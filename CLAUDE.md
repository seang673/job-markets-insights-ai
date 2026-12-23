# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Job market insights tool. Scrapes job postings, enriches them with LLM-extracted
structured fields, stores embeddings for similarity search, and surfaces
aggregate insights (top skills, tech stack, seniority) in a Gradio UI.

This is a **two-process app**: a FastAPI backend (port 8000) and a Gradio
frontend (`backend/app.py`) that talks to the backend over HTTP at
`http://127.0.0.1:8000` (the `API` constant). Both must be running. Keep it
`127.0.0.1`, not `localhost`: on this Windows setup `localhost` tries IPv6 `::1`
first and uvicorn listens on IPv4 only, which added ~2s to every backend call.

## Running

All commands must run from the `backend/` directory — module imports
(`app.*`, `embeddings.*`) and the ChromaDB path (`vector_store`, relative to cwd)
only resolve when cwd is `backend/`.

```bash
cd backend
.\venv\Scripts\activate          # venv lives at backend/venv (Windows)

uvicorn app.main:app --reload    # backend API on :8000
python app.py                    # Gradio frontend (separate terminal), :7860
```

There is no test suite. `backend/test_pw.py` is an ad-hoc Playwright scratch
script, not part of CI. Several modules have `if __name__ == "__main__"` blocks
for manual runs, but some call their entrypoints with no args and will error —
they are not maintained entrypoints.

### Maintenance scripts

Run from `backend/` (they use the app's async session + the `vector_store/`
path). Both default to a **dry run** and only mutate data with `--apply`:

```bash
python dedupe_jobs.py [--apply]              # remove duplicate job_postings rows + their embeddings
python prune_orphan_embeddings.py [--apply]  # drop ChromaDB embeddings with no matching Postgres row
```

In this environment `pip install` hits an SSL cert error; work around it with
`pip install <pkg> --trusted-host pypi.org --trusted-host files.pythonhosted.org`.

## Required environment (`.env` at repo root)

`load_dotenv()` is called from the `backend/` cwd and walks up to the repo-root
`.env` (which is gitignored).

- `OPENAI_API_KEY` — used for both LLM extraction and embeddings.
- `JSEARCH_API_KEY` — RapidAPI key for the JSearch job-search API.
- `DATABASE_URL` — async SQLAlchemy URL, e.g.
  `postgresql+asyncpg://postgres:<password>@localhost:5432/job_insights`.

## Architecture & data flow

The scrape pipeline is triggered by `POST /api/scrape?role=...` and runs
synchronously end-to-end:

1. **`app/ingestion/ingest_jobs.py`** → calls `scrape_jsearch` and writes raw
   `JobPosting` rows via `crud.create_job_posting`. That helper **de-duplicates
   at insert**: `find_duplicate_posting` matches on `(title, company, location)`
   case-insensitively and returns the existing row instead of inserting, so
   re-scraping a role no longer piles up duplicates (which previously each became
   their own ChromaDB embedding).
2. **`app/scraping/jsearch_scraper.py`** → fetches postings from the JSearch
   RapidAPI endpoint. (The `fetch_job_details` LinkedIn-scraping helper exists
   but is not wired into the active pipeline.)
3. **`app/llm/process_jobs.py`** → finds rows missing enrichment, calls
   `extract_job_insights` (OpenAI `gpt-5.4-mini`, strict-JSON system prompt in
   `app/llm/extractor.py`) to fill `skills_extracted`, `tech_stack`,
   `seniority`, `summary`, then generates an embedding (`text-embedding-3-small`)
   and upserts it into ChromaDB.

`GET /api/insights/overview?role=...&seniority=...&days=...` aggregates the
enriched fields in Python (`collections.Counter`) — `skills_extracted`/`tech_stack`
are stored as comma-joined strings and split back apart at query time. The Gradio
frontend renders these as Plotly charts (data columns are the lowercase keys
`name`/`count`/`level`; pass display titles via Plotly Express `labels=`, not by
renaming `x`/`y`). All three query params are optional and compose: **omitting
`role` aggregates across every posting**, omitting `seniority` aggregates across
levels, and omitting `days` aggregates across all time. The Gradio dropdown's
default "All Roles" option (`ALL_ROLES` in `app.py`) relies on this by calling the
endpoint with no `role` param; separate seniority and "Time Window" dropdowns
drive the other two filters (the window maps a label to a `days` int and filters
on `date_scraped`).

The same endpoint also returns a salary distribution (`salary_data` +
`salary_group_by`) for a box-plot. Salary points are derived at query time by
`_annualized_usd_midpoint` in `app/api/insights.py`: it takes the midpoint of
JSearch's raw `job_min_salary`/`job_max_salary` range, annualizes it via
`_PERIOD_FACTORS` (HOUR/DAY/WEEK/MONTH→YEAR), **skips non-USD postings**, and
drops parses outside `_MIN_ANNUAL`/`_MAX_ANNUAL` sanity bounds. Grouping is
adaptive: when a single `role` is in view the box-plot groups by seniority,
otherwise by role.

`DELETE /api/jobs` deletes postings for a given `role`, or — when `role` is
omitted — **every** posting in the table. The Gradio "All Roles" view keeps the
delete button enabled (delete-all) but disables scraping, which is inherently
role-specific. Note: delete only touches the Postgres table, not ChromaDB. The
Gradio delete button only reveals an inline "are you sure?" banner (two extra
buttons, shown/hidden via component visibility) before calling the same
endpoint — this is a client-side UX gate, not a server-side safeguard.

Similarity search (`GET /api/similar/{job_id}`) re-embeds the stored job and
queries ChromaDB by cosine distance. **This HTTP endpoint has no caller** — the
Gradio UI never hits it; the resume matcher below reuses the underlying
`query_similar_jobs()` helper directly instead.

### AI summary bot (Market Insights page only)

A fixed bottom-right sparkle button (`ai_fab`) opens an orange SVG bot
(`AI_BOT_SVG` in `app.py`) whose speech bubble types out a one-shot summary of
the current query. It is not a chatbot: no user input. Flow:

1. `GET /api/insights/summary?role&seniority&days` (`app/api/insights.py`) runs
   the same `_aggregate()` helper as `/insights/overview`, so the summary and the
   charts always describe identical data. It condenses salary points to
   min/median/max plus per-group medians (`_salary_summary`).
2. No data (zero postings, or no skills and no tech) → returns a fixed
   "more role data is needed" message with **no LLM call**.
3. Otherwise `generate_insights_summary` (`app/llm/summarizer.py`, `gpt-5.4-mini`,
   legacy SDK, run via `asyncio.to_thread`) writes plain text (no markdown, since
   half-typed `**` renders badly) grounded strictly in the JSON: overview, top
   skills/tech with counts, and 3 tips that each cite a skill/tech from the data.

Frontend wiring: `toggle_bot` / `reset_bot` are `queue=False` instant state flips;
`stream_summary` is a generator chained with `.then` that yields one character
per step (the typewriter effect). The bot's mood (`thinking`/`talking`/`idle`) is
driven by `elem_classes` on `#ai-bot`, so per-character updates only re-render
the bubble. A per-session counter (`_bot_gen`) stops a stale typewriter loop when
the user closes the bot or changes the query. Any dropdown change, scrape or
delete hides and resets the bot, because its summary describes a single query.
The components live only in the main `gr.Blocks`, never in the `/explore` route.

### Resume matcher (`/explore` page)

The Gradio second page (`demo.route("Resume Matcher", "/explore")` in `app.py`)
lets a user upload a résumé and see the most similar stored jobs. Flow behind
`POST /api/search/resume` (`app/api/resume.py`):

1. Extract text — `pypdf` for `.pdf`, raw UTF-8 decode for `.txt`.
2. `extract_resume_insights` (`app/llm/resume_extractor.py`) — a near-clone of
   the job `extractor.py` (same `gpt-5.4-mini`, strict-JSON pattern) that returns
   `{title, tech_stack, skills, summary}`.
3. `embed_job(...)` (reused unchanged from `embeddings/embedder.py`) →
   `query_similar_jobs(...)` → **join the returned ChromaDB ids back to Postgres**
   to hydrate full fields (ChromaDB metadata only stores title/company/location/url).

Results are **restricted to jobs scraped within `_RECENT_DAYS` (30)**. ChromaDB
has no timestamp in its metadata, so recency is enforced at query time on Postgres
`date_scraped`, **not** by deleting old embeddings: the endpoint over-fetches a
candidate pool (`candidate_k = max(top_k*5, 50)`) from ChromaDB, then the Postgres
hydration query filters `date_scraped >= now - 30d` and the result loop trims back
to `top_k`, preserving ChromaDB's nearest-first order. This keeps the vector store
intact and avoids index-mutating writes on the read path.

The frontend renders results as HTML "media cards" via a `gr.HTML` component
(not Markdown) styled by CSS in `app.py`; cosine distance is shown as a match %
(`round((1 - distance) * 100)`).

### Storage

- **PostgreSQL** holds the relational `job_postings` table (`app/db/models.py`).
  Access is fully async via SQLAlchemy `asyncpg`. The connection string is read
  from the `DATABASE_URL` environment variable (`.env`); `app/db/database.py`
  raises at import if it is unset.
- **ChromaDB** (`backend/vector_store/`, committed to the repo) is a persistent
  local vector store, collection `jobs`, cosine space. Wrapped by
  `embeddings/vector_store.py`. Embeddings are keyed by `str(job.id)`.

The two stores **drift**: `DELETE /api/jobs` and dedup only touch Postgres, so
deleted postings leave orphaned embeddings behind (ChromaDB can hold far more
vectors than there are rows). `prune_orphan_embeddings.py` reconciles them.

There is **no migration tooling and no `Base.metadata.create_all`** call — the
Postgres database and `job_postings` table must be provisioned manually before
the backend will work.

## Things that will trip you up

- **Legacy OpenAI SDK** (`openai==0.28.1`): code uses `openai.ChatCompletion.create`
  and `openai.Embedding.create`. Do not upgrade to the 1.x SDK without rewriting
  these call sites.
- **`requirements.txt` is incomplete / inconsistent**: it lists `psycopg2-binary`
  but the code uses `asyncpg`, lists `pinecone-client`/`pinecone-plugin-interface`
  that nothing imports (the actual vector store is ChromaDB), and omits runtime
  deps that are installed in the venv (fastapi, uvicorn, gradio, httpx,
  beautifulsoup4, plotly, `pypdf` for résumé parsing). Treat `backend/venv` as
  the source of truth for what's actually installed.
- **Dead routes**: the `app/routes/jobs.py` CRUD router (`POST/GET /api/jobs`,
  `GET /api/jobs/{id}`) and `GET /api/similar/{job_id}` have no caller — scraping
  writes via `create_job_posting` directly, not over HTTP. Only `POST /api/scrape`,
  `GET /api/insights/overview`, `GET /api/insights/summary`, `DELETE /api/jobs`,
  and `POST /api/search/resume` are actually exercised by the UI.
- **CORS** in `app/main.py` still allows `http://localhost:5173` — leftover from
  a removed React frontend; the live UI is Gradio.
- **Gradio multipage navbar**: `gr.Navbar(visible=False, main_page_name=False)`
  does *not* reliably suppress the auto-generated top-right "Home" button in this
  Gradio (6.x) build. It is hidden instead by a CSS rule in `app.py`'s `CSS`
  string (`.nav-holder { display: none !important; }`). The app's real navigation
  is two custom `gr.Button(link=...)` elements in the header row, outside
  `.nav-holder`. Cross-page navigation uses `demo.route(...)` (`/` and `/explore`).
- `process_jobs.py` marks jobs with no description as "processed" by setting all
  enrichment fields to empty strings, so they won't be retried.
- **The vector store is tracked in git and drifts into unrelated commits**:
  `.gitignore` has a `chroma_store/` entry that doesn't match the actual
  `backend/vector_store/` directory name, so `chroma.sqlite3` and its per-collection
  `*.bin` files are committed. Any scrape/embed run rewrites these binary files,
  so they show up as diffs in nearly every commit — avoid bundling them into
  unrelated changes, or fix the `.gitignore` entry. (`__pycache__/` itself *is*
  correctly ignored and untracked.)

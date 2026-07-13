import html
import os
import statistics

import gradio as gr
import requests
import plotly.express as px
import plotly.graph_objects as go

API = "http://localhost:8000"

# Special dropdown option that aggregates insights across every saved role.
# Sending no `role` param makes the backend skip its WHERE filter.
ALL_ROLES = "All Roles"

# Same idea for seniority: the sentinel option omits the `seniority` param so
# the backend aggregates across every level. The remaining values mirror the
# fixed set the LLM extractor emits (see app/llm/extractor.py).
ALL_SENIORITIES = "All Seniorities"
SENIORITY_LEVELS = [
    ALL_SENIORITIES,
    "Junior",
    "Mid-Level",
    "Senior",
    "Lead",
    "Principal",
    "Unknown",
]

ALL_TIME = "All Time"
DATE_RANGES = [ALL_TIME, "Past Week", "Past Month", "Past 3 Months", "Past 6 Months", "Past Year"]
_DATE_RANGE_DAYS = {
    "Past Week": 7,
    "Past Month": 30,
    "Past 3 Months": 90,
    "Past 6 Months": 180,
    "Past Year": 365,
}

# ---- UI styling -------------------------------------------------------------

# A richer theme than the default: indigo accents, slate neutrals, and a
# slightly larger, bolder type scale so headings and labels stand out.
THEME = gr.themes.Soft(
    primary_hue=gr.themes.colors.amber,
    secondary_hue=gr.themes.colors.pink,
    neutral_hue=gr.themes.colors.slate,
    font=[gr.themes.GoogleFont("Inter"), "ui-sans-serif", "system-ui", "sans-serif"],
).set(
    body_background_fill="*neutral_50",
    block_background_fill="white",
    block_shadow="0 1px 3px rgba(0,0,0,0.08)",
    block_radius="14px",
)

CSS = """
/* Hide Gradio's auto-generated multipage navbar (the default top-right "Home"
   button). The Python-side gr.Navbar(visible=False, main_page_name=False) does
   not reliably suppress it in this Gradio build, so we hide its wrapper here.
   Our own header buttons live outside .nav-holder and are unaffected. */
.nav-holder { display: none !important; }

/* Soft gradient backdrop instead of flat white */
.gradio-container {
    background: linear-gradient(160deg, #fefce8 0%, #f0f9ff 50%, #fdf2f8 100%) !important;
}

/* App heading */
#app-title h1 {
    font-size: 2.3rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    background: linear-gradient(90deg, #f59e0b, #ec4899);
    -webkit-background-clip: text;
    background-clip: text;
    -webkit-text-fill-color: transparent;
    margin-bottom: 0.1rem;
}
#app-subtitle p {
    color: #64748b;
    font-size: 1.02rem;
    margin-top: 0;
}

/* Make the action buttons compact and natural-sized rather than full width */
#action-row { align-items: flex-end; gap: 10px; }
#scrape-btn, #delete-btn {
    max-width: 220px;
    font-weight: 600;
    border-radius: 10px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.08);
}

/* Stronger summary text */
#summary-box { font-size: 1.05rem; }

/* Header row: title block on the left, nav button pinned top-right */
#header-row { align-items: flex-start; }
#nav-col { align-items: flex-end; }
#nav-btn {
    max-width: 200px;
    font-weight: 600;
    border-radius: 10px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.08);
}

/* ---- Resume matcher result cards ---- */
#match-results .job-results-head {
    font-size: 1.15rem;
    font-weight: 700;
    color: #1e293b;
    margin: 2px 0 16px 2px;
}
.job-card-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
    gap: 16px;
}
.job-card {
    position: relative;
    background: white;
    border: 1px solid #f1f5f9;
    border-radius: 14px;
    padding: 18px 18px 16px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
    transition: transform 0.15s ease, box-shadow 0.15s ease;
    display: flex;
    flex-direction: column;
    gap: 9px;
}
.job-card:hover {
    transform: translateY(-3px);
    box-shadow: 0 10px 26px rgba(236,72,153,0.16);
}
.job-card .jc-title {
    font-size: 1.06rem;
    font-weight: 700;
    color: #1e293b;
    line-height: 1.3;
    padding-right: 66px;
}
.job-card .jc-meta { font-size: 0.9rem; color: #64748b; margin-top: -2px; }
.job-card .jc-badge {
    position: absolute;
    top: 15px;
    right: 15px;
    background: linear-gradient(90deg, #f59e0b, #ec4899);
    color: white;
    font-weight: 700;
    font-size: 0.78rem;
    padding: 4px 11px;
    border-radius: 999px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.18);
}
.job-card .jc-pill {
    display: inline-block;
    width: fit-content;
    font-size: 0.74rem;
    font-weight: 600;
    color: #b45309;
    background: #fef3c7;
    border-radius: 999px;
    padding: 2px 11px;
}
.job-card .jc-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.job-card .chip {
    font-size: 0.72rem;
    font-weight: 500;
    padding: 3px 9px;
    border-radius: 8px;
    white-space: nowrap;
}
.job-card .chip-tech { background: #fff7ed; color: #c2410c; border: 1px solid #fed7aa; }
.job-card .chip-skill { background: #fdf2f8; color: #be185d; border: 1px solid #fbcfe8; }
.job-card .jc-summary {
    font-size: 0.85rem;
    color: #64748b;
    line-height: 1.45;
    display: -webkit-box;
    -webkit-line-clamp: 3;
    -webkit-box-orient: vertical;
    overflow: hidden;
}
.job-card .jc-link {
    margin-top: auto;
    align-self: flex-start;
    padding-top: 4px;
    font-size: 0.85rem;
    font-weight: 600;
    text-decoration: none;
    color: #ec4899;
}
.job-card .jc-link:hover { color: #f59e0b; }
.match-empty { color: #64748b; font-size: 1rem; padding: 10px 2px; }
"""

# Give the Plotly charts a transparent backdrop so they blend with the cards.
def _style_fig(fig):
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#334155"),
        title_font=dict(size=18, color="#1e293b"),
        margin=dict(l=10, r=10, t=50, b=10),
    )
    return fig

# Empty-state placeholder. A bare px.scatter() renders default axes/gridlines,
# so an empty chart looks broken; this strips the axes and centers a message in
# the plot area so blank slots read as intentional.
def _empty_fig(text="No data yet"):
    fig = go.Figure()
    fig.add_annotation(
        text=text,
        showarrow=False,
        xref="paper", yref="paper", x=0.5, y=0.5,
        font=dict(family="Inter, sans-serif", size=15, color="#94a3b8"),
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        margin=dict(l=10, r=10, t=50, b=10),
    )
    return fig

#Loading and displaying insights for job
def load_insights(role, seniority=ALL_SENIORITIES, date_range=ALL_TIME):
    # Each sentinel omits that param so the backend skips the WHERE filter.
    params = {}
    if role and role != ALL_ROLES:
        params["role"] = role
    if seniority and seniority != ALL_SENIORITIES:
        params["seniority"] = seniority
    if date_range and date_range != ALL_TIME:
        params["days"] = _DATE_RANGE_DAYS[date_range]

    res = requests.get(f"{API}/api/insights/overview", params=params).json()
    if (
        "top_skills" not in res
        or not res["top_skills"]
        or res.get("total_jobs", 0) == 0
    ):
        role_scope = "any role" if role == ALL_ROLES else f"'{role}'"
        sen_scope = "" if seniority == ALL_SENIORITIES else f" at '{seniority}' level"
        time_scope = "" if date_range == ALL_TIME else f" in the {date_range.lower()}"
        msg = f"**No job data found for {role_scope}{sen_scope}{time_scope}.**\nTry scraping some jobs first."
        hint = "Scrape some jobs to populate this chart"
        return (
            msg,
            _empty_fig(f"No skills data yet — {hint.lower()}"),
            _empty_fig(f"No tech-stack data yet — {hint.lower()}"),
            _empty_fig(f"No seniority data yet — {hint.lower()}"),
            _empty_fig(f"No salary data yet — {hint.lower()}"),
        )

    # Build charts
    skills_fig = _style_fig(px.bar(
        res["top_skills"],
        x="count",
        y="name",
        orientation="h",
        title="Top Skills",
        labels={"count": "Count", "name": "Skill Name"},
        color_discrete_sequence=["#22c55e"]
    ))

    tech_fig = _style_fig(px.bar(
        res["top_tech_stack"],
        x="count",
        y="name",
        orientation="h",
        title="Top Tech Stack",
        labels={"count": "Count", "name": "Tech Stack Name"},
        color_discrete_sequence=["#f59e0b"]
    ))

    seniority_fig = _style_fig(px.pie(
        res["seniority_distribution"],
        names="level",
        values="count",
        title="Seniority Distribution",
        color_discrete_sequence=["#ef4444", "#f59e0b", "#22c55e", "#0ea5e9", "#8b5cf6", "#ec4899"]
    ))

    # Salary box-plot. Grouped adaptively by the backend (per-role in the
    # "All Roles" view, per-seniority otherwise). JSearch reports salary on
    # only a minority of postings, so this can be empty even when other charts
    # are populated — fall back to a blank placeholder in that case.
    salary_data = res.get("salary_data", [])
    salary_count = len(salary_data)
    if salary_data:
        group_by = res.get("salary_group_by", "group")
        group_label = group_by.capitalize()

        # X-axis order: seniority follows the career ladder; roles sort by
        # median pay (highest first) so the comparison reads left-to-right.
        by_group = {}
        for row in salary_data:
            by_group.setdefault(row["group"], []).append(row["salary"])
        if group_by == "seniority":
            ladder = [s for s in SENIORITY_LEVELS if s != ALL_SENIORITIES] + ["Unknown"]
            order = [g for g in ladder if g in by_group]
        else:
            order = sorted(by_group, key=lambda g: statistics.median(by_group[g]), reverse=True)

        salary_fig = _style_fig(px.box(
            salary_data,
            x="group",
            y="salary",
            color="group",
            points="all",  # overlay every posting so sparse groups still read
            category_orders={"group": order},
            title=f"Salary Distribution by {group_label} (annualized USD)",
            color_discrete_sequence=px.colors.qualitative.Set2,
        ))
        # Show the mean line, spread overlaid points, and format pay as currency.
        salary_fig.update_traces(
            boxmean=True,
            jitter=0.4,
            pointpos=0,
            marker=dict(size=7, opacity=0.7),
            hoveron="boxes",
            hovertemplate=(
                "<b>%{x}</b><br>"
                "Median: $%{median:,.0f}<br>"
                "Mean:   $%{mean:,.0f}<br>"
                "Q3 (75th pct): $%{q3:,.0f}<br>"
                "Q1 (25th pct): $%{q1:,.0f}<br>"
                "Upper fence: $%{upperfence:,.0f}<br>"
                "Lower fence: $%{lowerfence:,.0f}<br>"
                "<extra></extra>"
            ),
        )
        salary_fig.update_layout(
            showlegend=False,
            boxgap=0.4,
            xaxis_title=None,
            yaxis_title="Annual salary (USD)",
            yaxis=dict(tickprefix="$", tickformat=",.0f"),
        )
    else:
        # JSearch reports salary on only a minority of postings, so this can be
        # empty even when the other charts are populated.
        salary_fig = _empty_fig("No salary data reported — scrape more jobs to populate the box-plot")

    label = ALL_ROLES if role == ALL_ROLES else res["role"]
    sen_label = ALL_SENIORITIES if seniority == ALL_SENIORITIES else seniority
    summary = (
        f"**Total Number of {label} Jobs:** {res['total_jobs']}  \n"
        f"**Role:** {label}  \n"
        f"**Seniority:** {sen_label}  \n"
        f"**Time Window:** {date_range}  \n"
        f"**Postings with salary data:** {salary_count}"
        + ("  _(scrape more to populate the box-plot)_" if salary_count == 0 else "")
    )

    return summary, skills_fig, tech_fig, seniority_fig, salary_fig

# Load insights and toggle the action buttons. Scraping targets a single role,
# so it's disabled in the "All Roles" view; delete stays enabled there and
# clears every posting in the database.
def load_view(role, seniority, date_range=ALL_TIME):
    summary, skills_fig, tech_fig, seniority_fig, salary_fig = load_insights(role, seniority, date_range)
    scrape_enabled = role != ALL_ROLES
    return (
        summary,
        skills_fig,
        tech_fig,
        seniority_fig,
        salary_fig,
        gr.update(interactive=scrape_enabled),
        gr.update(interactive=True),
    )

#Scraping jobs and refreshing insights
def scrape_and_refresh(role, seniority, date_range=ALL_TIME):
    # Scraping is role-specific (it drives the JSearch query); seniority and
    # date_range are only view filters applied when we refresh insights below.
    if role == ALL_ROLES:
        gr.Warning("Select a specific role to scrape jobs.")
        return
    yield (
          # button
        None, None, None, None, None,  # placeholders for charts/summary
        gr.update(value="Scraping...", interactive=False),
        gr.update(value="Delete Scraped Jobs", variant="stop", interactive=False)
    )
    gr.Info(f"Scraping more jobs for {role} role, this usually takes around 1 minute...")

    # Trigger scraping
    requests.post(f"{API}/api/scrape?role={role}")

    gr.Info("Scraping complete!")

    # After scraping, fetch updated insights
    summary, skills_fig, tech_fig, seniority_fig, salary_fig = load_insights(role, seniority, date_range)

    yield(
        summary,
        skills_fig,
        tech_fig,
        seniority_fig,
        salary_fig,
        gr.update(value="Scrape More Jobs", interactive=True),
        gr.update(value="Delete Scraped Jobs", variant="stop", interactive=True)
    )

    return (summary, skills_fig, tech_fig, seniority_fig, salary_fig, gr.update(value="Scrape More Jobs", interactive=True))

#Delete jobs, narrowed by the active role and seniority filters. With both set
#to their "All ..." sentinels this deletes every posting in the database.
def delete_jobs(role, seniority, date_range=ALL_TIME):
    is_all_roles = role == ALL_ROLES
    is_all_seniorities = seniority == ALL_SENIORITIES
    try:
        yield (
          # button
            None, None, None, None, None,  # placeholders for charts/summary
            gr.update(value="Scrape More Jobs", interactive=False),
            gr.update(value="Deleting...", variant="stop", interactive=False)
        )
        # Omit each param at its sentinel so the backend skips that filter:
        # no role => every role, no seniority => every level.
        params = {}
        if not is_all_roles:
            params["role"] = role
        if not is_all_seniorities:
            params["seniority"] = seniority
        resp = requests.delete(f"{API}/api/jobs", params=params).json()
        deleted = resp.get("deleted", 0)

        role_scope = "all roles" if is_all_roles else f"role: {role}"
        sen_scope = "" if is_all_seniorities else f", seniority: {seniority}"
        gr.Info(f"Deleted {deleted} jobs for {role_scope}{sen_scope}")
        summary, skills_fig, tech_fig, seniority_fig, salary_fig = load_insights(role, seniority, date_range)

        yield(
            summary,
            skills_fig,
            tech_fig,
            seniority_fig,
            salary_fig,
            # Scrape stays disabled while viewing "All Roles".
            gr.update(value="Scrape More Jobs", interactive=not is_all_roles),
            gr.update(value="Delete Scraped Jobs", variant="stop", interactive=True)
        )

    except Exception as e:
        gr.Error(f"Failed to delete jobs: {e}")
        return None, None, None, None, None, gr.update(value="Scrape More Jobs", interactive=True),  gr.update(value="Delete Scraped Jobs", variant="stop", interactive=True)


with gr.Blocks(theme=THEME, css=CSS, title="Job Market Insights") as demo:
    # Multi-page app: suppress Gradio's auto-generated navbar (and its default
    # "Home" page button via main_page_name=False) so the custom top-right button
    # below is the only navigation affordance.
    gr.Navbar(visible=False, main_page_name=False)

    with gr.Row(elem_id="header-row"):
        with gr.Column(scale=8):
            gr.Markdown("# Job Market Insights In Technology", elem_id="app-title")
            gr.Markdown(
                "Explore in-demand skills, tech stacks, and seniority trends across tech roles.",
                elem_id="app-subtitle",
            )
        with gr.Column(scale=1, min_width=180, elem_id="nav-col"):
            # `link=` turns the button into a client-side navigation to the
            # /explore route defined below — no callback needed.
            gr.Button(
                "Resume Job Matcher →", link="/explore", variant="secondary",
                size="sm", elem_id="nav-btn",
            )

    with gr.Row(elem_id="action-row"):
        role = gr.Dropdown(
            [ALL_ROLES,
             "Software Engineer",
             "Data Scientist",
             "Machine Learning Engineer",
             "Quality Assurance Engineer",
             "Backend Engineer",
             "Frontend Engineer",
             "DevOps Engineer",
             "Full Stack Engineer",
             "AI Engineer"
            ],
            label="Select Role",
            value=ALL_ROLES,
            scale=3,
        )
        seniority = gr.Dropdown(
            SENIORITY_LEVELS,
            label="Select Seniority",
            value=ALL_SENIORITIES,
            scale=2,
        )
        date_range = gr.Dropdown(
            DATE_RANGES,
            label="Time Window",
            value=ALL_TIME,
            scale=2,
        )
        scrape_btn = gr.Button(
            "Scrape More Jobs", variant="primary", size="sm",
            scale=1, min_width=160, elem_id="scrape-btn",
        )
        delete_btn = gr.Button(
            "Delete Scraped Jobs", variant="stop", size="sm",
            scale=1, min_width=160, elem_id="delete-btn",
        )

    summary = gr.Markdown(elem_id="summary-box")

    with gr.Row():
        skills_chart = gr.Plot()
        tech_chart = gr.Plot()

    seniority_chart = gr.Plot()

    # Salary box-plot — full width below the pie since box-plots read better wide.
    salary_chart = gr.Plot()

    _outputs = [summary, skills_chart, tech_chart, seniority_chart, salary_chart, scrape_btn, delete_btn]

    demo.load(load_view, inputs=[role, seniority, date_range], outputs=_outputs)
    role.change(load_view, inputs=[role, seniority, date_range], outputs=_outputs)
    seniority.change(load_view, inputs=[role, seniority, date_range], outputs=_outputs)
    date_range.change(load_view, inputs=[role, seniority, date_range], outputs=_outputs)
    scrape_btn.click(scrape_and_refresh, inputs=[role, seniority, date_range], outputs=_outputs)
    delete_btn.click(delete_jobs, inputs=[role, seniority, date_range], outputs=_outputs)

# ---- Second page: Resume Job Matcher ---------------------------------------

_MATCH_PROMPT = '<div class="match-empty">Upload a resume (.pdf or .txt) and click <b>Find Matching Jobs (Past Month) </b>.</div>'


def _chips(raw, cls, limit=8):
    items = [x.strip() for x in (raw or "").split(",") if x.strip()][:limit]
    return "".join(f'<span class="chip {cls}">{html.escape(x)}</span>' for x in items)


def _job_card(job):
    score = job.get("score")
    match_pct = round((1 - score) * 100) if score is not None else None
    title     = html.escape(job.get("title") or "Untitled Role")
    company   = html.escape(job.get("company") or "")
    location  = html.escape(job.get("location") or "")
    seniority = html.escape(job.get("seniority") or "")
    summary   = html.escape(job.get("summary") or "")
    url       = job.get("url") or ""

    meta_bits = " · ".join(b for b in [company, location] if b)
    badge = f'<span class="jc-badge">{match_pct}% match</span>' if match_pct is not None else ""
    meta  = f'<div class="jc-meta">{meta_bits}</div>' if meta_bits else ""
    pill  = f'<span class="jc-pill">{seniority}</span>' if seniority else ""

    tech_chips  = _chips(job.get("tech_stack"), "chip-tech")
    skill_chips = _chips(job.get("skills_extracted"), "chip-skill")
    tech_block  = f'<div class="jc-chips">{tech_chips}</div>' if tech_chips else ""
    skill_block = f'<div class="jc-chips">{skill_chips}</div>' if skill_chips else ""

    summary_block = f'<div class="jc-summary">{summary}</div>' if summary else ""
    link = (
        f'<a class="jc-link" href="{html.escape(url)}" target="_blank" rel="noopener">View posting →</a>'
        if url else ""
    )

    return (
        '<div class="job-card">'
        f'{badge}<div class="jc-title">{title}</div>{meta}{pill}'
        f'{tech_block}{skill_block}{summary_block}{link}'
        '</div>'
    )


def match_resume(file):
    if file is None:
        return _MATCH_PROMPT

    try:
        file_path = file.name if hasattr(file, "name") else file
        filename = os.path.basename(file_path)
        with open(file_path, "rb") as f:
            file_bytes = f.read()
        res = requests.post(
            f"{API}/api/search/resume",
            files={"file": (filename, file_bytes, "application/octet-stream")},
        ).json()
    except Exception as e:
        return f'<div class="match-empty"><b>Error:</b> Could not reach the backend — {html.escape(str(e))}</div>'

    results = res.get("results", [])
    if not results:
        return (
            '<div class="match-empty"><b>No matching jobs found.</b> '
            'Try scraping some jobs first, then re-upload your resume.</div>'
        )

    head = f'<div class="job-results-head">{len(results)} best-matching jobs</div>'
    cards = "".join(_job_card(job) for job in results)
    return f'{head}<div class="job-card-grid">{cards}</div>'


with demo.route("Resume Matcher", "/explore", show_in_navbar=False):
    gr.Navbar(visible=False, main_page_name=False)
    with gr.Row(elem_id="header-row"):
        with gr.Column(scale=8):
            gr.Markdown("# Resume Job Matcher", elem_id="app-title")
            gr.Markdown(
                "Upload your resume and we'll find the most semantically similar jobs in the database.",
                elem_id="app-subtitle",
            )
        with gr.Column(scale=1, min_width=180, elem_id="nav-col"):
            gr.Button("← Market Insights", link="/", variant="secondary", size="sm", elem_id="nav-btn")

    with gr.Row():
        with gr.Column(scale=1):
            resume_file = gr.File(
                label="Upload Resume",
                file_types=[".pdf", ".txt"],
                type="filepath",
            )
            match_btn = gr.Button("Find Matching Jobs", variant="primary", size="lg")
        with gr.Column(scale=2):
            match_results = gr.HTML(
                _MATCH_PROMPT,
                elem_id="match-results",
            )

    match_btn.click(match_resume, inputs=[resume_file], outputs=[match_results])

demo.launch()
import html
import os
import re
import statistics
import time
from urllib.parse import quote

import numpy as np
import gradio as gr
import requests
import plotly.express as px
import plotly.graph_objects as go

# 127.0.0.1, not "localhost": on Windows, localhost tries IPv6 (::1) first and
# uvicorn listens on IPv4 only, adding ~2s to every backend call.
API = "http://127.0.0.1:8000"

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
#scrape-btn, #delete-btn, #clear-btn {
    max-width: 220px;
    font-weight: 600;
    border-radius: 10px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.08);
}
/* Tight vertical stack: Clear Search sits directly above Scrape More Jobs */
#scrape-col { gap: 6px; }

/* Inline reconfirmation banner shown before the destructive delete fires */
#delete-confirm-row {
    align-items: center;
    gap: 14px;
    background: #fff1f2;
    border: 1px solid #fecdd3;
    border-radius: 10px;
    padding: 10px 14px;
    margin-top: -6px;
}
#delete-confirm-text { flex-grow: 1; font-weight: 600; color: #9f1239; }
#confirm-delete-btn, #cancel-delete-btn { max-width: 140px; }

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
def _query_params(role, seniority, date_range):
    # Each sentinel omits that param so the backend skips the WHERE filter.
    params = {}
    if role and role != ALL_ROLES:
        params["role"] = role
    if seniority and seniority != ALL_SENIORITIES:
        params["seniority"] = seniority
    if date_range and date_range != ALL_TIME:
        params["days"] = _DATE_RANGE_DAYS[date_range]
    return params


def load_insights(role, seniority=ALL_SENIORITIES, date_range=ALL_TIME):
    params = _query_params(role, seniority, date_range)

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
        # hoveron="points" (scoped to the box trace only) disables hover on the
        # box/whisker area entirely, leaving just the overlaid dots hoverable --
        # each showing its own posting's salary. Positional Q1/median/Q3 hover is
        # provided separately below via synthetic marker traces, since no native
        # Plotly box option exposes per-statistic positional hover.
        salary_fig.update_traces(
            selector=dict(type="box"),
            boxmean=True,
            jitter=0.4,
            pointpos=0,
            marker=dict(size=7, opacity=0.7),
            hoveron="points",
            hovertemplate="<b>%{x}</b><br>$%{y:,.0f}<extra></extra>",
        )

        # Invisible marker traces at each group's Q1/median/Q3 height so hovering
        # near a specific line on the box shows just that one stat. np.percentile's
        # default interpolation matches Plotly's default box quartilemethod, so
        # these align exactly with the box's own rendered lines.
        quartiles = {g: np.percentile(by_group[g], [25, 50, 75]) for g in order}
        for stat_label, stat_index in (("Q1", 0), ("Median", 1), ("Q3", 2)):
            salary_fig.add_trace(go.Scatter(
                x=order,
                y=[quartiles[g][stat_index] for g in order],
                mode="markers",
                marker=dict(opacity=0, size=20),
                hovertemplate=f"{stat_label}: $" + "%{y:,.0f}<extra></extra>",
                showlegend=False,
                name="",
            ))

        salary_fig.update_layout(
            showlegend=False,
            boxgap=0.4,
            xaxis_title=None,
            yaxis_title="Annual salary (USD)",
            yaxis=dict(tickprefix="$", tickformat=",.0f"),
            hoverdistance=30,
        )
    else:
        # JSearch reports salary on only a minority of postings, so this can be
        # empty even when the other charts are populated.
        salary_fig = _empty_fig("No salary data reported — scrape more jobs to populate the box-plot with salary data")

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

# Resets all three filters to their "All ..." sentinels and refreshes the view,
# so clearing the search is a single click rather than three dropdown resets.
def clear_search():
    return (ALL_ROLES, ALL_SENIORITIES, ALL_TIME) + load_view(ALL_ROLES, ALL_SENIORITIES, ALL_TIME)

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

#Reveals the inline reconfirmation banner, naming exactly what's about to be
#deleted so the scope (e.g. "all roles") is clear before the user commits.
def show_delete_confirm(role, seniority):
    role_scope = "all roles" if role == ALL_ROLES else f"role **{role}**"
    sen_scope = "" if seniority == ALL_SENIORITIES else f", seniority **{seniority}**"
    msg = f"⚠️ Are you sure you want to delete all scraped jobs for {role_scope}{sen_scope}? This cannot be undone."
    return gr.update(visible=True), msg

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


# ---- AI summary bot (Market Insights page only) ------------------------------
# A fixed bottom-right sparkle button reveals an orange bot that types out an
# LLM-written summary of exactly the data behind the current role/seniority/
# time-window query (GET /api/insights/summary). Not a chatbot: one-shot only.


def _sparkle(cx, cy, r, k=0.16):
    """SVG path for a four-point sparkle with concave sides, centred on (cx, cy)."""
    a = r * k
    return (
        f"M{cx:g} {cy - r:g} Q{cx + a:g} {cy - a:g} {cx + r:g} {cy:g} "
        f"Q{cx + a:g} {cy + a:g} {cx:g} {cy + r:g} Q{cx - a:g} {cy + a:g} {cx - r:g} {cy:g} "
        f"Q{cx - a:g} {cy - a:g} {cx:g} {cy - r:g}Z"
    )


# Sparkle icon for the floating button (and the bubble header), as a CSS data URI.
_SPARKLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#fbbf24"/><stop offset="1" stop-color="#f97316"/>'
    "</linearGradient></defs>"
    f'<path d="{_sparkle(10.5, 13.5, 9.5)}" fill="url(#g)"/>'
    f'<path d="{_sparkle(19.3, 4.7, 3.7)}" fill="url(#g)"/>'
    "</svg>"
)
_SPARKLE_URI = "data:image/svg+xml," + quote(_SPARKLE_SVG)

# The bot. Drawn once; its mood (idle / thinking / talking) is a class on the
# wrapper (#ai-bot.thinking, #ai-bot.talking), so streaming text never
# re-renders the SVG or restarts its animations.
AI_BOT_SVG = f"""
<svg class="aibot" viewBox="0 0 140 150" role="img" aria-label="AI summary assistant" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="aibot-shell" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#fdba74"/><stop offset="1" stop-color="#f97316"/>
    </linearGradient>
    <linearGradient id="aibot-spark" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#fde047"/><stop offset="1" stop-color="#f97316"/>
    </linearGradient>
    <radialGradient id="aibot-glow">
      <stop offset="0" stop-color="#fde68a" stop-opacity="0.95"/>
      <stop offset="1" stop-color="#fde68a" stop-opacity="0"/>
    </radialGradient>
  </defs>

  <ellipse class="aibot-shadow" cx="70" cy="144" rx="30" ry="4.5" fill="#7c2d12"/>

  <g class="aibot-float">
    <!-- antenna with a glowing sparkle tip (echoes the AI button) -->
    <line x1="70" y1="29" x2="70" y2="15" stroke="#ea580c" stroke-width="3.5" stroke-linecap="round"/>
    <circle class="aibot-halo" cx="70" cy="10" r="12" fill="url(#aibot-glow)"/>
    <path class="aibot-tip" d="{_sparkle(70, 10, 7.5)}" fill="url(#aibot-spark)" stroke="#ea580c" stroke-width="0.8" stroke-linejoin="round"/>

    <!-- arms sit behind the body -->
    <g class="aibot-arm aibot-arm-l">
      <rect x="27" y="101" width="12" height="25" rx="6" fill="#fb923c"/>
      <circle cx="33" cy="125" r="6.5" fill="#fdba74"/>
    </g>
    <g class="aibot-arm aibot-arm-r">
      <rect x="101" y="101" width="12" height="25" rx="6" fill="#fb923c"/>
      <circle cx="107" cy="125" r="6.5" fill="#fdba74"/>
    </g>

    <!-- neck + body with a sparkle "chest light" -->
    <rect x="61" y="91" width="18" height="10" rx="3" fill="#ea580c"/>
    <rect x="38" y="97" width="64" height="40" rx="18" fill="url(#aibot-shell)"/>
    <rect x="46" y="101" width="22" height="5" rx="2.5" fill="#fff" opacity="0.35"/>
    <circle cx="70" cy="118" r="10.5" fill="#fff7ed" stroke="#fed7aa" stroke-width="1.5"/>
    <path class="aibot-chest" d="{_sparkle(70, 118, 6.5)}" fill="url(#aibot-spark)"/>

    <!-- ear bolts -->
    <rect x="20" y="50" width="10" height="24" rx="5" fill="#ea580c"/>
    <rect x="110" y="50" width="10" height="24" rx="5" fill="#ea580c"/>

    <!-- head, highlight, and cream face screen -->
    <rect x="26" y="28" width="88" height="68" rx="24" fill="url(#aibot-shell)"/>
    <rect x="36" y="33" width="30" height="6" rx="3" fill="#fff" opacity="0.45"/>
    <rect x="36" y="42" width="68" height="44" rx="16" fill="#fff7ed" stroke="#fed7aa" stroke-width="1.5"/>

    <!-- eyes (blink; glance toward the bubble while thinking) -->
    <g class="aibot-eyes">
      <g class="aibot-eye">
        <ellipse cx="56" cy="60" rx="6" ry="7.5" fill="#7c2d12"/>
        <circle cx="58.2" cy="56.8" r="2" fill="#fff"/>
      </g>
      <g class="aibot-eye">
        <ellipse cx="84" cy="60" rx="6" ry="7.5" fill="#7c2d12"/>
        <circle cx="86.2" cy="56.8" r="2" fill="#fff"/>
      </g>
    </g>

    <!-- cheeks -->
    <ellipse cx="46" cy="72" rx="5.5" ry="3.2" fill="#fb7185" opacity="0.45"/>
    <ellipse cx="94" cy="72" rx="5.5" ry="3.2" fill="#fb7185" opacity="0.45"/>

    <!-- mouth: a smile at rest, an open animated mouth while talking -->
    <path class="aibot-mouth-smile" d="M63 73 Q70 79.5 77 73" fill="none" stroke="#7c2d12" stroke-width="3" stroke-linecap="round"/>
    <g class="aibot-mouth-talk">
      <ellipse cx="70" cy="75" rx="6" ry="5" fill="#7c2d12"/>
      <ellipse cx="70" cy="77.6" rx="3.6" ry="2" fill="#fb7185"/>
    </g>
  </g>
</svg>
"""

CSS += """
/* ---- AI summary: floating sparkle button ---- */
#ai-fab {
    position: fixed !important;
    right: 24px;
    bottom: 24px;
    z-index: 1200;
    width: 54px !important;
    height: 54px !important;
    min-width: 54px !important;
    max-width: 54px !important;
    flex: none !important;
    padding: 0 !important;
    border-radius: 50% !important;
    border: 1.5px solid #fed7aa !important;
    background: radial-gradient(circle at 30% 25%, #ffffff 0%, #fff7ed 72%) !important;
    box-shadow: 0 6px 18px rgba(249,115,22,0.28), 0 1px 3px rgba(0,0,0,0.08) !important;
    color: transparent !important;
    overflow: visible !important;
    cursor: pointer;
    transition: transform 0.18s ease, box-shadow 0.18s ease;
}
#ai-fab::before {
    content: "";
    position: absolute;
    inset: 12px;
    background: url("__SPARKLE__") center / contain no-repeat;
    animation: ai-twinkle 3.2s ease-in-out infinite;
}
#ai-fab::after {
    content: "AI summary of this view";
    position: absolute;
    right: 64px;
    top: 50%;
    transform: translateY(-50%);
    background: #1e293b;
    color: #fff;
    font-size: 0.78rem;
    font-weight: 600;
    white-space: nowrap;
    padding: 6px 10px;
    border-radius: 8px;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.15s ease;
}
#ai-fab:hover { transform: translateY(-2px) scale(1.05); box-shadow: 0 10px 24px rgba(249,115,22,0.36) !important; }
#ai-fab:hover::after { opacity: 1; }
#ai-fab.active {
    background: linear-gradient(135deg, #fff7ed, #ffedd5) !important;
    box-shadow: 0 0 0 4px rgba(251,146,60,0.30), 0 6px 18px rgba(249,115,22,0.30) !important;
}
#ai-fab.active::after { opacity: 0; }
/* Disabled until the page-load handler enables it (see demo.load below), so a
   click before Gradio has wired up events can't be silently dropped. */
#ai-fab:disabled { opacity: 0.55; cursor: progress; transform: none !important; }
#ai-fab:disabled::after { opacity: 0 !important; }

/* ---- AI summary: bot + speech bubble panel ---- */
#ai-panel {
    position: fixed !important;
    right: 24px;
    bottom: 92px;
    z-index: 1190;
    width: min(480px, calc(100vw - 32px)) !important;
    min-width: 0 !important;
    flex-wrap: nowrap !important;
    align-items: flex-end !important;
    gap: 8px !important;
    background: transparent !important;
    transform-origin: bottom right;
    animation: ai-pop 0.3s cubic-bezier(0.2, 0.9, 0.3, 1.2);
}
#ai-bot {
    position: relative;
    z-index: 2;
    flex: 0 0 124px !important;
    min-width: 124px !important;
    max-width: 124px !important;
    margin-right: -10px;
    padding: 0 !important;
    border: none !important;
    box-shadow: none !important;
    overflow: visible !important;
    /* soft cream halo so the orange bot reads clearly over orange charts */
    background: radial-gradient(circle at 50% 52%, rgba(255,247,237,0.97) 0%, rgba(255,247,237,0.85) 52%, rgba(255,247,237,0) 71%) !important;
}
/* Gradio's per-component progress overlay isn't wanted inside the bot panel */
#ai-panel .progress-text, #ai-panel .eta-bar, #ai-panel .wrap.translucent { display: none !important; }
#ai-bot .aibot { width: 124px; height: auto; display: block; overflow: visible; }
/* Speech-bubble tail: points from the bubble into the bot's mouth. Two
   stacked triangles fake a bordered tail that merges into the bubble edge. */
#ai-bot::before, #ai-bot::after {
    content: "";
    position: absolute;
    right: -2px;
    bottom: 68px;
    width: 22px;
    height: 18px;
    clip-path: polygon(100% 0, 100% 100%, 0 55%);
}
#ai-bot::before { background: #fed7aa; }
#ai-bot::after { background: #fff; right: -4px; transform: scale(0.82); transform-origin: right center; }

#ai-bubble {
    flex: 1 1 auto !important;
    min-width: 0 !important;
    max-height: 56vh;
    overflow-y: auto !important;
    scrollbar-gutter: stable;
    background: #fff !important;
    border: 1.5px solid #fed7aa !important;
    border-radius: 18px !important;
    box-shadow: 0 12px 32px rgba(249,115,22,0.18), 0 2px 6px rgba(0,0,0,0.06) !important;
    padding: 14px 16px 12px !important;
}
.ai-head {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 0.76rem;
    font-weight: 800;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #ea580c;
}
.ai-head .ai-mini {
    width: 15px;
    height: 15px;
    background: url("__SPARKLE__") center / contain no-repeat;
}
.ai-scope { font-size: 0.78rem; color: #94a3b8; margin: 2px 44px 10px 0; }
.ai-text { white-space: pre-wrap; font-size: 0.92rem; line-height: 1.55; color: #334155; }
.ai-text strong { font-weight: 700; color: #1e293b; }
.ai-caret {
    display: inline-block;
    width: 7px;
    height: 1.05em;
    margin-left: 1px;
    vertical-align: -3px;
    border-radius: 2px;
    background: #f97316;
    animation: ai-caret 1s steps(1) infinite;
}
.ai-foot {
    margin-top: 10px;
    padding-top: 8px;
    border-top: 1px dashed #fed7aa;
    font-size: 0.74rem;
    color: #94a3b8;
}
.ai-thinking { display: flex; align-items: center; gap: 8px; color: #64748b; font-size: 0.92rem; }
.ai-dots { display: inline-flex; gap: 4px; }
.ai-dots i {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #fb923c;
    animation: ai-dot 1s ease-in-out infinite;
}
.ai-dots i:nth-child(2) { animation-delay: 0.15s; }
.ai-dots i:nth-child(3) { animation-delay: 0.3s; }

#ai-close {
    position: absolute !important;
    top: 10px;
    /* clear of #ai-bubble's vertical scrollbar (~12px) plus a gap */
    right: 22px;
    z-index: 3;
    width: 26px !important;
    height: 26px !important;
    min-width: 26px !important;
    max-width: 26px !important;
    flex: none !important;
    padding: 0 !important;
    border-radius: 50% !important;
    border: 1px solid #fed7aa !important;
    background: #fff7ed !important;
    color: #ea580c !important;
    font-size: 1.05rem !important;
    line-height: 1 !important;
    box-shadow: none !important;
}
#ai-close:hover { background: #ffedd5 !important; }

/* ---- bot animation ---- */
.aibot * { transform-box: fill-box; transform-origin: center; }
.aibot-float { animation: aibot-float 3.6s ease-in-out infinite; }
.aibot-shadow { opacity: 0.16; animation: aibot-shadow 3.6s ease-in-out infinite; }
.aibot-eye { animation: aibot-blink 4.8s infinite; }
.aibot-eyes { transition: transform 0.35s ease; }
.aibot-tip, .aibot-halo { animation: aibot-pulse 2.4s ease-in-out infinite; }
.aibot-chest { animation: ai-twinkle 4s ease-in-out infinite; }
.aibot-arm { transform-origin: 50% 10%; }
.aibot-arm-r { animation: aibot-wave 1.4s ease-in-out 0.25s 1; }
.aibot-mouth-smile { transition: opacity 0.12s; }
.aibot-mouth-talk { opacity: 0; transition: opacity 0.12s; }

#ai-bot.thinking .aibot-eyes { transform: translate(2.5px, -3px); }
#ai-bot.thinking .aibot-tip, #ai-bot.thinking .aibot-halo { animation-duration: 0.7s; }
#ai-bot.talking .aibot-mouth-smile { opacity: 0; }
#ai-bot.talking .aibot-mouth-talk { opacity: 1; animation: aibot-talk 0.22s ease-in-out infinite alternate; }
#ai-bot.talking .aibot-arm-l { animation: aibot-gesture 1.6s ease-in-out infinite; }

@keyframes ai-twinkle { 0%, 100% { transform: scale(1) rotate(0deg); } 50% { transform: scale(1.12) rotate(10deg); } }
@keyframes ai-pop { from { opacity: 0; transform: translateY(12px) scale(0.94); } to { opacity: 1; transform: none; } }
@keyframes ai-caret { 50% { opacity: 0; } }
@keyframes ai-dot { 0%, 100% { transform: translateY(0); opacity: 0.5; } 50% { transform: translateY(-4px); opacity: 1; } }
@keyframes aibot-float { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-4px); } }
@keyframes aibot-shadow { 0%, 100% { transform: scaleX(1); opacity: 0.16; } 50% { transform: scaleX(0.84); opacity: 0.10; } }
@keyframes aibot-blink { 0%, 92%, 100% { transform: scaleY(1); } 95% { transform: scaleY(0.1); } }
@keyframes aibot-pulse { 0%, 100% { transform: scale(1); opacity: 0.85; } 50% { transform: scale(1.15); opacity: 1; } }
@keyframes aibot-talk { from { transform: scaleY(0.35); } to { transform: scaleY(1); } }
@keyframes aibot-wave {
    0%, 100% { transform: rotate(0deg); }
    25%, 75% { transform: rotate(-145deg); }
    50% { transform: rotate(-115deg); }
}
@keyframes aibot-gesture { 0%, 100% { transform: rotate(0deg); } 50% { transform: rotate(14deg); } }

@media (max-width: 560px) {
    #ai-fab { right: 14px; bottom: 14px; }
    #ai-panel { right: 14px; bottom: 80px; width: calc(100vw - 28px) !important; }
    #ai-bot { flex-basis: 78px !important; min-width: 78px !important; max-width: 78px !important; }
    #ai-bot .aibot { width: 78px; }
    #ai-bot::before, #ai-bot::after { bottom: 40px; }
}
@media (prefers-reduced-motion: reduce) {
    #ai-fab::before, #ai-panel, #ai-panel *, #ai-panel *::before, #ai-panel *::after {
        animation: none !important;
        transition: none !important;
    }
}
""".replace("__SPARKLE__", _SPARKLE_URI)

# Per-session generation counter. Opening, closing, or changing the query bumps
# it; a typewriter loop still running for an older generation sees the
# mismatch and stops, so stale text never lands in a newer bubble.
_bot_gen = {}
_TYPE_DELAY = 0.004
_PAUSE_AFTER = {".": 0.09, "!": 0.09, "?": 0.09, ":": 0.05, ",": 0.03, "\n": 0.05}


def _session_key(request):
    return getattr(request, "session_hash", None) or "_default"


def _bump_bot(request):
    key = _session_key(request)
    _bot_gen[key] = _bot_gen.get(key, 0) + 1
    return _bot_gen[key]


def _scope_label(role, seniority, date_range):
    return " · ".join([role or ALL_ROLES, seniority or ALL_SENIORITIES, date_range or ALL_TIME])


# A short label at the start of a line ending in a colon, e.g. "Top skills:",
# "Top tech (languages/frameworks):", "How to stand out:". Excludes bullets
# ("•") and sentences (no "." before the colon). Bolded at render time because
# the summarizer deliberately returns plain text: half-typed markdown "**"
# would flash during the typewriter effect, whereas this regex simply starts
# matching the moment the colon is typed.
_LABEL_RE = re.compile(r"^([A-Z][^:\n•.]{0,45}:)", re.MULTILINE)


def _bold_labels(escaped_text):
    return _LABEL_RE.sub(r"<strong>\1</strong>", escaped_text)


def _bubble_html(scope, body="", state="text", footnote=""):
    head = (
        '<div class="ai-head"><span class="ai-mini"></span>AI Summary</div>'
        f'<div class="ai-scope">{html.escape(scope)}</div>'
    )
    if state == "thinking":
        main = ('<div class="ai-thinking">Analyzing this view'
                '<span class="ai-dots"><i></i><i></i><i></i></span></div>')
    else:
        caret = '<span class="ai-caret"></span>' if state == "typing" else ""
        main = f'<div class="ai-text">{_bold_labels(html.escape(body))}{caret}</div>'
    foot = f'<div class="ai-foot">{html.escape(footnote)}</div>' if footnote else ""
    return head + main + foot


def _bot_closed():
    # Outputs: bot_open, ai_panel, ai_fab, ai_bubble, ai_bot
    return (
        False,
        gr.update(visible=False),
        gr.update(elem_classes=["idle"]),
        "",
        gr.update(elem_classes=["idle"]),
    )


def toggle_bot(is_open, role, seniority, date_range, request: gr.Request):
    _bump_bot(request)
    if is_open:
        return _bot_closed()
    return (
        True,
        gr.update(visible=True),
        gr.update(elem_classes=["active"]),
        _bubble_html(_scope_label(role, seniority, date_range), state="thinking"),
        gr.update(elem_classes=["thinking"]),
    )


def reset_bot(request: gr.Request):
    _bump_bot(request)
    return _bot_closed()


def stream_summary(role, seniority, date_range, is_open, request: gr.Request):
    # Outputs: ai_bubble, ai_bot. Runs after toggle_bot; does nothing on close.
    if not is_open:
        yield gr.update(), gr.update()
        return

    key = _session_key(request)
    token = _bot_gen.get(key)
    scope = _scope_label(role, seniority, date_range)

    try:
        r = requests.get(
            f"{API}/api/insights/summary",
            params=_query_params(role, seniority, date_range),
            timeout=90,
        )
        r.raise_for_status()
        data = r.json()
        text = data["summary"]
        n = data.get("total_jobs", 0)
        footnote = (
            f"Based on {n} posting{'s' if n != 1 else ''} in this app"
            if data.get("has_data") else "No postings in this view yet"
        )
    except Exception as e:
        print("AI summary error:", e)
        text = ("Hmm, I couldn't generate a summary right now. Make sure the backend is "
                "running, then click the sparkle to try again.")
        footnote = ""

    if _bot_gen.get(key) != token:  # closed or query changed while waiting
        yield gr.update(), gr.update()
        return

    # Typewriter: reveal the response one character at a time.
    shown = ""
    yield _bubble_html(scope, shown, state="typing"), gr.update(elem_classes=["talking"])
    for ch in text:
        if _bot_gen.get(key) != token:
            return
        shown += ch
        yield _bubble_html(scope, shown, state="typing"), gr.update()
        time.sleep(_PAUSE_AFTER.get(ch, _TYPE_DELAY))

    yield _bubble_html(scope, shown, state="done", footnote=footnote), gr.update(elem_classes=["idle"])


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
        with gr.Column(scale=1, min_width=160, elem_id="scrape-col"):
            clear_btn = gr.Button(
                "Clear Search", variant="secondary", size="sm",
                elem_id="clear-btn",
            )
            scrape_btn = gr.Button(
                "Scrape More Jobs", variant="primary", size="sm",
                elem_id="scrape-btn",
            )
        delete_btn = gr.Button(
            "Delete Scraped Jobs", variant="stop", size="sm",
            scale=1, min_width=160, elem_id="delete-btn",
        )

    # Hidden until "Delete Scraped Jobs" is clicked — reconfirming here keeps
    # the destructive delete from firing on a single accidental click.
    with gr.Row(visible=False, elem_id="delete-confirm-row") as delete_confirm_row:
        delete_confirm_text = gr.Markdown(elem_id="delete-confirm-text")
        confirm_delete_btn = gr.Button(
            "Yes, Delete", variant="stop", size="sm",
            scale=0, min_width=120, elem_id="confirm-delete-btn",
        )
        cancel_delete_btn = gr.Button(
            "Cancel", variant="secondary", size="sm",
            scale=0, min_width=120, elem_id="cancel-delete-btn",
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
    delete_btn.click(show_delete_confirm, inputs=[role, seniority], outputs=[delete_confirm_row, delete_confirm_text])
    cancel_delete_btn.click(lambda: gr.update(visible=False), inputs=None, outputs=delete_confirm_row)
    confirm_delete_btn.click(delete_jobs, inputs=[role, seniority, date_range], outputs=_outputs).then(
        lambda: gr.update(visible=False), inputs=None, outputs=delete_confirm_row
    )
    clear_btn.click(clear_search, inputs=[], outputs=[role, seniority, date_range] + _outputs)

    # AI summary bot: fixed bottom-right, defined only in this page's Blocks so
    # it never appears on /explore.
    bot_open = gr.State(False)
    # Starts disabled; enabled by an instant load handler below once Gradio has
    # wired up events, so a click right after first paint isn't silently lost.
    ai_fab = gr.Button("", elem_id="ai-fab", elem_classes=["idle"], interactive=False)
    with gr.Row(visible=False, elem_id="ai-panel", equal_height=False) as ai_panel:
        ai_close = gr.Button("×", elem_id="ai-close")
        ai_bot = gr.HTML(AI_BOT_SVG, elem_id="ai-bot", elem_classes=["idle"])
        ai_bubble = gr.HTML(elem_id="ai-bubble", autoscroll=True)

    _bot_outputs = [bot_open, ai_panel, ai_fab, ai_bubble, ai_bot]
    # Separate from the slow load_view load: this one is instant (no backend call).
    demo.load(lambda: gr.update(interactive=True), inputs=None, outputs=ai_fab,
              queue=False, show_progress="hidden")
    # The js preprocessor replaces the bot_open State with whether the panel is
    # actually on screen, so open/close always matches what the user sees even
    # if the State ever drifts. (getClientRects, not offsetParent: the panel is
    # position:fixed, whose offsetParent is always null.) trigger_mode="once"
    # ignores a second click while this quick toggle is in flight, so a
    # double-click can't open and immediately close the panel.
    ai_fab.click(
        toggle_bot,
        inputs=[bot_open, role, seniority, date_range],
        outputs=_bot_outputs,
        js="""(isOpen, role, seniority, dateRange) => {
            const panel = document.querySelector('#ai-panel');
            const visible = !!panel && panel.getClientRects().length > 0;
            return [visible, role, seniority, dateRange];
        }""",
        trigger_mode="once",
        queue=False,
        show_progress="hidden",
    ).then(
        stream_summary,
        inputs=[role, seniority, date_range, bot_open],
        outputs=[ai_bubble, ai_bot],
        concurrency_limit=None,
        show_progress="hidden",
    )
    # Open/close/reset are instant state flips, so they bypass the queue:
    # queued behind other events they could land late and close a panel the
    # user had just reopened.
    ai_close.click(reset_bot, inputs=None, outputs=_bot_outputs,
                   queue=False, show_progress="hidden")
    # Any query/data change makes the summary stale: hide and reset the bot.
    # (Clear Search is covered via the dropdown .change events it triggers.)
    for _trigger in (role.change, seniority.change, date_range.change,
                     scrape_btn.click, confirm_delete_btn.click):
        _trigger(reset_bot, inputs=None, outputs=_bot_outputs,
                 queue=False, show_progress="hidden")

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
                "Upload your resume and we'll find the provide the most recommended job openings based on your background.",
                elem_id="app-subtitle",
            )
            gr.Markdown("(Be aware that recommendations are based off of web-scraped jobs in our database, which may not be comprehensive.)",
                elem_id="app-subtitle"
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
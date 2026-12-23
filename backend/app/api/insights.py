import asyncio
import statistics
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from collections import Counter

from app.db.database import async_get_db
from app.db import models
from app.llm.summarizer import generate_insights_summary
router = APIRouter()

# Factors to convert a salary quoted in a given period into an annual figure.
_PERIOD_FACTORS = {"YEAR": 1, "MONTH": 12, "WEEK": 52, "DAY": 260, "HOUR": 2080}

# Sanity bounds (annual USD) to drop obviously-bad parses, e.g. an hourly rate
# mislabeled as yearly, or a stray "0".
_MIN_ANNUAL = 1_000
_MAX_ANNUAL = 2_000_000


def _annualized_usd_midpoint(job):
    """Return one annualized USD salary point for a job, or None if unusable.

    Uses the midpoint of the advertised min/max range, normalized to a yearly
    figure. Non-USD postings are skipped (missing currency is treated as USD)
    so the distribution stays on one scale.
    """
    currency = (job.salary_currency or "USD").strip().upper()
    if currency != "USD":
        return None

    values = [v for v in (job.job_min_salary, job.job_max_salary) if v]
    if not values:
        return None
    midpoint = sum(values) / len(values)

    period = (job.salary_period or "YEAR").strip().upper()
    annual = midpoint * _PERIOD_FACTORS.get(period, 1)

    if not (_MIN_ANNUAL < annual < _MAX_ANNUAL):
        return None
    return round(annual, 2)

async def _aggregate(db: AsyncSession, role: Optional[str], seniority: Optional[str], days: Optional[int]) -> dict:
    """Filter postings by the optional role/seniority/days query and aggregate
    the enriched fields. Shared by the overview (charts) and summary (AI bot)
    endpoints so both always describe exactly the same data."""
    # Build base query. All filters are optional and compose.
    query = select(models.JobPosting)

    if role:
        query = query.where(models.JobPosting.role == role)

    if seniority:
        query = query.where(models.JobPosting.seniority == seniority)

    if days:
        cutoff = datetime.now(tz=timezone.utc) - timedelta(days=days)
        query = query.where(models.JobPosting.date_scraped >= cutoff)

    # Execute async query
    result = await db.execute(query)
    jobs = result.scalars().all()

    total_jobs = len(jobs)

    skill_counter = Counter()
    tech_counter = Counter()
    seniority_counter = Counter()

    # Box-plot grouping is adaptive: when a single role is in view, compare
    # salaries across seniority levels; otherwise compare across roles.
    group_by = "seniority" if role else "role"
    salary_data = []

    for job in jobs:
        if job.skills_extracted:
            skills = [s.strip() for s in job.skills_extracted.split(',') if s.strip()]
            skill_counter.update(skills)

        if job.tech_stack:
            techs = [t.strip() for t in job.tech_stack.split(',') if t.strip()]
            tech_counter.update(techs)

        if job.seniority:
            seniority_counter.update([job.seniority.strip()])

        annual = _annualized_usd_midpoint(job)
        if annual is not None:
            group = (getattr(job, group_by) or "").strip() or "Unknown"
            salary_data.append({"group": group, "salary": annual})

    top_skills = [
        {"name": name, "count": count}
        for name, count in skill_counter.most_common(10)
    ]

    top_tech_stack = [
        {"name": name, "count": count}
        for name, count in tech_counter.most_common(10)
    ]

    seniority_distribution = [
        {"level": level, "count": count}
        for level, count in seniority_counter.most_common()
    ]

    return {
        "total_jobs": total_jobs,
        "top_skills": top_skills,
        "top_tech_stack": top_tech_stack,
        "seniority_distribution": seniority_distribution,
        "salary_data": salary_data,
        "salary_group_by": group_by,
        "role": role or "all",
        "seniority": seniority or "all",
    }


@router.get("/insights/overview")
async def get_insights_overview(
    role: Optional[str] = None,
    seniority: Optional[str] = None,
    days: Optional[int] = None,
    db: AsyncSession = Depends(async_get_db),
):
    return await _aggregate(db, role, seniority, days)


def _salary_summary(salary_data: list, group_by: str) -> dict:
    """Condense the per-posting salary points into the few figures the LLM may cite."""
    values = [row["salary"] for row in salary_data]
    if not values:
        return {"count": 0}
    by_group = {}
    for row in salary_data:
        by_group.setdefault(row["group"], []).append(row["salary"])
    return {
        "count": len(values),
        "currency": "USD, annualized",
        "min": round(min(values)),
        "median": round(statistics.median(values)),
        "max": round(max(values)),
        f"median_by_{group_by}": {
            g: {"median": round(statistics.median(v)), "postings": len(v)}
            for g, v in by_group.items()
        },
    }


@router.get("/insights/summary")
async def get_insights_summary(
    role: Optional[str] = None,
    seniority: Optional[str] = None,
    days: Optional[int] = None,
    db: AsyncSession = Depends(async_get_db),
):
    """AI-written overview of exactly the data behind the current insights query."""
    agg = await _aggregate(db, role, seniority, days)

    scope = {
        "role": role or "All Roles",
        "seniority": seniority or "All Seniorities",
        "time_window": f"past {days} days" if days else "all time",
    }

    # Same emptiness rule the Gradio page uses before drawing charts. No data
    # means no LLM call: the bot just asks for more data.
    if agg["total_jobs"] == 0 or not (agg["top_skills"] or agg["top_tech_stack"]):
        parts = [scope["role"] if role else "any role"]
        if seniority:
            parts.append(f"at the {seniority} level")
        if days:
            parts.append(f"in the {scope['time_window']}")
        return {
            "has_data": False,
            "total_jobs": agg["total_jobs"],
            "summary": (
                f"I don't have any scraped postings for {' '.join(parts)} yet, "
                "so more role data is needed before I can summarize anything. "
                "Try scraping some jobs for this role first!"
            ),
        }

    payload = {
        "query": scope,
        "total_jobs": agg["total_jobs"],
        "top_skills": agg["top_skills"],
        "top_tech_stack": agg["top_tech_stack"],
        "seniority_distribution": agg["seniority_distribution"],
        "salary": _salary_summary(agg["salary_data"], agg["salary_group_by"]),
    }

    # The legacy OpenAI SDK call is blocking; keep it off the event loop.
    text = await asyncio.to_thread(generate_insights_summary, payload)
    if not text:
        raise HTTPException(status_code=502, detail="Summary generation failed")

    return {"has_data": True, "total_jobs": agg["total_jobs"], "summary": text}

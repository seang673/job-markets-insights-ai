from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from . import models, schemas


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


#Look up an existing posting matching this one on its natural key
#(title + company + location, case-insensitive). The same posting is
#frequently re-returned when a role is re-scraped; matching here lets the
#caller skip a duplicate insert (which would later become a duplicate
#ChromaDB embedding, since each row is embedded under its own id).
async def find_duplicate_posting(db: AsyncSession, job: schemas.JobPostingCreate):
    result = await db.execute(
        select(models.JobPosting).where(
            func.lower(func.trim(models.JobPosting.title)) == _norm(job.title),
            func.lower(func.trim(models.JobPosting.company)) == _norm(job.company),
            func.lower(func.trim(func.coalesce(models.JobPosting.location, ""))) == _norm(job.location),
        ).limit(1)
    )
    return result.scalar_one_or_none()


#Create a new job posting, skipping the insert if an identical posting
#already exists (returns the existing row in that case).
async def create_job_posting(db: AsyncSession, job: schemas.JobPostingCreate):
    existing = await find_duplicate_posting(db, job)
    if existing:
        return existing

    db_job = models.JobPosting(
        title=job.title,
        company=job.company,
        location=job.location,
        description=job.description,
        url=job.url,
        source=job.source,
        date_posted=job.date_posted,
        role=job.role,
        job_min_salary=job.job_min_salary,
        job_max_salary=job.job_max_salary,
        salary_currency=job.salary_currency,
        salary_period=job.salary_period,
    )
    db.add(db_job)
    await db.commit()
    await db.refresh(db_job)
    return db_job

#Get all job postings with pagination
async def get_job_postings(db: AsyncSession, skip: int = 0, limit: int = 100):
    result = await db.execute(
        select(models.JobPosting).offset(skip).limit(limit)
    )
    return result.scalars().all()

#Get a single job posting by ID
async def get_job_posting(db: AsyncSession, job_id: int):
    result = await db.execute(
        select(models.JobPosting).where(models.JobPosting.id == job_id)
    )
    return result.scalar_one_or_none()
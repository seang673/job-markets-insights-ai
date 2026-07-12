import io

import pypdf
from fastapi import APIRouter, File, HTTPException, UploadFile, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.database import async_get_db
from app.db import models
from app.llm.resume_extractor import extract_resume_insights
from embeddings.embedder import embed_job
from embeddings.vector_store import query_similar_jobs

router = APIRouter()


@router.post("/search/resume")
async def search_by_resume(
    file: UploadFile = File(...),
    top_k: int = 10,
    db: AsyncSession = Depends(async_get_db),
):
    file_bytes = await file.read()

    if (file.filename or "").lower().endswith(".pdf"):
        reader = pypdf.PdfReader(io.BytesIO(file_bytes))
        raw_text = "\n".join(
            page.extract_text() for page in reader.pages if page.extract_text()
        )
    else:
        raw_text = file_bytes.decode("utf-8", errors="ignore")

    if not raw_text.strip():
        raise HTTPException(status_code=400, detail="Could not extract text from the uploaded file.")

    extracted = await extract_resume_insights(raw_text) or {}

    job_dict = {
        "title": extracted.get("title", ""),
        "company": "",
        "location": "",
        "summary": extracted.get("summary", ""),
        "tech_stack": extracted.get("tech_stack", []),
        "skills_extracted": extracted.get("skills", []),
        "description": raw_text,
    }

    embedding = await embed_job(job_dict)
    chroma_results = query_similar_jobs(embedding=embedding, top_k=top_k)

    match_ids = chroma_results["ids"][0]
    distances = chroma_results["distances"][0]

    int_ids, id_to_distance = [], {}
    for match_id, dist in zip(match_ids, distances):
        try:
            iid = int(match_id)
            int_ids.append(iid)
            id_to_distance[iid] = dist
        except ValueError:
            pass

    if not int_ids:
        return {"results": []}

    db_result = await db.execute(
        select(models.JobPosting).where(models.JobPosting.id.in_(int_ids))
    )
    jobs_by_id = {job.id: job for job in db_result.scalars().all()}

    results = []
    for iid in int_ids:
        job = jobs_by_id.get(iid)
        if not job:
            continue
        results.append({
            "score": id_to_distance[iid],
            "title": job.title,
            "company": job.company,
            "location": job.location,
            "url": job.url,
            "seniority": job.seniority,
            "tech_stack": job.tech_stack,
            "skills_extracted": job.skills_extracted,
            "summary": job.summary,
        })

    return {"results": results}

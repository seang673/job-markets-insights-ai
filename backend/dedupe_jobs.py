"""One-off maintenance: remove duplicate job postings from Postgres and their
embeddings from ChromaDB.

A duplicate is any posting sharing the same natural key as an earlier one:
(title, company, location), compared case-insensitively and whitespace-trimmed
— the same key used by crud.find_duplicate_posting to prevent new duplicates.
For each group the earliest row (lowest id) is kept; the rest are deleted.

Run from the backend/ directory (so app.*/embeddings.* imports and the
vector_store path resolve):

    python dedupe_jobs.py            # dry run — reports what would be deleted
    python dedupe_jobs.py --apply    # actually delete from Postgres + ChromaDB
"""
import asyncio
import sys
from collections import defaultdict

from sqlalchemy import select, delete

from app.db.database import async_session
from app.db import models
from embeddings.vector_store import delete_job_embeddings


def _norm(value) -> str:
    return (value or "").strip().lower()


def _key(job) -> tuple:
    return (_norm(job.title), _norm(job.company), _norm(job.location))


async def main(apply: bool):
    async with async_session() as db:
        result = await db.execute(select(models.JobPosting).order_by(models.JobPosting.id))
        jobs = result.scalars().all()

        groups = defaultdict(list)
        for job in jobs:
            groups[_key(job)].append(job)

        dup_ids = []
        dup_groups = 0
        for key, members in groups.items():
            if len(members) > 1:
                dup_groups += 1
                keep = members[0]
                drop = members[1:]
                dup_ids.extend(j.id for j in drop)
                print(f"  '{keep.title}' @ '{keep.company}' ({keep.location or '-'}): "
                      f"keep id={keep.id}, drop {[j.id for j in drop]}")

        print(f"\nTotal postings: {len(jobs)}")
        print(f"Duplicate groups: {dup_groups}")
        print(f"Duplicate rows to remove: {len(dup_ids)}")

        if not dup_ids:
            print("Nothing to do — no duplicates found.")
            return

        if not apply:
            print("\nDry run. Re-run with --apply to delete the rows above.")
            return

        # Remove embeddings first (ids not present in Chroma are ignored),
        # then delete the Postgres rows.
        delete_job_embeddings([str(i) for i in dup_ids])
        await db.execute(delete(models.JobPosting).where(models.JobPosting.id.in_(dup_ids)))
        await db.commit()
        print(f"\nDeleted {len(dup_ids)} duplicate rows from Postgres and their ChromaDB embeddings.")


if __name__ == "__main__":
    asyncio.run(main(apply="--apply" in sys.argv))

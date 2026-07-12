"""One-off maintenance: prune ChromaDB embeddings that no longer correspond to
a current Postgres posting.

The app's DELETE /api/jobs (and earlier data churn) removed Postgres rows without
touching ChromaDB, leaving orphaned embeddings behind. Those orphans waste top-K
slots in similarity search and are duplicative. This keeps only embeddings whose
id matches a live job_postings row.

Run from the backend/ directory:

    python prune_orphan_embeddings.py            # dry run — reports orphan count
    python prune_orphan_embeddings.py --apply    # delete orphaned embeddings
"""
import asyncio
import sys

from sqlalchemy import select

from app.db.database import async_session
from app.db import models
from embeddings.vector_store import collection, delete_job_embeddings


async def main(apply: bool):
    async with async_session() as db:
        result = await db.execute(select(models.JobPosting.id))
        live_ids = {str(i) for i in result.scalars().all()}

    all_ids = collection.get(include=[])["ids"]
    orphan_ids = [i for i in all_ids if i not in live_ids]

    print(f"ChromaDB embeddings: {len(all_ids)}")
    print(f"Live Postgres postings: {len(live_ids)}")
    print(f"Orphaned embeddings (no matching posting): {len(orphan_ids)}")

    if not orphan_ids:
        print("Nothing to do — ChromaDB is already aligned with Postgres.")
        return

    if not apply:
        print("\nDry run. Re-run with --apply to delete the orphaned embeddings.")
        return

    delete_job_embeddings(orphan_ids)
    print(f"\nDeleted {len(orphan_ids)} orphaned embeddings. "
          f"ChromaDB now holds {collection.count()} embeddings.")


if __name__ == "__main__":
    asyncio.run(main(apply="--apply" in sys.argv))

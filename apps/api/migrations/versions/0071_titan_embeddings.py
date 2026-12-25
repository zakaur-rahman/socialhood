"""Knowledge embeddings move to Amazon Titan Text Embeddings v2 at 1024 dimensions (C-224).

Gemini's 768-value vectors can't be compared with Titan's, so every chunk is deleted, the column
becomes vector(1024) (its HNSW index is dropped and made again around the change), and every
source that had chunks, or was being read, is read in again: it goes back to ``pending`` with its
version + 1 (so a job still running for the old version drops its result) and an
ingest_knowledge_source job is queued for it, exactly as the app queues one (bulk queue, the same
queueing lock). A website source itself has no chunks (its pages do), so it is left alone; sources
pending, failed or awaiting approval are left alone too. The downgrade is the same in reverse.

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-15 12:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0071"
down_revision: str | None = "0070"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _reembed(dim: int) -> None:
    op.execute("DELETE FROM knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_embedding", table_name="knowledge_chunks")
    op.execute(f"ALTER TABLE knowledge_chunks ALTER COLUMN embedding TYPE vector({dim})")
    op.create_index(
        "ix_knowledge_chunks_embedding",
        "knowledge_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.execute(
        "WITH again AS ("
        " UPDATE knowledge_sources SET status = 'pending', version = version + 1,"
        " chunk_count = 0, error = NULL"
        " WHERE type <> 'site' AND status IN ('ready', 'processing')"
        " RETURNING id, workspace_id, version)"
        " INSERT INTO procrastinate_jobs (queue_name, task_name, queueing_lock, args)"
        " SELECT 'bulk', 'ingest_knowledge_source', 'kb:' || id || ':' || version,"
        " jsonb_build_object('workspace_id', workspace_id::text, 'source_id', id::text,"
        " 'version', version)"
        " FROM again"
    )


def upgrade() -> None:
    _reembed(1024)


def downgrade() -> None:
    _reembed(768)

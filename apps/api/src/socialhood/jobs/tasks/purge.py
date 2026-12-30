"""Deletion and retention jobs (T9.6; FR-ACC-05, §5.9). Thin tasks: the workspace purge is in
services/workspace_deletion.py, the retention deletes in repositories/retention.py.

- purge_workspace(workspace_id): bulk lane, queueing lock and run lock ``purge:{id}`` (queued when
  a deletion commits). Retries any failure with backoff (10 s doubling, capped at 10 minutes, 8
  tries); a run that uses up its time budget queues the next one.
- purge_account_data(workspace_id, account_id): bulk lane, queueing lock and run lock
  ``acctpurge:{id}`` (C-067; queued when an account's deletion is due: Meta's data-deletion
  callback at once, Disconnect and delete data or Remove 15 days later, by the sweep, C-214).
  The purge is services/account_deletion.py; this keeps the Meta requests waiting on the account
  in step (jobs/tasks/privacy.py). Same retries as purge_workspace; a run that uses up its time
  budget queues the next one.
- sweep_deletions: periodic, every 15 minutes (bulk lane, singleton). Re-queues the purge of every
  workspace still deleting and every account whose deletion is due (one that just fell due, a lost
  enqueue, a purge that ran out of retries), alerts on one still there 6 hours after it was due,
  and re-queues or settles open Meta requests.
- purge_expired: periodic, daily 04:00 UTC (bulk lane, singleton, 600 s), §5.9's retention:
  webhook events 30 days (TR-WH-07; failed ones too, TR-OPS-04), notifications 90 days, AI usage
  events 13 months, finished agent runs 180 days (TR-AGT-08), messages beyond the plan's
  message_history_days (Free: 90) with the conversations they leave empty, and finished queue jobs
  30 days (TR-OPS-04). It also sweeps deletions. Idempotency keys live in Valkey with a 24-hour
  TTL (services/idempotency.py) and audit_logs doesn't exist in R1, so neither has a rule here.
- clean_mcp_uploads: periodic, daily 04:30 UTC (bulk lane, singleton, 600 s), C-167 (01-design.md
  §5.3): MCP upload tickets that never finished and expired more than a day ago have their one
  file deleted from Cloudinary (never one registered in the library) and then their rows
  (services/mcp_uploads.clean_stale). A ticket whose storage call fails stays for the next run.
- clean_unregistered_uploads: periodic, daily 05:00 UTC (bulk lane, singleton, 600 s): a file signed
  for at least a day ago and never registered in the library is deleted from Cloudinary. It only
  ever looks at names we signed (services/media_assets.SIGNED_UPLOADS_KEY). One whose storage call
  fails stays for the next run.
"""

from __future__ import annotations

import asyncio
import calendar
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import cast

from procrastinate import BaseRetryStrategy, RetryDecision
from procrastinate.jobs import Job
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from socialhood.billing.plans import PLANS, entitlement
from socialhood.billing.registry import get_dodo
from socialhood.db.tenancy import tenant_bypass_scope, workspace_scope
from socialhood.jobs.app import BULK, app
from socialhood.jobs.retry import BASE_DELAY_S, MAX_DELAY_S
from socialhood.jobs.runtime import runtime
from socialhood.jobs.tasks import privacy
from socialhood.media.cloudinary import Cloudinary, CloudinaryError
from socialhood.media.purge import MediaPurger, get_media_purger
from socialhood.observability.logging import get_logger
from socialhood.repositories import account_deletion as account_rows
from socialhood.repositories import retention
from socialhood.services import account_deletion, mcp_uploads, media_assets
from socialhood.services import workspace_deletion as deletion
from socialhood.services.connections import YOUTUBE_LAPSED_AFTER

log = get_logger(__name__)

PURGE_EXPIRED_TIMEOUT_S = 600
PURGE_EXPIRED_BUDGET_S = 540.0  # stop starting batches in time to commit and log
RETENTION_BATCH = 5000

WEBHOOK_EVENTS_KEPT = timedelta(days=30)
WEBHOOK_DELIVERIES_KEPT = timedelta(days=30)  # GR-04: the outbound delivery log
NOTIFICATIONS_KEPT = timedelta(days=90)
AGENT_RUNS_KEPT = timedelta(days=180)
YOUTUBE_AGENT_RUNS_KEPT = timedelta(days=29)  # C-247: YouTube data goes within 30 days
MCP_TOOL_CALLS_KEPT = timedelta(days=90)  # C-165: the MCP audit
# C-165 phase C, OAuth: used codes a day (a second use is still caught), expired tokens a day,
# ended connections 90 days (the Settings list's history is the audit's), unused DCR clients 30.
OAUTH_CODES_KEPT = timedelta(days=1)
OAUTH_TOKENS_KEPT = timedelta(days=1)
MCP_CONNECTIONS_KEPT = timedelta(days=90)
DCR_CLIENTS_UNUSED = timedelta(days=30)
TRIAL_EMAILS_KEPT = timedelta(days=3 * 365)  # stated in the Privacy Policy
AI_USAGE_KEPT_MONTHS = 13
FINISHED_JOBS_KEPT_HOURS = 30 * 24


# ---------------------------------------------------------------- purge_workspace


class PurgeRetry(BaseRetryStrategy):
    """Any failure is retried: Dodo, Cloudinary or Valkey not answering (PurgeBlocked), or the
    database. After the last try, sweep_deletions queues it again."""

    def __init__(self, max_attempts: int = 8) -> None:
        self.max_attempts = max_attempts

    def get_retry_decision(self, *, exception: BaseException, job: Job) -> RetryDecision | None:
        if job.attempts + 1 >= self.max_attempts:
            return None
        return RetryDecision(
            retry_in={"seconds": min(MAX_DELAY_S, BASE_DELAY_S << min(job.attempts, 16))}
        )


@app.task(name="purge_workspace", queue=BULK, retry=PurgeRetry())
async def purge_workspace(workspace_id: str) -> None:
    rt = runtime()
    deps = deletion.PurgeDeps(
        sessionmaker=rt.sessionmaker,
        redis=rt.redis,
        dodo=get_dodo(rt.http, rt.settings),
        media=get_media_purger(rt.http, rt.settings),
    )
    wid = uuid.UUID(workspace_id)
    result = await deletion.purge_workspace(deps, wid)
    if result.status == "continue":
        await deletion.enqueue_purge(wid)


# ---------------------------------------------------------------- purge_account_data


@app.task(name="purge_account_data", queue=BULK, retry=PurgeRetry())
async def purge_account_data(workspace_id: str, account_id: str) -> None:
    rt = runtime()
    deps = account_deletion.PurgeDeps(
        sessionmaker=rt.sessionmaker,
        redis=rt.redis,
        media=get_media_purger(rt.http, rt.settings),
    )
    await run_account_purge(deps, uuid.UUID(workspace_id), uuid.UUID(account_id))


async def run_account_purge(
    deps: account_deletion.PurgeDeps, workspace_id: uuid.UUID, account_id: uuid.UUID
) -> account_deletion.PurgeResult:
    """One run of the account's purge, with the Meta requests waiting on it kept in step:
    in progress while it runs, failed when it fails (the job retries), completed when it was the
    last of the platform user's accounts."""
    ids = await privacy.platform_ids(deps.sessionmaker, workspace_id, account_id)
    await privacy.purge_started(deps.sessionmaker, ids)
    try:
        result = await account_deletion.purge_account(deps, workspace_id, account_id)
    except Exception:
        await privacy.purge_failed(deps.sessionmaker, ids)
        raise
    if result.status == "continue":
        await account_deletion.enqueue_purge(workspace_id, account_id)
    else:
        await privacy.settle_requests(deps.sessionmaker, ids)
    return result


# ---------------------------------------------------------------- sweep_deletions


async def sweep_all(sessionmaker: async_sessionmaker[AsyncSession], now: datetime) -> None:
    """Workspaces and accounts still deleting get their purge queued again; open Meta requests
    are re-queued or settled."""
    await deletion.sweep(sessionmaker, now)
    async with sessionmaker() as session:
        with tenant_bypass_scope():  # every workspace's deleting accounts
            lapsed = await account_rows.lapsed_youtube(session, now - YOUTUBE_LAPSED_AFTER)
    for account_id, workspace_id in lapsed:  # C-242: access removed at Google, never reconnected
        async with sessionmaker() as session:
            with workspace_scope(workspace_id):
                await account_rows.mark_deleting(
                    session, account_id, requested_by=None, at=now, due=now
                )
                await session.commit()
    async with sessionmaker() as session:
        with tenant_bypass_scope():
            pending = await account_rows.deleting_accounts(session, now)
    await account_deletion.sweep(pending, now)
    await privacy.sweep_requests(sessionmaker)


@app.periodic(cron="*/15 * * * *", periodic_id="sweep_deletions")
@app.task(name="sweep_deletions", queue=BULK, queueing_lock="sweep_deletions")
async def sweep_deletions(timestamp: int) -> None:
    await sweep_all(runtime().sessionmaker, datetime.now(UTC))


# ---------------------------------------------------------------- purge_expired


def months_before(at: datetime, months: int) -> datetime:
    """The same day and time ``months`` calendar months earlier (the month's last day when that
    month is shorter)."""
    index = at.year * 12 + at.month - 1 - months
    year, month = divmod(index, 12)
    day = min(at.day, calendar.monthrange(year, month + 1)[1])
    return at.replace(year=year, month=month + 1, day=day)


def history_limits() -> dict[str, int]:
    """Plans with a finite message history, and its length in days (§1.7)."""
    limits: dict[str, int] = {}
    for plan in PLANS:
        days = entitlement(plan, "message_history_days")
        if days is not None:
            limits[plan] = int(days)
    return limits


Batch = Callable[[AsyncSession], Awaitable[int]]


async def purge_expired_rows(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    batch: int = RETENTION_BATCH,
    budget_s: float = PURGE_EXPIRED_BUDGET_S,
) -> dict[str, int]:
    """Apply §5.9's retention rules, a batch per transaction, until done or the budget is spent
    (the next day's run continues). Returns the rows deleted per rule."""
    now = now or datetime.now(UTC)
    deadline = time.monotonic() + budget_s
    counts: dict[str, int] = {}

    async def drain(rule: str, delete: Batch) -> bool:
        """False once the time is up."""
        while True:
            async with sessionmaker() as session:
                n = await delete(session)
                await session.commit()
            counts[rule] = counts.get(rule, 0) + n
            if n < batch:
                return True
            if time.monotonic() > deadline:
                return False

    webhook_cutoff = now - WEBHOOK_EVENTS_KEPT
    deliveries_cutoff = now - WEBHOOK_DELIVERIES_KEPT
    notification_cutoff = now - NOTIFICATIONS_KEPT
    usage_cutoff = months_before(now, AI_USAGE_KEPT_MONTHS)
    runs_cutoff = now - AGENT_RUNS_KEPT
    youtube_runs_cutoff = now - YOUTUBE_AGENT_RUNS_KEPT
    mcp_cutoff = now - MCP_TOOL_CALLS_KEPT
    rules: list[tuple[str, Batch]] = [
        (
            "webhook_events",
            lambda s: retention.webhook_events_before(s, webhook_cutoff, limit=batch),
        ),
        (
            "webhook_deliveries",
            lambda s: retention.webhook_deliveries_before(s, deliveries_cutoff, limit=batch),
        ),
        (
            "sheet_rows",
            lambda s: retention.sheet_rows_before(s, deliveries_cutoff, limit=batch),
        ),
        (
            "story_mention_links",
            lambda s: retention.clear_expired_mention_links(s, now, limit=batch),
        ),
        (
            "notifications",
            lambda s: retention.notifications_before(s, notification_cutoff, limit=batch),
        ),
        (
            "ai_usage_events",
            lambda s: retention.ai_usage_events_before(s, usage_cutoff, limit=batch),
        ),
        ("agent_runs", lambda s: retention.agent_runs_before(s, runs_cutoff, limit=batch)),
        (
            "youtube_agent_runs",
            lambda s: retention.youtube_agent_runs_before(s, youtube_runs_cutoff, limit=batch),
        ),
        (
            "mcp_tool_calls",
            lambda s: retention.mcp_tool_calls_before(s, mcp_cutoff, limit=batch),
        ),
        (
            "oauth_codes",
            lambda s: retention.oauth_codes_before(s, now - OAUTH_CODES_KEPT, limit=batch),
        ),
        (
            "oauth_tokens",
            lambda s: retention.oauth_tokens_expired_before(
                s, now - OAUTH_TOKENS_KEPT, limit=batch
            ),
        ),
        (
            "mcp_connections",
            lambda s: retention.mcp_connections_ended_before(
                s, now - MCP_CONNECTIONS_KEPT, limit=batch
            ),
        ),
        (
            "oauth_clients",
            lambda s: retention.unused_dcr_clients_before(s, now - DCR_CLIENTS_UNUSED, limit=batch),
        ),
        (
            "trial_emails",
            lambda s: retention.trial_emails_before(s, now - TRIAL_EMAILS_KEPT, limit=batch),
        ),
    ]
    for rule, delete in rules:
        if not await drain(rule, delete):
            break
    else:
        await _expire_message_history(sessionmaker, now, drain, batch)
    counts = {rule: n for rule, n in counts.items() if n}
    log.info("purge_expired_run", **counts)
    return counts


Drain = Callable[[str, Batch], Awaitable[bool]]


async def _expire_message_history(
    sessionmaker: async_sessionmaker[AsyncSession], now: datetime, drain: Drain, batch: int
) -> None:
    for plan, days in history_limits().items():
        cutoff = now - timedelta(days=days)
        async with sessionmaker() as session:
            with tenant_bypass_scope():
                workspace_ids = await retention.workspaces_on_plans(session, [plan])
        for workspace_id in workspace_ids:
            if not await _expire_workspace_history(drain, workspace_id, cutoff, batch):
                return


async def _expire_workspace_history(
    drain: Drain, workspace_id: uuid.UUID, cutoff: datetime, batch: int
) -> bool:
    async def messages(session: AsyncSession) -> int:
        return await retention.messages_before(session, workspace_id, cutoff, limit=batch)

    async def conversations(session: AsyncSession) -> int:
        return await retention.empty_conversations(session, workspace_id, cutoff, limit=batch)

    with workspace_scope(workspace_id):
        return await drain("messages", messages) and await drain("conversations", conversations)


async def delete_finished_jobs() -> None:
    """TR-OPS-04: queue jobs that finished (succeeded, failed, cancelled or aborted) more than 30
    days ago, through the queue's own API."""
    await app.job_manager.delete_old_jobs(
        nb_hours=FINISHED_JOBS_KEPT_HOURS,
        include_failed=True,
        include_cancelled=True,
        include_aborted=True,
    )


async def _purge_expired() -> None:
    rt = runtime()
    await purge_expired_rows(rt.sessionmaker)
    await delete_finished_jobs()
    await sweep_all(rt.sessionmaker, datetime.now(UTC))


# ---------------------------------------------------------------- clean_mcp_uploads (C-167)

MCP_UPLOADS_BATCH = 500


async def clean_mcp_upload_tickets(
    sessionmaker: async_sessionmaker[AsyncSession],
    media: MediaPurger,
    *,
    now: datetime | None = None,
    batch: int = MCP_UPLOADS_BATCH,
) -> dict[str, int]:
    """One pass over the stale tickets, each in its own workspace and transaction. Returns the
    tickets cleaned, the files deleted and the tickets left for the next run."""
    now = now or datetime.now(UTC)
    counts = {"tickets": 0, "files": 0, "failed": 0}
    async with sessionmaker() as session:
        with tenant_bypass_scope():
            stale = await retention.stale_mcp_uploads(
                session, now - mcp_uploads.STALE_AFTER, limit=batch
            )
    for upload_id, workspace_id in stale:
        async with sessionmaker() as session:
            with workspace_scope(workspace_id):
                try:
                    counts["files"] += await mcp_uploads.clean_stale(session, media, upload_id)
                except CloudinaryError as error:
                    log.warning(
                        "mcp_upload_cleanup_failed",
                        workspace_id=str(workspace_id),
                        upload_id=str(upload_id),
                        error=str(error)[:200],
                    )
                    counts["failed"] += 1
                    continue
                await session.commit()
        counts["tickets"] += 1
    log.info("mcp_uploads_cleaned", **counts)
    return counts


@app.periodic(cron="30 4 * * *", periodic_id="clean_mcp_uploads")
@app.task(name="clean_mcp_uploads", queue=BULK, queueing_lock="clean_mcp_uploads")
async def clean_mcp_uploads(timestamp: int) -> None:
    rt = runtime()
    await asyncio.wait_for(
        clean_mcp_upload_tickets(rt.sessionmaker, get_media_purger(rt.http, rt.settings)),
        timeout=PURGE_EXPIRED_TIMEOUT_S,
    )


# ---------------------------------------------------------------- clean_unregistered_uploads

UNREGISTERED_AFTER_S = 86_400
UNREGISTERED_BATCH = 2000


async def clean_signed_uploads(
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    cloudinary: Cloudinary,
    *,
    now: float | None = None,
) -> dict[str, int]:
    """One pass over uploads signed over a day ago: a registered file is forgotten, any other is
    deleted from storage and then forgotten. Returns the files deleted and those left for the next
    run."""
    cutoff = (time.time() if now is None else now) - UNREGISTERED_AFTER_S
    entries: list[str] = cast(
        list[str],
        await redis.zrangebyscore(
            media_assets.SIGNED_UPLOADS_KEY, "-inf", cutoff, start=0, num=UNREGISTERED_BATCH
        ),
    )
    counts = {"deleted": 0, "failed": 0}
    for entry in entries:
        workspace_id, resource_type, public_id = json.loads(entry)
        with workspace_scope(uuid.UUID(workspace_id)):
            async with sessionmaker() as session:
                registered = await media_assets.find_by_public_id(session, public_id)
        if registered is None:
            try:
                await cloudinary.destroy(public_id, resource_type)
            except CloudinaryError as error:
                log.warning("signed_upload_cleanup_failed", error=str(error)[:200])
                counts["failed"] += 1
                continue
            counts["deleted"] += 1
        await redis.zrem(media_assets.SIGNED_UPLOADS_KEY, entry)
    log.info("signed_uploads_cleaned", **counts)
    return counts


@app.periodic(cron="0 5 * * *", periodic_id="clean_unregistered_uploads")
@app.task(name="clean_unregistered_uploads", queue=BULK, queueing_lock="clean_unregistered_uploads")
async def clean_unregistered_uploads(timestamp: int) -> None:
    rt = runtime()
    await asyncio.wait_for(
        clean_signed_uploads(rt.sessionmaker, rt.redis, Cloudinary(rt.http, rt.settings)),
        timeout=PURGE_EXPIRED_TIMEOUT_S,
    )


@app.periodic(cron="0 4 * * *", periodic_id="purge_expired")
@app.task(name="purge_expired", queue=BULK, queueing_lock="purge_expired")
async def purge_expired(timestamp: int) -> None:
    await asyncio.wait_for(_purge_expired(), timeout=PURGE_EXPIRED_TIMEOUT_S)

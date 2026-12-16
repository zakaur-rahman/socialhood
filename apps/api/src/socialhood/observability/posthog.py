"""Server failures to PostHog's error tracking (C-225), beside Sentry (which stays optional).

Nothing happens without ``POSTHOG_API_KEY``: local runs and tests send nothing. With a key, the
API reports unhandled request errors (``observability/http.py``) and the worker reports jobs that
failed for good (``observability/jobs.py``), each as one ``$exception`` event on PostHog's EU cloud
by default. The event is tied to the signed-in member (their Clerk user id, the same id the
dashboard identifies with) and to the workspace as a group, so a failure shows up on that member's
timeline next to their session.

Every event passes ``scrub``: the same scrubber as Sentry's, so content keys are dropped and emails
and tokens are masked inside exception messages. Code variables are never captured (the SDK's
default) and GeoIP is off.
"""

from __future__ import annotations

import atexit
from contextvars import ContextVar
from typing import Any

import structlog
from posthog import Posthog

from socialhood.observability.logging import get_logger
from socialhood.observability.sentry import scrub_value
from socialhood.settings import Settings, get_settings

log = get_logger(__name__)

# The signed-in member's Clerk user id, set by auth (auth/deps.py). Logs keep the internal id.
person: ContextVar[str | None] = ContextVar("posthog_person", default=None)

_client: Posthog | None = None
_started = False


def scrub(event: dict[str, Any]) -> dict[str, Any]:
    """Drop content keys and mask emails and tokens in the event's properties."""
    if isinstance(event.get("properties"), dict):
        event["properties"] = scrub_value(event["properties"])
    return event


def client(settings: Settings | None = None) -> Posthog | None:
    """The process's client, or None when no key is set."""
    global _client, _started
    if _started:
        return _client
    settings = settings or get_settings()
    _started = True
    if settings.posthog_api_key is None:
        return None
    _client = Posthog(
        settings.posthog_api_key.get_secret_value(),
        host=settings.posthog_host,
        before_send=scrub,
        super_properties={"environment": settings.app_env.value},
    )
    atexit.register(_client.shutdown)  # send what is queued when the process exits
    log.info("posthog_on", host=settings.posthog_host)
    return _client


def report(error: BaseException, *, component: str, **properties: str) -> None:
    """One ``$exception`` event for an unhandled error. Never raises."""
    ph = client()
    if ph is None:
        return
    bound = structlog.contextvars.get_contextvars()
    props: dict[str, Any] = {"component": component, **properties}
    for key in ("request_id", "job"):
        if bound.get(key) is not None:
            props[key] = str(bound[key])
    workspace_id = bound.get("workspace_id")
    try:
        ph.capture_exception(
            error,
            distinct_id=person.get(),  # None: PostHog records it without a person
            properties=props,
            groups={"workspace": str(workspace_id)} if workspace_id else None,
        )
    except Exception as failure:  # reporting must never break the request or the job
        log.warning("posthog_report_failed", reason=type(failure).__name__)


def reset_for_tests() -> None:
    global _client, _started
    _client, _started = None, False

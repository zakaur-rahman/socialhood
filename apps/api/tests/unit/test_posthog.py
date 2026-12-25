"""C-225: server failures go to PostHog only with a key, tied to the member and the workspace,
with content keys dropped and emails masked."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import structlog
from fastapi import FastAPI

from socialhood.api.middleware import RequestContextMiddleware
from socialhood.observability import posthog
from socialhood.observability.http import MetricsMiddleware
from socialhood.settings import AppEnv, Settings


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": AppEnv.STAGING,
        "database_url": "postgresql+asyncpg://u:p@localhost/db",
        "database_url_direct": "postgresql://u:p@localhost/db",
        "redis_url": "redis://localhost:6379/3",
    }
    return Settings(**{**base, **overrides})


class FakeClient:
    """Stands in for posthog.Posthog: records what would be sent."""

    def __init__(self, key: str, **options: Any) -> None:
        self.key, self.options = key, options
        self.sent: list[dict[str, Any]] = []

    def capture_exception(self, error: BaseException, **kwargs: Any) -> None:
        self.sent.append({"error": error, **kwargs})

    def shutdown(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _fresh() -> Iterator[None]:
    posthog.reset_for_tests()
    structlog.contextvars.clear_contextvars()
    yield
    posthog.reset_for_tests()
    structlog.contextvars.clear_contextvars()


def start(monkeypatch: pytest.MonkeyPatch, key: str | None) -> FakeClient | None:
    monkeypatch.setattr(posthog, "Posthog", FakeClient)
    settings = make_settings(posthog_api_key=key) if key else make_settings()
    monkeypatch.setattr(posthog, "get_settings", lambda: settings)
    client = posthog.client()
    assert client is None or isinstance(client, FakeClient)
    return client


def test_without_a_key_nothing_is_created_or_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    assert start(monkeypatch, None) is None
    posthog.report(RuntimeError("boom"), component="api")  # no error, nothing to send


def test_a_blank_key_counts_as_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    assert start(monkeypatch, "  ") is None
    assert posthog.enabled(make_settings(posthog_api_key="")) is False
    assert posthog.enabled(make_settings(posthog_api_key="phc_x")) is True


def test_a_client_that_fails_to_start_never_breaks_the_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise ValueError("bad host")

    monkeypatch.setattr(posthog, "Posthog", broken)
    monkeypatch.setattr(posthog, "get_settings", lambda: make_settings(posthog_api_key="phc_x"))
    posthog.report(RuntimeError("boom"), component="api")


def test_a_failure_carries_the_member_the_workspace_and_safe_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = start(monkeypatch, "phc_test")
    assert client is not None
    assert client.options["host"] == "https://eu.i.posthog.com"
    assert client.options["super_properties"] == {"environment": "staging"}
    structlog.contextvars.bind_contextvars(request_id="01REQ", workspace_id="w-1", user_id="u-1")
    token = posthog.person.set("user_clerk_1")
    try:
        error = RuntimeError("boom")
        posthog.report(error, component="api", route="/v1/w/{workspace_id}/posts")
    finally:
        posthog.person.reset(token)
    [sent] = client.sent
    assert sent["error"] is error
    assert sent["distinct_id"] == "user_clerk_1"
    assert sent["groups"] == {"workspace": "w-1"}
    assert sent["properties"] == {
        "component": "api",
        "route": "/v1/w/{workspace_id}/posts",
        "request_id": "01REQ",
    }


def test_a_job_failure_without_a_member_has_no_person(monkeypatch: pytest.MonkeyPatch) -> None:
    client = start(monkeypatch, "phc_test")
    assert client is not None
    structlog.contextvars.bind_contextvars(job="send_reply")
    posthog.report(ValueError("x"), component="worker", lane="default")
    [sent] = client.sent
    assert sent["distinct_id"] is None
    assert sent["groups"] is None
    assert sent["properties"] == {"component": "worker", "lane": "default", "job": "send_reply"}


def test_a_broken_sdk_never_breaks_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    client = start(monkeypatch, "phc_test")
    assert client is not None

    def explode(*_: Any, **__: Any) -> None:
        raise OSError("network down")

    monkeypatch.setattr(client, "capture_exception", explode)
    posthog.report(RuntimeError("boom"), component="api")


def test_scrub_masks_emails_in_exception_messages_and_leaves_posthog_fields() -> None:
    event = {
        "event": "$exception",
        "properties": {
            "$exception_list": [
                {"type": "ValueError", "value": "bad address priya@example.com", "data": "x"}
            ],
            "$session_id": "s1",
            "component": "api",
        },
    }
    props = posthog.scrub(event)["properties"]
    assert props["$exception_list"] == [{"type": "ValueError", "value": "bad address [email]"}]
    assert props["$session_id"] == "s1"
    assert props["component"] == "api"


async def test_an_unhandled_request_error_is_reported_with_its_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = start(monkeypatch, "phc_test")
    assert client is not None
    app = FastAPI()

    @app.get("/v1/w/{workspace_id}/boom")
    async def boom(workspace_id: str) -> None:
        raise RuntimeError("kaboom")

    wrapped = RequestContextMiddleware(MetricsMiddleware(app))
    transport = httpx.ASGITransport(app=wrapped, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.get("/v1/w/w-1/boom")
    assert response.status_code == 500
    [sent] = client.sent
    assert str(sent["error"]) == "kaboom"
    assert sent["properties"]["route"] == "/v1/w/{workspace_id}/boom"
    assert sent["properties"]["component"] == "api"

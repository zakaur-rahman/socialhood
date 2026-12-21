"""The Instagram silence alert (TR-WH-08) fires once per quiet stretch, not every 5 minutes."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

from socialhood.jobs.tasks.maintenance import webhook_health


class Store:
    """Just enough of Valkey for webhook_health: get, and set with nx."""

    def __init__(self, **values: Any) -> None:
        self.values = dict(values)

    async def get(self, key: str) -> Any:
        return self.values.get(key)

    async def set(self, key: str, value: Any, *, nx: bool = False, ex: int | None = None) -> bool:
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True


def connected_accounts(n: int) -> MagicMock:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=n)
    sessionmaker = MagicMock()
    sessionmaker.return_value.__aenter__ = AsyncMock(return_value=session)
    sessionmaker.return_value.__aexit__ = AsyncMock(return_value=None)
    return sessionmaker


async def test_one_alert_per_quiet_stretch() -> None:
    redis = Store(**{"wh:instagram:last": "1000"})
    accounts = connected_accounts(1)

    assert await webhook_health(redis, accounts, now_minute=1030) == []  # under an hour
    assert await webhook_health(redis, accounts, now_minute=1060) == [
        "no instagram webhook for 60 minutes"
    ]
    assert await webhook_health(redis, accounts, now_minute=1065) == []
    assert await webhook_health(redis, accounts, now_minute=1500) == []

    redis.values["wh:instagram:last"] = "1600"  # a webhook arrived; a new stretch starts
    assert await webhook_health(redis, accounts, now_minute=1660) == [
        "no instagram webhook for 60 minutes"
    ]


async def test_no_alert_without_connected_accounts() -> None:
    redis = Store(**{"wh:instagram:last": "1000"})
    assert await webhook_health(redis, connected_accounts(0), now_minute=2000) == []

"""Outside apps see nothing of YouTube (C-247): Google doesn't allow YouTube data, or its features,
to reach an AI app through a connector, an MCP server or an API of ours.

Inside ``youtube_hidden()`` every ORM SELECT leaves out YouTube channels and whatever belongs to
one: videos, comments, commenters, figures, and any post with a YouTube target (a post that also
goes to Instagram too, or changing its caption would change the video's description). The MCP
pipeline (mcp/calls.py), an Ask run asked over MCP (agent/orchestrator.py) and the public API
(auth/api_key.py) run inside it, so a new tool or route is covered without doing anything.
``create_youtube_post`` steps out with ``youtube_shown()`` to prepare a post that waits for a
person in Amplychat.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any

from sqlalchemy import ColumnElement, event, exists, or_
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria
from sqlalchemy.orm.util import LoaderCriteriaOption

from socialhood.db.base import Base
from socialhood.models.connections import Platform, SocialAccount
from socialhood.models.media import MediaItem
from socialhood.models.publishing import ScheduledPost, ScheduledPostTarget

hidden: ContextVar[bool] = ContextVar("youtube_hidden", default=False)


# Plain table aliases, not the mapped classes: this filter must not apply to its own subqueries.
_accounts = SocialAccount.__table__.alias("yt_accounts")
_media = MediaItem.__table__.alias("yt_media")
_targets = ScheduledPostTarget.__table__.alias("yt_targets")


def _of_youtube(account_id: ColumnElement[Any]) -> ColumnElement[bool]:
    return exists().where(_accounts.c.id == account_id, _accounts.c.platform == Platform.YOUTUBE)


def _rule(cls: Any) -> ColumnElement[bool] | None:
    if cls is SocialAccount:
        return SocialAccount.platform != Platform.YOUTUBE
    if cls is ScheduledPost:
        return ~exists().where(
            _targets.c.scheduled_post_id == ScheduledPost.id,
            _targets.c.social_account_id == _accounts.c.id,
            _accounts.c.platform == Platform.YOUTUBE,
        )
    if hasattr(cls, "social_account_id"):
        return or_(cls.social_account_id.is_(None), ~_of_youtube(cls.social_account_id))
    if hasattr(cls, "media_item_id"):
        return or_(
            cls.media_item_id.is_(None),
            ~exists().where(
                _media.c.id == cls.media_item_id,
                _media.c.social_account_id == _accounts.c.id,
                _accounts.c.platform == Platform.YOUTUBE,
            ),
        )
    return None


@lru_cache(maxsize=1)
def _criteria() -> tuple[LoaderCriteriaOption, ...]:
    import socialhood.models  # noqa: F401  (every table is known before the rules are made)

    rules = [(m.class_, _rule(m.class_)) for m in Base.registry.mappers]
    return tuple(
        with_loader_criteria(cls, rule, include_aliases=True)
        for cls, rule in rules
        if rule is not None
    )


@event.listens_for(Session, "do_orm_execute")
def _hide(state: ORMExecuteState) -> None:
    if hidden.get() and state.is_select and not state.is_column_load:
        state.statement = state.statement.options(*_criteria())


@contextmanager
def youtube_hidden(on: bool = True) -> Iterator[None]:
    """Run a block without YouTube (``on`` False: as usual)."""
    token = hidden.set(on)
    try:
        yield
    finally:
        hidden.reset(token)


def youtube_shown() -> AbstractContextManager[None]:
    return youtube_hidden(False)

"""Platforms switched on per workspace: YOUTUBE_WORKSPACES (C-195) and TELEGRAM_WORKSPACES (C-239)
are each "" (off everywhere), "*" (on for every workspace) or a comma list of workspace slugs or
ids."""

from __future__ import annotations

import uuid
from typing import Literal

from socialhood.settings import Settings

FeatureName = Literal["youtube", "telegram"]


def _listed(workspaces: str, workspace_id: uuid.UUID | str, slug: str) -> bool:
    allowed = {item.strip() for item in workspaces.split(",") if item.strip()}
    return "*" in allowed or slug in allowed or str(workspace_id) in allowed


def youtube_enabled(settings: Settings, workspace_id: uuid.UUID | str, slug: str) -> bool:
    return _listed(settings.youtube_workspaces, workspace_id, slug)


def telegram_enabled(settings: Settings, workspace_id: uuid.UUID | str, slug: str) -> bool:
    return _listed(settings.telegram_workspaces, workspace_id, slug)


def features_for(settings: Settings, workspace_id: uuid.UUID | str, slug: str) -> list[FeatureName]:
    """What WorkspaceOut and WorkspaceSummary list in ``features``."""
    features: list[FeatureName] = []
    if youtube_enabled(settings, workspace_id, slug):
        features.append("youtube")
    if telegram_enabled(settings, workspace_id, slug):
        features.append("telegram")
    return features

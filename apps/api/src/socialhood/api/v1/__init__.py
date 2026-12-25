"""Product API, all under /v1 (TR-API-01).

Each router carries the full /v1 prefix itself and is included on the app without a prefix:
FastAPI reports route templates without include-time prefixes, and logs and metrics need the
full template.
"""

from fastapi import APIRouter

from socialhood.api.v1 import (
    accounts,
    activity,
    agent,
    ai,
    ai_connections,
    analytics,
    api_keys,
    assignment,
    automations,
    billing,
    broadcasts,
    business_hours,
    captions,
    catalogue,
    catalogue_feed,
    comments,
    connect,
    contacts,
    conversations,
    entry_links,
    events,
    facebook,
    google_sheets,
    help,
    ice_breakers,
    integrations,
    knowledge,
    leads,
    mcp_uploads,
    me,
    media,
    messages,
    notification_settings,
    notifications,
    oauth,
    orders,
    posts,
    privacy,
    publishing,
    reports,
    saved_replies,
    scheduled,
    security,
    sequences,
    stories,
    team,
    telegram,
    wa_catalogue,
    whatsapp,
    widget,
    widget_public,
    workspace_deletion,
    workspaces,
    youtube,
)

ROUTERS: tuple[APIRouter, ...] = (
    me.router,
    workspaces.router,
    accounts.router,
    activity.router,
    notifications.router,
    oauth.router,
    privacy.router,
    conversations.router,
    assignment.router,
    messages.router,
    media.router,
    scheduled.router,
    stories.router,
    entry_links.router,
    ice_breakers.router,
    events.router,
    whatsapp.router,
    facebook.router,
    youtube.router,  # C-195
    telegram.router,  # C-239
    youtube.dev_router,  # C-196: the sandbox channel's upload address (dev only)
    automations.router,
    posts.router,
    ai.router,
    knowledge.router,
    billing.router,
    billing.public_router,
    comments.router,
    contacts.router,
    leads.router,
    saved_replies.router,
    business_hours.router,
    broadcasts.router,
    catalogue.router,  # GR-31
    catalogue_feed.router,  # C-215: the WhatsApp catalogue's public feed
    orders.router,  # GR-32
    wa_catalogue.router,  # GR-33
    sequences.router,
    integrations.router,
    google_sheets.router,
    api_keys.router,  # GR-25
    ai_connections.router,  # C-165
    mcp_uploads.router,  # C-165 phase B: the upload page for AI apps
    connect.router,  # C-165 phase C: the AI app consent page
    analytics.router,
    reports.router,
    help.router,  # C-237
    publishing.router,
    captions.router,
    agent.router,
    notification_settings.router,
    workspace_deletion.router,
    team.router,
    widget.router,
    widget_public.router,
    security.router,
)

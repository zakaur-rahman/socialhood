"""TR-TEN-03: every route with an id in its path hides other workspaces.

Workspaces A and B each get one of every resource. For every such route in the OpenAPI document,
a member of A calls it with B's ids: the answer must be 404 and B must be unchanged. Routes with ids
below the workspace are called a second time with A's own workspace and B's resource ids, which
tests the row filter rather than membership. A route whose path parameters (or request body) have
no seed entry fails the suite, so new routes cannot slip through without coverage. Public routes
(no workspace, no session) are listed in ``PUBLIC_ROUTES`` and tested on their own.

When a phase adds a resource, extend ``Seed`` with B's id for it, map the path parameter in
``PARAM_TO_SEED``, and add an example body for any new write route in ``EXAMPLE_BODIES``.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, replace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.agent import make_agent_approval, make_agent_run, make_approval_event
from tests.support.ai import (
    make_analysis,
    make_decision,
    make_gap,
    make_site,
    make_source,
    make_suggestion,
)
from tests.support.analytics import make_account_day, make_comment_analysis, make_snapshot
from tests.support.api import Clerk, sign_in
from tests.support.automations import make_automation, make_comment, make_media_item
from tests.support.billing import make_payment
from tests.support.broadcasts import make_broadcast_row
from tests.support.inbox import make_asset, make_scheduled, make_thread
from tests.support.notify import (
    make_email_delivery,
    make_notification,
    make_push_subscription,
    make_weekly_digest,
    push_endpoint,
)
from tests.support.publishing import make_hashtag_group, make_posting_slot, make_scheduled_post
from tests.support.sequences import make_sequence_rows

METHODS = ("get", "post", "put", "patch", "delete")

# Path parameter name -> Seed attribute holding workspace B's id for it.
PARAM_TO_SEED: dict[str, str] = {
    "wid": "workspace_id",
    "account_id": "account_id",
    "conversation_id": "conversation_id",
    "message_id": "message_id",
    "scheduled_message_id": "scheduled_message_id",
    "asset_id": "asset_id",
    "automation_id": "automation_id",
    "analysis_id": "analysis_id",
    "suggestion_id": "suggestion_id",
    "source_id": "source_id",
    "gap_id": "gap_id",
    "decision_id": "decision_id",
    "post_id": "post_id",
    "comment_id": "comment_id",
    "scheduled_post_id": "scheduled_post_id",
    "hashtag_group_id": "hashtag_group_id",
    "run_id": "run_id",
    "approval_id": "approval_id",
    "thread_id": "thread_id",  # in bodies only: POST …/agent/runs continues a thread
    "contact_id": "contact_id",  # GR-02
    "tag_id": "tag_id",
    "field_id": "field_id",
    "endpoint_id": "endpoint_id",  # GR-04
    "delivery_id": "delivery_id",
    "link_id": "link_id",  # GR-08
    "segment_id": "segment_id",  # GR-17
    "reply_id": "reply_id",  # GR-21
    "page_id": "page_id",  # GR-35
    "user_id": "user_id",  # GR-19
    "invitation_id": "invitation_id",
    "key_id": "api_key_id",  # GR-25
    "upload_id": "mcp_upload_id",  # C-165 phase B
    "hook_id": "hook_id",  # GR-26 (the public API's routes, tested below)
    "broadcast_id": "broadcast_id",  # GR-23
    "product_id": "product_id",  # GR-31
    "order_id": "order_id",  # GR-32
    "sequence_id": "sequence_id",  # GR-24
    "enrolment_id": "enrolment_id",
    "connection_id": "connection_id",  # C-165 phase C: an AI app connection (OAuth grant)
}

# Public routes keyed by something other than a workspace; each has its own tests.
# "/l/{code}" (GR-15, the tracked link redirect) is public and not in the OpenAPI schema, so the
# walk never sees it; it is tested in tests/integration/test_link_clicks.py.
# C-165 phase C: the consent page's routes are keyed by a waiting OAuth request (a Valkey id), not
# a workspace; the workspace is chosen in the body and checked against the caller's memberships
# (tests/integration/test_mcp_oauth.py, test_one_connection_one_workspace).
# C-167: GitHub's secret scanning reports (POST /v1/security/secret-scanning) name no workspace
# and no id; GitHub's signature stands in for a sign-in, and a reported key is found by its hash
# in whichever workspace holds it (tests/integration/test_api_key_hardening.py).
PUBLIC_ROUTES = frozenset(
    {
        "/v1/security/secret-scanning",
        "/v1/data-deletion/{code}",
        "/l/{code}",
        "/v1/connect/requests/{request_id}",
        "/v1/connect/requests/{request_id}/approve",
        "/v1/connect/requests/{request_id}/deny",
    }
)

# A valid body for each write route, so the call fails on tenancy, not validation.
# A string "{param}" in a body is replaced by B's id for that parameter.
EXAMPLE_BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/v1/w/{wid}/entry-links"): {"social_account_id": "{account_id}", "name": "Into B"},
    ("PUT", "/v1/w/{wid}/entry-links/{link_id}"): {"name": "Taken over"},
    ("PATCH", "/v1/w/{wid}"): {"name": "Taken over", "timezone": "UTC"},
    ("PATCH", "/v1/w/{wid}/social-accounts/{account_id}"): {"auto_hide_spam": True},
    ("POST", "/v1/w/{wid}/dev/sandbox/inbound"): {
        "account_id": "{account_id}",
        "kind": "dm",
        "text": "Injected into B",
    },
    ("POST", "/v1/w/{wid}/notifications/read"): {"all": True},
    ("PATCH", "/v1/w/{wid}/conversations/{conversation_id}"): {"status": "archived"},
    # GR-20: assignment. B's conversation, B's member as the assignee; B's member's availability.
    ("PUT", "/v1/w/{wid}/conversations/{conversation_id}/assignee"): {"user_id": "{user_id}"},
    ("PUT", "/v1/w/{wid}/members/{user_id}/availability"): {"available": False},
    ("PUT", "/v1/w/{wid}/assignment/settings"): {"round_robin": True},  # the workspace's own
    ("POST", "/v1/w/{wid}/conversations/{conversation_id}/messages"): {
        "client_id": "5f0c3c1e-2d7a-4b43-9d35-9d7f0b0c2a11",
        "text": "Sent into B",
    },
    # GR-42: a reaction to B's message.
    ("PUT", "/v1/w/{wid}/conversations/{conversation_id}/messages/{message_id}/reaction"): {
        "emoji": "❤️"
    },
    ("PATCH", "/v1/w/{wid}/conversations/{conversation_id}/messages/{message_id}"): {
        "text": "Edited in B"
    },
    ("POST", "/v1/w/{wid}/conversations/{conversation_id}/scheduled-messages"): {
        "text": "Scheduled into B",
        "send_at": "2030-01-01T09:00:00Z",
    },
    ("PATCH", "/v1/w/{wid}/scheduled-messages/{scheduled_message_id}"): {"text": "Changed"},
    ("POST", "/v1/w/{wid}/media-assets/upload-signature"): {
        "resource_type": "image",
        "purpose": "message",
    },
    ("POST", "/v1/w/{wid}/media-assets"): {
        "public_id": "ws/not-yours/message/x",
        "resource_type": "image",
    },
    ("POST", "/v1/w/{wid}/social-accounts/whatsapp/embedded-signup"): {
        "code": "c",
        "waba_id": "1",
        "phone_number_id": "2",
    },
    ("POST", "/v1/w/{wid}/social-accounts/instagram/complete"): {"nonce": "not-yours"},
    ("POST", "/v1/w/{wid}/mcp-uploads/{upload_id}/complete"): {"video_id": "abc123"},
    # GR-29: Facebook Pages connect (the nonce is bound to the member and workspace) and a
    # sandbox Facebook Page.
    ("POST", "/v1/w/{wid}/social-accounts/facebook/pages"): {"nonce": "not-yours"},
    ("POST", "/v1/w/{wid}/social-accounts/facebook/connect-pages"): {
        "nonce": "not-yours",
        "page_ids": ["1"],
    },
    ("POST", "/v1/w/{wid}/dev/sandbox/accounts"): {"platform": "facebook"},
    # C-195: YouTube connect (the nonce is bound to the member and workspace, like Facebook's).
    ("POST", "/v1/w/{wid}/social-accounts/youtube/channels"): {"nonce": "not-yours"},
    ("POST", "/v1/w/{wid}/social-accounts/youtube/connect-channels"): {
        "nonce": "not-yours",
        "channel_ids": ["UCxxxxxxxxxxxxxxxxxxxxxx"],
    },
    # GR-02: contacts, tags, custom fields, consent.
    ("PATCH", "/v1/w/{wid}/contacts/{contact_id}"): {"email": "taken@example.com"},
    ("POST", "/v1/w/{wid}/contacts/{contact_id}/tags"): {"add": ["{tag_id}"]},
    ("POST", "/v1/w/{wid}/contacts/{contact_id}/consents"): {
        "channel": "whatsapp",
        "status": "granted",
        "note": "Asked in the shop",
    },
    # GR-43: importing into B's WhatsApp account is refused like any other unknown account.
    ("POST", "/v1/w/{wid}/contacts/import/preview"): {
        "account_id": "{account_id}",
        "csv": "Phone\n+15550100",
    },
    ("POST", "/v1/w/{wid}/contacts/import"): {
        "account_id": "{account_id}",
        "csv": "Phone\n+15550100",
    },
    ("POST", "/v1/w/{wid}/contacts/bulk-tags"): {
        "contact_ids": ["{contact_id}"],
        "add": ["{tag_id}"],
    },
    # GR-17: saved segments (the filter names B's tag, which A cannot see) and bulk tagging.
    ("POST", "/v1/w/{wid}/contact-segments"): {
        "name": "Not yours",
        "filter": {"tag_ids": ["{tag_id}"]},
    },
    ("PATCH", "/v1/w/{wid}/contact-segments/{segment_id}"): {"name": "Renamed"},
    # GR-18: moving B's lead is 404 from A's workspace; the cold setting is the workspace's own.
    ("POST", "/v1/w/{wid}/contacts/{contact_id}/lead-stage"): {"stage": "won"},
    ("PATCH", "/v1/w/{wid}/leads/settings"): {"cold_after_days": 30},
    ("POST", "/v1/w/{wid}/api-keys"): {"name": "Not yours", "scopes": ["contacts:read"]},  # GR-25
    ("PATCH", "/v1/w/{wid}/api-keys/{key_id}"): {"name": "Taken over"},  # C-167
    ("PUT", "/v1/w/{wid}/ai-connections/settings"): {"mode": "off"},  # C-165
    ("POST", "/v1/w/{wid}/tags"): {"name": "Not yours"},
    ("PATCH", "/v1/w/{wid}/tags/{tag_id}"): {"name": "Renamed"},
    ("POST", "/v1/w/{wid}/contact-fields"): {"key": "not_yours", "label": "Not yours"},
    ("PATCH", "/v1/w/{wid}/contact-fields/{field_id}"): {"label": "Renamed"},
    ("POST", "/v1/w/{wid}/webhook-endpoints"): {
        "url": "https://hooks.example.com/not-yours",
        "events": ["lead.captured"],
    },
    ("PATCH", "/v1/w/{wid}/webhook-endpoints/{endpoint_id}"): {"description": "Taken over"},
    # GR-27: B's Google connection, sheet and mapping are not reachable from A.
    ("POST", "/v1/w/{wid}/integrations/google-sheets/complete"): {"nonce": "not-yours-nonce"},
    ("POST", "/v1/w/{wid}/integrations/google-sheets/sheet"): {"title": "Not yours"},
    ("PUT", "/v1/w/{wid}/integrations/google-sheets/sheet"): {"link": "not-yours-sheet-id"},
    ("PUT", "/v1/w/{wid}/integrations/google-sheets/mapping"): {
        "columns": [{"field": "email", "header": "Mail"}]
    },
    # GR-11: conversation starters of B's account.
    ("PUT", "/v1/w/{wid}/social-accounts/{account_id}/ice-breakers"): {
        "items": [{"question": "Taken over", "answer_with_ai": True}]
    },
}

# GR-21 saved replies and GR-22 business hours of B's workspace and account.
HOURS_OFF = {"enabled": False, "days": [], "away_enabled": False, "auto_mode": "always"}
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/saved-replies"): {
            "title": "Taken over",
            "shortcut": "taken",
            "body": "Hi {first_name}",
        },
        ("PATCH", "/v1/w/{wid}/saved-replies/{reply_id}"): {"title": "Taken over"},
        ("POST", "/v1/w/{wid}/saved-replies/{reply_id}/fill"): {
            "conversation_id": "{conversation_id}"
        },
        ("PUT", "/v1/w/{wid}/business-hours"): HOURS_OFF,
        ("PUT", "/v1/w/{wid}/social-accounts/{account_id}/business-hours"): HOURS_OFF,
        # GR-28: B's website chat settings (its public routes are in test_widget_tenancy.py).
        ("PUT", "/v1/w/{wid}/widget"): {"enabled": False},
    }
)

# GR-31: the catalogue. A picture of B's is a 404 before any plan check, so the walk (a Free
# workspace A) still proves isolation; the other bodies name nothing of B's.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/products"): {
            "name": "Into B",
            "price": "1",
            "image_asset_id": "{asset_id}",
        },
        ("PATCH", "/v1/w/{wid}/products/{product_id}"): {"name": "Taken over"},
        ("POST", "/v1/w/{wid}/products/import/preview"): {"csv": "name,price\nA,1\n"},
        ("POST", "/v1/w/{wid}/products/import"): {"csv": "name,price\nA,1\n"},
        ("POST", "/v1/w/{wid}/integrations/shopify/connect"): {"shop": "into-b"},
        ("POST", "/v1/w/{wid}/integrations/shopify/complete"): {"nonce": "n" * 16},
    }
)

# GR-32: orders. B's conversation and product in a new order are a 404 before any plan check;
# the other routes name B's order in the path.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/orders"): {
            "conversation_id": "{conversation_id}",
            "items": [{"product_id": "{product_id}", "quantity": 1}],
        },
        ("POST", "/v1/w/{wid}/orders/{order_id}/payment-request"): {"method": "upi"},
        ("POST", "/v1/w/{wid}/orders/{order_id}/mark-paid"): {},
        # C-218: B's order's address read from B's message.
        ("POST", "/v1/w/{wid}/orders/{order_id}/address/read"): {"message_id": "{message_id}"},
        # C-125: B's order edited, shipped and refunded.
        ("PATCH", "/v1/w/{wid}/orders/{order_id}"): {"note": "Taken over"},
        ("POST", "/v1/w/{wid}/orders/{order_id}/cancel"): {},
        ("POST", "/v1/w/{wid}/orders/{order_id}/fulfil"): {},
        ("POST", "/v1/w/{wid}/orders/{order_id}/refunds"): {"reason": "Taken over"},
        ("PUT", "/v1/w/{wid}/integrations/payments/razorpay"): {
            "key_id": "rzp_test_abcdefgh",
            "private_key": "secretsecret",
            "webhook_key": "hooksecret1",
        },
        ("PUT", "/v1/w/{wid}/integrations/payments/upi"): {
            "vpa": "shop@okbank",
            "name": "Shop",
        },
    }
)

# GR-33: the WhatsApp catalogue. B's number and B's conversation are a 404 before any plan check.
EXAMPLE_BODIES.update(
    {
        ("PUT", "/v1/w/{wid}/integrations/whatsapp-catalogue"): {
            "social_account_id": "{account_id}",
            "catalog_id": "1000000000000002",
        },
        ("POST", "/v1/w/{wid}/conversations/{conversation_id}/product-message"): {
            "kind": "product",
            "body": "Sent into B",
            "item": {"product_id": "{product_id}"},
        },
    }
)

# GR-23: broadcasts. The walk turns BROADCASTS_ENABLED on (it is off by default); with it off every
# route is a plain 404 and proves nothing.
BROADCAST_DRAFT = {
    "social_account_id": "{account_id}",
    "segment_id": "{segment_id}",
    "template_name": "sale_offer",
    "template_language": "en",
    "variables": [],
}
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/broadcasts"): {**BROADCAST_DRAFT, "name": "Taken over"},
        ("POST", "/v1/w/{wid}/broadcasts/preview"): BROADCAST_DRAFT,
        ("PATCH", "/v1/w/{wid}/broadcasts/{broadcast_id}"): {"name": "Taken over"},
        # GR-24: B's account in a new sequence, and B's sequence replaced.
        ("POST", "/v1/w/{wid}/sequences"): {
            "name": "Into B",
            "social_account_id": "{account_id}",
            "entry": {"type": "captured"},
            "steps": [{"delay_seconds": 60, "text": "Hi"}],
        },
        ("POST", "/v1/w/{wid}/sequences/preview"): {
            "name": "Into B",
            "social_account_id": "{account_id}",
            "entry": {"type": "captured"},
            "steps": [{"delay_seconds": 60, "text": "Hi"}],
        },
        ("PUT", "/v1/w/{wid}/sequences/{sequence_id}"): {
            "name": "Taken over",
            "social_account_id": "{account_id}",
            "entry": {"type": "tagged", "tag_id": "{tag_id}"},
            "steps": [{"delay_seconds": 60, "text": "Hi"}],
        },
        ("POST", "/v1/w/{wid}/broadcasts/{broadcast_id}/start"): {},
    }
)

EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/automations"): {"name": "Taken over"},
        ("PUT", "/v1/w/{wid}/automations/priorities"): {
            "social_account_id": "{account_id}",
            "ordered_ids": ["{automation_id}"],
        },
        ("POST", "/v1/w/{wid}/automations/pause"): {"ids": ["{automation_id}"]},
        ("PUT", "/v1/w/{wid}/automations/{automation_id}"): {"name": "Taken over"},
        ("PUT", "/v1/w/{wid}/automations/{automation_id}/flow"): {
            "start": "a",
            "steps": [{"type": "send", "id": "a", "text": "Taken over"}],
        },
        ("POST", "/v1/w/{wid}/automations/{automation_id}/test"): {"kind": "dm", "text": "link"},
    }
)

EXAMPLE_BODIES.update(
    {
        ("PATCH", "/v1/w/{wid}/message-analyses/{analysis_id}"): {"intent": "complaint"},
        ("PATCH", "/v1/w/{wid}/knowledge-sources/{source_id}"): {"title": "Taken over"},
        ("POST", "/v1/w/{wid}/ai-decisions/{decision_id}/feedback"): {"feedback": "bad"},
        ("PUT", "/v1/w/{wid}/ai-settings"): {"tone": "playful", "takeover_minutes": 30},
        # AI Polish (C-063): polishing against B's conversation is 404 and spends nothing.
        ("POST", "/v1/w/{wid}/conversations/{conversation_id}/polish"): {"text": "hi there"},
    }
)

# Knowledge (T5.3, T5.10): answering B's gap from A's workspace must be 404 and leave it open.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/knowledge-sources"): {
            "type": "faq",
            "question": "Do you ship to Dubai?",
            "body": "Yes.",
            "gap_id": "{gap_id}",
        },
        ("POST", "/v1/w/{wid}/knowledge/test"): {"question": "Do you ship to Dubai?"},
        # GR-35: excluding a path on B's source from A's workspace is 404 (the site tests also
        # run it against B's real site).
        ("POST", "/v1/w/{wid}/knowledge-sources/{source_id}/excluded-paths"): {"path": "/blog"},
    }
)

# Comments (T6.3): replying to, hiding or deleting B's comment from A's workspace must be 404.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/comments/{comment_id}/reply"): {"text": "Replied into B"},
        ("POST", "/v1/w/{wid}/comments/{comment_id}/private-reply"): {"text": "DM into B"},
        ("POST", "/v1/w/{wid}/comments/{comment_id}/suggest-reply"): {"kind": "reply"},
        ("PUT", "/v1/w/{wid}/posts/{post_id}/text"): {"text": "Taken over"},
    }
)

# Publishing (T7.1, T7.4): B's posts, posting times and hashtag groups are 404 from A's workspace;
# a bulk action naming one of B's posts is 404 as a whole and changes nothing.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/scheduled-posts"): {"caption": "Taken over"},
        ("PUT", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}"): {"caption": "Taken over"},
        ("POST", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}/schedule"): {
            "publish_at": "2030-01-01T09:00:00Z"
        },
        ("POST", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}/reschedule"): {
            "publish_at": "2030-01-01T09:00:00Z"
        },
        # GR-48: approving or sending back B's post from A's workspace is 404.
        ("POST", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}/approve"): {"now": True},
        ("POST", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}/send-back"): {"note": "Taken"},
        ("POST", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}/youtube-upload"): {
            "target_id": "{account_id}",
            "file_size": 1024,
            "content_type": "video/mp4",
        },
        ("POST", "/v1/w/{wid}/scheduled-posts/{scheduled_post_id}/youtube-upload/complete"): {
            "target_id": "{account_id}",
            "video_id": "abc123",
        },
        ("POST", "/v1/w/{wid}/scheduled-posts/bulk"): {
            "ids": ["{scheduled_post_id}"],
            "action": "delete",
        },
        ("PUT", "/v1/w/{wid}/social-accounts/{account_id}/posting-slots"): {
            "slots": [{"weekday": 2, "local_time": "18:00"}]
        },
        ("POST", "/v1/w/{wid}/hashtag-groups"): {"name": "Taken over", "hashtags": ["taken"]},
        ("PATCH", "/v1/w/{wid}/hashtag-groups/{hashtag_group_id}"): {"name": "Taken over"},
        ("POST", "/v1/w/{wid}/ai/caption"): {"brief": "New arrivals"},
        ("POST", "/v1/w/{wid}/help-messages"): {"kind": "question", "message": "Hello"},
        ("POST", "/v1/w/{wid}/ai/hashtags"): {"caption": "New arrivals"},
    }
)

# Ask Amplychat (TA.1, R2): continuing B's thread from A's workspace is 404 and starts no run;
# B's policy and approvals can't be changed or decided from A's workspace.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/agent/runs"): {
            "request": "What did Ben ask?",
            "thread_id": "{thread_id}",
        },
        ("PUT", "/v1/w/{wid}/agent/policy"): {
            "mode": "copilot",
            "permissions": {
                "send_replies": True,
                "schedule_messages": True,
                "schedule_posts": True,
                "create_automations": True,
                "delete_automations": True,
                "bulk_actions": True,
            },
            "limits": {"bulk_max": 50, "writes_per_hour": 30, "writes_per_day": 200},
        },
        ("POST", "/v1/w/{wid}/agent/approvals/{approval_id}/approve"): {
            "args": {"text": "Taken over"}
        },
    }
)

# Team (GR-19): B's members and invitations can't be changed, and nobody can be invited or made
# the owner, from A's workspace.
EXAMPLE_BODIES.update(
    {
        ("PATCH", "/v1/w/{wid}/members/{user_id}"): {"role": "agent"},
        ("POST", "/v1/w/{wid}/invitations"): {"email": "intruder@example.com", "role": "agent"},
        ("POST", "/v1/w/{wid}/ownership-transfer"): {
            "user_id": "{user_id}",
            "confirm_name": "Taken over",
        },
    }
)

# Billing and notification settings (P8: T8.2, T8.6): B's checkout and preferences can't be
# started or changed from A's workspace.
EXAMPLE_BODIES.update(
    {
        ("POST", "/v1/w/{wid}/billing/checkout"): {"plan": "pro"},
        ("POST", "/v1/w/{wid}/billing/change-plan"): {"plan": "max"},
        ("POST", "/v1/w/{wid}/billing/change-plan/preview"): {"plan": "max"},
        ("PUT", "/v1/w/{wid}/notification-preferences"): {
            "email_digest": False,
            "email_ai_changes": False,
            "push": {
                "needs_you": False,
                "new_lead": False,
                "window_closing": False,
                "account": False,
            },
        },
    }
)

# Headers a route requires, so the call fails on tenancy, not validation.
EXAMPLE_HEADERS: dict[tuple[str, str], dict[str, str]] = {
    ("POST", "/v1/w/{wid}/conversations/{conversation_id}/messages"): {
        "Idempotency-Key": "isolation-test-key"
    },
    ("POST", "/v1/w/{wid}/comments/{comment_id}/reply"): {"Idempotency-Key": "isolation-test-key"},
    ("POST", "/v1/w/{wid}/comments/{comment_id}/private-reply"): {
        "Idempotency-Key": "isolation-test-key"
    },
}

# Tables snapshotted for workspace B before and after every call.
B_TABLES = (
    "workspaces",
    "workspace_members",
    "subscriptions",
    "ai_settings",
    "usage_counters",
    "social_accounts",
    "notifications",
    "contacts",
    "conversations",
    "messages",
    "scheduled_messages",
    "media_assets",
    "automations",
    "automation_keywords",
    "automation_posts",
    "automation_runs",
    "automation_flows",
    "automation_run_steps",
    "webhook_endpoints",
    "webhook_deliveries",
    "google_connections",  # GR-27
    "sheet_rows",
    "api_keys",  # GR-25
    "story_mentions",
    "tracked_links",
    "link_clicks",
    "entry_links",
    "contact_segments",
    "lead_stage_changes",
    "ice_breakers",
    "saved_replies",
    "business_hours",
    "widget_settings",  # GR-28
    "products",  # GR-31
    "product_variants",
    "shopify_connections",
    "catalogue_connections",  # GR-33
    "catalogue_items",
    "payment_connections",  # GR-32
    "orders",
    "order_items",
    "order_payments",  # C-125
    "order_refunds",
    "sequences",  # GR-24
    "sequence_steps",
    "sequence_enrolments",
    "sequence_step_runs",
    "broadcasts",  # GR-23
    "broadcast_recipients",
    "whatsapp_number_health",
    "comments",
    "message_analyses",
    "reply_suggestions",
    "knowledge_sources",
    "knowledge_chunks",
    "knowledge_gaps",
    "site_crawls",  # GR-35
    "site_pages",
    "ai_decisions",
    "ai_usage_events",
    "media_items",
    "comment_analyses",
    "post_metric_snapshots",
    "account_daily_metrics",
    "scheduled_posts",
    "scheduled_post_assets",
    "scheduled_post_targets",
    "posting_slots",
    "hashtag_groups",
    "agent_runs",
    "agent_steps",
    "agent_approvals",
    "agent_approval_events",
    "agent_policies",
    "payments",
    "email_deliveries",
    "weekly_digests",
    "workspace_invitations",  # GR-19
    "audit_events",
    "mcp_tool_calls",  # C-165
    "mcp_uploads",
    "mcp_connections",  # C-165 phase C
    "oauth_codes",
    "oauth_tokens",
)


@dataclass(frozen=True)
class Seed:
    workspace_id: str
    account_id: str = ""
    conversation_id: str = ""
    message_id: str = ""
    scheduled_message_id: str = ""
    asset_id: str = ""
    automation_id: str = ""
    analysis_id: str = ""
    suggestion_id: str = ""
    source_id: str = ""
    gap_id: str = ""
    decision_id: str = ""
    post_id: str = ""
    comment_id: str = ""
    scheduled_post_id: str = ""
    hashtag_group_id: str = ""
    run_id: str = ""
    approval_id: str = ""
    thread_id: str = ""
    contact_id: str = ""
    tag_id: str = ""
    field_id: str = ""
    endpoint_id: str = ""
    delivery_id: str = ""
    link_id: str = ""
    segment_id: str = ""
    reply_id: str = ""
    page_id: str = ""
    user_id: str = ""
    invitation_id: str = ""
    api_key_id: str = ""  # GR-25
    mcp_upload_id: str = ""  # C-165 phase B: an AI app's upload ticket
    hook_id: str = ""  # GR-26: a REST hook that key subscribed
    broadcast_id: str = ""
    product_id: str = ""  # GR-31
    order_id: str = ""  # GR-32
    sequence_id: str = ""  # GR-24
    enrolment_id: str = ""
    connection_id: str = ""  # C-165 phase C


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    url: str
    body: dict[str, Any] | None
    headers: dict[str, str]


def _fill(body: dict[str, Any] | None, seed: Seed) -> tuple[dict[str, Any] | None, bool]:
    """Resolve "{param}" placeholders; report whether the body refers to another resource."""
    if body is None:
        return None, False
    refers = False

    def resolve(value: Any) -> Any:
        nonlocal refers
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        match = re.fullmatch(r"{(\w+)}", value) if isinstance(value, str) else None
        if match:
            refers = True
            return getattr(seed, PARAM_TO_SEED[match.group(1)])
        return value

    filled = {key: resolve(value) for key, value in body.items()}
    return filled, refers


def plan_calls(
    openapi: dict[str, Any], seed: Seed, *, nested_only: bool = False
) -> tuple[list[Call], list[str]]:
    """Return the calls to make and the routes that lack seed data.

    ``nested_only`` keeps the routes that name a resource besides the workspace (in the path or
    the body), for the pass that uses the caller's own workspace.
    """
    calls: list[Call] = []
    uncovered: list[str] = []
    for path, operations in openapi.get("paths", {}).items():
        params = re.findall(r"{(\w+)}", path)
        if not params or path in PUBLIC_ROUTES:
            continue
        for method in METHODS:
            operation = operations.get(method)
            if operation is None or "x-pending" in operation:
                continue  # stubs of routes not built yet (see the route module)
            key = (method.upper(), path)
            missing = [p for p in params if p not in PARAM_TO_SEED]
            needs_body = "requestBody" in operation and key not in EXAMPLE_BODIES
            if missing or needs_body:
                reason = f"params {missing}" if missing else "no example body"
                uncovered.append(f"{method.upper()} {path} ({reason})")
                continue
            body, refers = _fill(EXAMPLE_BODIES.get(key), seed)
            if nested_only and params == ["wid"] and not refers:
                continue
            url = path.format(**{p: getattr(seed, PARAM_TO_SEED[p]) for p in params})
            calls.append(Call(method.upper(), path, url, body, EXAMPLE_HEADERS.get(key, {})))
    return calls, uncovered


async def snapshot(engine: AsyncEngine, workspace_id: str) -> str:
    parts = {}
    async with engine.connect() as conn:
        for table in B_TABLES:
            column = "id" if table == "workspaces" else "workspace_id"
            rows = await conn.execute(
                text(f"SELECT * FROM {table} WHERE {column} = :w ORDER BY id"),  # noqa: S608
                {"w": workspace_id},
            )
            parts[table] = [dict(row._mapping) for row in rows]
    return json.dumps(parts, default=str, sort_keys=True)


async def seed_workspace_b(client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine) -> Seed:
    """Workspace B with one of every resource, created through the API."""
    owner_b, b = await sign_in(client, clerk, email="b@example.com", first_name="Ben")
    wid = b["workspaces"][0]["id"]
    account = await client.post(f"/v1/w/{wid}/dev/sandbox/accounts", headers=clerk.headers(owner_b))
    assert account.status_code == 201, account.text
    account_id = account.json()["id"]
    thread = await make_thread(engine, workspace_id=wid, account_id=account_id)
    tag = await client.post(
        f"/v1/w/{wid}/tags", json={"name": "VIP"}, headers=clerk.headers(owner_b)
    )
    assert tag.status_code == 201, tag.text
    field = await client.post(
        f"/v1/w/{wid}/contact-fields",
        json={"key": "city", "label": "City"},
        headers=clerk.headers(owner_b),
    )
    assert field.status_code == 201, field.text
    segment = await client.post(  # GR-17: a saved segment
        f"/v1/w/{wid}/contact-segments",
        json={"name": "VIPs", "filter": {"tag_ids": [tag.json()["id"]]}},
        headers=clerk.headers(owner_b),
    )
    assert segment.status_code == 201, segment.text
    for path, body in (
        ("tags", {"add": [tag.json()["id"]]}),
        ("consents", {"channel": "instagram", "status": "granted", "note": "In the shop"}),
    ):
        done = await client.post(
            f"/v1/w/{wid}/contacts/{thread.contact_id}/{path}",
            json=body,
            headers=clerk.headers(owner_b),
        )
        assert done.status_code == 200, done.text
    moved = await client.post(  # GR-18: a lead stage and its history
        f"/v1/w/{wid}/contacts/{thread.contact_id}/lead-stage",
        json={"stage": "qualified", "note": "Asked for a quote"},
        headers=clerk.headers(owner_b),
    )
    assert moved.status_code == 200, moved.text
    hook = await client.post(  # GR-04: an endpoint and a delivery to it
        f"/v1/w/{wid}/webhook-endpoints",
        json={"url": "https://hooks.example.com/b", "events": ["lead.captured"]},
        headers=clerk.headers(owner_b),
    )
    assert hook.status_code == 201, hook.text
    sent = await client.post(
        f"/v1/w/{wid}/webhook-endpoints/{hook.json()['id']}/test", headers=clerk.headers(owner_b)
    )
    assert sent.status_code == 202, sent.text
    async with engine.begin() as conn:  # GR-27: a Google connection with a sheet and a waiting row
        connection = await conn.execute(
            text(
                "INSERT INTO google_connections (workspace_id, google_email, credential_enc,"
                " status, connected_at, spreadsheet_id, spreadsheet_title, spreadsheet_url,"
                " sheet_tab, mapping) VALUES (:w, 'b@example.com', :c, 'active', now(), 'b-sheet',"
                " 'B leads', 'https://docs.google.test/b', 'Leads',"
                ' CAST(\'[{"field": "email", "header": "Mail"}]\' AS jsonb))'
                " RETURNING id"
            ),
            {"w": wid, "c": b"not-a-real-credential"},
        )
        await conn.execute(
            text(
                "INSERT INTO sheet_rows (workspace_id, connection_id, event_id, source, status)"
                ' VALUES (:w, :c, gen_random_uuid(), CAST(\'{"email": "b@x.test"}\' AS jsonb),'
                " 'pending')"
            ),
            {"w": wid, "c": connection.scalar_one()},
        )
    async with engine.begin() as conn:  # GR-25: an API key, and GR-26: the REST hook it made
        api_key = (
            await conn.execute(
                text(
                    "INSERT INTO api_keys (workspace_id, name, key_prefix, key_hash, scopes)"
                    " VALUES (:w, 'Zapier', 'shk_bbbbbbbb', :h, ARRAY['contacts:read'])"
                    " RETURNING id"
                ),
                {"w": wid, "h": "b" * 64},
            )
        ).scalar_one()
        mcp_upload = (
            await conn.execute(
                text(
                    "INSERT INTO mcp_uploads (workspace_id, kind, status, expires_at)"
                    " VALUES (:w, 'video', 'waiting', now() + interval '30 minutes')"
                    " RETURNING id"
                ),
                {"w": wid},
            )
        ).scalar_one()
        oauth_client = (
            await conn.execute(
                text(
                    "INSERT INTO oauth_clients (client_id, kind, client_name, redirect_uris,"
                    " token_endpoint_auth_method) VALUES ('dcr_isolation_b', 'dcr', 'B app',"
                    " ARRAY['http://127.0.0.1/cb'], 'none') RETURNING id"
                )
            )
        ).scalar_one()
        connection = (
            await conn.execute(
                text(
                    "INSERT INTO mcp_connections (workspace_id, user_id, oauth_client_id,"
                    " client_name, redirect_uri, scopes, resource, expires_at)"
                    " SELECT :w, owner_user_id, :c, 'B app', 'http://127.0.0.1/cb',"
                    " ARRAY['posts:read'], 'http://localhost:8000/mcp', now() + interval '1 day'"
                    " FROM workspaces WHERE id = :w RETURNING id"
                ),
                {"w": wid, "c": oauth_client},
            )
        ).scalar_one()
        rest_hook = (
            await conn.execute(
                text(
                    "INSERT INTO webhook_endpoints (workspace_id, url, events, status, secret_enc,"
                    " failing_deliveries, api_key_id) VALUES (:w, 'https://hooks.example.com/z',"
                    " ARRAY['contact.created'], 'active', '\\x00'::bytea, 0, :k) RETURNING id"
                ),
                {"w": wid, "k": api_key},
            )
        ).scalar_one()
    widget = await client.get(  # GR-28: the website chat (its web account and settings)
        f"/v1/w/{wid}/widget", headers=clerk.headers(owner_b)
    )
    assert widget.status_code == 200, widget.text
    async with engine.begin() as conn:  # GR-11: a conversation starter
        await conn.execute(
            text(
                "INSERT INTO ice_breakers (workspace_id, social_account_id, position, question,"
                " answer_with_ai) VALUES (:w, :a, 0, 'Opening hours?', true)"
            ),
            {"w": wid, "a": account_id},
        )
    async with engine.begin() as conn:  # GR-07: a story mention
        await conn.execute(
            text(
                "INSERT INTO story_mentions (workspace_id, social_account_id, contact_id,"
                " message_id, mentioned_at, media_url, media_expires_at)"
                " VALUES (:w, :a, :c, :m, now(), 'https://cdn.example/b.jpg',"
                " now() + interval '1 hour')"
            ),
            {"w": wid, "a": account_id, "c": thread.contact_id, "m": thread.message_ids[0]},
        )
    link = await client.post(  # GR-08: an entry link
        f"/v1/w/{wid}/entry-links",
        json={"social_account_id": account_id, "name": "B link"},
        headers=clerk.headers(owner_b),
    )
    assert link.status_code == 201, link.text
    reply = await client.post(  # GR-21: a saved reply
        f"/v1/w/{wid}/saved-replies",
        json={"title": "Price", "shortcut": "price", "body": "Hi {first_name}, from 499."},
        headers=clerk.headers(owner_b),
    )
    assert reply.status_code == 201, reply.text
    for path in ("business-hours", f"social-accounts/{account_id}/business-hours"):  # GR-22
        hours = await client.put(
            f"/v1/w/{wid}/{path}",
            json={
                "enabled": True,
                "days": [{"day": 0, "ranges": [{"start": "09:00", "end": "17:00"}]}],
                "away_enabled": True,
                "away_message": "Back at 9.",
                "auto_mode": "out_of_hours",
            },
            headers=clerk.headers(owner_b),
        )
        assert hours.status_code == 200, hours.text
    scheduled = await make_scheduled(
        engine, workspace_id=wid, conversation_id=thread.conversation_id
    )
    asset = await make_asset(engine, workspace_id=wid)
    automation = await make_automation(engine, workspace_id=wid, account_id=account_id)
    flow = await client.put(
        f"/v1/w/{wid}/automations/{automation}/flow",
        json={"start": "a", "steps": [{"type": "send", "id": "a", "text": "Hi"}]},
        headers=clerk.headers(owner_b),
    )
    assert flow.status_code == 200, flow.text
    on = {
        "workspace_id": wid,
        "conversation_id": thread.conversation_id,
        "message_id": thread.message_ids[0],
    }
    analysis = await make_analysis(engine, **on)
    suggestion = await make_suggestion(engine, **on)
    decision = await make_decision(engine, **on)
    source = await make_source(engine, workspace_id=wid)
    _, site_page = await make_site(engine, workspace_id=wid)  # GR-35
    gap = await make_gap(engine, workspace_id=wid)
    post = await make_media_item(engine, workspace_id=wid, account_id=account_id)
    comment = await make_comment(
        engine, workspace_id=wid, account_id=account_id, media_item_id=post
    )
    await make_comment_analysis(engine, workspace_id=wid, comment_id=comment)
    async with engine.begin() as conn:  # GR-15: a tracked link and a click on it, on a
        # comment-triggered run (the workspace deletion test adds one triggered by the message)
        await conn.execute(
            text(
                "WITH r AS (INSERT INTO automation_runs (workspace_id, automation_id,"
                " trigger_comment_id, matched_keyword, result)"
                " VALUES (:w, :a, :m, 'link', 'sent') RETURNING id),"
                " l AS (INSERT INTO tracked_links (workspace_id, automation_id, run_id,"
                " contact_id, step_id, button_index, code, title, url)"
                " SELECT :w, :a, id, :c, 'hello', 0, 'bbbbbbbbbbbbbbbb', 'Open',"
                " 'https://shop.example/b' FROM r RETURNING id, run_id)"
                " INSERT INTO link_clicks (workspace_id, link_id, automation_id, run_id,"
                " contact_id, step_id) SELECT :w, id, :a, run_id, :c, 'hello' FROM l"
            ),
            {"w": wid, "a": automation, "c": thread.contact_id, "m": comment},
        )
    await make_snapshot(engine, workspace_id=wid, media_item_id=post)
    await make_account_day(engine, workspace_id=wid, account_id=account_id)
    scheduled_post = await make_scheduled_post(
        engine, workspace_id=wid, account_ids=[account_id], first_comment="#summer"
    )
    await make_posting_slot(engine, workspace_id=wid, account_id=account_id)
    hashtag_group = await make_hashtag_group(engine, workspace_id=wid)
    run = await make_agent_run(engine, workspace_id=wid, requested_by_user_id=b["id"])
    waiting = await make_agent_run(
        engine,
        workspace_id=wid,
        requested_by_user_id=b["id"],
        request="Reply Thank you! to the positive comments on my latest post",
        status="awaiting_approval",
        answer=None,
        answer_refs=[],
        completed_at=None,
        steps=[
            {
                "tool": "reply_to_comments",
                "tier": "high",
                "args": {"text": "Thank you!", "max": 12},
                "status": "awaiting_approval",
                "decision": "approval",
                "attempts": 0,
                "completed_at": None,
            }
        ],
    )
    approval = await make_agent_approval(
        engine, workspace_id=wid, run_id=waiting.id, step_id=waiting.step_ids[0]
    )
    await make_approval_event(engine, workspace_id=wid, approval_id=approval)
    await make_payment(engine, workspace_id=wid)
    notification = await make_notification(engine, workspace_id=wid, user_id=b["id"])
    await make_email_delivery(
        engine,
        workspace_id=wid,
        user_id=b["id"],
        notification_id=notification,
        to_email="b@example.com",
    )
    await make_weekly_digest(engine, workspace_id=wid)
    async with engine.begin() as conn:  # GR-19: an open invitation and an audit row
        invitation = (
            await conn.execute(
                text(
                    "INSERT INTO workspace_invitations (workspace_id, email, role, expires_at)"
                    " VALUES (:w, 'invited-b@example.com', 'agent', now() + interval '7 days')"
                    " RETURNING id"
                ),
                {"w": wid},
            )
        ).scalar_one()
    broadcast = (
        await make_broadcast_row(  # GR-23: a broadcast, its recipient and the number's health
            engine,
            workspace_id=wid,
            account_id=account_id,
            segment_id=segment.json()["id"],
            contact_id=thread.contact_id,
            message_id=thread.message_ids[0],
        )
    )
    async with engine.begin() as conn:  # GR-31: a product with a variant, and a Shopify store
        product = (
            await conn.execute(
                text(
                    "INSERT INTO products (workspace_id, name, currency, price_minor, source,"
                    " search_text) VALUES (:w, 'B kurta', 'INR', 79900, 'manual', 'b kurta')"
                    " RETURNING id"
                ),
                {"w": wid},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO product_variants (workspace_id, product_id, title, price_minor)"
                " VALUES (:w, :p, 'M', 79900)"
            ),
            {"w": wid, "p": product},
        )
        await conn.execute(
            text(
                "INSERT INTO shopify_connections (workspace_id, shop_domain, token_enc,"
                " connected_at) VALUES (:w, 'b-store.myshopify.com', :t, now())"
            ),
            {"w": wid, "t": b"not-a-real-token"},
        )
    async with engine.begin() as conn:  # GR-32: an order for B's contact, a line, payment settings
        order = (
            await conn.execute(
                text(
                    "INSERT INTO orders (workspace_id, number, contact_id, conversation_id, status,"
                    " currency, total_minor) VALUES (:w, 1, :c, :v, 'draft', 'INR', 79900)"
                    " RETURNING id"
                ),
                {"w": wid, "c": thread.contact_id, "v": thread.conversation_id},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO order_items (workspace_id, order_id, product_id, name, quantity,"
                " unit_price_minor, line_total_minor)"
                " VALUES (:w, :o, :p, 'B kurta', 1, 79900, 79900)"
            ),
            {"w": wid, "o": order, "p": product},
        )
        paid = (
            await conn.execute(
                text(
                    "INSERT INTO order_payments (workspace_id, order_id, amount_minor, method,"
                    " paid_at) VALUES (:w, :o, 79900, 'upi', now()) RETURNING id"
                ),
                {"w": wid, "o": order},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO order_refunds (workspace_id, order_id, payment_id, amount_minor,"
                " reason, method, status) VALUES (:w, :o, :p, 100, 'Returned', 'manual',"
                " 'processed')"
            ),
            {"w": wid, "o": order, "p": paid},
        )
        await conn.execute(
            text(
                "INSERT INTO payment_connections (workspace_id, webhook_token, upi_vpa, upi_name)"
                " VALUES (:w, 'b-webhook-token', 'b@okbank', 'B')"
            ),
            {"w": wid},
        )
    async with engine.begin() as conn:  # GR-33: B's catalogue connection and one item sent
        await conn.execute(
            text(
                "INSERT INTO catalogue_connections (workspace_id, social_account_id, catalog_id,"
                " brand) VALUES (:w, :a, 'b-catalog', 'B')"
            ),
            {"w": wid, "a": account_id},
        )
        await conn.execute(
            text(
                "INSERT INTO catalogue_items (workspace_id, retailer_id, product_id, state)"
                " VALUES (:w, :r, :p, 'synced')"
            ),
            {"w": wid, "r": str(product), "p": product},
        )
    sequence, enrolment = await make_sequence_rows(  # GR-24
        engine,
        workspace_id=wid,
        account_id=account_id,
        contact_id=thread.contact_id,
        message_id=thread.message_ids[0],
    )
    return Seed(
        workspace_id=wid,
        account_id=account_id,
        conversation_id=str(thread.conversation_id),
        message_id=str(thread.message_ids[0]),
        scheduled_message_id=str(scheduled),
        asset_id=str(asset),
        automation_id=str(automation),
        analysis_id=str(analysis),
        suggestion_id=str(suggestion),
        source_id=str(source),
        gap_id=str(gap),
        decision_id=str(decision),
        post_id=str(post),
        comment_id=str(comment),
        scheduled_post_id=str(scheduled_post.id),
        hashtag_group_id=str(hashtag_group),
        run_id=str(run.id),
        approval_id=str(approval),
        thread_id=str(run.thread_id),
        contact_id=str(thread.contact_id),
        tag_id=tag.json()["id"],
        field_id=field.json()["id"],
        endpoint_id=hook.json()["id"],
        delivery_id=sent.json()["id"],
        link_id=link.json()["id"],
        segment_id=segment.json()["id"],
        reply_id=reply.json()["id"],
        page_id=str(site_page),
        user_id=b["id"],
        invitation_id=str(invitation),
        api_key_id=str(api_key),
        mcp_upload_id=str(mcp_upload),
        hook_id=str(rest_hook),
        broadcast_id=broadcast,
        product_id=str(product),
        order_id=str(order),
        sequence_id=sequence,
        enrolment_id=enrolment,
        connection_id=str(connection),
    )


async def test_every_route_with_a_path_id_hides_other_workspaces(
    app: FastAPI,
    client: httpx.AsyncClient,
    clerk: Clerk,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "broadcasts_enabled", True)  # GR-23
    member_a, a = await sign_in(client, clerk, email="a@example.com", first_name="Anna")
    seed = await seed_workspace_b(client, clerk, engine)
    own = replace(seed, workspace_id=a["workspaces"][0]["id"])

    calls, uncovered = plan_calls(app.openapi(), seed)
    assert not uncovered, "Routes without isolation seed data:\n" + "\n".join(uncovered)
    assert calls, "no routes with path ids found; is the router mounted?"
    nested, _ = plan_calls(app.openapi(), own, nested_only=True)
    assert nested, "no nested routes found"

    for call in calls + nested:
        before = await snapshot(engine, seed.workspace_id)
        # A fresh session token per request: the walk takes about a minute, as long as a token
        # lives (the fake Clerk's 60 s, like Clerk's own).
        headers = clerk.headers(member_a)
        # One test makes hundreds of requests from 127.0.0.1: empty the per-IP rate-limit windows
        # (TR-API-07) before each, or a fast runner meets a 429 instead of the 404 under test.
        stale = [key async for key in app.state.redis.scan_iter("rl:*")]
        if stale:
            await app.state.redis.delete(*stale)
        response = await client.request(
            call.method, call.url, json=call.body, headers={**headers, **call.headers}
        )
        assert response.status_code == 404, f"{call.method} {call.url}: {response.text}"
        assert response.json()["code"] == "not_found"
        assert await snapshot(engine, seed.workspace_id) == before, f"{call.method} {call.url}"


async def test_stubbed_routes_already_have_seed_data(app: FastAPI) -> None:
    """Routes marked x-pending are skipped above until their task builds them; their seeds and
    example bodies are ready, so removing the marker needs nothing more here."""
    openapi = copy.deepcopy(app.openapi())
    for operations in openapi["paths"].values():
        for operation in operations.values():
            if isinstance(operation, dict):
                operation.pop("x-pending", None)
    _, uncovered = plan_calls(openapi, Seed(workspace_id="b"))
    assert not uncovered, "Stubbed routes without isolation seed data:\n" + "\n".join(uncovered)


def test_a_new_route_without_seed_data_fails_the_suite() -> None:
    openapi = {
        "paths": {
            "/v1/w/{wid}": {"get": {}},
            "/v1/w/{wid}/widgets/{widget_id}": {"get": {}},
            "/v1/w/{wid}/things": {"post": {"requestBody": {}}},
        }
    }
    calls, uncovered = plan_calls(openapi, Seed(workspace_id="b"))
    assert [c.url for c in calls] == ["/v1/w/b"]
    assert plan_calls(openapi, Seed(workspace_id="b"), nested_only=True)[0] == []
    assert uncovered == [
        "GET /v1/w/{wid}/widgets/{widget_id} (params ['widget_id'])",
        "POST /v1/w/{wid}/things (no example body)",
    ]


@pytest.mark.parametrize("path", ["/v1/me", "/v1/workspaces"])
async def test_user_level_routes_only_list_the_callers_workspaces(
    client: httpx.AsyncClient, clerk: Clerk, path: str
) -> None:
    member_a, a = await sign_in(client, clerk, email="a@example.com")
    await sign_in(client, clerk, email="b@example.com")
    body = (await client.get(path, headers=clerk.headers(member_a))).json()
    listed = body["workspaces"] if path == "/v1/me" else body["items"]
    assert [w["id"] for w in listed] == [a["workspaces"][0]["id"]]


def _pending(app: FastAPI, method: str, path: str) -> str | None:
    task: str | None = app.openapi()["paths"][path][method].get("x-pending")
    return task


async def test_a_user_cannot_remove_another_users_push_device(
    app: FastAPI, client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine
) -> None:
    """Push subscriptions are user-scoped (§5.3): /v1/me/push-subscriptions only ever touches
    the caller's rows. Removing B's endpoint as A answers 204 and B keeps the device. Runs once
    T8.6 removes the route's x-pending marker."""
    if task := _pending(app, "delete", "/v1/me/push-subscriptions"):
        pytest.skip(f"{task} builds DELETE /v1/me/push-subscriptions")
    member_a, _ = await sign_in(client, clerk, email="a@example.com")
    _, b = await sign_in(client, clerk, email="b@example.com")
    endpoint = push_endpoint()
    device = await make_push_subscription(engine, user_id=b["id"], endpoint=endpoint)

    response = await client.delete(
        "/v1/me/push-subscriptions",
        params={"endpoint": endpoint},
        headers=clerk.headers(member_a),
    )
    assert response.status_code == 204, response.text
    async with engine.connect() as conn:
        owner = (
            await conn.execute(
                text("SELECT user_id FROM push_subscriptions WHERE id = :d"), {"d": device}
            )
        ).scalar_one()
    assert str(owner) == b["id"]


# ---------------------------------------------------------------- the public API (GR-25, GR-26)

# The public routes authenticate with an API key, so the walk above (a member's session, the
# app's OpenAPI document) never sees them. A key of workspace A calls each with B's ids: 404, and
# B is unchanged. Bodies are valid, so a call fails on tenancy and not on validation.
PUBLIC_EXAMPLE_BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/public/v1/contacts"): {"account_id": "{account_id}", "phone": "+919876543210"},
    ("PATCH", "/public/v1/contacts/{contact_id}"): {"email": "taken@example.com"},
    ("POST", "/public/v1/contacts/{contact_id}/tags"): {"add": ["{tag_id}"]},
    ("POST", "/public/v1/conversations/{conversation_id}/messages"): {"text": "Sent into B"},
    ("POST", "/public/v1/hooks"): {
        "trigger": "new_contact",
        "target_url": "https://hooks.example.com/a",
    },
}
PUBLIC_PARAMS = {
    "contact_id": "contact_id",
    "conversation_id": "conversation_id",
    "hook_id": "hook_id",
    "account_id": "account_id",
    "tag_id": "tag_id",
}
# Routes with no id of B's to name: they list A's own data, and must show none of B's.
PUBLIC_LISTS = {
    "/public/v1/contacts",
    "/public/v1/conversations",
    "/public/v1/tags",
    "/public/v1/accounts",
    "/public/v1/automation-runs",
    "/public/v1/contact-fields",
    "/public/v1/hooks",
    "/public/v1/me",  # the key's own workspace: it names no id at all
    "/public/v1/openapi.json",
}


async def test_public_routes_hide_other_workspaces(
    app: FastAPI, client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine
) -> None:
    from socialhood.api.public_openapi import public_openapi
    from tests.support.automation_api import set_plan

    member_a, a = await sign_in(client, clerk, email="a@example.com", first_name="Anna")
    seed = await seed_workspace_b(client, clerk, engine)
    wid_a = a["workspaces"][0]["id"]
    await set_plan(engine, wid_a, "max")
    made = await client.post(
        f"/v1/w/{wid_a}/api-keys",
        json={
            "name": "All",
            "scopes": [
                "contacts:read",
                "contacts:write",
                "tags:read",
                "tags:write",
                "conversations:read",
                "messages:send",
                "automations:read",
                "webhooks:subscribe",
            ],
        },
        headers=clerk.headers(member_a),
    )
    assert made.status_code == 201, made.text
    headers = {"Authorization": f"Bearer {made.json()['key']}"}

    document = public_openapi(app)
    walked = 0
    for path, operations in document["paths"].items():
        params = re.findall(r"{(\w+)}", path)
        for method, operation in operations.items():
            key = (method.upper(), path)
            if not params and path in PUBLIC_LISTS and "requestBody" not in operation:
                continue  # a list of A's own data, checked below
            if key == ("POST", "/public/v1/hooks"):
                continue  # names nothing of B's: it makes A's own hook (tests/integration)
            assert all(p in PUBLIC_PARAMS for p in params), f"{key}: no seed for {params}"
            assert not ("requestBody" in operation and key not in PUBLIC_EXAMPLE_BODIES), key
            body, _ = _fill(PUBLIC_EXAMPLE_BODIES.get(key), seed)
            url = path.format(**{p: getattr(seed, PUBLIC_PARAMS[p]) for p in params})
            before = await snapshot(engine, seed.workspace_id)
            response = await client.request(method, url, json=body, headers=headers)
            assert response.status_code == 404, f"{method.upper()} {url}: {response.text}"
            assert response.json()["code"] == "not_found"
            assert await snapshot(engine, seed.workspace_id) == before, f"{method.upper()} {url}"
            walked += 1
    assert walked >= 7, "the public walk found too few routes"

    for path in sorted(PUBLIC_LISTS - {"/public/v1/openapi.json"}):
        listed = await client.get(path, headers=headers)
        assert listed.status_code == 200, f"{path}: {listed.text}"
        for value in (seed.contact_id, seed.conversation_id, seed.tag_id, seed.hook_id):
            assert value not in listed.text, f"{path} shows B's {value}"

"""Application settings (§2.16).

Every variable comes from the environment. DATABASE_URL, DATABASE_URL_DIRECT and REDIS_URL are
always required (no hard-coded fallbacks). In production, every variable without a default is
required too, and startup fails with the full list of what is missing. SEC-14: production
refuses development features.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class AppEnv(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


CommaList = Annotated[list[str], NoDecode]

# Settings without a default that production must provide (§2.16). Checked together so the
# error lists everything at once.
REQUIRED_IN_PRODUCTION: tuple[str, ...] = (
    "api_base_url",
    "web_base_url",
    "cors_allowed_origins",
    "metrics_token",
    "clerk_secret_key",
    "clerk_jwt_key",
    "clerk_issuer",
    "clerk_authorized_parties",
    "clerk_webhook_secret",
    "token_encryption_keys",
    "ig_app_id",
    "ig_app_secret",
    "ig_redirect_uri",
    "ig_webhook_verify_token",
    "meta_app_id",
    "meta_app_secret",
    "whatsapp_config_id",
    "whatsapp_webhook_verify_token",
    "cloudinary_cloud_name",
    "cloudinary_api_key",
    "cloudinary_api_secret",
    "resend_api_key",
    "vapid_public_key",
    "vapid_private_key",
    "client_ip_header",
)


# C-149: billing is optional, like Google Sheets and Shopify. With none of these set, paid plans
# are off ("not available yet") and every workspace stays on Free; production refuses some but
# not all of them, so a half-configured billing can't run. SENTRY_DSN is optional too: without
# it Sentry isn't started (observability/sentry.py).
BILLING_SETTINGS: tuple[str, ...] = (
    "dodo_api_key",
    "dodo_webhook_secret",
    "dodo_product_pro_monthly",
)


class ConfigurationError(RuntimeError):
    """Raised at startup when settings are missing or unsafe."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    app_env: AppEnv = AppEnv.LOCAL
    api_base_url: str | None = None
    # The web app's origin: every link into the app (emails, OAuth and checkout returns,
    # invitations). C-146: in production the signed-in app is https://dashboard.amplychat.com.
    web_base_url: str | None = None
    # C-146: the public website's origin, for links to its public pages (the digest's unsubscribe
    # page, the data deletion status page, the chat widget's "Amplychat" link). Unset: the same
    # as WEB_BASE_URL (one origin serves both, as in local development).
    site_base_url: str | None = None
    # GR-15: the address tracked links (/l/<code>) are built on, if not the API's own, such as a
    # short domain pointed at the API. Neither set: link buttons are sent as written.
    link_base_url: str | None = None
    cors_allowed_origins: CommaList = Field(default_factory=list)

    database_url: str
    database_url_direct: str
    bulk_concurrency_per_workspace: int = Field(default=4, ge=1, le=64)
    # The largest video a post upload accepts, in MB (C-134). Cloudinary's free plan stops single
    # uploads at 100 MB; above that the browser sends the file in chunks and the plan must allow
    # large files. Instagram takes Reels up to 300 MB.
    post_video_max_mb: int = Field(default=100, ge=10, le=300)
    redis_url: str

    log_level: str = "INFO"
    sentry_dsn: str | None = None
    # Share of requests and jobs traced (0 = errors only); T9.3.
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    # Release tag on errors: SENTRY_RELEASE, else the commit Render deploys (RENDER_GIT_COMMIT).
    sentry_release: str | None = Field(
        default=None, validation_alias=AliasChoices("sentry_release", "render_git_commit")
    )
    metrics_token: SecretStr | None = None
    # PostHog error tracking for server failures (C-225): off without a key. The project key is
    # the same public one the dashboard uses; EU cloud by default.
    posthog_api_key: SecretStr | None = None
    posthog_host: str = "https://eu.i.posthog.com"

    clerk_secret_key: SecretStr | None = None
    clerk_jwt_key: str | None = None
    clerk_issuer: str | None = None
    clerk_authorized_parties: CommaList = Field(default_factory=list)
    clerk_webhook_secret: SecretStr | None = None
    # fake: keep team invitations in memory (auth/invitations.py); refused in production. Tests
    # swap the sender with auth.invitations.use_invitation_sender whatever this says.
    clerk_invitations_provider: Literal["clerk", "fake"] = "clerk"

    token_encryption_keys: CommaList = Field(default_factory=list)

    ig_app_id: str | None = None
    ig_app_secret: SecretStr | None = None
    ig_redirect_uri: str | None = None
    ig_webhook_verify_token: SecretStr | None = None
    ig_graph_version: str = "v25.0"
    meta_graph_version: str = "v25.0"
    ig_request_insights_scope: bool = False
    # C-131: ask Facebook Pages for read_insights, which Page post insights need (a Meta App
    # Review item, O-10). Off: Pages connect without it and show no post insights.
    fb_request_insights_scope: bool = False
    ig_human_agent_enabled: bool = False

    meta_app_id: str | None = None
    meta_app_secret: SecretStr | None = None
    # GR-29 Facebook Pages: Facebook Login's redirect URI (api/v1/oauth/facebook/callback) and the
    # verify token of the Page webhook (/webhooks/facebook, signed with META_APP_SECRET). Neither
    # set: Facebook connections are off. Messenger's 7-day HUMAN_AGENT window follows
    # IG_HUMAN_AGENT_ENABLED: Meta approves Human Agent once for the app.
    fb_redirect_uri: str | None = None
    fb_webhook_verify_token: SecretStr | None = None
    whatsapp_config_id: str | None = None
    whatsapp_webhook_verify_token: SecretStr | None = None

    # Amazon Bedrock through boto3's default credential chain: the EC2 instance role in
    # production, AWS_PROFILE (or the usual AWS_* variables) locally.
    ai_provider: Literal["bedrock", "fake"] = "bedrock"  # fake: run without AWS (TR-AI-01)
    aws_region: str = "ap-south-1"
    aws_profile: str | None = None
    ai_model_analysis: str = "moonshotai.kimi-k2.5"
    ai_model_reply: str = "moonshotai.kimi-k2.5"
    ai_model_embed: str = "amazon.titan-embed-text-v2:0"
    # Ask Amplychat's planner and report (TR-AGT-02); unset: AI_MODEL_REPLY.
    ai_model_agent: str | None = None
    ai_embed_dim: int = 1024
    # GR-38: Ask Amplychat's runs expose typed visuals (cards, ranked posts, sentiment) beside
    # the answer. Off: ``visuals`` is always empty and the prompt doesn't mention them.
    agent_visuals_enabled: bool = False
    # GR-23: WhatsApp broadcasts. Off by default until the legal check of marketing consent in
    # India (O-11) is done: off, the routes answer 404 "not available yet" (except the availability
    # check the web asks), nothing is dispatched and the web shows nothing.
    broadcasts_enabled: bool = False
    ai_daily_spend_limit_usd: float = 100.0
    # Set from a small Titan v2 test (2026-12-15); re-tune both on real data. Retrieval keeps chunks
    # at or above the first; Auto counts an answer as grounded at or above the second.
    ai_retrieval_min_sim: float = 0.05
    auto_min_similarity: float = 0.25
    auto_min_confidence: float = 0.75

    cloudinary_cloud_name: str | None = None
    cloudinary_api_key: str | None = None
    cloudinary_api_secret: SecretStr | None = None
    # Storage alert (jobs/tasks/maintenance.check_storage_usage): emailed to OPS_ALERT_EMAIL when
    # Cloudinary's credits this cycle reach this share, and again at 90%. Unset email: logged only.
    cloudinary_alert_percent: float = 70.0
    ops_alert_email: str | None = None

    dodo_api_key: SecretStr | None = None
    dodo_environment: str = "test"
    dodo_webhook_secret: SecretStr | None = None
    dodo_product_pro_monthly: str | None = None
    dodo_product_max_monthly: str | None = None
    # C-174: optional, and never part of BILLING_SETTINGS: each goes on sale once its id is set.
    dodo_product_pro_six_month: str | None = None
    dodo_product_max_six_month: str | None = None
    dodo_product_agency_monthly: str | None = None
    dodo_product_agency_six_month: str | None = None
    # fake: run without Dodo (billing/dodo_fake.py); refused in production. Tests swap the client
    # with billing.registry.use_dodo whatever this says.
    dodo_provider: Literal["dodo", "fake"] = "dodo"

    resend_api_key: SecretStr | None = None
    email_from: str = "Amplychat <support@amplychat.com>"
    # fake: keep emails in memory (notify/email_fake.py); refused in production.
    email_provider: Literal["resend", "fake"] = "resend"

    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str = "mailto:support@amplychat.com"
    # fake: keep pushes in memory (notify/push_fake.py); refused in production.
    push_provider: Literal["webpush", "fake"] = "webpush"

    # GR-27: Google Sheets sync. The OAuth client of the "drive.file" scope (not required: the
    # card says "not set up" without them). fake: keep sheets in memory, or in Redis where the API
    # and the worker are separate processes (google/fake.py); refused in production.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    google_provider: Literal["google", "fake"] = "google"

    # C-195: YouTube channels (publish only). The same Google OAuth client as Clerk's Google
    # sign-in, with the youtube.force-ssl scope and its own redirect address. Unset: connecting
    # YouTube answers 503 "not configured". fake: a built-in channel (platforms/youtube/fake.py);
    # refused in production. YOUTUBE_WORKSPACES is the feature switch: "" off everywhere, "*" on
    # for all, otherwise a comma list of workspace slugs or ids.
    youtube_client_id: str | None = None
    youtube_client_secret: SecretStr | None = None
    youtube_redirect_uri: str | None = None
    youtube_provider: Literal["google", "fake"] = "google"
    youtube_workspaces: str = ""

    # C-239: Telegram chats through one bot of ours, made in @BotFather with business mode on. After
    # the token is set or changed: python -m socialhood.ops telegram setup. Unset: connecting
    # answers 503. TELEGRAM_WORKSPACES is the feature switch, like YOUTUBE_WORKSPACES.
    telegram_bot_token: SecretStr | None = None
    telegram_workspaces: str = ""

    # GR-31: the Shopify app (owner track O-10: a Partner account and an app listing). All unset by
    # default: connecting Shopify then answers 503 "not configured" and the webhook route refuses.
    # The API key and secret are the app's client credentials (the secret also signs the webhooks
    # and the install redirect). fake: a built-in store for development and the end-to-end stack
    # (shopify/fake.py); refused in production.
    shopify_api_key: str | None = None
    shopify_api_secret: SecretStr | None = None
    shopify_redirect_uri: str | None = None
    shopify_scopes: str = "read_products"
    shopify_api_version: str = "2025-07"
    shopify_provider: Literal["shopify", "fake"] = "shopify"

    # GR-32: Razorpay payment links use each business's own keys (stored per workspace, encrypted),
    # so there are no app-wide credentials. fake: a sandbox that accepts rzp_test_ keys, for
    # development and the end-to-end stack (razorpay/fake.py); refused in production.
    razorpay_provider: Literal["razorpay", "fake"] = "razorpay"

    sandbox_platform_enabled: bool = False
    # GR-04: outbound webhooks may go to private and local addresses (development and e2e, which
    # receive them locally); refused in production (security/ssrf.py).
    webhooks_allow_private: bool = False
    # GR-35: a website crawl may read private and local addresses (development and e2e, which crawl
    # a local fixture site); refused in production (security/ssrf.py).
    crawl_allow_private: bool = False

    # TR-API-07 (security/ratelimit.py). Off only for local load or end-to-end runs; refused in
    # production. CLIENT_IP_HEADER names the header that carries the caller's address; required
    # in production, where the socket peer is the proxy. On Render it is x-forwarded-for, read
    # from the right past the proxies (security/client_ip.py), because its first entry is
    # whatever the client sent. Any other header is taken as it is.
    rate_limits_enabled: bool = True
    client_ip_header: str | None = None

    # C-165: the MCP server at /mcp (docs/architecture/mcp). Off: /mcp isn't served at all (404),
    # the operator's switch over every workspace's own (workspaces.ai_connections_mode).
    mcp_enabled: bool = True
    # Host header values /mcp accepts besides API_BASE_URL's host (DNS-rebinding protection, the
    # MCP spec's MUST); localhost on any port is accepted outside production.
    mcp_allowed_hosts: CommaList = Field(default_factory=list)

    @field_validator(
        "cors_allowed_origins",
        "clerk_authorized_parties",
        "token_encryption_keys",
        "mcp_allowed_hosts",
        mode="before",
    )
    @classmethod
    def _split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _asyncpg_driver(cls, value: str) -> str:
        # Render hands out postgresql://… (infra/render.yaml links it); the engine needs asyncpg.
        for prefix in ("postgresql://", "postgres://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value[len(prefix) :]
        return value

    @field_validator("clerk_jwt_key")
    @classmethod
    def _pem_newlines(cls, value: str | None) -> str | None:
        # Hosts often store a PEM on one line with literal backslash-n sequences.
        return value.replace("\\n", "\n").strip() if value else value

    @field_validator("log_level")
    @classmethod
    def _upper_level(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _production_rules(self) -> Settings:
        if self.app_env is not AppEnv.PRODUCTION:
            return self
        missing = [
            name.upper() for name in REQUIRED_IN_PRODUCTION if _is_empty(getattr(self, name))
        ]
        unsafe = []
        if self.sandbox_platform_enabled:
            unsafe.append("SANDBOX_PLATFORM_ENABLED must be false in production")
        if self.webhooks_allow_private:
            unsafe.append("WEBHOOKS_ALLOW_PRIVATE must be false in production")
        if self.crawl_allow_private:
            unsafe.append("CRAWL_ALLOW_PRIVATE must be false in production")
        if self.log_level == "DEBUG":
            unsafe.append("LOG_LEVEL must not be DEBUG in production")
        if not self.rate_limits_enabled:
            unsafe.append("RATE_LIMITS_ENABLED must be true in production")
        unsafe.extend(self._origin_problems())
        billing_missing = [
            name.upper() for name in BILLING_SETTINGS if _is_empty(getattr(self, name))
        ]
        if billing_missing and len(billing_missing) < len(BILLING_SETTINGS):
            unsafe.append(
                "billing is half configured: set all of "
                + ", ".join(name.upper() for name in BILLING_SETTINGS)
                + " or none (missing: "
                + ", ".join(billing_missing)
                + ")"
            )
        for name in (
            "ai_provider",
            "dodo_provider",
            "email_provider",
            "push_provider",
            "clerk_invitations_provider",
            "google_provider",
            "youtube_provider",
            "shopify_provider",
            "razorpay_provider",
        ):
            if getattr(self, name) == "fake":
                unsafe.append(f"{name.upper()} must not be fake in production")
        problems = []
        if missing:
            problems.append("missing: " + ", ".join(missing))
        problems.extend(unsafe)
        if problems:
            raise ConfigurationError("Invalid production settings: " + "; ".join(problems))
        return self

    def _origin_problems(self) -> list[str]:
        # C-143: the browser-facing addresses are https, and the API trusts exact origins only
        # (no "*", no path), including the web app's own origin.
        problems = []
        for name in ("api_base_url", "web_base_url", "site_base_url"):
            value = getattr(self, name)
            if value and _https_origin(value) is None:
                problems.append(f"{name.upper()} must be an https URL")
        for name in ("cors_allowed_origins", "clerk_authorized_parties"):
            values: list[str] = getattr(self, name)
            bad = [value for value in values if _https_origin(value) != value]
            if bad:
                problems.append(
                    f"{name.upper()} must list exact https origins (no path, no wildcard): "
                    + ", ".join(bad)
                )
            web = _https_origin(self.web_base_url or "")
            if web and values and web not in values:
                problems.append(f"{name.upper()} must include WEB_BASE_URL's origin {web}")
        # C-146: the public site calls the API from the browser too (unsubscribe, the data
        # deletion status, plans), so CORS must allow its origin. It never sends Clerk tokens,
        # so CLERK_AUTHORIZED_PARTIES needs only the app's origin.
        site = _https_origin(self.site_base_url or "")
        if site and self.cors_allowed_origins and site not in self.cors_allowed_origins:
            problems.append(f"CORS_ALLOWED_ORIGINS must include SITE_BASE_URL's origin {site}")
        return problems

    @property
    def site_url(self) -> str | None:
        """The public site's base URL: SITE_BASE_URL, else WEB_BASE_URL (one origin)."""
        return self.site_base_url or self.web_base_url

    @property
    def mcp_resource_url(self) -> str:
        """The MCP server's canonical URL (RFC 9728 ``resource``): API_BASE_URL + /mcp."""
        return f"{(self.api_base_url or 'http://localhost:8000').rstrip('/')}/mcp"

    @property
    def billing_enabled(self) -> bool:
        """Whether paid plans can be sold (C-149): the fake, or every Dodo setting present.
        Off: checkout, the portal, cancel, resume and the Dodo webhook answer 503
        billing_unavailable, and the plan list marks the paid plans unavailable."""
        if self.dodo_provider == "fake":
            return True
        return not any(_is_empty(getattr(self, name)) for name in BILLING_SETTINGS)

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.PRODUCTION

    @property
    def is_local(self) -> bool:
        return self.app_env in (AppEnv.LOCAL, AppEnv.TEST)


def _https_origin(value: str) -> str | None:
    """'https://host[:port]' of an https URL, or None for anything else (http, '*', junk)."""
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or "*" in parts.netloc:
        return None
    if parts.username or parts.password:
        return None
    return f"https://{parts.netloc.lower()}"


def _is_empty(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, SecretStr):
        return value.get_secret_value() == ""
    if isinstance(value, str | list):
        return len(value) == 0
    return False


@lru_cache
def get_settings() -> Settings:
    return Settings()  # required values come from the environment

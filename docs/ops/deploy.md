# Deploy: environments, domains and the first deploy (T9.5)

> **Superseded for hosting (C-145).** Production now runs on one Google Cloud VM with Docker
> Compose: **[deploy-vm.md](deploy-vm.md)** is the runbook (images in Artifact Registry, Caddy, the Production
> workflow over SSH, backups). The Render and Vercel steps below (sections 1-3, 5, and the Render
> parts of 7 and 8) are kept for reference only, as is `infra/render.yaml`. Still current and used
> by the VM runbook: the variable reference (section 4; on the VM they live in
> `/opt/amplychat/api.env` and `web.env`, and the web's `NEXT_PUBLIC_*` are GitHub build
> variables), the website-first notes (section 5a), the vendor URLs (section 6) and the
> production checks in section 7.

This is a step-by-step runbook for the owner. Steps marked **[owner account]** need the business's
own vendor accounts (§6.5: fresh accounts owned by the business, two-factor authentication on, no
v1 keys). Nothing here was deployed on the owner's behalf.

- **API and worker, Postgres, Valkey:** Render, Singapore, from [`infra/render.yaml`](../../infra/render.yaml).
- **Web:** Vercel, from `apps/web` ([`apps/web/vercel.json`](../../apps/web/vercel.json)).
- **Errors:** Sentry. **Metrics and alerts:** Grafana Cloud or Prometheus ([alerts.md](alerts.md)).
- **Branches, merges, approvals and the GitHub settings:** [branching.md](branching.md).

## 1. Environments

| | Staging | Production |
|---|---|---|
| Git branch | `develop` (every merge) | `main` (a release: `develop` → `main` pull request, or a hotfix) |
| Deploys when | every check on the commit passes (`autoDeployTrigger: checksPass`) | CI passes on `main` **and** the owner approves (`.github/workflows/production.yml` calls the deploy hooks; `autoDeployTrigger: "off"`) |
| Render services | `socialhood-api-staging`, `socialhood-worker-staging` | `socialhood-api`, `socialhood-worker` |
| Render data | `socialhood-db-staging` (Postgres 18), `socialhood-kv-staging` | `socialhood-db`, `socialhood-kv` |
| Vercel | Custom environment `staging` (branch `develop`) | Production (branch `main`) |
| Vercel previews | every pull request, against the staging API | |
| Web domain | `staging.amplychat.com` (site and app on one origin) | `amplychat.com` (the site; `www.amplychat.com` redirects to it) and `dashboard.amplychat.com` (the signed-in app, C-146) |
| API domain | `api.staging.amplychat.com` | `api.amplychat.com` |
| `APP_ENV` | `staging` | `production` (settings refuse fakes, the sandbox and DEBUG) |
| Sandbox platform | on (drills and end-to-end runs) | off (SEC-14) |
| Clerk | development instance, or a second production instance | production instance |
| Dodo | test mode (`DODO_ENVIRONMENT=test`) | live mode (`live`) |
| Meta app | the same app in development mode, or a test app | the live app |
| Sentry `environment` | `staging` | `production` |

Staging deploys by itself once every GitHub check on the `develop` commit passes. Production
never deploys by itself: after CI passes on `main`, the Production workflow waits in the GitHub
environment `production` for the owner's approval, then calls the Render deploy hooks of
`socialhood-api` and `socialhood-worker` with that commit ([branching.md](branching.md)).

Domains (C-142, C-146): the public site is the apex, `https://amplychat.com`, the canonical origin
for search engines and Meta. The signed-in app (`/app`, `/w/…`, sign-in, sign-up) is
`https://dashboard.amplychat.com`, served by the same web deployment: with `NEXT_PUBLIC_APP_URL`
set, its proxy sends each page to the host that serves it (308). `www.amplychat.com` permanently
redirects to the apex. Staging keeps one origin (`NEXT_PUBLIC_APP_URL` unset). The API is
`api.amplychat.com`. If the domain changes, change it in `infra/render.yaml` (config groups),
`DEFAULT_SITE_URL` in `apps/web/src/lib/marketing/site.ts`, Vercel, and every vendor URL in section 6.

## 2. Accounts and plans [owner account]

1. **Render:** a workspace on the Pro plan or higher (autoscaling, and 7 days of point-in-time
   recovery instead of Hobby's 3; see [backup.md](backup.md)). Connect the GitHub repository.
2. **Vercel:** Pro (Hobby forbids commercial use, §6.4). Import the repository.
3. **Sentry:** Team plan. Create two projects: `socialhood-api` (Python; the API and the worker
   share it, split by the `component` tag) and `socialhood-web` (Next.js). Copy both DSNs. Create
   an auth token with `project:releases` and `org:read` for source maps.
4. **Grafana Cloud** (free tier is enough at launch) or your own Prometheus: [alerts.md](alerts.md).
5. **Domain and DNS:** the company domain, with DNS you can edit.

## 3. Render: create both stacks [owner account]

1. In `infra/render.yaml`, check the domains in the two `*-config` groups (section 1). Commit.
2. Render → **New → Blueprint** → choose the repository → **Branch** `main` → **Blueprint file
   path** `infra/render.yaml` → Apply. Render creates the project `socialhood` with the `production` and
   `staging` environments, both databases, both Key Value instances, the two config groups and the
   four services. The first deploys fail at startup until step 4 is done; that is expected
   (production settings list every missing variable).

   Then the Blueprint's **Settings → Auto Sync: No**. A Blueprint sync redeploys every service
   whose settings it changes, from the newest commit on that service's branch, so an automatic
   sync on `main` would deploy production without the approval. After a release that changes
   `infra/render.yaml` has been approved and deployed, open the Blueprint and click **Manual
   Sync** (staging gets the change at the same time).
3. Plans in the file (check current prices on render.com/pricing before applying):

   | Resource | Production | Staging |
   |---|---|---|
   | API | `1c-2g`, autoscale 1 to 3 at 70% CPU or 80% memory | `0.5c-512mb`, 1 instance |
   | Worker | `1c-2g`, 1 instance (both lanes) | `0.5c-512mb` |
   | Postgres 18 | `1c-4g`, 50 GB | `0.5c-1g`, 10 GB |
   | Key Value | `256mb`, `noeviction` | `256mb` |

   Scaling: add API instances freely (metrics, SSE and rate limits are shared through Valkey). Add
   worker instances when `socialhood_queue_oldest_ready_seconds{lane="interactive"}` stays above
   a few seconds; periodic jobs still run once (TR-JOB-02). Raise
   `WORKER_INTERACTIVE_CONCURRENCY` / `WORKER_BULK_CONCURRENCY` in the config group before adding
   instances.
4. **Secrets group, per environment.** Render cannot keep secrets in a Blueprint-managed group, so
   create them by hand: **Env Groups → New** `socialhood-production-secrets` (and
   `socialhood-staging-secrets`), fill in every variable marked "secrets group" in section 4, then
   open each of the two services of that environment → **Environment → Link environment group**.
   After the next Blueprint sync, check both groups are still linked.
5. Generate the random values locally:

   ```sh
   # METRICS_TOKEN, IG_WEBHOOK_VERIFY_TOKEN, WHATSAPP_WEBHOOK_VERIFY_TOKEN (one each)
   openssl rand -hex 32
   # TOKEN_ENCRYPTION_KEYS (a Fernet key; keep old keys after it, comma-separated, when rotating)
   cd apps/api && uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   # VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY
   npx web-push generate-vapid-keys
   ```

   Staging and production get different values for every secret.
6. **Custom domains:** `socialhood-api` → Settings → Custom Domains → `api.amplychat.com`; add the
   CNAME Render shows to your DNS. Render issues the TLS certificate. Same for
   `api.staging.amplychat.com` on the staging API.
7. **Deploy hooks.** `socialhood-api` → **Settings → Deploy Hook**: copy the URL into the GitHub
   environment secret `RENDER_DEPLOY_HOOK_API`; the same for `socialhood-worker` →
   `RENDER_DEPLOY_HOOK_WORKER` ([branching.md](branching.md), section 6). Treat both URLs as
   secrets. The staging services need none.
8. **Deploy** each service again (Manual Deploy → Deploy latest commit). The API's pre-deploy
   command runs `alembic upgrade head`, which also creates the `vector`, `pg_trgm` and `pgcrypto`
   extensions and the job queue's tables. Then check:

   ```sh
   curl https://api.amplychat.com/healthz                       # {"status":"ok"}
   curl -H "Authorization: Bearer $METRICS_TOKEN" https://api.amplychat.com/readyz
   curl -o /dev/null -w "%{http_code}\n" https://api.amplychat.com/metrics   # 401 (launch checklist)
   ```

   The worker's log shows both lanes starting and a `ping` job every minute.

Migrations run only in the API's pre-deploy. Both services deploy from the same commit, so a new
worker can start a minute before the API's migration finishes: keep every migration expand-only
(TR-OPS-02; add nullable columns, drop in a later release) and it never matters. If a pre-deploy
fails, Render keeps the previous API version running; the worker may already be on the new code,
which expand-only migrations also make safe.

## 4. Environment variables

Every setting in `apps/api/src/socialhood/settings.py` and every web variable. "Link" means
`infra/render.yaml` wires it from the database or Key Value; "config" means the Blueprint's
`socialhood-<env>-config` group; "secrets" means the hand-made `socialhood-<env>-secrets` group.
API and worker read the same variables.

### API and worker (Render)

| Variable | Where | Secret | Production value / notes |
|---|---|---|---|
| `APP_ENV` | config | no | `production` / `staging` |
| `PYTHON_VERSION` | config | no | `3.13.14` |
| `API_BASE_URL` · `WEB_BASE_URL` | config | no | `https://api.amplychat.com` · `https://dashboard.amplychat.com` (the app: email links, invitations, the OAuth return and the checkout return) |
| `SITE_BASE_URL` | config | no | `https://amplychat.com` (C-146: the public pages the API links to: unsubscribe, the data deletion status, the widget's brand link). Unset = `WEB_BASE_URL` (staging, one origin) |
| `CORS_ALLOWED_ORIGINS` | config | no | both web origins, exact: `https://dashboard.amplychat.com,https://amplychat.com` (the site's pages call the API from the browser too) |
| `DATABASE_URL` | link | yes | Render's `postgresql://…`; the API adds the asyncpg driver itself |
| `DATABASE_URL_DIRECT` | link | yes | same database, direct (the queue's LISTEN/NOTIFY, migrations) |
| `REDIS_URL` | link | yes | Key Value, private network |
| `BULK_CONCURRENCY_PER_WORKSPACE` | config | no | `4` |
| `LOG_LEVEL` | config | no | `INFO` (DEBUG refused in production) |
| `SENTRY_DSN` | secrets | no* | `socialhood-api` project DSN; unset = no Sentry |
| `SENTRY_TRACES_SAMPLE_RATE` | config | no | `0.1` (staging `0.5`) |
| `SENTRY_RELEASE` | automatic | no | defaults to Render's `RENDER_GIT_COMMIT` |
| `METRICS_TOKEN` | secrets | yes | random; guards `/metrics` and `/readyz` |
| `CLERK_SECRET_KEY` | secrets | yes | Clerk → API keys |
| `CLERK_JWT_KEY` | secrets | no* | Clerk → API keys → PEM public key (one line, `\n` allowed) |
| `CLERK_ISSUER` | secrets | no* | Clerk Frontend API URL, e.g. `https://clerk.amplychat.com` |
| `CLERK_AUTHORIZED_PARTIES` | config | no | the app's origin (`https://dashboard.amplychat.com`); the site sends no Clerk tokens to the API |
| `CLERK_WEBHOOK_SECRET` | secrets | yes | Clerk → Webhooks → signing secret (`whsec_…`) |
| `TOKEN_ENCRYPTION_KEYS` | secrets | yes | Fernet keys, newest first |
| `IG_APP_ID` · `IG_APP_SECRET` | secrets | secret: yes | Meta app → Instagram → API setup with Instagram login |
| `IG_REDIRECT_URI` | config | no | `https://api.amplychat.com/v1/oauth/instagram/callback` |
| `IG_WEBHOOK_VERIFY_TOKEN` | secrets | yes | random; also typed into Meta's webhook form |
| `IG_GRAPH_VERSION` · `META_GRAPH_VERSION` | config | no | `v25.0` |
| `IG_REQUEST_INSIGHTS_SCOPE` · `FB_REQUEST_INSIGHTS_SCOPE` · `IG_HUMAN_AGENT_ENABLED` | config | no | `false` until Meta approves (`FB_REQUEST_INSIGHTS_SCOPE` asks Facebook Pages for `read_insights`, C-131) |
| `POST_VIDEO_MAX_MB` | config | no | `100`; the largest video a post upload accepts (10 to 300). Above 100 the browser uploads in 20 MB chunks, which needs a Cloudinary plan that allows large files (C-134) |
| `META_APP_ID` · `META_APP_SECRET` | secrets | secret: yes | Meta app → Settings → Basic |
| `WHATSAPP_CONFIG_ID` | secrets | no* | Embedded Signup configuration id |
| `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | secrets | yes | random; also typed into Meta |
| `AI_PROVIDER` | default | no | `bedrock`; never `fake` outside local. No key in env: the EC2 role `amplychat-ec2` needs `bedrock:InvokeModel` on the models used (metadata hop limit 2 so containers reach it). Locally set `AWS_PROFILE`; `AWS_REGION` defaults to `ap-south-1` |
| `AI_MODEL_ANALYSIS` · `AI_MODEL_REPLY` · `AI_MODEL_EMBED` · `AI_MODEL_AGENT` · `AI_EMBED_DIM` | default | no | defaults in settings.py (`moonshotai.kimi-k2.5`; agent = reply model; `amazon.titan-embed-text-v2:0`, 1024); set in config only to override, then restart the API and worker |
| `AI_DAILY_SPEND_LIMIT_USD` | config | no | `100` (staging `10`) |
| `AI_RETRIEVAL_MIN_SIM` · `AUTO_MIN_SIMILARITY` · `AUTO_MIN_CONFIDENCE` | default | no | `0.05` · `0.25` · `0.75`; the first two come from a small test, re-tune on real data |
| `CLOUDINARY_CLOUD_NAME` · `CLOUDINARY_API_KEY` | secrets | no* | Cloudinary console |
| `CLOUDINARY_API_SECRET` | secrets | yes | Cloudinary console |
| `DODO_API_KEY` · `DODO_WEBHOOK_SECRET` | secrets | no | Dodo dashboard (live keys in production); with `DODO_PRODUCT_PRO_MONTHLY`, all three or none (C-149: none = billing off, everyone on Free) |
| `DODO_ENVIRONMENT` | config | no | `live` / `test` |
| `DODO_PRODUCT_PRO_MONTHLY` · `DODO_PRODUCT_MAX_MONTHLY` | secrets | no* | product ids (pro is Creator, max is Business; Business is sold once its id is set) |
| `DODO_PRODUCT_PRO_SIX_MONTH` · `DODO_PRODUCT_MAX_SIX_MONTH` · `DODO_PRODUCT_AGENCY_MONTHLY` · `DODO_PRODUCT_AGENCY_SIX_MONTH` | secrets | no | product ids (C-174); optional, each on sale once set; Agency needs its monthly id |
| `DODO_PROVIDER` · `EMAIL_PROVIDER` · `PUSH_PROVIDER` | default | no | real providers; `fake` refused in production |
| `RESEND_API_KEY` | secrets | yes | Resend → API keys (sending access, one domain) |
| `EMAIL_FROM` | config | no | `Amplychat <support@amplychat.com>` |
| `VAPID_PUBLIC_KEY` | secrets | no | from `web-push generate-vapid-keys` |
| `VAPID_PRIVATE_KEY` | secrets | yes | same pair |
| `VAPID_SUBJECT` | config | no | `mailto:support@amplychat.com` |
| `SANDBOX_PLATFORM_ENABLED` | config | no | `false` (production refuses `true`) |
| `CLIENT_IP_HEADER` | config | no | `x-forwarded-for` (required in production; see "Client IP" below) |
| `RATE_LIMITS_ENABLED` | default | no | `true` (production refuses `false`) |
| `WORKER_INTERACTIVE_CONCURRENCY` · `WORKER_BULK_CONCURRENCY` | config | no | `20` · `8` (worker only) |

\* Not secret, but specific to one vendor account and environment, so it lives with the secrets.

**Client IP (per-IP rate limits).** Render documents only `X-Forwarded-For` for the caller's
address (render.com/articles/how-render-handles-ddos-attacks); `True-Client-IP` and
`CF-Connecting-IP` are Cloudflare headers Render does not promise to pass. A client can send its
own `X-Forwarded-For`, which stays on the left, so its first entry is never used. With
`CLIENT_IP_HEADER=x-forwarded-for` the API reads the list from the right and takes the first
entry that is not a proxy: Cloudflare's published ranges and the private ranges Render's load
balancers use (`apps/api/src/socialhood/security/client_ip.py`; update `CLOUDFLARE_RANGES` there
if https://www.cloudflare.com/ips/ changes). The start command's `--proxy-headers
--forwarded-allow-ips="*"` only gives the app the https scheme; the address uvicorn derives from
the header's first entry is not used for anything. `--no-server-header` drops `server: uvicorn`
(SEC-11).

### Web (Vercel → Settings → Environment Variables, per environment)

| Variable | Secret | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | no | `https://api.amplychat.com` (staging: `https://api.staging.amplychat.com`). May stay unset for a website-only deploy (section 5a) |
| `NEXT_PUBLIC_SITE_URL` | no | the canonical origin for canonical links, Open Graph, structured data, `sitemap.xml`, `robots.txt` and `llms.txt`. Production: leave unset (defaults to `https://amplychat.com`) or set exactly that; staging: `https://staging.amplychat.com` |
| `NEXT_PUBLIC_APP_URL` | no | C-146: the signed-in app's origin. Production `https://dashboard.amplychat.com`; staging and local: unset (one origin, nothing redirects) |
| `NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION` | no | Production only. Google Search Console → Add property → URL prefix `https://amplychat.com/` → HTML tag; paste only the `content` value. Unset = no tag |
| `NEXT_PUBLIC_BING_SITE_VERIFICATION` | no | Production only. Bing Webmaster Tools → Add site → HTML Meta Tag (`msvalidate.01`); the `content` value. Unset = no tag (or import the site from Search Console instead) |
| `NEXT_PUBLIC_FACEBOOK_DOMAIN_VERIFICATION` | no | Production only. Meta Business Manager → Business settings → Brand safety → Domains → add `amplychat.com` → Meta-tag method; the `content` value (`<meta name="facebook-domain-verification">`). Unset = no tag |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` | no | Clerk → API keys |
| `CLERK_SECRET_KEY` | yes (Sensitive) | same instance as the API's |
| `NEXT_PUBLIC_CLERK_SIGN_IN_URL` · `NEXT_PUBLIC_CLERK_SIGN_UP_URL` | no | `/sign-in` · `/sign-up` |
| `NEXT_PUBLIC_META_APP_ID` · `NEXT_PUBLIC_WHATSAPP_CONFIG_ID` | no | same values as the API's `META_APP_ID`, `WHATSAPP_CONFIG_ID` |
| `NEXT_PUBLIC_SENTRY_DSN` | no | `socialhood-web` project DSN; unset = no Sentry |
| `NEXT_PUBLIC_SENTRY_ENVIRONMENT` | no | `production` / `staging` |
| `NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE` | no | `0.1` |
| `SENTRY_AUTH_TOKEN` | yes (Sensitive, build only) | uploads source maps; unset = no upload |
| `SENTRY_ORG` · `SENTRY_PROJECT` | no (build only) | your org slug, `socialhood-web` |
| `NEXT_PUBLIC_ENABLE_SW` | no | leave unset (the service worker is on in production builds) |

The VAPID public key reaches the browser from the API (`GET /v1/push/config`, C-049), so the web
app has no VAPID variable.

## 5. Vercel [owner account]

1. **Add New → Project** → the repository → **Root Directory** `apps/web`. Framework, install
   and build commands come from `apps/web/vercel.json` (`pnpm install --frozen-lockfile`,
   `pnpm build`); keep "Include files outside the root directory" on (the workspace packages).
   Node.js 24.
2. Functions region: `sin1` (Singapore, next to the API; set in `vercel.json`).
3. **Settings → Environments → Production → Branch Tracking:** `main`. **Settings →
   Environments → Create environment** `staging`, **Branch Tracking** `develop` (custom
   environments need Pro). Every other branch, and so every pull request, gets a Preview
   deployment and a link on the pull request.
4. Environment variables from section 4, separately for Production, staging and **Preview**.
   Preview uses the staging values: `NEXT_PUBLIC_API_BASE_URL=https://api.staging.amplychat.com`
   and the staging Clerk keys.

   Previews are served from `*.vercel.app` addresses, and the staging API only accepts
   `https://staging.amplychat.com` (`CORS_ALLOWED_ORIGINS` and `CLERK_AUTHORIZED_PARTIES` are
   exact origins). Until the staging API also accepts preview origins (a code change: a pattern
   for both settings), a preview shows the pages but its API calls and sign-in are refused; test
   API-backed changes on staging after the merge to `develop`.
5. Optional, **Settings → Deployment Checks → Add Checks → GitHub**: `api`, `web`, `contract`,
   `secrets`. A production deployment then goes live on `amplychat.com` only after CI has
   passed on its `main` commit. The web does not wait for the production approval, so the API must
   stay compatible with the web that is live (add endpoints before the web uses them), and approve
   release deploys promptly.
6. **Domains** (Settings → Domains):
   - `amplychat.com` → Production, the **primary** domain. Add the A record Vercel shows for an
     apex (or move the domain's nameservers to Vercel).
   - `www.amplychat.com` → **Redirect to** `amplychat.com`, permanent (308). CNAME
     `cname.vercel-dns.com`.
   - `staging.amplychat.com` → the `staging` environment (CNAME `cname.vercel-dns.com`).
   - If the old `app.amplychat.com` was ever connected, redirect it to `amplychat.com` too.
   The signed-in app is the same deployment under `/app`; there is no separate app domain.
7. Deploy, then open the site and sign in.
8. Security headers and the CSP are in `next.config.ts` (SEC-11). The CSP's `connect-src` must
   allow the Sentry ingest host from your DSN (for example `https://*.ingest.us.sentry.io`), or
   browser errors never arrive.

## 5a. Website first, without the API [owner account]

Meta's business verification compares the legal name, the website and the contact email, so the
public site can go live before the API (C-142). For that first deploy:

- **Set:** `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` and `CLERK_SECRET_KEY` (the root layout and the
  middleware use Clerk on every page; without them every page fails), the Clerk sign-in/up paths,
  and the three verification variables as you get them. Leave `NEXT_PUBLIC_SITE_URL` unset.
- **Leave unset:** `NEXT_PUBLIC_API_BASE_URL`. The public pages build and render without it: the
  plan cards list each plan's features from the bundled plan table and say "See pricing when you
  sign up" instead of a price (no blank, no "null"); the structured data has no offers; the
  public API reference (`/developers/api`) says it isn't available right now; the data-deletion
  status lookup (`/data-deletion?code=…`) shows "Request not found". Nothing else on a public page
  calls the API, at build or at request time.
- **What doesn't work yet:** signing up or in reaches the app, which needs the API, so a new
  account sees the app's error state; the unsubscribe page can't unsubscribe. Until the API is
  live, consider Clerk → Restrictions → sign-up mode "Restricted" so nobody creates an account
  they can't use.
- **After it is live:** in Google Search Console and Bing Webmaster Tools, verify the property
  (the tags above; or a DNS TXT record, which needs no deploy), then submit
  `https://amplychat.com/sitemap.xml`. In Meta Business Manager, verify the domain, then start
  business verification with the same legal name, website and `support@amplychat.com`.

## 6. Vendor URLs to set per environment [owner account]

Replace `{API}`, `{SITE}` and `{APP}` with the environment's domains (production: `https://api.amplychat.com`, `https://amplychat.com` and `https://dashboard.amplychat.com`; staging has one web origin, so `{SITE}` and `{APP}` are both `https://staging.amplychat.com`).

| Vendor | Setting | Value |
|---|---|---|
| Meta (Instagram login) | Valid OAuth redirect URI | `{API}/v1/oauth/instagram/callback` |
| Meta (Instagram) | Webhook callback URL · verify token | `{API}/webhooks/instagram` · `IG_WEBHOOK_VERIFY_TOKEN`; fields `messages`, `messaging_seen`, `message_reactions`, `message_edit`, `comments` (the API re-subscribes accounts to these every 6 hours) |
| Meta (WhatsApp) | Webhook callback URL · verify token | `{API}/webhooks/whatsapp` · `WHATSAPP_WEBHOOK_VERIFY_TOKEN` |
| Meta | Deauthorize callback URL | `{API}/webhooks/meta/deauthorize` |
| Meta | Data deletion request URL | `{API}/webhooks/meta/data-deletion` |
| Meta | Privacy policy, terms, data deletion instructions | `{SITE}/privacy`, `{SITE}/terms`, `{SITE}/data-deletion` |
| Meta | App domains (Settings → Basic) | `amplychat.com` and `dashboard.amplychat.com` |
| Meta (Facebook Login for Business, WhatsApp Embedded Signup) | Allowed domains for the JavaScript SDK | `{APP}` (Embedded Signup and Facebook Login run in the app); the OAuth redirect URIs stay on `{API}` (above) |
| Clerk | Domain (production instance) | the company domain; add Clerk's DNS records (Frontend API, accounts, email DKIM) |
| Clerk | Allowed subdomains (Domains) · redirect origins | `{SITE}` and `{APP}`: the root-domain instance shares the session across both; sign-out lands on `{SITE}` |
| Clerk | Webhook endpoint | `{API}/webhooks/clerk`, events `user.updated` and `user.deleted` (copy the signing secret) |
| Clerk | Google OAuth | your own Google OAuth client in production |
| Dodo | Webhook endpoint | `{API}/webhooks/dodo` (copy the secret) |
| Dodo | Products | Creator, Business and Agency, monthly and every 6 months (C-174); ids into the secrets group |
| Dodo | Return URL | built by the API from `WEB_BASE_URL` (`{APP}/w/{slug}/settings/billing`) |
| Resend | Sending domain | verify the `EMAIL_FROM` domain: SPF, DKIM and DMARC records |
| Cloudinary | nothing per environment | one cloud per environment is simplest |
| Sentry | Allowed domains (web project) | `{SITE}` and `{APP}` |

## 7. First-deploy checklist

Staging first, then production. Tick each line.

- [ ] GitHub set up as in [branching.md](branching.md), section 6: default branch `main`,
      `develop` created from `main`, rulesets on both with the checks `api`, `web`, `contract`
      and `secrets`, environment `production` with the owner as required reviewer (or
      `PRODUCTION_DEPLOY=manual`), and the two deploy hook secrets.
- [ ] Staging and production stacks created from `infra/render.yaml` (Blueprint on `main`,
      Auto Sync off); plans checked. Staging services track `develop` with "After CI checks
      pass"; production services track `main` with auto-deploy off.
- [ ] Both secrets groups created, filled and linked to both services of their environment.
- [ ] `amplychat.com`, `www.amplychat.com` (redirecting to the apex), `dashboard.amplychat.com` and `api.amplychat.com` (and the staging pair) resolve, with TLS.
- [ ] API pre-deploy ran `alembic upgrade head`; `/healthz` is `{"status":"ok"}`; `/readyz` with
      the token is `ready`.
- [ ] `/metrics` returns 401 without the token and metrics with it (launch checklist).
- [ ] No `server` header: `curl -sI https://api.staging.amplychat.com/healthz | grep -i ^server`
      shows nothing (or only Cloudflare's `server: cloudflare`).
- [ ] The per-IP limit keys on the real client, not on a forged `X-Forwarded-For`: from one
      machine, 61 requests to `/v1/billing/plans`, each with a different forged header, and the
      61st is 429:

      ```sh
      for i in $(seq 1 61); do
        curl -s -o /dev/null -w "%{http_code}\n" -H "X-Forwarded-For: 198.51.100.$i" \
          https://api.staging.amplychat.com/v1/billing/plans
      done | sort | uniq -c    # 60 × 200 and 1 × 429
      ```

      If every request is 200, Render's `X-Forwarded-For` doesn't have the layout described
      under "Client IP" (section 4): fix `security/client_ip.py` before launch.
- [ ] Worker log shows both lanes and the `ping` job every minute.
- [ ] Vercel production tracks `main`, `staging` tracks `develop`, previews use the staging
      variables; sign-in works; the web talks to the right API.
- [ ] A merge to `develop` deployed staging by itself; a release to `main` waited for approval,
      and approving it deployed the API (migration first) and the worker at that commit.
- [ ] Sentry: a test error from each of API, worker and web arrives, tagged with the environment
      and release, with no headers, emails or message text ([alerts.md](alerts.md), section 4).
- [ ] Grafana Cloud scrapes `/metrics`; the dashboard is imported; alert rules loaded.
- [ ] Every alert drill in [alerts.md](alerts.md) fired in staging and resolved.
- [ ] Vendor URLs in section 6 set for staging; Meta's test webhook deliveries succeed.
- [ ] Staging runs a full F-13 against a test Instagram account (T9.5).
- [ ] Point-in-time recovery shows on the production database; restore rehearsed
      ([backup.md](backup.md)).
- [ ] Production settings validation passes (the API starts); `SANDBOX_PLATFORM_ENABLED=false`.
- [ ] Vendor URLs set for production; App switched to Live mode (§6.4).

## 8. Everyday releases

The branch model and the merge methods are in [branching.md](branching.md).

1. Squash-merge pull requests into `develop`: CI runs, then staging deploys (API migrates first).
2. Check staging: the dashboard, Sentry, a quick run of the main flows.
3. Release: a pull request `develop` → `main`, merged with **Create a merge commit**. CI runs on
   `main`; approve the Production run (Actions → Production → **Review deployments**). The API
   migrates and deploys, then the worker, at that commit; Vercel deploys the web from `main`.
4. Watch the dashboard and Sentry for 15 minutes. To roll back, Render → the service → Events →
   pick the previous deploy → **Rollback** (and the same in Vercel). Migrations are expand-only,
   so the previous code runs on the new schema.

If the Python build fails on Render's native uv support, use `pip install uv && uv sync --locked
--no-dev` as the build command (uv then stays on the path for the start commands).

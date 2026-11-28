# Royal Libas Production Nginx Configuration & Deployment Guide

This directory holds the version-controlled **candidate** configuration for the production Nginx virtual host of Royal Libas by Tanya.

- **Repository Candidate Configuration**: `deploy/nginx/royal-libas-domain.conf`
- **Target Production Host Path**: `/etc/nginx/conf.d/royal-libas-domain.conf`
- **Guarded Installation Script**: `deploy/install_nginx_config.sh`
- **Target Domain**: `royallibasbytanya.com` / `www.royallibasbytanya.com`

---

## 1. Deployment Architecture & Source-of-Truth Distinction

### Application Deployments vs. Nginx Configuration
- **Application Deployment (`.github/workflows/main.yml`)**: On pushes to `main`, GitHub Actions prepares a new release directory (`/var/www/royal-libas-releases/builds/release-<id>`), updates the active symlink (`/var/www/royal-libas-releases/current`), and restarts the Python Uvicorn service (`royal-libas.service`).
- **Nginx Infrastructure Configuration**: The automated application workflow **does not** modify `/etc/nginx/conf.d/royal-libas-domain.conf` or reload the Nginx daemon.
- **Repository Candidate Role**: `deploy/nginx/royal-libas-domain.conf` is the version-controlled candidate. When changes to virtual host directives or security headers are approved, they are installed on the host using the reviewable root helper [`deploy/install_nginx_config.sh`](file:///f:/Project%20File/royal-libas-website/royal-libas-website/deploy/install_nginx_config.sh).

---

## 2. Security Headers & Policy Invariants

### 2.1 Server Token Minimization
- `server_tokens off;`: Configured in both the HTTPS server block and HTTP redirect server block. Strips Nginx version and OS information (`nginx/1.24.0 (Ubuntu)`) from all HTTP response headers.

### 2.2 Baseline HTTP Security Headers
Every security header directive includes the `always` parameter to ensure headers attach to all HTTP responses (2xx, 3xx, 4xx, and 5xx):
- **`Strict-Transport-Security: max-age=15768000`**: Enforces HTTPS for 6 months (182.5 days). `includeSubDomains` and `preload` are strictly omitted per policy to allow safe operational rollback.
- **`X-Content-Type-Options: nosniff`**: Prevents browsers from MIME-sniffing responses away from the declared `Content-Type`.
- **`Referrer-Policy: strict-origin-when-cross-origin`**: Protects private order codes and tokens while sending required origin info for cross-origin HTTPS requests.
- **`Permissions-Policy: camera=(), microphone=(), geolocation=()`**: Strictly disables browser hardware APIs not utilized by the boutique application. Speculative payment delegations are omitted.
- **`X-Frame-Options: SAMEORIGIN`**: Protects storefront and admin views against clickjacking.

### 2.3 Content Security Policy (Report-Only Mode)
- **`Content-Security-Policy-Report-Only`**: Configured in **report-only mode** so that modern browsers execute all legitimate assets while reporting any policy violations to the browser developer console without blocking customer checkout or admin tasks.
- **Audited External Allowed Sources**:
  - `default-src 'self'`: Safe default restriction to the local origin.
  - `script-src 'self' 'unsafe-inline' https://sdk.cashfree.com`: Authorizes Vite JS chunks, React hydration, inline JSON-LD structured data, and the Cashfree JS SDK (`cashfree.js`).
  - `style-src 'self' 'unsafe-inline' https://fonts.googleapis.com`: Authorizes production Tailwind styles, dynamic inline style attributes, and Google Fonts stylesheets.
  - `font-src 'self' https://fonts.gstatic.com data:`: Authorizes Google Fonts WOFF2 binaries and local/base64 fallbacks.
  - `img-src 'self' data: https://res.cloudinary.com https://*.cashfree.com https://maps.gstatic.com https://*.googleapis.com`: Authorizes local images, Cloudinary catalog images, Cashfree payment method icons, and Google Maps tiles.
  - `connect-src 'self' https://api.cashfree.com https://sandbox.cashfree.com`: Authorizes `/api/*` REST endpoints and Cashfree payment session telemetry.
  - `frame-src 'self' https://sdk.cashfree.com https://api.cashfree.com https://sandbox.cashfree.com https://maps.google.com https://www.google.com`: Authorizes Cashfree payment modal / 3DS challenge frames and the Google Maps storefront embed.
  - `frame-ancestors 'self'`: Prevents third-party framing (clickjacking defense).
  - `form-action 'self' https://*.cashfree.com`: Restricts form POST targets.
  - `object-src 'none'`: Disables legacy plugins (Flash, Java).
  - `base-uri 'self'`: Prevents DOM-based base tag manipulation.

---

## 3. Targeted Nginx Rate Limiting (Phase 2 Architecture)

### 3.1 Rate-Limiting Trust Model & Zone Keys
- **Zone Key**: `$binary_remote_addr`. The binary representation of the kernel socket address (4 bytes for IPv4, 16 bytes for IPv6). Unspoofable directly from the TCP handshake.
- **Anti-Spoofing Rule**: The website receives public traffic directly at Nginx port 443. `X-Forwarded-For` is **never** used as a rate-limiting key.
- **Status Response**: `limit_req_status 429;` ensures standard `HTTP 429 Too Many Requests` responses when limits are exceeded.
- **No Blanket `/api/` Throttling**: Broad `/api/` traffic (e.g. catalogue browsing, categories) remains unconstrained in this phase.

### 3.2 Targeted High-Abuse Zones & Limits
Limits and bursts are conservatively calibrated to protect backend resources without impacting legitimate users:

| Zone Name | Size | Target Route | Rate | Burst | Mode | Threat & Justification |
| :--- | :---: | :--- | :---: | :---: | :---: | :--- |
| `rl_admin_login` | 2MB | `= /api/admin/login` | 5r/m | 5 | `nodelay` | Stops automated password guessing / credential stuffing. Normal admin logs in once or twice. |
| `rl_orders_track` | 5MB | `= /api/orders/track` | 20r/m | 10 | `nodelay` | Prevents automated order-code enumeration and brute-force phone scraping. |
| `rl_coupon_val` | 3MB | `= /api/coupons/validate` | 10r/m | 10 | `nodelay` | Throttles dictionary attacks scanning for private VIP / influencer promo codes. |
| `rl_contact` | 2MB | `= /api/contact` | 3r/m | 3 | `nodelay` | Prevents contact form spamming and database bloat. |
| `rl_newsletter` | 2MB | `= /api/newsletter` | 3r/m | 3 | `nodelay` | Stops mass automated newsletter subscription attacks. |
| `rl_orders_create` | 5MB | `= /api/orders` & `= /api/orders/` | 10r/m | 10 | `nodelay` | **Checkout Safe**: Allows order submission and retries; blocks automated inventory depletion scripts. |
| `rl_cf_create_order` | 3MB | `= /api/payments/cashfree/create-order` | 10r/m | 10 | `nodelay` | Accommodates payment session creation retries without overloading Cashfree APIs. |
| `rl_cf_sync` | 5MB | `^~ /api/payments/cashfree/sync/` | 15r/m | 10 | `nodelay` | Allows customer polling after payment redirects; prevents hammering outbound gateway APIs. |

### 3.3 Strict Rate-Limiting Exemptions
The following critical endpoints contain **zero `limit_req` directives** and are completely exempted:
1. **Cashfree Webhook (`= /api/payments/cashfree/webhook`)**:
   - Webhook updates originate from Cashfree's server pool. Throttling webhooks risks dropping payment confirmations and causing inventory inconsistencies.
   - Raw request body and HMAC signature verification are preserved.
2. **Shiprocket Webhook (`= /api/shiprocket/webhook`)**:
   - Logistics pushes must never be dropped; authenticated via fail-closed API key.
3. **Health Endpoint (`= /api/health`)**:
   - Uptime monitoring and load-balancer probes must never trigger false-positive 429 alarms.

---

## 4. Nginx Header Inheritance Model

In Nginx, `add_header` directives at a parent level (`server`) are inherited by child levels (`location`) **only if** the child level defines *no* `add_header` directives of its own.

- None of the targeted rate-limiting `location` blocks declare local `add_header` directives.
- Therefore, all baseline security headers and the CSP Report-Only header are inherited seamlessly across:
  1. Frontend HTML and static assets (`/`, `/assets/*`).
  2. Backend API endpoints (`/api/*`).
  3. Dynamic sitemap XML (`/sitemap.xml`).
  4. Targeted rate-limited endpoints (`/api/admin/login`, `/api/orders`, etc.).
  5. Error pages and rate-limiting rejections (401, 403, 404, 429, 500) via `always`.

---

## 5. Production Installation & Validation Procedure

### Why Naive Validation Methods Fail:
1. **The `.stage` Trap**: If a candidate is copied as `/etc/nginx/conf.d/royal-libas-domain.conf.stage`, Nginx's `include /etc/nginx/conf.d/*.conf;` wildcard **ignores** it. Running `nginx -t` validates only the old live file, falsely reporting success even if the candidate contains broken syntax.
2. **The Duplicate `*.conf` Trap**: If a candidate is copied as `/etc/nginx/conf.d/royal-libas-candidate.conf`, Nginx includes **both** files simultaneously. Both files bind the same ports and server names, generating conflicting listener / server_name errors.

### The Isolated Staging Solution ([`deploy/install_nginx_config.sh`](file:///f:/Project%20File/royal-libas-website/royal-libas-website/deploy/install_nginx_config.sh)):
The installer creates a clean, ephemeral staging directory (`$STAGE_DIR`):
1. Copies the candidate into `$STAGE_DIR/conf.d/royal-libas-domain.conf`.
2. Copies any other non-conflicting `*.conf` files from the real `/etc/nginx/conf.d/`.
3. Prepares `$STAGE_DIR/nginx.conf` pointing to `$STAGE_DIR/conf.d/*.conf`.
4. Executes:
   ```bash
   nginx -t -c "$STAGE_DIR/nginx.conf"
   ```
5. If syntax validation fails, the installer aborts immediately with code 1. **The live file is never touched.**

### Executing the Guarded Installation:
```bash
# Run as root from the current release directory on the VPS
sudo bash /var/www/royal-libas-releases/current/deploy/install_nginx_config.sh
```

**Step-by-step Execution Flow**:
1. **Idempotence Check**: If the candidate and live files are byte-for-byte identical (`cmp -s`), skips installation and reload.
2. **Isolated Validation**: Tests the candidate file in the isolated staging tree via `nginx -t -c`.
3. **Exact Backup**: Creates an exact timestamped backup file directly in the live configuration directory (`/etc/nginx/conf.d/royal-libas-domain.conf.bak-<YYYYMMDDHHMMSS>`) without wildcards.
4. **Atomic Copy**: Copies candidate to `/etc/nginx/conf.d/royal-libas-domain.conf`.
5. **Live Sanity Check**: Runs `nginx -t` on the live configuration tree.
6. **Graceful Reload**: Runs `systemctl reload nginx`.
7. **Failure Rollback**: If live validation or reload fails, immediately restores strictly from the exact recorded backup.

---

## 6. Instant Rollback Procedure

The installer outputs the exact recorded backup path upon execution. To roll back manually:
```bash
# Example exact rollback command (use the exact backup path output during installation):
EXACT_BACKUP="/etc/nginx/conf.d/royal-libas-domain.conf.bak-20261128192000"

sudo cp -p "$EXACT_BACKUP" /etc/nginx/conf.d/royal-libas-domain.conf && sudo nginx -t && sudo systemctl reload nginx
```
*Note*: Never use wildcards (`.bak-*`) for restoration. Always specify the exact recorded backup file.

---

## 7. Verification Invariant Notice

> [!WARNING]
> Local static configuration inspections and isolated runner simulations test file syntax, zone definitions, regex patterns, and script decision branches, but **do not prove live Nginx runtime traffic behavior**. Live runtime validation (including verifying 429 response bodies and zero webhook drops) occurs only after authorized root execution of `install_nginx_config.sh` on the production host.

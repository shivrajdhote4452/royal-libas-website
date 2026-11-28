# Royal Libas Production Nginx Configuration & Deployment Guide

This directory holds the canonical, repository-managed source of truth for the production Nginx virtual host configuration of Royal Libas by Tanya.

- **Repository File**: `deploy/nginx/royal-libas-domain.conf`
- **Live Production Target**: `/etc/nginx/conf.d/royal-libas-domain.conf`
- **Domain**: `royallibasbytanya.com` / `www.royallibasbytanya.com`

---

## 1. Security Architecture & Invariants

### 1.1 Server Token Minimization
- `server_tokens off;` is configured in both the HTTPS and HTTP redirect server blocks.
- Strips the Nginx version and OS identity (`nginx/1.24.0 (Ubuntu)`) from all HTTP response headers, mitigating automated vulnerability scanner reconnaissance.

### 1.2 Baseline HTTP Security Headers
All security headers are specified with the `always` directive so they attach to all HTTP status codes (2xx, 3xx, 4xx, and 5xx):
- **`Strict-Transport-Security: max-age=15768000`**: Enforces HTTPS for 6 months (182.5 days). Does *not* include `includeSubDomains` or `preload` in this baseline phase to preserve operational flexibility and safe rollback capabilities.
- **`X-Content-Type-Options: nosniff`**: Prevents browsers from MIME-sniffing responses away from the declared `Content-Type`.
- **`Referrer-Policy: strict-origin-when-cross-origin`**: Protects customer order tokens and parameters by only sending origin information on cross-origin HTTPS requests.
- **`Permissions-Policy: camera=(), microphone=(), geolocation=()`**: Strictly disables browser hardware APIs not utilized by the boutique application.
- **`X-Frame-Options: SAMEORIGIN`**: Protects the storefront and admin panels against clickjacking.

### 1.3 Content Security Policy (Report-Only)
- **`Content-Security-Policy-Report-Only`**: Configured in report-only mode so that modern browsers execute all legitimate assets while reporting any policy violations to the browser developer console without blocking customer checkout or admin tasks.
- **Allowed Source Justifications**:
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

## 2. Nginx Header Inheritance Model

In Nginx, `add_header` directives at a parent level (`server`) are inherited by child levels (`location`) **only if** the child level defines *no* `add_header` directives of its own.

- `location /api/`, `location = /sitemap.xml`, and `location /` intentionally do **not** declare local `add_header` directives.
- Therefore, all baseline security headers and the CSP Report-Only header are inherited seamlessly across:
  1. Frontend HTML and static assets (`/`, `/assets/*`).
  2. Backend API endpoints (`/api/*`).
  3. Dynamic sitemap XML (`/sitemap.xml`).
  4. Error pages (401, 403, 404, 500) via `always`.

---

## 3. Deployment Procedure (Guarded, Zero-Downtime)

> **IMPORTANT**: This deployment procedure requires root privileges on the VPS and must be run manually or via authorized deployment automation after PR merge.

### Pre-Deployment Verification
```bash
# 1. Stage the candidate configuration from the active release
CANDIDATE_CONF="/var/www/royal-libas-releases/current/deploy/nginx/royal-libas-domain.conf"
LIVE_CONF="/etc/nginx/conf.d/royal-libas-domain.conf"
BACKUP_CONF="/etc/nginx/conf.d/royal-libas-domain.conf.bak-$(date +%Y%m%d%H%M%S)"

# 2. Verify candidate file syntax before touching live configuration
sudo nginx -t -c <(cat /etc/nginx/nginx.conf | sed "s|include /etc/nginx/conf.d/\*\.conf;|include /etc/nginx/conf.d/royal-libas-domain.conf;|")
```

### Atomic Deployment & Reload
```bash
# 3. Create verified backup of existing live configuration
sudo cp -p "$LIVE_CONF" "$BACKUP_CONF"

# 4. Atomically update live configuration from repository release
sudo cp -p "$CANDIDATE_CONF" "$LIVE_CONF"

# 5. Test configuration syntax on active Nginx tree
sudo nginx -t

# 6. Perform zero-downtime graceful reload
sudo systemctl reload nginx
```

---

## 4. Instant Rollback Procedure

If any unexpected issue occurs after reload:
```bash
# Immediately restore exact pre-deployment configuration
sudo cp -p "$BACKUP_CONF" "$LIVE_CONF"
sudo nginx -t
sudo systemctl reload nginx
```
Rollback takes under 2 seconds, drops no active HTTP/HTTPS connections, and immediately restores previous behavior.

---

## 5. Post-Deployment Verification Checklist

Verify the following in a browser and via `curl`:
1. **Header Presence Check**:
   ```bash
   curl -I https://royallibasbytanya.com/
   curl -I https://royallibasbytanya.com/api/health
   curl -I https://royallibasbytanya.com/sitemap.xml
   ```
   Confirm presence of `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `X-Frame-Options: SAMEORIGIN`, and `Content-Security-Policy-Report-Only`.
   Confirm `Server` header displays `nginx` without version numbers.
2. **Storefront & Product Images**: Navigate to `/shop` and open a product page; confirm Cloudinary images render without console errors.
3. **Google Fonts**: Confirm luxury boutique fonts (Cinzel, DM Sans, Playfair Display) load cleanly.
4. **Boutique Map Embed**: Navigate to homepage `/`; confirm Google Maps iframe displays boutique location without CSP blocks.
5. **Cashfree Checkout Launch**: Open cart, proceed to `/checkout`, select online payment; confirm Cashfree JS SDK loads and launches without CSP violations.
6. **Admin Dashboard**: Sign in at `/admin/login` and verify dashboard functionality.
7. **Developer Console**: Check browser DevTools console across all pages to ensure no unexpected CSP-Report-Only violation warnings are logged.

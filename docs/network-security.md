# Encryption, TLS, proxies and response headers

Status: **reference**, 2026-12-22 · what is encrypted and where, how to serve HTTPS, what to set behind a reverse proxy,
and the headers every response carries. The controls behind them are in [`auth-design.md`](auth-design.md); what counts as
a finding is in [SECURITY.md](../SECURITY.md).

## Is everything encrypted?

A fair question, and one that comes up in every security review. The honest answer has
two halves.

**At rest.** MDM credentials, webhook secrets, and license keys are encrypted with
Fernet (AES-128-CBC + HMAC) using the `ENCRYPTION_KEY` you generate at install. The
database itself is an unencrypted Postgres on its own volume — encrypt the volume if
your threat model needs that. The short-lived Jamf Pro access token a connection signs in
for is never stored at all: under its **Sign-in reuse** setting it is kept in the running
process's memory, is never logged, and is gone when the container stops.

**In transit.** Configurable, because deployments differ:

| `TLS_MODE` | Behaviour | Use when |
| --- | --- | --- |
| `off` (default) | Plain HTTP on 8001 | Local use, or something in front already terminates TLS and you're content with a plaintext hop inside your own network |
| `self-signed` | Generates a certificate on first boot, persists it on the data volume, serves HTTPS | You need TLS all the way to the application process — typically to satisfy a review that asks about the load-balancer-to-container hop |
| `provided` | Serves HTTPS from a certificate and key you mount in | You have a real certificate for the hostname, or an internal CA |

```bash
TLS_MODE=self-signed docker compose up -d
```

The self-signed certificate is **not trusted by browsers** — that's inherent, not a
defect. It exists so the hop between your load balancer and this container is encrypted
and you can say so plainly. Browsers, and anything else that validates chains, need
`TLS_MODE=provided` with a real certificate.

**Behind a reverse proxy**, set `FORWARDED_ALLOW_IPS` to the proxy's address, or to its
subnet when the address changes (a compose network's subnet, from `docker network inspect`;
a load balancer's subnets). Otherwise the audit log records the proxy's IP for every event
instead of the real client's, and every caller shares one sign-in lockout. `X-Forwarded-For`
is left untrusted by default because anything that can reach the port could otherwise forge
it. Do not set `*`: the app then believes the leftmost entry, which a proxy that appends to the
header passes on as the caller wrote it, so a caller picks the address the lockout counts and
the audit log records. The app starts with `*` and warns that `FORWARDED_ALLOW_IPS trusts every
address`. LoonInspect.app has nothing in front of it and believes no forwarded header.
Set `KEEP_ALIVE_TIMEOUT_SECONDS` above the proxy's idle timeout
too — an AWS ALB's defaults to 60 seconds, and the hosted pods' load balancer runs 130, so
they set 135. Leave it at or below and the proxy answers an occasional blank `502` from a
healthy app, having reused a connection the app already closed
([troubleshooting.md](troubleshooting.md#a-proxy-in-front-answers-for-itself) §0).

**Request bodies are capped at 2 MiB.** A larger one is refused with a `413` before the app
reads it: on its declared length, or, sent without one, as soon as it passes 2 MiB.
Authentication runs after a body has been read, so this cap is what bounds the memory a caller
with no session can make the process spend. Nothing LoonInspect is sent comes near it (its
pages and Jamf Pro's webhooks send kilobytes, and MCP clients are held to 256 KiB), so it is
not a setting. Cap bodies at the proxy in front as well, at 2 MiB or less (nginx's
`client_max_body_size`, 1 MiB unless set): the app's cap bounds what one request costs it, and
the proxy's stops the bytes before they reach the app at all. Which of the two answered a `413`
is the first step of
[troubleshooting.md](troubleshooting.md#40-a-request-is-refused-with-413-the-request-body-is-larger-than-the-2-mib-this-server-accepts)
§40.

**One thing to watch:** session cookies are marked `Secure` by default, and browsers
discard `Secure` cookies over plain HTTP on any hostname other than `localhost`. If you
serve plain HTTP on a real hostname, sign-in will fail silently — the login succeeds,
the cookie is dropped, and everything afterwards looks logged out. The startup logs
warn about this. Either terminate TLS in front, use `TLS_MODE=self-signed`, or set
`SECURE_COOKIES=false` if you genuinely intend to run without TLS.

**Response headers.** Every response carries `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, and a `Permissions-Policy` that
denies what a Jamf console never asks for. `SECURITY_HEADERS=false` turns off every
header described here at once — there is deliberately no way to keep some and drop
others. `Strict-Transport-Security` is not one of the four defaults: the app can judge
its own bundle, but only you know whether this hostname will still terminate valid
HTTPS in six months, so HSTS is relayed verbatim from `HSTS_MAX_AGE` (seconds; `0`, the
default, means never send it) and is never `includeSubDomains` or `preload`. Set it only
once you're sure — a `max-age` a browser has already seen can only be withdrawn over a
still-validating HTTPS connection on the same hostname, which is unavailable in exactly
the situation that makes you want to withdraw it.

**Content-Security-Policy.** Every response also carries a CSP. The app's pages get a
strict one — `script-src 'self'` with no inline script, hash or nonce (the pre-paint
theme script lives in its own file), `connect-src 'self'`, no framing, no objects — with
one accepted weakness: `style-src 'unsafe-inline'`, because a dozen React style
attributes compute severity and status colours at runtime. `/docs` and `/redoc` get a
second, weaker policy that names `cdn.jsdelivr.net`, where Swagger UI and ReDoc load
from, and `cdn.redoc.ly` for the one image ReDoc fetches on its own, its footer logo;
both pages sit behind sign-in, so it is never served to an anonymous visitor.
`CONTENT_SECURITY_POLICY` is a value, not a toggle: leave it unset for the built-in
policies, set it to `off` to send no CSP while keeping the other headers, or set it to a
policy string, which is sent verbatim on every response — it **replaces** the built-in
policy rather than extending it, so start from the one in `backend/app/core/middleware.py`.
The one case that needs it: a frontend you rebuilt with `VITE_API_BASE_URL` pointing at
another origin, which the backend cannot know about and whose `connect-src` must then
name that origin. The startup log says whether a custom policy is in force, never what
it contains.

Self-signed certificates (`TLS_MODE=self-signed`) now renew themselves: at boot, a
certificate past the midpoint of its own validity window (capped at 183 days) is
regenerated in place and the previous one stops being served, so a self-signed pair
generated once is no longer served indefinitely past its own expiry. A `TLS_MODE=provided`
certificate is never touched — the app logs a warning as it nears that same point and an
error once it has actually expired, but only ever regenerates a certificate it minted
itself. A provided pair the TLS library cannot load stops the start with one line that
names both files and what to check; a certificate it can load, but whose dates the app
cannot read, is served with a warning that the expiry check is off for it
([troubleshooting.md](troubleshooting.md) §4).

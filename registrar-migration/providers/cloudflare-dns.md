# Cloudflare (DNS)

Read this before staging a zone on Cloudflare.

- **Only `A`, `AAAA`, and `CNAME` can be proxied.** `MX`, `TXT`, `SRV` are inherently DNS-only and safe.
- **Set `proxied: false` explicitly on every record.** A proxied CNAME returns Cloudflare's IPs instead of the real target and breaks mail autodiscover, federation, and device enrollment. Do not rely on defaults.
- **`Zone : Write` is required to create a zone.** Cloudflare's own docs state `Zone DNS Edit` also suffices for `POST /zones` — **measured false**, failing with:
  ```
  Requires permission "com.cloudflare.api.account.zone.create" to create zones for the selected account
  ```
- **Free-plan zones left pending >28 days are auto-deleted**, and re-adding a deleted zone gets a *new* nameserver pair — invalidating any recorded zone IDs and nameservers.
- Zone creation via API runs **no DNS quick scan** — the zone is empty unless you populate it.
- Redirect-only domains need a **proxied placeholder**: `AAAA @ → 100::` or `A @ → 192.0.2.0`, orange-clouded, plus a Single Redirect rule. These are documented reserved addresses for originless setups; the proxy intercepts before anything reaches them.
- Minimum useful token/OAuth scopes for a DNS migration: `DNS:Write`, `Zone:Write`, `Account Settings:Read`, plus `Dynamic URL Redirects:Write` if using Single Redirects. **The consent-screen labels differ from the API token permission-group names** — "Dynamic URL Redirects" is the Single Redirect permission.
- Exclude Registrar permissions unless registering there — that is the scope that can spend money.

**The MCP's tool list is not the security boundary.** `mcp.cloudflare.com` is a "Code Mode" server: it exposes three generic tools (`docs`, `search`, `execute`) and `execute` reaches roughly 2,500 API endpoints across Workers, R2, Zero Trust, billing, and everything else. Reasoning about blast radius from tool names ("it is the DNS server, so it does DNS") is wrong. **The credential is the only real control** — scope it deliberately.

OAuth and API tokens both offer per-permission granularity, so OAuth is fine. What OAuth gives up is **per-zone resource scoping** — a token can be restricted to named zones, an OAuth grant applies account-wide. Irrelevant on a single-purpose account; worth a token if the account holds unrelated zones.

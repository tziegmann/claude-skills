# Porkbun

Read this before a migration that leaves or enters Porkbun.

## API and account behaviour

Read the live docs via `list_doc_topics` / `read_doc` / `search_docs`; what follows is only what they get wrong or omit.

- **Documented rate-limit defaults do not match reality.** Renewal attempts are documented at 1 per 10s; measured at 1 per 1s. Limits are configurable per key and the live values come back in the `limits` field of every response. **Read `limits` from the response; do not pace against the docs.** Rate-limited responses also carry `Retry-After` plus `X-RateLimit-Limit`/`-Remaining`/`-Reset` — use those over any fixed sleep.
- `check_domain` is **1 call per 10 seconds** (docs confirm) — the real constraint on portfolio work. Parallel calls fail with `RATE_LIMIT_EXCEEDED`. Use `get_pricing` (bulk, no auth) for many TLDs.
- **Dry runs do not consume rate-limit budget.** Rehearse freely. Confirmed in the docs for register/renew/transfer: nothing is created and the budget is untouched.
- **Registration and renewal each carry two limits, not one:** an attempt limit (default 1 per 10s) *and* a success limit (default 50 per 86,400s). A portfolio migration can pass the first and hit the second.
- **`Idempotency-Key` is honoured on POSTs for 24h**, and it is opt-in — see *Ordering and money* for why that matters on a spend.
- Renewal also requires the domain **not have been renewed in the last 30 days**, on top of the creation-date rule below.
- **A credential-free mock server exists:** `GET /mock` and `GET|POST /mock/<path>` return schema-accurate examples for any endpoint with no key at all (`?status=error` for the error shape). Use it to shape request/response handling before any key exists.
- Every operation carries an `x-porkbun-agent` extension marking it `safe` / `cost` / `destructive` / `reversible` / `requiresConfirmation`. **This is the blast-radius signal to read** — far better than inferring risk from a tool's name.
- **`PROCTRANSFER` is an undocumented status** rendered as *"Transfer status unknown."* It means: registry transfer complete, account provisioning still running.
- **Credit and monthly spend limit are independent gates.** Having the money does not mean the call is permitted. Size the monthly cap against everything the calendar month will spend, including renewals — not just the immediate operation.
- **Renewal's 30-day rule is checked against the domain's creation date, which transfers preserve.** A transferred-in domain keeps its original registration date, so it can be renewed immediately. A newly *registered* domain cannot.
- **Read the transfer price from `additional.transfer.price`, not the headline `price`** — the top-level field may carry a first-year *registration* promo that does not apply to transfers.
- **A sandbox exists.** `POST /apikey/request` with `{"sandbox": true}` returns a throwaway key pair instantly with fake credit, no signup, and pricing that mirrors production. **Rehearse a whole migration before spending anything.** Sandbox keys are prefixed `pk1_sb_` and responses carry `sandbox: true`, so there is no ambiguity about which environment a call hit. `POST /sandbox/topup` adds fake credit and `POST /sandbox/reset` clears state, so a rehearsal is repeatable. Hosting and email endpoints return `SANDBOX_UNSUPPORTED` — those paths can only be exercised for real.
- **Email forwarding is not reachable through the MCP.** The connector's own directory blurb lists "email forwarding" among what it manages, but **none of its 61 tools touches email** — counted against the tool list on 2026-08-16. The v3 API does have email endpoints, which is why a sandbox key rejects them by name. So a record sweep driven by the MCP cannot see Porkbun email forwarding, and it will not appear in any tool output. Read it from the web panel and record it by hand before a cutover. This is the same shape as the Namecheap `EmailType` trap: forwarding is account state, not a listable DNS record.

## MCP connector — install and scoping

Install *Porkbun* from the **Claude directory** (`ant.dir.gh.oborseth.porkbun-mcp`,
verified, added August 2026). It is a desktop extension, so it needs Claude for Desktop
and runs locally. It is the same build as npm `@porkbunllc/mcp-server` — v0.17.1, 61
tools. Every Porkbun tool name in this skill is that server.

Install it **with both key fields empty**. The API key is marked Optional, and
`search_docs`, `read_doc`, `list_doc_topics`, `mock_call` and `create_sandbox_key` all
work without it. That is enough to research the API and rehearse a whole migration against
a sandbox key. Add the live keys only when you intend to spend. They are a pair — the
secret key is required together with the API key.

Then set both guards before the keys go in:

- **Deny the spend tools** in the connector's tool-permissions list — `register_domain`,
  `renew_domain`, `transfer_domain`, `create_hosting` — until the moment you intend to buy.
- **Set the per-key domain allowlist** in Porkbun's account API settings. The server
  exposes writes as soon as keys are present, so this is what bounds the blast radius.
  Out-of-policy calls fail closed with `403 DOMAIN_NOT_ALLOWED`. There is a source-IP
  allowlist (CIDR) too, but a dynamic residential IP breaks it when it changes — the
  domain allowlist carries most of the benefit without that failure mode. The allowlist
  accepts **names**, so list every target domain before it exists in the account. The
  per-domain API opt-in toggle cannot do this: it only appears once the domain is in the
  account, which is impossible during an inbound transfer.
- **Give this key to nothing else**, so it can be revoked on its own.

Keys pasted into the pane are masked and cannot be read back, and Porkbun shows a secret
key once — put it in a password manager first.

**If the tools do not appear, check the enable toggle before anything else.** An installed
connector can sit **Disabled**, which looks identical to a failed install.

For a CLI install instead, at user scope so it is available across projects:

```bash
claude mcp add porkbun --scope user \
  -e PORKBUN_API_KEY=pk1_xxx -e PORKBUN_SECRET_API_KEY=sk1_xxx \
  -- npx -y @porkbunllc/mcp-server

claude mcp list   # expect: porkbun: npx -y @porkbunllc/mcp-server - ✔ Connected
```

The secret variable is `PORKBUN_SECRET_API_KEY`. `PORKBUN_SECRET_KEY` is the near-miss,
and it fails silently: the server still starts and connects, the credential-free tools
still work, and only authenticated calls fail — which reads as an API outage, not a typo.

## CLI install mechanics

Use the short `-e` flag. `--env` also works, but `-env` with a single dash — an easy typo — fails with a misleading `Invalid environment variable format: nv`, because the parser reads it as `-e` carrying the value `nv`. And `claude mcp add <name>` with no command is a silent no-op; the command argument is required.

User scope writes to `mcpServers` at the top level of `~/.claude.json`. Project scope writes under `projects.<path>.mcpServers`. Verify which you got:

```bash
python3 -c "
import json,os; d=json.load(open(os.path.expanduser('~/.claude.json')))
print('user scope:', list((d.get('mcpServers') or {}).keys()))
"
```

Restart Claude Code after adding an MCP server — a running session's tool registry is built at startup and will not pick up a newly added server.

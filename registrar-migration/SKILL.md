---
name: registrar-migration
description: Use when migrating domains between registrars (Namecheap, Porkbun, GoDaddy, Cloudflare Registrar, etc.), moving DNS hosting to Cloudflare, or both together. Covers the safe ordering of nameserver cutover vs registrar transfer, exhaustive record discovery before and after, and the traps that cause silent mail outages — including Microsoft 365, Google Workspace, DKIM, SPF, DMARC, MTA-STS, DNSSEC and CAA. Triggers on "transfer my domain", "move domains to another registrar", "migrate DNS to Cloudflare", "change nameservers", "leave my current registrar", "will this break my email".
---

# Registrar + DNS migration

**Perform** the migration. Follow the pipeline in order — the ordering is the safety property, not a preference.

Two independent moves are usually happening at once, and conflating them is how outages happen:

- **DNS hosting** — who answers queries for the zone (nameserver delegation)
- **Registrar** — who holds the registration

They can move separately, and **DNS should move first and be verified before the registrar transfer**. A registrar generally stops serving DNS for a domain it no longer sponsors, so transferring while nameservers still point at the old registrar risks the zone going dark.

**Prefer live retrieval over memory.** Provider docs change; the sections below record where docs were measured to be *wrong*, which is the part worth carrying. If an MCP for the provider offers doc tools (the official Porkbun server ships `search_docs` / `read_doc`, and they need no credentials; Cloudflare and Microsoft Learn both ship docs MCPs), use them rather than recalling API shapes. Google Workspace has no MCP — fetch `knowledge.workspace.google.com` directly.

**Enumerate exhaustively, not from the tenant you happen to know.** A record list assembled around one mail platform silently exempts every other platform's records from the whole pipeline — sweep, diff, and verification alike. Where a name or type is vendor-specific, cover every vendor plausibly in play, and prefer a discovery method (zone transfer, certificate transparency) over any hand-written list.

---

## Pipeline

Run per domain. Steps 0–4 are DNS. Steps 5–6 are the registrar.

### 0. Sweep live DNS with `dig` — never trust the registrar's API for this

**This step exists because a registrar API omitted live MX records entirely.** Not in `items`, not counted in `total`, not listed in any "omitted" field. Only a direct query against the authoritative nameserver revealed them.

Three passes. Skipping any of them leaves a class of record invisible.

**Pass 1 — every type that can exist at the apex.**

```bash
DOMAIN=example.com
NS=$(dig +short NS "$DOMAIN" | head -1)      # authoritative server for the zone
for t in SOA NS A AAAA MX TXT CAA SRV DS DNSKEY SVCB HTTPS TLSA NAPTR SPF; do
  v=$(dig +short $t "$DOMAIN" @"$NS")
  if [ -n "$v" ]; then printf '%-6s %s\n' "$t" "$v"; fi
done
```

Use `if`, not `[ -n "$v" ] && printf`: the `&&` form makes the loop exit non-zero whenever the *last* type probed is absent, which aborts the sweep under `set -e` and looks like a lookup failure.

`SPF` (type 99) is obsolete but still sits in old zones. `SVCB`/`HTTPS` matter behind any ALPN- or ECH-aware edge. `CAA` and `DS` each have their own cutover consequence — see below.

**Pass 2 — collect candidate names.** Two sources, neither of which you may rely on.

```bash
NAMES=$(mktemp)

# 2a. zone transfer — when it works it IS the zone, and no enumeration is needed
for ns in $(dig +short NS "$DOMAIN"); do
  out=$(dig +noall +answer AXFR "$DOMAIN" @"${ns%.}" 2>/dev/null)
  # a real transfer always carries the SOA; a refusal does not
  if printf '%s\n' "$out" | grep -qE '[[:space:]]IN[[:space:]]+SOA[[:space:]]'; then
    echo "AXFR allowed by $ns — full zone below, and report it: an open AXFR leaks the zone"
    printf '%s\n' "$out"
    printf '%s\n' "$out" | awk '{print $1}' >> "$NAMES"
    break
  fi
done

# 2b. certificate transparency — every name that ever received a public cert
ct_names() {  # $1 = domain; names to stdout, non-zero when the service failed
  tmp=$(mktemp)
  code=$(curl -sS --max-time 30 -o "$tmp" -w '%{http_code}' "https://crt.sh/?q=%25.$1&output=json")
  if [ "$code" != 200 ] || ! python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$tmp" 2>/dev/null; then
    echo "crt.sh: HTTP $code / non-JSON — CT pass DID NOT RUN. Not the same as 'no subdomains'." >&2
    return 1
  fi
  python3 -c 'import json,sys; print("\n".join(sorted({n.lstrip("*.")
    for e in json.load(open(sys.argv[1])) for n in e["name_value"].split()})))' "$tmp"
}
ct_names "$DOMAIN" >> "$NAMES" || echo "!! CT discovery unavailable — retry before trusting the sweep"
```

**AXFR is refused by default at every competent provider — expect it to fail, and never gate anything on it.** Treat a success as two things at once: a complete zone, and a finding to report to the owner. **When it is refused nothing is lost, because passes 1 and 3 do not depend on it.** They are the fallback and they run either way.

Two measured traps in these two commands, both the same bug the skill warns about at the bottom of this file — **do not simplify either check back**:

- **`dig +noall +answer AXFR` prints `; Transfer failed.` on stdout even when refused.** `+noall` does not suppress it. So `[ -n "$out" ]` is true for every refusal, and a naive check reports AXFR success on a zone that refused it and then feeds a literal `;` into the name list. **Test for the SOA record instead** — a real transfer always carries one, a refusal never does. Verified both directions: refused against `iana.org`, succeeded with 52 records against `zonetransfer.me` (a deliberately open zone, useful for exercising the positive path).
- **crt.sh fails open.** A transient `502` piped straight into `json.load` yields zero names, which reads identically to "this domain has no subdomains". It also answers **`404` for a domain with no logged certificates**, so that status is inconclusive rather than negative. Assert HTTP 200 *and* parseable JSON before believing an empty result, and retry — the 502 above cleared on the next attempt.

CT logs are the highest-yield source that usually *does* work: they name hosts the owner has forgotten and no list would guess. They also list names that *used to* exist, so every candidate is resolved in pass 3 and only what answers is kept.

If the zone is DNSSEC-signed with NSEC rather than NSEC3, it is walkable — `dig NSEC` from the apex and follow the chain for a third, also-usually-unavailable source.

**Pass 3 — resolve every candidate across every type that can carry a service record.** This is the pass that always runs, and it covers the wordlist *and* whatever passes 2a/2b turned up. A name discovered but never type-swept is the same omission as a name never discovered.

```bash
HOSTS="
www mail smtp imap pop webmail mx ftp vpn remote portal static cdn api staging
autodiscover lyncdiscover sip msoid enterpriseenrollment enterpriseregistration
calendar drive docs sites groups video meet chat
mta-sts _mta-sts _smtp._tls _dmarc _domainkey default._bimi _acme-challenge
selector1._domainkey selector2._domainkey google._domainkey
k1._domainkey k2._domainkey s1._domainkey s2._domainkey
mandrill._domainkey pm._domainkey zoho._domainkey fd._domainkey
_autodiscover._tcp _sip._tls _sipfederationtls._tcp
_caldavs._tcp _carddavs._tcp _xmpp-server._tcp _jabber._tcp
"
sweep() {  # $1 = fqdn
  for t in A AAAA CNAME MX TXT SRV CAA NS; do
    v=$(dig +short $t "$1" @"$NS")
    # label EVERY line: a name can hold many records of one type
    if [ -n "$v" ]; then printf '%s\n' "$v" | sed "s|^|$t $1 |"; fi
  done
}
{ echo "$DOMAIN"
  for h in $HOSTS; do echo "$h.$DOMAIN"; done
  cat "$NAMES" 2>/dev/null
} | sed 's/\.$//' | grep -i "$DOMAIN\$" | sort -fu | while read -r n; do sweep "$n"; done
```

**Probe every type, not just `CNAME`.** The same service name is a different type per vendor: Microsoft 365 publishes `selector1._domainkey` as a **CNAME**, Google Workspace publishes `google._domainkey` as a **TXT**, `_dmarc` is TXT (or a CNAME when DMARC reporting is outsourced), `mta-sts` is an A/CNAME policy host while `_mta-sts` beside it is TXT, and M365's `_sip._tls` is an **SRV**. A `CNAME`-only loop returns nothing for most of this list and reads as "no records here".

**DKIM selectors are arbitrary strings** — no wordlist is complete by construction. The list above covers the common defaults; the authoritative source is the sending platform's admin console. Cheapest cross-check: open a real message sent from the domain and read the `s=` parameter out of its `DKIM-Signature` header. Every distinct `s=` value across the domain's senders is a selector that must exist at the new provider.

**Reconcile all three passes against the API's record list. Anything present in DNS but absent from the API output is a finding, not noise.** Common culprits: registrar email-forwarding MX + SPF, parking A records, proprietary URL-redirect pseudo-records.

Two apex records change what the cutover can safely do:

- **`DS`** — a DS record at the parent means DNSSEC is on and **must be removed before changing nameservers**, or the zone fails validation after cutover.
- **`CAA`** — restricts which CAs may issue for the domain. A CAA set pinned to the old stack's CA **blocks the new provider from issuing a certificate**, so HTTPS never comes up while DNS looks perfect. Check whose CA the new edge uses and add it before cutover, or drop the CAA set deliberately.

### 1. Stage the new DNS zone

Create the zone at the new provider and load every record from step 0 **before** touching nameservers.

Cloudflare specifically enforces this ordering:

> To prevent domain hijacking, you can no longer preset Cloudflare nameservers at your registrar before creating the respective zone in Cloudflare. If you preset your nameservers and then add the domain, your domain will be assigned a new pair of nameservers.

So "getting ahead" by pointing the registrar early actively breaks the cutover.

**Capture the assigned nameservers per zone.** Do not assume they match another zone's, even in the same account.

### 2. Pre-verify, and diff rather than eyeball

A staged zone is not authoritative until delegated, so query its assigned nameservers directly:

```bash
dig MX "$DOMAIN" @<assigned-ns>
```

**Diff the same candidate set step 0 swept — `$HOSTS` *and* `$NAMES`.** A narrower list here silently exempts records from the check, which defeats the whole point: a name discovered by CT and then left out of the diff is unprotected exactly like a name never discovered.

Then diff the old zone against the new one, sorted and normalised:

```bash
CANDIDATES=$(mktemp)
{ echo "$DOMAIN"; for h in $HOSTS; do echo "$h.$DOMAIN"; done; cat "$NAMES" 2>/dev/null; } \
  | sed 's/\.$//' | grep -i "$DOMAIN\$" | sort -fu > "$CANDIDATES"

dump() { # $1 = nameserver
  { for t in A AAAA MX TXT CAA SRV; do
      dig +short $t "$DOMAIN" @$1 | sed "s/^/$t /"
    done
    while read -r n; do
      for t in CNAME A AAAA TXT SRV; do
        v=$(dig +short $t "$n" @$1)
        if [ -n "$v" ]; then printf '%s\n' "$v" | sed "s|^|$t $n |"; fi
      done
    done < "$CANDIDATES"
  } | sed 's/\.$//' | tr -d '"' | tr -s ' ' | sort
}
diff <(dump "$OLD_NS") <(dump "$NEW_NS")
```

`NS` is deliberately absent from `dump` — it differs by design after cutover and would be the one line of noise in an otherwise empty diff.

**Label every line, not every answer.** `echo "$t $n $v"` prefixes only the first line when a name holds several records of one type, leaving the rest as bare values — measured on `iana.org`, which carries 11 apex TXT records and produced 1 labelled line and 10 unlabelled. Piping through `sed` labels each. The diff still detects changes either way, but the sweep output in step 0 is what a human reconciles against the registrar's API list, and unlabelled values are unreadable there.

The `tr -d '"'` matters: **a TXT value over 255 characters is published as multiple quoted strings in one record**, and providers chunk it differently. A 2048-bit DKIM key is always over that limit. Stripping quotes and collapsing whitespace compares the reassembled value instead of the chunking, which is what actually has to match. If a provider *truncates* rather than chunks, this diff is what catches it — a silently shortened DKIM key fails verification with no error anywhere.

**Aim for an empty diff.** An identical record set means mail routing does not change across the cutover at all — the only possible failure becomes a serving gap, which the old nameservers cover until the registry publishes. This is what turns the scariest cutover in a portfolio into a boring one.

Note propagation: a record queried seconds after creation may return NODATA and then answer moments later. Check the dig header (`status:`, `ANSWER:`) rather than relying on `+short`, which cannot distinguish "no record" from "not yet".

### 3. Cut over nameservers at the registrar

Confirm `dig DS "$DOMAIN"` is empty first.

**Three layers move at different speeds — verify them separately:**

```bash
# 1. registrar accepted it        → registrar API / dashboard
# 2. registry published it        → dig NS $DOMAIN @$(dig +short NS ${DOMAIN##*.}. | head -1)
# 3. resolvers caught up          → dig NS $DOMAIN @1.1.1.1
```

Layer 3 lags. Read the actual remaining TTL rather than guessing:

```bash
dig NS "$DOMAIN" @1.1.1.1 +noall +answer +authority   # read the TTL column
```

**Never verify a cutover against a public resolver** — it serves cached pre-cutover answers and reads as failure. Query the new authoritative nameservers, and the TLD server for the delegation.

### 4. Verify live

```bash
for R in 1.1.1.1 8.8.8.8 9.9.9.9; do
  dig +short NS "$DOMAIN" @$R; dig +short MX "$DOMAIN" @$R
done

# if MTA-STS is in play, the policy file is a separate artifact from DNS — check it directly
dig +short TXT "_mta-sts.$DOMAIN" @1.1.1.1
curl -sS -o /dev/null -w '%{http_code} %{ssl_verify_result}\n' \
  "https://mta-sts.$DOMAIN/.well-known/mta-sts.txt"
curl -sS "https://mta-sts.$DOMAIN/.well-known/mta-sts.txt"   # do its mx: lines match live MX?
```

**HTTPS is not covered by DNS activation.** A newly activated zone provisions its certificate *after* activation — there is a window where HTTP works and HTTPS fails with a timeout or `sslv3 alert handshake failure`.

> **On an HSTS-preloaded name this window means the site is completely unreachable, not degraded** — browsers refuse plain HTTP entirely. An HTTP-only test **falsely passes**. Test over HTTPS specifically.

**Check preload status rather than recalling which TLDs are affected.** Measured against the Chromium preload list on 2026-08-09: **51 TLDs are preloaded entire**, not the handful usually cited — including `.app`, `.dev`, `.page`, `.new`, `.foo`, `.zip`, `.mov`, `.day`, `.ing`, `.esq`, `.phd`, `.prof`, `.boo`, `.rsvp`, `.channel`, `.nexus`, `.meme`, and — easy to miss because they are not Google TLDs — **`.bank` and `.insurance`**. Preloading also applies **per domain**: the list carried 94,628 individual entries, so a `.com` can be preloaded too and a TLD check alone is insufficient.

```bash
curl -sS "https://hstspreload.org/api/v2/status?domain=$DOMAIN"      # the exact name
curl -sS "https://hstspreload.org/api/v2/status?domain=${DOMAIN##*.}" # and its TLD
```

`status: preloaded` means plan for HTTPS being mandatory from the first second. Treat any other value with suspicion unless corroborated — this API returned `unknown` for `.soy` and `.how`, which the Chromium list confirms are genuinely absent, but "unknown" is also what a failed lookup looks like. The authoritative source, if it matters:

```bash
curl -sSL -o pl.json https://raw.githubusercontent.com/chromium/chromium/main/net/http/transport_security_state_static.json
python3 -c "
import json,re,sys
d=json.loads(re.sub(r'^\s*//.*$','',open('pl.json').read(),flags=re.M))
print(sorted(e['name'] for e in d['entries'] if '.' not in e['name']))"
```

**Mail requires a real delivery test, and it must originate outside the tenant.** Records resolving correctly is not the same claim as mail arriving. If sender and recipient domains share a mail tenant (e.g. both on the same Microsoft 365 or Google Workspace org), messages route internally and never perform an external MX lookup — such a test proves nothing about the record you migrated. Send from an unrelated address.

Note that SMTP probing is often impossible from an agent sandbox: raw TCP may be blocked (port 25 hangs; `nc -z` fails even against known-open ports while `curl` works, indicating an HTTP-only proxy). Treat the mail test as a human step.

### 5. Transfer the registrar

Manual at the losing registrar, no API in most cases:

1. Transfer Lock **OFF**
2. Pull the **EPP/auth code**
3. Submit the transfer at the gaining registrar
4. **Approve the confirmation email** — this is the gate

**Check for a 60-day transfer lock before planning anything.** A prior transfer or a new registration locks the domain for 60 days — those are firm. A **registrant contact change** (name, organization, email) is the one to actually verify rather than assume: **registrar practice varies.** Porkbun documents that its registrant change triggers the material-change record and new-owner verification email but imposes **no** 60-day lock; other registrars do impose one absent a designated-agent opt-out. Confirm the specific registrar's behaviour and when contacts were last touched — especially after a recent "verify your details" exercise — instead of treating the lock as automatic in either direction.

**Leave auto-renew ON at the losing registrar.** Disabling it as a "clean up before leaving" precaution risks the domain lapsing into redemption if a transfer stalls. Worst case with it on is one unnecessary renewal charge — and the transfer's added year preserves that time anyway.

**With the approval email clicked, transfers complete in minutes, not the advertised 5–7 days.** That window is the ceiling for when the losing registrar is left to time out. Explicit approval collapses it.

Always **dry run first** if the API supports it. Confirm cost, funds, and any spend cap before spending.

### 6. Post-transfer verification

```bash
whois "$DOMAIN" | grep -iE "registrar:|domain status|registry expiry"
dig +short NS "$DOMAIN" @1.1.1.1     # nameservers should be unchanged
```

Check three things:

- **Nameservers survived.** Registry delegation normally persists across a registrar change, and this was measured to hold — but verify per domain and per TLD rather than assuming.
- **Transfer lock re-applied.** Gaining registrars typically set `clientTransferProhibited` and `clientDeleteProhibited` automatically. **Do not read lock state mid-provisioning** — there is a window where the registry shows the new registrar while the lock has not yet been applied, which reads as "unlocked" and prompts pointless manual work.
- **Auto-renew** matches what you had before.

**The registry is authoritative, not the gaining registrar's status field.** `whois` showed the new registrar while the registrar's own API still returned `DOMAIN_NOT_FOUND` for the same domain.

---

## Mail tenants

Mail is the part of a migration that fails silently and expensively, and the **tenant** owns most of these records, not the registrar. **Copy them verbatim.** A migration is the wrong time to also modernise them — one variable at a time. The exceptions that must *not* be copied are called out below.

### Microsoft 365 / Exchange Online

- MX target `<token>.mail.protection.outlook.com`, priority lower than any other MX. **Exchange Online does not support an MX TTL of 6 hours or more** (21,600s cap) — a longer TTL is both unsupported and slows the cutover.
- `autodiscover` → `autodiscover.outlook.com` (CNAME). SPF `v=spf1 include:spf.protection.outlook.com -all`. DKIM is **two CNAMEs**, `selector1._domainkey` and `selector2._domainkey`.
- Teams / Skype federation is an **SRV**: `_sipfederationtls._tcp`, port 5061, priority 100, weight 1, target `sipfed.online.lync.com`. Intune is CNAMEs — `enterpriseregistration` → `enterpriseregistration.windows.net`, `enterpriseenrollment` → `enterpriseenrollment-s.manage.microsoft.com`.
- **`msoid` is the exception to copy-verbatim: if the sweep finds one, do not recreate it.** Microsoft states an existing `msoid` CNAME is incompatible with current Microsoft 365 Apps and prevents activation. Same class as registrar parking records — harmless-looking in the old zone, actively harmful in the new one.
- **Only one SPF record is permitted, under a hard 10-DNS-lookup limit.** Migrations breach it by leaving the old provider's `include:` beside the new one. Merge to a single record and count the lookups — the failure is a permerror that presents as "SPF just stopped working".
- **Sovereign clouds use entirely different targets.** GCC High and DoD use `*.mail.protection.office365.us`, `autodiscover.office365.us` / `autodiscover-dod.office365.us`, and their own federation targets. Never carry commercial-cloud values into one.
- **If the domain runs inbound SMTP DANE, DNSSEC is load-bearing rather than decoration.** That configuration has its own MX — `<domain-with-dashes>.o-v1.mx.microsoft` at priority 20 — plus TLSA records Exchange Online provisions for you. Step 3's "remove DS before cutover" still applies mechanically, but treat re-enabling at the new provider as part of the migration, not an afterthought: `Disable-SmtpDaneInbound -DomainName <domain>` before, `Enable-DnssecForVerifiedDomain -DomainName <domain>` after (it returns the MX value to publish).

### MTA-STS — the record set that copying DNS does not fix

Check for this **before** planning a cutover; on an enforcing domain it converts the HTTPS gap in step 4 from a website problem into a mail outage.

- MTA-STS is **two artifacts**: the `_mta-sts.<domain>` TXT record, *and* a policy file served over HTTPS at `https://mta-sts.<domain>/.well-known/mta-sts.txt`. Copying the zone moves the TXT record and the `mta-sts` host record. **It does not move the file, and it does not move the certificate.**
- **In `mode: enforce`, senders refuse delivery when the policy cannot be honoured.** A newly activated zone's certificate provisions *after* activation — so the policy URL is unreachable during exactly the window when everything in DNS looks correct.
- The policy **pins MX hostnames**. Changing MX while the published policy still lists the old ones fails delivery from every enforcing sender.
- Policies cache for `max_age` (commonly a week), so senders keep enforcing a stale policy after DNS is fixed. **Any policy edit needs a new `id` in the TXT record** or senders do not refetch.
- Safe order: set `mode: testing`, migrate, verify, then restore `enforce` with a fresh `id`. Microsoft documents this same sequence for their own MX changes.
- Exchange Online does not host the policy on a customer's behalf — establish who does before assuming the file survives.
- `_smtp._tls` (TLS-RPT) is the instrument that reveals senders failing TLS. If it exists, read the reports after cutover instead of assuming success.

### Google Workspace

Google moved these docs: `support.google.com/a/answer/*` now 301s to `knowledge.workspace.google.com`.

- **MX is a single record, `smtp.google.com` at priority 1**, for tenants set up from 2023 onward. Earlier tenants have the five-record `aspmx.*` set, **which is still supported.** Google's own guidance: "If your email is working, no changes are required."
- **Do not consolidate a legacy `aspmx` set to `smtp.google.com` during the migration.** It is a legitimate change and a tempting cleanup, which is precisely why it belongs in a separate operation — otherwise a mail failure has two candidate causes.
- **DKIM is a TXT record at `google._domainkey`, not a CNAME.** This is the record an M365-shaped checklist misses: the name is absent from a Microsoft-derived wordlist, and a `CNAME`-only probe would not see it even if the name were present.
- SPF: `v=spf1 include:_spf.google.com ~all`. Same single-record and 10-lookup constraints as above.
- Service URLs are CNAMEs to `ghs.googlehosted.com` — typically `mail`, `calendar`, `drive`, `docs`, `sites`, `groups`. Protocol-pinned variants exist (`ghs4` IPv4-only, `ghs6` IPv6-only, `ghs46` dual-stack); **copy whichever the zone has rather than normalising to `ghs.googlehosted.com`**, since the variant is usually a deliberate workaround.
- **Domain-ownership verification must survive the move** or the tenant can drop the domain. It is either a TXT beginning `google-site-verification=` or a CNAME to `gv-<52 chars>.domainverify.googlehosted.com`. Both read as junk and get dropped.
- Admin password reset is a CNAME to `google.com`.
- On Cloudflare every `ghs.googlehosted.com` CNAME must be **DNS-only**. Proxied, it returns Cloudflare's IPs and the service URL breaks.

---

## Provider notes

**Read the file for both providers before step 0** — the one you are leaving and the one
you are entering. Each records only what that provider's docs get wrong or omit.

| Provider | File |
|---|---|
| Namecheap | `providers/namecheap.md` |
| Cloudflare (DNS) | `providers/cloudflare-dns.md` |
| Porkbun — API behaviour, and the MCP connector this skill uses | `providers/porkbun.md` |
| **Any provider not listed above** | `providers/unknown-provider.md` |

The symptoms these files explain are all in *Failure modes to check first* below, so a
trap still surfaces from the table even when the provider file was not read.

`unknown-provider.md` is the checklist to run against a registrar or DNS host this skill
has never covered. It asks the questions that a *named* provider has already failed —
whether the read API returns the whole zone, whether a write replaces or patches, what the
docs get numerically wrong. Answer them, then write the new provider file.

---

## Restricted-whois TLDs — `.dev`, `.app` and others

`whois` returns only `status: ACTIVE` — which reads like a failed lookup but is the complete answer. Use RDAP:

```bash
curl -sSL "https://rdap.org/domain/$DOMAIN" | python3 -m json.tool
```

RDAP gives registrar, status (`pending transfer`, `active`, `client transfer prohibited`), and expiry unambiguously.

**Use RDAP, not `whois`, for anything that polls.** Registry whois servers throttle repeated queries, and a throttled response is an empty or truncated body — so a `grep -q "clientTransferProhibited"` check reads "not locked" when the real answer is "no usable response". This produced a false "still unlocked after 55 minutes" report on domains that were in fact locked.

If you must poll whois, **assert you got a real response before interpreting its absence**:

```bash
w=$(whois "$DOMAIN" 2>&1)
[ "$(echo "$w" | wc -c)" -lt 500 ] && { echo "throttled/empty — retry"; continue; }
echo "$w" | grep -q clientTransferProhibited && echo locked || echo unlocked
```

General form of the same bug: **checking for a success string without distinguishing "absent" from "no answer"**. It applies equally to `dig +short` (cannot tell "no record" from "not yet propagated") and to any grep-based health check.

---

## Ordering and money

**Sequence domains by risk, not convenience.** Run a parked or otherwise worthless domain end-to-end first as a dry run. It exercises every step — permissions, staging, cutover, transfer, approval — where a failure costs nothing. Several of the findings above were caught exactly this way.

**Transfers add a year to the existing expiry** (ICANN, up to a 10-year cap). Transferring early wastes nothing; it converts the next renewal into the new registrar's rate. It also means expiry dates land a year out — check whether that already meets a target before buying extra years.

**If funding an account to the exact total, order expensive TLDs first.** A price movement then strands a cheap domain rather than an expensive one. Better: leave headroom.

**Dry run every billable call.** A cost mismatch, insufficient credit, or a spend-cap breach then surfaces as a clean pre-flight rejection instead of a partial state.

**Send an idempotency key on every billable call that supports one.** A timeout on a charge leaves you unable to tell whether it landed, and the retry is what actually double-charges. Porkbun honours `Idempotency-Key` for 24h; check for the equivalent before retrying any spend elsewhere. **The official Porkbun MCP attaches one to write tools itself**, so this is only your job when you call the REST API directly — which is the usual case for the other registrars in this skill.

---

## Failure modes to check first

| Symptom | Likely cause |
|---|---|
| Mail stops after a registrar transfer | DNS still delegated to the losing registrar, which stopped serving |
| Mail stops after a nameserver cutover | A record the registrar's API never reported (step 0 sweep) |
| MX records vanish after editing one unrelated record | Namecheap `setHosts` full-zone replace, fed by a `getHosts` read that omitted them |
| Namecheap email forwards configured but no mail | `EmailType` is not `FWD`, or the domain is on custom DNS — stored but inert |
| Porkbun email forwarding lost after a migration | No MCP tool reads it — the sweep never saw it; read it from the web panel |
| Mail rejected by *some* senders only, TLS errors in reports | MTA-STS in `enforce` — stale policy, unreachable policy host, or MX no longer matching `mx:` |
| DKIM fails verification, record looks present | TXT over 255 chars truncated rather than chunked by the new provider |
| Google Workspace DKIM missing entirely | `google._domainkey` is a **TXT**; a CNAME-only probe never saw it |
| Microsoft 365 Apps will not activate after migration | A legacy `msoid` CNAME was copied across — it must be dropped, not recreated |
| SPF permerror after migration | Two providers' `include:` in one record, over the 10-lookup limit |
| Autodiscover / federation / enrollment breaks | A CNAME left proxied instead of DNS-only |
| HTTPS fails but HTTP works, new zone | Certificate still provisioning — wait; fatal on HSTS-preloaded TLDs |
| HTTPS never provisions at all | A `CAA` record pinned to the old stack's CA is refusing the new one |
| Zone stuck pending | Delegation not published, wrong nameservers, or a stale DS record at the registrar |
| Zone creation returns a permission error | Needs zone-create scope; DNS-write alone is insufficient despite docs |
| Registrar API says domain not found post-transfer | Provisioning lag — check `whois`, which updates first |
| "Record missing" immediately after writing it | Edge propagation; re-query and read the dig header, not `+short` |
| Sweep found suspiciously few subdomains | crt.sh returned 502/404 and the CT pass never ran — assert HTTP 200 + valid JSON |
| AXFR appeared to succeed but yielded junk | `; Transfer failed.` counted as output; test for the SOA record instead |
| Porkbun MCP connects, but every authenticated call fails | Secret key set as `PORKBUN_SECRET_KEY`; the official server reads `PORKBUN_SECRET_API_KEY` |
| Porkbun tools missing, or fewer than 61 | Connector toggled **Disabled**, tools denied in its permissions list, or a look-alike unscoped `porkbun-mcp` package got installed instead |
| A billable call timed out, state unknown | Retry only with an idempotency key, or you double-charge |
| Renewal rejected with funds in the account | Monthly spend cap, a separate gate from credit |

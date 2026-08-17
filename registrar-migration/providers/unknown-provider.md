# Any provider with no file here

Use this when a migration touches a registrar or DNS host this skill has not covered.
Answer these questions, then write `providers/<name>.md` and add the symptoms to the
failure table in `SKILL.md`.

Every question below is here because a *named* provider failed it. The shapes repeat
across vendors; the specific field names do not.

## 1. Is the read API the whole zone?

- **Does the record list omit categories?** Look for separate endpoints covering email
  forwarding, URL redirects, and parking. Namecheap has three categories in two APIs:
  `URL` redirects are omitted from `items` but appear in `omittedRecords`, and
  email-forwarding records are omitted from `items`, `total` **and** `omittedRecords` —
  they live behind `getEmailForwarding` entirely.
- **Is there a count field that disagrees with the item count?** That gap is the tell when
  the provider is honest about omitting. Namecheap's `total` is.
- **Is any DNS-visible record generated from account state rather than stored?** Email
  forwarding is the usual one — Namecheap and Porkbun both publish real MX records that no
  record-list call returns. Porkbun's MCP has no tool for it at all.
- **Test:** diff the API's list against the step-0 `dig` sweep. Any name that resolves but
  the API never returned is this bug.

## 2. Does a write replace, or patch?

- **Full-zone replace or per-record edit?** Namecheap's `setHosts` replaces everything;
  its `setEmailForwarding` is a full-table replace too.
- **Combine the answer with question 1.** Incomplete read plus full replace equals silent
  deletion — the read-modify-write the API forces on you drops records it never showed
  you. This is the highest-severity trap found so far, and neither half looks dangerous
  alone. Always check the pair together.
- **Does a wrapper inherit the semantics?** An MCP tool, a Terraform resource or any
  convenience client sitting on a replace API inherits the replace. It will not warn you.
- **Does a full-replace nameserver write reject a no-op?** Namecheap returns a validation
  error rather than succeeding silently when you re-apply existing state.
- **Test on a worthless domain:** write one unrelated record, re-run the `dig` sweep, and
  compare record counts. Treat a shrinking count as an emergency stop.

## 3. What do the docs get numerically wrong?

- **Re-measure every rate limit.** Porkbun documents renewal attempts at 1 per 10s; the
  measured value is 1 per 1s. If the response carries live values, read those instead of
  pacing against the docs.
- **Is it one limit or two?** Porkbun gates registration and renewal on an attempt limit
  *and* a separate daily success limit. A portfolio job passes the first and hits the second.
- **Does a dry run consume budget?** Porkbun's does not, which makes rehearsal free.
- **Does a permission actually match its documentation?** Cloudflare's docs say
  `Zone DNS Edit` suffices for `POST /zones`. Measured false — it needs `Zone : Write`.

## 4. How many independent gates sit in front of a spend?

- **List them all.** Account credit, a monthly spend cap, the permission scope, the plan,
  and a per-domain API opt-in are separate gates. Porkbun's credit and monthly cap are
  independent — having the money does not mean the call is permitted.
- **Which field is the transfer price?** Not necessarily the headline one. Porkbun's
  top-level `price` can carry a first-year registration promo that transfers do not get.
- **Is there an idempotency key, and who sends it?** Porkbun honours one for 24h, and its
  official MCP attaches it for you. On a direct REST call it is your job.

## 5. What can you rehearse for free?

- **Sandbox, mock server, or dry run?** Establish this before anything else — it decides
  whether the whole migration can be rehearsed. Porkbun has all three.
- **Does the sandbox cover everything?** Porkbun's does not: hosting and email endpoints
  return `SANDBOX_UNSUPPORTED`, so those paths can only be exercised for real.
- **If there is none,** fall back to the rule in `SKILL.md` — run a parked or worthless
  domain end-to-end first.

## 6. What is the real blast radius of the credential?

- **Is the tool list the security boundary?** Often not. `mcp.cloudflare.com` exposes three
  generic tools, and `execute` reaches roughly 2,500 endpoints across billing and
  everything else. Never infer blast radius from tool names.
- **What per-key scoping exists?** Domain allowlist, source-IP allowlist, per-zone token
  restriction. Porkbun has the first two; Cloudflare tokens scope to named zones.
- **Can scoping be set before the resource exists?** This decides whether it works during
  an inbound transfer. Porkbun's domain allowlist accepts names, so it can. A per-domain
  opt-in toggle cannot — the domain must already be in the account.
- **OAuth or API token?** Both may offer per-permission granularity. OAuth usually gives up
  per-resource scoping, which only matters if the account holds unrelated resources.
- **Do consent-screen labels match the API permission names?** Cloudflare's do not.
- **Which scope spends money?** Exclude it unless you are buying. For Cloudflare that is
  the Registrar permissions.
- **Is there a per-operation risk annotation?** Porkbun marks every operation `safe` /
  `cost` / `destructive` / `reversible` / `requiresConfirmation`. Read it if it exists.

## 7. Which states are undocumented or misleading?

- **Undocumented status strings.** Porkbun returns `PROCTRANSFER`, rendered as "Transfer
  status unknown", which actually means the registry transfer finished.
- **Stored-but-inert configuration.** Namecheap accepts email forwards that never take
  effect when `EmailType` is not `FWD` — no error, no mail.
- **Does the losing registrar's API lie after a transfer out?** Namecheap's keeps listing
  the domain with stale expiry and status; only `autoRenew` flipping to `false` is
  reliable. **Never confirm a transfer from the losing registrar — use RDAP.**
- **Does an error name the thing it needs?** Cloudflare's zone-create failure names the
  exact permission. That is the good case; expect worse and log the raw error.

## 8. What is dashboard-only?

Anything that cannot be automated has to be sequenced by hand, so find it before planning
the run. At Namecheap the transfer lock and EPP code retrieval are both dashboard-only.

## 9. What does the provider change on its own?

- **Time-based deletion.** Cloudflare auto-deletes free-plan zones left pending over 28
  days, and re-adding one assigns a *new* nameserver pair — which invalidates any zone ID
  or nameserver you recorded.
- **Records that stop working on exit.** Namecheap parking records stop resolving once the
  domain leaves their DNS. Drop them rather than recreating them.
- **Does a create run a DNS scan?** Cloudflare's API zone creation does not, so the zone is
  empty until you populate it — unlike the dashboard.

## Recording what you find

Write `providers/<name>.md`, add a row to the provider table in `SKILL.md`, and add a
symptom row to *Failure modes to check first* for anything that fails silently. The table
is what makes a trap surface when nobody thought to open the file.

**Mark provenance on every claim.** Say whether it was measured or only read, and when.
An unverified claim that sits unmarked next to a measured one gets cited back later as a
reason, and one wrong belief becomes an hour.

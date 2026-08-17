# Namecheap

Read this before a migration that leaves or enters Namecheap.

Their docs return 403 to automated fetchers, so the checkable primary source is Namecheap's own `namecheap/terraform-provider-namecheap` repo on GitHub — first-party code and issues, readable with `gh`. Cited below where it settles something.

- **`dns_records_get` is not a complete zone view.** Two distinct omissions:
  - Proprietary `URL` redirect records are omitted from `items` but *are* counted in `total` and listed under `omittedRecords`. A record count that does not match the item count is this.
  - **Email-forwarding records (MX + SPF + apex A) are omitted from `items`, `total`, *and* `omittedRecords`.** They live behind a different API pair entirely — `domains.dns.getEmailForwarding` / `setEmailForwarding` — which is *why* a host-records call cannot see them. **Call `getEmailForwarding` as well; `getHosts` alone is structurally not the zone.**
- **One field does betray them: `EmailType` on the `getHosts` response.** `EmailType == "FWD"` means Namecheap email forwarding is active, so forwarding MX records exist in DNS even though no record list will show them. Namecheap's own provider reads exactly this field to warn that "mail will keep routing to the current MX targets" when it is not `FWD`. Read `EmailType` before concluding a zone has no mail.
- **`setHosts` replaces the entire zone — it is not a patch.** Namecheap engineers, on their own tracker: *"Our API `setHosts` requires to send back all existing records with(out) amended/created/removed one."* Any convenience wrapper (the MCP's `dns_records_save`, a Terraform `mode = "OVERWRITE"` resource) inherits this.
- **Those two facts compose into the worst trap here.** The API forces read-modify-write through `getHosts` → `setHosts`, and `getHosts` does not return the email-forwarding or URL-redirect records. **So a faithful read-modify-write silently deletes the records it was never shown.** Changing one unrelated A record can drop the MX set. Before any `setHosts`, reconcile against the step-0 `dig` sweep and `getEmailForwarding`, and treat a shrinking record count as an emergency stop.
- `setEmailForwarding` is likewise a **full-table replace**, per the provider's own source comment. Partial updates delete the rest.
- Nameservers *can* be set via API (`domain_set_nameservers`, `provider: "custom"`). Re-applying an existing state returns a validation error rather than a no-op.
- Transfer lock and EPP retrieval are **dashboard-only**.
- **Email forwarding requires Namecheap BasicDNS/FreeDNS**, so those MX records cannot follow the domain elsewhere — decide explicitly whether to replace them (e.g. Cloudflare Email Routing) or drop them. Two related failure modes, both first-party: on custom DNS `getHosts` **errors outright** rather than returning an empty list, and forwards configured while `EmailType != "FWD"` are stored account-side but **inert** — no error, no mail.
- Parking records (`www → parkingpage...`) stop resolving once the domain leaves their DNS. **Drop them; do not recreate them** at the new provider.
- **After a transfer out, their API keeps listing the domain with stale data** — old expiry, `lifecycleStatus: registered` — for some time. The only reliable tell is `autoRenew` flipping to `false`. **Never use the losing registrar's API to confirm a transfer completed.** Use `whois` / RDAP.

# registrar-migration

A [Claude Code](https://claude.com/claude-code) skill for moving domains between
registrars, moving DNS hosting, or doing both at once.

The hard part of a domain migration is not the steps. It is that the failures are
silent. Mail stops and nothing reports an error. A DKIM key is truncated rather than
rejected. A registrar API returns a record list that is missing live MX records, with no
field to say so. This skill exists to prepare for a migration, dry-run the migration, perform the migration, and validate the migration.

## What it covers

- **Ordering** — DNS hosting and the registrar are two separate moves. The skill fixes
  the order, because the order is the safety property.
- **Exhaustive record discovery** — a three-pass `dig` sweep that never trusts the
  registrar's API, with zone transfer and certificate transparency as discovery sources
  and a wordlist as the fallback.
- **Mail** — Microsoft 365, Google Workspace, MTA-STS, DKIM, SPF, DMARC, DNSSEC and CAA,
  including the records that must *not* be copied across.
- **Verification** — how to check a cutover without asking a public resolver, which
  serves stale answers and reads as failure.
- **Provider traps** — what each provider's documentation gets wrong or omits.

## Install

This skill is one directory inside a multi-skill repository, so clone the repository and
copy the directory you want:

```bash
git clone https://github.com/tziegmann/claude-skills.git
cp -R claude-skills/registrar-migration ~/.claude/skills/
```

Restart Claude Code. A running session builds its skill list at startup and does not pick
up a new skill until it restarts.

The skill then loads itself when you describe a migration — "transfer my domain", "move
DNS to Cloudflare", "will this break my email".

For a single project instead of every project, copy it into `.claude/skills/` inside that
project.

To update later, pull and copy again:

```bash
git -C claude-skills pull && cp -R claude-skills/registrar-migration ~/.claude/skills/
```

Sparse checkout is not worth it here. In cone mode `git sparse-checkout set` keeps every
file at the repository root as well as the directory you asked for, so it does not give
you a single skill on its own.

## Layout

```
SKILL.md                       the pipeline, mail tenants, failure table  (always loaded)
providers/porkbun.md           API behaviour and the official MCP connector
providers/namecheap.md
providers/cloudflare-dns.md
providers/unknown-provider.md  the checklist for a provider with no file yet
```

`SKILL.md` holds everything that applies to any migration. The provider files load only
when a migration touches that provider, so a job that never sees Namecheap never pays for
Namecheap's notes.

## Why the provider files are short

They contain only what a provider's documentation gets wrong or leaves out. Anything the
docs state correctly is not repeated here — read the docs.

Some examples of what that means in practice:

- Namecheap's `setHosts` replaces the whole zone, and `getHosts` does not return the
  email-forwarding records. The read-modify-write that the API forces on you therefore
  deletes records it never showed you.
- Cloudflare's documentation says `Zone DNS Edit` is enough to create a zone. It is not.
- Porkbun documents a renewal rate limit of one per ten seconds. The measured value is one
  per second.

## Adding a provider

Open `providers/unknown-provider.md`. It asks the questions that a named provider has
already failed — whether the read API returns the whole zone, whether a write replaces or
patches, how many separate gates sit in front of a spend. Answer them against the new
provider, write `providers/<name>.md`, add a row to the table in `SKILL.md`, and add a
symptom row to *Failure modes to check first*.

That last step matters most. The failure table is always loaded, so a trap listed there
still surfaces for someone who never opened the provider file.

## Provenance

Every claim in this skill was measured or read from a primary source, and the ones that
contradict a vendor's own documentation say so. Claims that were not verified are marked
as unverified.

Please keep that convention if you extend it. An unmarked guess sitting beside a measured
finding gets quoted back later as a reason, and it costs somebody an afternoon.

## License

MIT — see [LICENSE](LICENSE).

# claude-skills

[Claude Code](https://claude.com/claude-code) skills that are intended to be shared and used by the community.

A skill is a folder with a `SKILL.md` in it. Claude Code reads every skill's name and
description at startup, then loads the body only when the work matches.

## Skills

| Skill | What it does |
|---|---|
| [registrar-migration](registrar-migration/) | Move domains between registrars and DNS hosts without a silent mail outage. Covers cutover ordering, exhaustive record discovery, Microsoft 365 and Google Workspace, MTA-STS, DNSSEC and CAA, and the traps in each provider's API. |

## Install

### Claude Desktop

Download the skill's `.zip` from [Releases](../../releases), then in the app:

**Settings → Skills → Add → Upload a skill**, and choose the file.

The upload accepts a zip only, and the zip must contain the skill folder at its top level
— `registrar-migration/SKILL.md`, not a bare `SKILL.md`. The release files are built that
way. If you make your own, see *Building a release* below.

### Claude Code

Clone the repository, then copy the skills you want:

```bash
git clone https://github.com/tziegmann/claude-skills.git
cp -R claude-skills/registrar-migration ~/.claude/skills/
```

Restart Claude Code afterwards. A running session builds its skill list at startup and
does not see a new skill until it restarts.

Use `~/.claude/skills/` to make a skill available everywhere, or `.claude/skills/` inside
a project to limit it to that project.

Each skill folder has its own README with anything specific to it.

## Working on a skill

This repository is the working copy. `~/.claude/skills/` is where Claude Code actually
loads from, so the two are separate and you copy between them.

Edit here, then install to test:

```bash
cp -R registrar-migration ~/.claude/skills/
```

If you edit the installed copy instead, copy it back before you commit, and check the two
agree:

```bash
diff -rq registrar-migration ~/.claude/skills/registrar-migration
```

To add a new skill, put the folder here and add a row to the table above.

## Building a release

Validate first. The upload rejects a bad skill with a short message and no line
number, so it is cheaper to catch it here:

```bash
SKILL=registrar-migration
python3 scripts/validate-skill.py "$SKILL"
```

It checks the rules the upload actually enforces: one `SKILL.md` at the top of the folder,
a name under 64 characters that matches the folder, and a description under 1024
characters with **no angle brackets**. That last one is the easy mistake — a placeholder
such as `move domains to <registrar>` reads as an XML tag and the upload refuses it. This
happened to v1.0.0.

Then build the zip with `git archive`, from a commit:

```bash
git archive --format=zip HEAD "$SKILL" -o "$SKILL.zip"
```

`git archive` reads the tree from the commit, so
uncommitted work in progress cannot leak into a release. It puts the skill folder at the
top level, which is what the upload needs. And its output is byte-identical between runs
of the same commit, so anyone can rebuild the artifact and compare checksums.

Archive a **commit**, not a tree. `HEAD:registrar-migration` also works and gives the same
files, but a tree carries no commit date, so git stamps the entries with the wall-clock
time of the build instead — which loses reproducibility for no benefit.

Then publish, and record the checksum so the artifact is verifiable:

```bash
shasum -a 256 "$SKILL.zip"
gh release create "v1.0.0" "$SKILL.zip" --title "$SKILL v1.0.0" --generate-notes
```

Before publishing, confirm the archive holds what you expect and nothing else:

```bash
unzip -Z1 "$SKILL.zip"                        # file list
zipinfo -v "$SKILL.zip" | grep -c 0x7875      # must print 0
```

## License

MIT — see [LICENSE](LICENSE).

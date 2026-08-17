#!/usr/bin/env python3
"""Check a skill folder against the rules the Claude skill upload enforces.

Usage:
    python3 scripts/validate-skill.py registrar-migration

Run this before building a release. The upload rejects a skill with a terse
message and no line number, so catching it here saves a round trip. Every rule
below exists because the upload enforces it, not because it is good style.
"""

import re
import sys
from pathlib import Path

NAME_MAX = 64
DESCRIPTION_MAX = 1024
COMPATIBILITY_MAX = 500


def fail(message, remedy):
    print(f"FAIL  {message}")
    print(f"      remedy: {remedy}")
    return 1


def validate(folder: Path) -> int:
    errors = 0

    if not folder.is_dir():
        return fail(f"{folder} is not a directory", "pass the skill folder, not a file")

    # The upload wants exactly one SKILL.md, at the top of the skill folder.
    # A stray second one (a copy, or a bundled doc named SKILL.md) is rejected.
    found = sorted(p for p in folder.rglob("SKILL.md"))
    expected = folder / "SKILL.md"
    if expected not in found:
        return fail(f"no SKILL.md at {expected}",
                    "every skill needs SKILL.md at the top of its folder")
    if len(found) > 1:
        extra = ", ".join(str(p) for p in found if p != expected)
        errors += fail(f"{len(found)} SKILL.md files found; only one is allowed",
                       f"rename or remove: {extra}")

    text = expected.read_text()
    if not text.startswith("---"):
        return fail("SKILL.md does not open with YAML frontmatter",
                    "the first line must be exactly ---")

    parts = text.split("---", 2)
    if len(parts) < 3:
        return fail("frontmatter is not closed",
                    "add a closing --- after the metadata block")
    frontmatter = parts[1]

    fields = {}
    for match in re.finditer(
        r"^([a-z_]+):\s*(.*?)(?=\n[a-z_]+:|\Z)", frontmatter, re.S | re.M
    ):
        fields[match.group(1)] = " ".join(match.group(2).split())

    for required in ("name", "description"):
        if not fields.get(required):
            errors += fail(f"frontmatter has no {required}",
                           f"add a {required}: line to the frontmatter")

    name = fields.get("name", "")
    if name and len(name) > NAME_MAX:
        errors += fail(f"name is {len(name)} characters, over the {NAME_MAX} limit",
                       "shorten the name")
    if name and name != folder.name:
        errors += fail(f"name is {name!r} but the folder is {folder.name!r}",
                       "make them match, or the installed skill is hard to find")

    description = fields.get("description", "")
    # This is the one that is easy to hit by accident: an angle-bracket
    # placeholder such as "move domains to <registrar>" reads as an XML tag.
    brackets = re.findall(r"<[^>]*>|[<>]", description)
    if brackets:
        errors += fail(
            f"description contains angle brackets: {', '.join(sorted(set(brackets)))}",
            "the upload reads them as XML tags — reword without < or >, "
            'e.g. "move domains to another registrar"',
        )
    if len(description) > DESCRIPTION_MAX:
        errors += fail(
            f"description is {len(description)} characters, over the {DESCRIPTION_MAX} limit",
            "trim the description",
        )

    compatibility = fields.get("compatibility", "")
    if len(compatibility) > COMPATIBILITY_MAX:
        errors += fail(
            f"compatibility is {len(compatibility)} characters, "
            f"over the {COMPATIBILITY_MAX} limit",
            "trim the compatibility field",
        )

    if errors == 0:
        print(f"OK    {folder}/SKILL.md")
        print(f"      name        {len(name)}/{NAME_MAX} characters")
        print(f"      description {len(description)}/{DESCRIPTION_MAX} characters, "
              "no angle brackets")
    return errors


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(1 if validate(Path(sys.argv[1])) else 0)

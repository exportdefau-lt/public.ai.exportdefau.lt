#!/usr/bin/env python3
"""Compare every changed skill in a git checkout with a base commit, as Markdown for the trim report.

Shows sizes and descriptions before and after, and the code that is gone from the whole skill:
text moved to a reference file is not reported as lost. --lines adds the other lost lines.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from skill_inventory import CONFIG, REPO_SKILL_ROOTS, collect_repo_skills, parse_frontmatter, read_text, reference_words

FENCE = re.compile(r"^\s*(```|~~~)")
SPAN = re.compile(r"`([^`\n]+)`")


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True).stdout


def names(root, command, *args):
    # -z: without it git quotes a path with a non-ASCII character.
    return [name for name in git(root, command, "-z", *args).decode().split("\0") if name]


def changed_skills(root, base):
    """Skill folders with a change against the base, untracked files included."""
    changed = names(root, "diff", "--no-renames", "--name-only", base) \
        + names(root, "ls-files", "--others", "--exclude-standard")
    folders = set()
    for name in changed:
        for skill_root in REPO_SKILL_ROOTS:
            rest = name.removeprefix(skill_root + "/")
            if rest != name and "/" in rest:
                folders.add(f"{skill_root}/{rest.split('/')[0]}")
    return sorted(folders)


def base_texts(root, base, folder):
    texts = {}
    for name in names(root, "ls-tree", "-r", "--name-only", base, "--", folder + "/"):
        try:
            texts[name.removeprefix(folder + "/")] = git(root, "show", f"{base}:{name}").decode()
        except UnicodeDecodeError:
            continue
    return texts


def work_texts(root, folder):
    # Git's list, not the disk: ignored files such as caches are not part of the skill.
    listed = names(root, "ls-files", "--cached", "--others", "--exclude-standard", "--", folder + "/")
    return {name.removeprefix(folder + "/"): read_text(root / name) for name in listed if (root / name).is_file()}


def squash(text):
    return " ".join(text.split())


def split_code(text):
    """Return (code, prose): backtick spans plus fenced lines, and the remaining lines."""
    code, prose, fenced = [], [], False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif fenced:
            code.append(squash(line))
        else:
            code += [squash(span) for span in SPAN.findall(line)]
            prose.append(squash(line))
    return code, prose


def lost(items, new):
    """Items that appear nowhere in the new text; a match inside a longer word does not count."""
    gone = []
    for item in dict.fromkeys(items):
        if re.search(r"\w", item) and not re.search(rf"(?<!\w){re.escape(item)}(?!\w)", new):
            gone.append(item)
    return gone


def sizes(texts):
    fields, _, body = parse_frontmatter(texts.get("SKILL.md", ""))
    description = fields.get("description", "")
    return description, [len(description.split()), len(body.split()), reference_words(texts)]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", nargs="?", type=Path, default=CONFIG, help="git checkout, default the config")
    parser.add_argument("--base", default="HEAD", help="compare with the merge base of this ref and HEAD")
    parser.add_argument("--lines", action="store_true", help="also list lost lines outside code")
    args = parser.parse_args()
    try:
        root = Path(git(args.repo.expanduser(), "rev-parse", "--show-toplevel").decode().strip())
        # The merge base, so commits that landed on the base branch later do not show as changes.
        base = git(root, "merge-base", args.base, "HEAD").decode().strip()
    except subprocess.CalledProcessError as error:
        print(error.stderr.decode().strip() or f"no merge base with {args.base}", file=sys.stderr)
        return 1

    vendored = {folder.relative_to(root).as_posix()
                for _, source, folder, _ in collect_repo_skills(root) if source == "vendored"}
    rows, details = [], []
    for folder in changed_skills(root, base):
        old, new = base_texts(root, base, folder), work_texts(root, folder)
        if "SKILL.md" not in old and "SKILL.md" not in new:
            continue
        name = folder.split("/")[-1]
        (before, old_sizes), (after, new_sizes) = sizes(old), sizes(new)
        note = "removed" if "SKILL.md" not in new else "new, lost text not checked" if "SKILL.md" not in old else \
            "vendored, do not edit" if folder in vendored else "-"
        cells = [str(a) if a == b else f"{a} → {b}" for a, b in zip(old_sizes, new_sizes)]
        rows.append(f"| {name} | {' | '.join(cells)} | {note} |")
        if note.startswith(("removed", "new")):
            if before:
                details.append(f"## {name}\n\nDescription before: {before}")
            continue
        parts = []
        if before != after:
            parts.append(f"Description before: {before}\n\nDescription after: {after}")
        code, prose = [], []
        for file, text in old.items():
            if file.endswith(".md"):
                found = split_code(parse_frontmatter(text)[2])
                code += found[0]
                prose += found[1]
        everything = squash("\n".join(new.values()))
        gone = lost(code, everything)
        if gone:
            # Double backticks: a fenced line can hold a backtick itself.
            parts.append("Lost code:\n\n" + "\n".join(f"- `` {item} ``" for item in gone))
        if args.lines and (gone := lost(prose, everything)):
            parts.append("Lost lines:\n\n" + "\n".join(f"- {item}" for item in gone))
        if parts:
            details.append(f"## {name}\n\n" + "\n\n".join(parts))
    if not rows:
        print(f"No changed skills in {root} since {base[:7]}")
        return 0
    print(f"Changed skills in {root} since {base[:7]}\n")
    print("| skill | desc words | body words | reference words | note |\n|---|---|---|---|---|")
    print("\n".join(rows))
    for detail in details:
        print(f"\n{detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

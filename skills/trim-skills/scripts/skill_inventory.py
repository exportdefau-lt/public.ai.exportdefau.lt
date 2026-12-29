#!/usr/bin/env python3
"""List every installed skill with its context cost, load status, usage and description flags.

Reads CLAUDE_CONFIG_DIR (or ~/.claude) for skills and settings, or a repository's skill
folders with --repo. Usage comes from the transcripts in that config, plus those of each
--usage-from. With --deps it lists the files that name each skill instead.
Stdlib only, so it runs without installing anything.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
COMMAND = re.compile(r"<command-name>/?([\w:.-]+)</command-name>")
# Three or more quoted phrases: a trigger list the "Use when" pattern replaces.
QUOTED = re.compile(r'["“][^"”]{1,60}["”]')
# Paths a body can point at: config paths, the skill's own subfolders and relative Markdown links.
# Other home paths are skipped: they are mostly files a step creates, such as ~/Downloads/x.json.
# A link target without a dot or slash, such as (link), is a placeholder.
BODY_PATH = re.compile(r"(~/\.claude[\w./-]*|(?<![\w/.~-])(?:scripts|references|assets)/[\w./-]+"
                       r"|\]\((?!\w+:|#)([^)\s#]*[./][^)\s#]*)\))")
# YAML drops the rest of an unquoted value from here on.
COMMENT = re.compile(r"\s#")
# The docs: description plus when_to_use is cut at 1,536 characters, set by skillListingMaxDescChars.
DESC_CAP = 1536
REPO_SKILL_ROOTS = (".agents/skills", ".claude/skills", "skills")
CONFIG_DEP_ROOTS = ("hooks", "skills", "rules", "agents", "scripts", "output-styles", "CLAUDE.md", "settings.json")


def parse_frontmatter(text):
    """Return (fields, raw_values, body) for a SKILL.md. Handles quotes, >/| blocks and wrapped values."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, {}, text
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return {}, {}, ""
    fields, raw = {}, {}
    i = 1
    while i < end:
        match = re.match(r"^([\w-]+):\s*(.*)$", lines[i])
        i += 1
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        block = []
        while i < end and (not lines[i].strip() or lines[i][:1] in (" ", "\t")):
            block.append(lines[i].strip())
            i += 1
        block = [part for part in block if part]
        if value[:1] in (">", "|"):
            raw[key] = value
            value = (" " if value[0] == ">" else "\n").join(block)
        else:
            raw[key] = value = " ".join(filter(None, [value, *block]))
            if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
                quote = value[0]
                value = value[1:-1].replace("\\\"" if quote == "\"" else "\'\'", quote)
            elif value[:1] not in ("\"", "'"):
                value = COMMENT.split(value)[0]
        fields[key] = value
    return fields, raw, "\n".join(lines[end + 1:])


def missing_paths(body, *folders):
    """Paths in the text that do not exist; a relative one may resolve against any of the folders."""
    missing = []
    for match in BODY_PATH.finditer(body):
        ref = (match.group(2) or match.group(1)).rstrip(".,;:")
        paths = [Path(ref).expanduser()] if ref.startswith("~") else [folder / ref for folder in folders]
        if not any(path.exists() for path in paths) and ref not in missing:
            missing.append(ref)
    return missing


def read_text(path):
    """The text of a file, or "" for a binary or unreadable one."""
    try:
        return path.read_text()
    except (OSError, ValueError):
        return ""


def skill_texts(folder):
    """Text of every file in the skill, keyed by its path relative to the skill folder."""
    return {path.relative_to(folder).as_posix(): read_text(path)
            for path in sorted(folder.rglob("*")) if path.is_file() and "__pycache__" not in path.parts}


def reference_words(texts):
    return sum(len(text.split()) for name, text in texts.items() if name.endswith(".md") and name != "SKILL.md")


def reference_flags(texts, folder):
    """Broken paths in the reference files, and reference files that no other file of the skill names."""
    flags = []
    for name, text in texts.items():
        if not name.endswith(".md") or name == "SKILL.md":
            continue
        flags += [f"missing-path {ref} in {name}" for ref in missing_paths(text, folder, (folder / name).parent)]
        stem = re.compile(rf"(?<![\w-]){re.escape(Path(name).stem)}(?![\w-])")
        if name.startswith("references/") and not any(
                stem.search(other) for key, other in texts.items() if key != name):
            flags.append(f"orphan {name}")
    return flags


def flags_for(description, raw, cap=DESC_CAP):
    flags = []
    if len(description) > cap:
        flags.append("over-cap")
    if raw[:1] not in ("\"", "'", ">", "|") and ": " in raw:
        flags.append("unquoted-colon")
    if raw[:1] not in ("\"", "'", ">", "|") and COMMENT.search(raw):
        flags.append("unquoted-hash")
    if len(QUOTED.findall(description)) >= 3:
        flags.append("quoted-triggers")
    return flags


def load_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def plugin_skill_dirs(root):
    """A plugin lists its skills in plugin.json, or keeps them in skills/*/."""
    manifest = load_json(root / ".claude-plugin" / "plugin.json")
    listed = manifest.get("skills")
    if isinstance(listed, list):
        dirs = [root / entry for entry in listed]
    else:
        dirs = sorted(path.parent for path in root.glob("skills/*/SKILL.md"))
    return manifest.get("name") or root.name, [d for d in dirs if (d / "SKILL.md").is_file()]


def collect_skills(enabled):
    skills = []  # (full_name, source, skill_dir, plugin_off)
    for path in sorted((CONFIG / "skills").glob("*/SKILL.md")):
        source = "vendored" if (path.parent / "UPSTREAM.json").is_file() else "own"
        skills.append((path.parent.name, source, path.parent, False))
    installed = load_json(CONFIG / "plugins" / "installed_plugins.json").get("plugins", {})
    for key, entries in sorted(installed.items()):
        for entry in entries[:1]:
            name, dirs = plugin_skill_dirs(Path(entry["installPath"]))
            skills += [(f"{name}:{d.name}", "plugin", d, enabled.get(key) is False) for d in dirs]
    for root in sorted((CONFIG / "plugins" / "synced").glob("*/*/")):
        if not (root / "skills").is_dir():
            continue
        name, dirs = plugin_skill_dirs(root)
        off = enabled.get(f"{name}@synced") is False
        skills += [(f"{name}:{d.name}", "synced", d, off) for d in dirs]
    return skills


def collect_repo_skills(repo):
    """A repository's skills once each; a lock file or UPSTREAM.json marks a copy of someone else's."""
    locked = load_json(repo / "skills-lock.json").get("skills", {})
    skills, seen = [], set()
    for root in REPO_SKILL_ROOTS:
        for path in sorted((repo / root).glob("*/SKILL.md")):
            folder = path.parent
            if folder.resolve() in seen:
                continue
            seen.add(folder.resolve())
            vendored = folder.name in locked or (folder / "UPSTREAM.json").is_file()
            skills.append((folder.name, "vendored" if vendored else "repo", folder, False))
    return skills


def git(folder, *args):
    try:
        return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True).stdout
    except OSError:
        return ""


def dependencies(skills, base, repo):
    """Files outside a skill that name it, per editable skill."""
    if repo:
        # -z: without it git quotes a path with a non-ASCII character.
        paths = [base / name for name in git(base, "ls-files", "-z").split("\0") if name]
    else:
        paths = []
        for root in CONFIG_DEP_ROOTS:
            paths += [base / root] if (base / root).is_file() else sorted((base / root).rglob("*"))
    texts = {path.resolve(): (path, read_text(path)) for path in paths
             if path.is_file() and "__pycache__" not in path.parts}
    for name, source, folder, _ in skills:
        if source not in ("own", "repo"):
            continue
        # A one-word name such as "context" is also plain English, so it needs a marker in front.
        before = r"(?<![\w-])" if "-" in name else r"(?<=[/`\"':@])"
        pattern = re.compile(rf"{before}{re.escape(name)}(?![\w-])")
        home = folder.resolve()
        yield name, [path.relative_to(base).as_posix() for real, (path, text) in texts.items()
                     if home not in real.parents and pattern.search(text)]


def local_date(timestamp):
    """Transcripts stamp in UTC; a run after midnight local time must count as that day."""
    if not timestamp:
        return ""
    try:
        return datetime.datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError:
        return timestamp[:10]


def added_dates(skills):
    """Date each own or repo SKILL.md entered git, so a new skill's 0 uses are not read as disuse."""
    # resolve(): a second config can link its skills to the first one, where git knows them.
    folders = {folder: folder.resolve() for _, source, folder, _ in skills if source not in ("plugin", "synced")}
    known = {}
    for parent in {real.parent for real in folders.values()}:
        # R too: a renamed skill (ship to ship-pr) starts counting uses under its new name.
        out = git(parent, "log", "--relative", "--diff-filter=AR", "--format=%as", "--name-only", "--", "*/SKILL.md")
        day = ""
        for line in out.splitlines():
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", line):
                day = line
            elif line.count("/") == 1:
                # git log runs newest first, so the last write is the first addition.
                known[parent / line.split("/")[0]] = day
    return {folder: known[real] for folder, real in folders.items() if real in known}


def collect_usage(configs):
    """Count Skill tool calls and typed /commands per name, with the last date and the window start."""
    counts, last, oldest, files, seen = {}, {}, None, 0, set()
    # resolve(): the same config named twice must count once.
    for config in {config.expanduser().resolve() for config in configs}:
        for path in config.glob("projects/*/*.jsonl"):
            # A session in a scratchpad repo is a skill test run, not real use.
            if "-scratchpad-" in path.parent.name:
                continue
            files += 1
            stamp = datetime.date.fromtimestamp(path.stat().st_mtime)
            for line in path.open(errors="replace"):
                if '"Skill"' not in line and "<command-name>" not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                # A resumed session copies the earlier lines into its own file.
                if entry.get("uuid") in seen:
                    continue
                if entry.get("uuid"):
                    seen.add(entry["uuid"])
                when = local_date(entry.get("timestamp"))
                if when and (oldest is None or when < oldest):
                    oldest = when
                for name in names_in(entry):
                    counts[name] = counts.get(name, 0) + 1
                    last[name] = max(last.get(name, ""), when or stamp.isoformat())
    return counts, last, oldest, files


def names_in(entry):
    message = entry.get("message") or {}
    content = message.get("content")
    if entry.get("type") == "assistant" and isinstance(content, list):
        for block in content:
            if block.get("type") == "tool_use" and block.get("name") == "Skill":
                yield str((block.get("input") or {}).get("skill", "")).lstrip("/")
    elif entry.get("type") == "user":
        text = content if isinstance(content, str) else ""
        if isinstance(content, list):
            text = " ".join(b.get("text", "") for b in content if b.get("type") == "text")
        # A typed command opens the message with these tags; quoted ones elsewhere do not count.
        match = COMMAND.search(text)
        if match and text.lstrip().startswith(("<command-message>", "<command-name>")):
            yield match.group(1)


def is_personal(source):
    return source not in ("plugin", "synced")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", metavar="skill", help="show only these skills, and their folders")
    parser.add_argument("--repo", type=Path, help="list the skills of this repository instead of the config")
    parser.add_argument("--deps", action="store_true", help="list the files that name each own or repo skill")
    parser.add_argument("--usage-from", type=Path, action="append", default=[], metavar="CONFIG",
                        help="also count the uses in this config folder; repeatable")
    args = parser.parse_args()
    base = args.repo.expanduser().resolve() if args.repo else CONFIG
    settings = load_json(CONFIG / "settings.json")
    # Overrides belong to one user, so they say nothing about a repository's skills.
    overrides = {} if args.repo else settings.get("skillOverrides", {})
    enabled = settings.get("enabledPlugins", {})
    skills = collect_repo_skills(base) if args.repo else collect_skills(enabled)
    if args.repo and not skills:
        print(f"No skills in {base}: looked in {', '.join(REPO_SKILL_ROOTS)}", file=sys.stderr)
        return 1
    # A plugin skill also answers to its name without the prefix.
    wanted = {full for full, *_ in skills if not args.names or {full, full.split(":")[-1]} & set(args.names)}
    unknown = [name for name in args.names if not any(name in (full, full.split(":")[-1]) for full in wanted)]
    if unknown:
        print(f"No skill named {', '.join(unknown)} in {base}", file=sys.stderr)
        return 1
    if args.deps:
        for name, files in dependencies([skill for skill in skills if skill[0] in wanted], base, args.repo):
            print(f"{name}: {', '.join(files) or '-'}")
        return 0
    counts, last, oldest, files = collect_usage([CONFIG, *args.usage_from])
    added = added_dates(skills)
    own_names = {name for name, source, _, _ in skills if is_personal(source)}
    cap = settings.get("skillListingMaxDescChars", DESC_CAP)
    parsed = {full: parse_frontmatter((folder / "SKILL.md").read_text(errors="replace"))
              for full, _, folder, _ in skills}
    # Own skills, or those of one repository, share one command namespace; plugin skills carry their plugin prefix.
    commands = [parsed[full][0].get("name") or full for full, source, _, _ in skills
                if is_personal(source)]
    clashes = {name for name in commands if commands.count(name) > 1}

    print(f"{'Repository' if args.repo else 'Config'}: {base}")
    print(f"Usage window: {files} transcripts since {oldest or 'unknown'}")
    print()
    print("| skill | source | status | desc words | desc tokens | body words | reference words | used | last used | added | flags |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    listed = []
    for full, source, folder, plugin_off in skills:
        fields, raw, text = parsed[full]
        personal = is_personal(source)
        texts = skill_texts(folder)
        body = len(text.split())
        bare = full.split(":")[-1]
        description = fields.get("description", "")
        if plugin_off:
            status = "off"
        # The docs: "Plugin skills are not affected by skillOverrides."
        elif personal and full in overrides:
            status = overrides[full]
        elif fields.get("disable-model-invocation", "").lower() == "true":
            status = "user-invoked"
        else:
            status = "listed"
        words, tokens = len(description.split()), round(len(description) / 4)
        names = {full}
        if full != bare and bare not in own_names:
            names.add(bare)
        if args.repo:
            # The repository may also reach the user as a plugin, under a prefix.
            names |= {name for name in counts if name.split(":")[-1] == bare}
        used = sum(counts.get(name, 0) for name in names)
        when = max(last.get(name, "") for name in names)
        listing = " ".join(filter(None, [description, fields.get("when_to_use", "")]))
        flags = flags_for(listing, raw.get("description", ""), cap)
        if "description" not in fields:
            flags.append("no-description")
        # Usage counts under the folder name, so a different name undercounts it.
        if fields.get("name", folder.name) != folder.name:
            flags.append("name-mismatch")
        if personal and (fields.get("name") or full) in clashes:
            flags.append("duplicate-name")
        flags += [f"missing-path {ref}" for ref in missing_paths(text, folder)]
        if source in ("own", "repo"):
            flags += reference_flags(texts, folder)
        if full in wanted:
            print(f"| {full} | {source} | {status} | {words} | {tokens} | {body} | {reference_words(texts)} | {used} | {when or '-'} | {added.get(folder, '-')} | {', '.join(flags) or '-'} |")
        if status == "listed":
            listed.append((words, tokens))
    print()
    if args.names:
        for full, _, folder, _ in skills:
            if full in wanted:
                print(f"{full}: {folder}")
    print(f"Listed in every session: {len(listed)} skills, {sum(w for w, _ in listed)} description words, "
          f"about {sum(t for _, t in listed)} tokens")
    for key in sorted(set(overrides) - own_names):
        print(f"override without a skill: {key} = {overrides[key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

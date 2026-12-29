#!/usr/bin/env python3
"""Test skill_inventory.py offline against a fake HOME with skills, a plugin, settings and transcripts."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skill_inventory.py")
failures = []


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def row(out, name):
    for line in out.splitlines():
        if line.startswith(f"| {name} |"):
            return [cell.strip() for cell in line.strip("|").split("|")]
    return None


def assistant_skill(skill, when):
    return {"type": "assistant", "timestamp": when, "message": {"content": [
        {"type": "tool_use", "name": "Skill", "input": {"skill": skill}}]}}


def typed_command(name, when):
    return {"type": "user", "timestamp": when, "message": {
        "content": f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>"}}


tmp = tempfile.mkdtemp(prefix="skill-inventory-")
try:
    config = os.path.join(tmp, ".claude")
    skills = os.path.join(config, "skills")
    write(f"{skills}/quoted/SKILL.md", '---\nname: quoted\ndescription: "Does X: then Y."\n---\nBody\nline\n')
    write(f"{skills}/folded/SKILL.md",
          "---\nname: folded\ndescription: >\n  Folds two\n  lines here.\nother: x\n---\nBody\n")
    write(f"{skills}/broken/SKILL.md",
          f'---\nname: broken\ndescription: Fix it: say "a", "b" or "c" now.\n---\n')
    write(f"{skills}/manual/SKILL.md",
          "---\nname: manual\ndescription: Typed by hand.\ndisable-model-invocation: true\n---\n")
    write(f"{skills}/hidden/SKILL.md", "---\nname: hidden\ndescription: Only the name loads.\n---\n")
    # The new skills are user-invoked, so check K keeps its count of listed skills.
    manual = "disable-model-invocation: true\n"
    write(f"{skills}/long/SKILL.md",
          f"---\nname: long\ndescription: {'a' * 1000}\nwhen_to_use: {'b' * 600}\n{manual}---\n")
    write(f"{skills}/renamed/SKILL.md", f"---\nname: manual\ndescription: Same command.\n{manual}---\n")
    write(f"{skills}/paths/scripts/run.py", "")
    write(f"{skills}/paths/SKILL.md", f"---\nname: paths\ndescription: Points at files.\n{manual}---\n"
          "Run `python3 scripts/run.py`, read references/gone.md, see [notes](notes.md),\n"
          "[docs](https://example.com/x.md) and ~/.claude/skills/quoted/SKILL.md, not ~/.claude/nope.md.\n"
          "Placeholders and created files are skipped: [title](link), ~/Downloads/new.json.\n")

    write(f"{skills}/hashed/SKILL.md",
          f"---\nname: hashed\ndescription: Watches\n  the channel #support for bugs.\n{manual}---\n")
    write(f"{skills}/copied/SKILL.md", f"---\nname: copied\ndescription: From upstream.\n{manual}---\n")
    write(f"{skills}/copied/UPSTREAM.json", "{}")
    write(f"{skills}/copied/references/loose.md", "Nothing names this file.\n")
    write(f"{config}/rules/r.md", "Read `quoted` first. A folded map, broken-link and unquoted text are no hits.\n")

    plugin = os.path.join(tmp, "cache", "pkg")
    write(f"{plugin}/.claude-plugin/plugin.json", json.dumps({"name": "pkg"}))
    write(f"{plugin}/skills/tool/SKILL.md", "---\nname: tool\ndescription: Plugin tool.\n---\n")
    write(f"{config}/plugins/installed_plugins.json", json.dumps(
        {"version": 2, "plugins": {"pkg@market": [{"installPath": plugin}]}}))
    write(f"{config}/settings.json", json.dumps({
        "skillOverrides": {"hidden": "name-only", "gone": "off", "tool": "name-only"},
        "enabledPlugins": {"pkg@market": False}}))

    transcripts = os.path.join(config, "projects", "-proj")
    lines = [assistant_skill("quoted", "2026-07-01T10:00:00Z"),
             typed_command("quoted", "2026-08-02T10:00:00Z"),
             assistant_skill("pkg:tool", "2026-08-03T10:00:00Z"),
             # A quoted command inside a tool result is not a use.
             {"type": "user", "timestamp": "2026-08-04T10:00:00Z", "message": {"content": [
                 {"type": "tool_result", "content": "<command-name>/folded</command-name>"}]}}]
    # A resumed session copies earlier lines, so the same uuid counts once.
    lines += [{**assistant_skill("hashed", "2026-08-03T11:00:00Z"), "uuid": "u1"}] * 2
    # The repository run counts these under the bare name too.
    lines += [assistant_skill("ai:shared", "2026-08-03T12:00:00Z"), assistant_skill("shared", "2026-08-02T12:00:00Z")]
    write(f"{transcripts}/a.jsonl", "\n".join(json.dumps(line) for line in lines) + "\n")
    write(os.path.join(config, "projects", "-private-tmp-x-scratchpad-case1", "c.jsonl"),
          json.dumps(assistant_skill("manual", "2026-09-01T10:00:00Z")) + "\n")
    write(os.path.join(tmp, ".claude-work", "projects", "-proj", "b.jsonl"),
          json.dumps(typed_command("folded", "2026-09-05T10:00:00Z")) + "\n")

    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env["HOME"] = tmp
    # UTC+14: every 10:00Z timestamp falls on the next local day.
    env["TZ"] = "Etc/GMT-14"
    stamp = "2026-07-15T12:00:00+00:00"
    git = ["git", "-C", config, "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["init", "-q"], check=True, env=env)
    subprocess.run(git + ["add", "skills"], check=True, env=env)
    subprocess.run(git + ["commit", "-qm", "add"], check=True,
                   env={**env, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})
    both = ["--usage-from", os.path.join(tmp, ".claude-work")]
    out = subprocess.run([sys.executable, SCRIPT, *both], capture_output=True, text=True, env=env).stdout

    quoted, folded, broken = row(out, "quoted"), row(out, "folded"), row(out, "broken")
    if not quoted or quoted[1:4] != ["own", "listed", "4"] or quoted[10] != "-":
        failures.append(f"A  quoted description parses without flags: {quoted}")
    if not folded or folded[3] != "4" or folded[5] != "1" or (quoted or [""] * 6)[5] != "2":
        failures.append(f"B  folded block joins into 4 words, bodies count words: {folded} {quoted}")
    if not broken or broken[10] != "unquoted-colon, quoted-triggers":
        failures.append(f"C  broken description gets both flags: {broken}")
    if (row(out, "manual") or [""] * 3)[2] != "user-invoked":
        failures.append("D  disable-model-invocation gives user-invoked")
    if (row(out, "manual") or [""] * 8)[7] != "0":
        failures.append(f"Q  a use in a scratchpad session is a test run, not counted: {row(out, 'manual')}")
    if (row(out, "hidden") or [""] * 3)[2] != "name-only":
        failures.append("E  skillOverrides name-only is read")
    tool = row(out, "pkg:tool") or [""] * 11
    if tool[1:3] != ["plugin", "off"] or tool[7] != "1" or tool[9] != "-":
        failures.append(f"F  disabled plugin skill is off and counted once: {tool}")
    if not quoted or quoted[7:10] != ["2", "2026-08-03", "2026-07-15"]:
        failures.append(f"G  count 2, last local date 2026-08-03, added 2026-07-15: {quoted}")
    if not folded or folded[7:9] != ["1", "2026-09-06"]:
        failures.append(f"H  transcripts of --usage-from count, quoted tool results do not: {folded}")
    if "override without a skill: gone = off" not in out or "override without a skill: hidden" in out:
        failures.append("I  only the unmatched override is listed")
    # skillOverrides does not reach plugin skills, so a plugin skill's name stays unmatched.
    if "override without a skill: tool = name-only" not in out:
        failures.append("L  an override on a plugin skill name counts as unmatched")
    if "2 transcripts since 2026-07-02" not in out:
        failures.append("J  usage window names files and oldest date")
    if "Listed in every session: 3 skills" not in out:
        failures.append("K  total counts only listed skills")
    if (row(out, "long") or [""] * 11)[10] != "over-cap":
        failures.append(f"M  description plus when_to_use over 1,536 characters: {row(out, 'long')}")
    if (row(out, "renamed") or [""] * 11)[10] != "name-mismatch, duplicate-name":
        failures.append(f"N  name differs from folder and clashes: {row(out, 'renamed')}")
    if (row(out, "manual") or [""] * 11)[10] != "duplicate-name":
        failures.append(f"O  the other skill in the clash is flagged too: {row(out, 'manual')}")
    expected = "missing-path references/gone.md, missing-path notes.md, missing-path ~/.claude/nope.md"
    if (row(out, "paths") or [""] * 11)[10] != expected:
        failures.append(f"P  only missing paths are flagged, URLs skipped: {row(out, 'paths')}")
    hashed = row(out, "hashed") or [""] * 11
    if hashed[3] != "3" or hashed[10] != "unquoted-hash":
        failures.append(f"R  a wrapped description joins, and YAML cuts it at the hash: {hashed}")
    if hashed[7] != "1":
        failures.append(f"S  a line copied into a resumed session counts once: {hashed}")
    copied = row(out, "copied") or [""] * 11
    if copied[1] != "vendored" or copied[10] != "-":
        failures.append(f"T  UPSTREAM.json marks a vendored skill, its references are not flagged: {copied}")
    deps = subprocess.run([sys.executable, SCRIPT, "--deps"], capture_output=True, text=True, env=env).stdout
    if "quoted: skills/paths/SKILL.md, rules/r.md\n" not in deps or "folded: -\n" not in deps or "broken: -\n" not in deps \
            or "copied:" in deps:
        failures.append(f"U  deps name real references only, for editable skills: {deps}")

    # A second config can link its skills to the first one.
    team = os.path.join(tmp, ".claude-work")
    os.makedirs(f"{team}/skills")
    os.symlink(f"{skills}/quoted", f"{team}/skills/quoted")
    linked = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True,
                            env={**env, "CLAUDE_CONFIG_DIR": team}).stdout
    if (row(linked, "quoted") or [""] * 11)[9] != "2026-07-15":
        failures.append(f"V  a linked skill gets its date from the repo that holds it: {row(linked, 'quoted')}")

    repo = os.path.join(tmp, "repo")
    write(f"{repo}/skills-lock.json", json.dumps({"skills": {"locked": {}}}))
    write(f"{repo}/README.md", "Local skills: `shared`.\n")
    write(f"{repo}/.agents/skills/locked/SKILL.md", "---\nname: locked\ndescription: Not ours.\n---\n")
    write(f"{repo}/.agents/skills/shared/SKILL.md",
          "---\nname: shared\ndescription: Ours.\n---\nRead [a](references/a.md).\n")
    write(f"{repo}/.agents/skills/shared/references/a.md", "See [b](b.md), scripts/run.py and [gone](gone.md).\n")
    write(f"{repo}/.agents/skills/shared/references/b.md", "Four words are here.\n")
    write(f"{repo}/.agents/skills/shared/references/c.md", "Orphan.\n")
    write(f"{repo}/.agents/skills/shared/scripts/run.py", "")
    os.makedirs(f"{repo}/.claude")
    os.symlink("../.agents/skills", f"{repo}/.claude/skills")
    subprocess.run(["git", "-C", repo, "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    listed = subprocess.run([sys.executable, SCRIPT, "--repo", repo], capture_output=True, text=True, env=env).stdout
    shared = row(listed, "shared") or [""] * 11
    if shared[1] != "repo" or (row(listed, "locked") or [""] * 2)[1] != "vendored" or "quoted" in listed:
        failures.append(f"W  a repo run splits own and locked skills, without the config: {listed}")
    if listed.count("| shared |") != 1 or "override" in listed:
        failures.append(f"X  a linked skill folder is listed once, overrides stay out: {listed}")
    if shared[6:9] != ["10", "2", "2026-08-04"]:
        failures.append(f"Y  reference words count, uses add the plugin prefix: {shared}")
    if shared[10] != "missing-path gone.md in references/a.md, orphan references/c.md":
        failures.append(f"Z  references resolve from both folders, orphans are flagged: {shared}")
    deps = subprocess.run([sys.executable, SCRIPT, "--repo", repo, "--deps"],
                          capture_output=True, text=True, env=env).stdout
    if deps != "shared: README.md\n":
        failures.append(f"AA repo deps read the tracked files: {deps}")
    empty = subprocess.run([sys.executable, SCRIPT, "--repo", transcripts], capture_output=True, text=True, env=env)
    if empty.returncode != 1 or "No skills in" not in empty.stderr:
        failures.append(f"AB a folder without skills is an error: {empty}")

    def inventory(*args, **extra):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env={**env, **extra})

    alone = inventory().stdout
    if "1 transcripts since" not in alone or row(alone, "folded")[7] != "0":
        failures.append(f"AC without --usage-from only the config's own transcripts count: {row(alone, 'folded')}")
    fresh = os.path.join(tmp, "fresh")
    write(f"{fresh}/skills/one/SKILL.md", "---\nname: one\ndescription: One.\n---\n")
    if "0 transcripts since unknown" not in (other := inventory(CLAUDE_CONFIG_DIR=fresh).stdout):
        failures.append(f"AD a config without transcripts counts none of another config: {other}")
    named = inventory("quoted").stdout
    if not row(named, "quoted") or row(named, "folded") or f"quoted: {skills}/quoted\n" not in named:
        failures.append(f"AE a named skill prints only its row and folder: {named}")
    total = [line for line in alone.splitlines() if line.startswith("Listed in every session")]
    if not total or total[0] not in named:
        failures.append(f"AF the listed total still covers every skill: {named}")
    unknown = inventory("quoted", "nope")
    if unknown.returncode != 1 or "nope" not in unknown.stderr or "Traceback" in unknown.stderr:
        failures.append(f"AG an unknown skill name is a plain error: {unknown}")
    if (only := inventory("quoted", "--deps").stdout).count("\n") != 1 or not only.startswith("quoted: "):
        failures.append(f"AH --deps takes a skill name too: {only}")
finally:
    shutil.rmtree(tmp)

if failures:
    print("FAIL")
    print("\n".join(failures))
    print(out)
    sys.exit(1)
print("OK  34 checks")

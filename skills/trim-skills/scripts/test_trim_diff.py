#!/usr/bin/env python3
"""Test trim_diff.py offline on a temp git repo with trimmed, split, removed and vendored skills."""
import os
import shutil
import subprocess
import sys
import tempfile

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trim_diff.py")
failures = []


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def skill(description, body):
    return f"---\nname: x\ndescription: {description}\n---\n{body}"


tmp = tempfile.mkdtemp(prefix="trim-diff-")
try:
    env = {**os.environ, "HOME": tmp}
    git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t"]
    skills = os.path.join(tmp, "skills")

    def run(*args):
        return subprocess.run([sys.executable, SCRIPT, tmp, *args], capture_output=True, text=True, env=env)

    def commit(message):
        subprocess.run(git + ["add", "."], check=True, env=env)
        subprocess.run(git + ["commit", "-qm", message], check=True, env=env)

    subprocess.run(git + ["init", "-q", "-b", "main"], check=True, env=env)
    write(f"{skills}/split/SKILL.md", skill("Old words here.", "Run `make all` and `make`.\nKeep this reason.\n"
                                            "Drop this line.\n```bash\nmoved --flag\ngone --flag\n```\n"))
    write(f"{skills}/same/SKILL.md", skill("Untouched.", "Body.\n"))
    write(f"{skills}/dead/SKILL.md", skill("Goes away.", "Body.\n"))
    write(f"{skills}/copy/SKILL.md", skill("Vendored.", "Body.\n"))
    write(f"{skills}/copy/UPSTREAM.json", "{}")
    commit("base")
    if "No changed skills" not in run().stdout:
        failures.append("A  a clean tree reports no changes")

    subprocess.run(git + ["checkout", "-qb", "trim"], check=True, env=env)
    write(f"{skills}/split/SKILL.md", skill("New.", "Run `makefile`.\nKeep this\nreason.\nRead references/r.md.\n"))
    write(f"{skills}/split/references/r.md", "```bash\nmoved --flag\n```\n")
    os.remove(f"{skills}/dead/SKILL.md")
    write(f"{skills}/copy/SKILL.md", skill("Vendored.", "Edited body.\n"))
    write(f"{skills}/fresh/SKILL.md", skill("Made now.", "Body.\n"))
    out = run("--lines").stdout

    if "| split | 3 → 1 | 17 → 7 | 0 → 4 | - |" not in out:
        failures.append("B  sizes show before and after, an untracked reference file included")
    if "Description before: Old words here.\n\nDescription after: New." not in out:
        failures.append("C  a changed description shows both versions")
    if "- `` gone --flag ``" not in out or "moved --flag" in out:
        failures.append("D  lost code is listed, code moved to a reference is not")
    if "- `` make ``" not in out:
        failures.append("E  a match inside a longer word does not count as kept")
    if "- Drop this line." not in out or "- Keep this reason." in out:
        failures.append("F  --lines lists lost prose, a rewrapped line is not lost")
    if "Drop this line." in run().stdout:
        failures.append("G  lost prose stays out without --lines")
    if "| dead | 2 → 0 | 1 → 0 | 0 | removed |" not in out or "Description before: Goes away." not in out:
        failures.append("H  a removed skill is named with its old description")
    if "| copy | 1 | 1 → 2 | 0 | vendored, do not edit |" not in out:
        failures.append("I  an edited vendored skill gets a warning")
    if "| same |" in out:
        failures.append("J  an unchanged skill stays out")

    if "| fresh | 0 → 2 | 0 → 1 | 0 | new, lost text not checked |" not in out:
        failures.append("M  a skill missing from the base says that its lost text is not checked")

    commit("trim")
    subprocess.run(git + ["checkout", "-q", "main"], check=True, env=env)
    write(f"{skills}/same/SKILL.md", skill("Changed on main.", "Body.\n"))
    commit("main moves on")
    subprocess.run(git + ["checkout", "-q", "trim"], check=True, env=env)
    later = run("--base", "main").stdout
    if "| split |" not in later or "| same |" in later:
        failures.append(f"K  a branch compares with the merge base, not the moved main: {later}")
    bad = run("--base", "nope")
    if bad.returncode != 1 or "nope" not in bad.stderr or "Traceback" in bad.stderr:
        failures.append(f"L  an unknown base is a plain error: {bad.stderr}")
finally:
    shutil.rmtree(tmp)

if failures:
    print("FAIL")
    print("\n".join(failures))
    print(out)
    sys.exit(1)
print("OK  13 checks")

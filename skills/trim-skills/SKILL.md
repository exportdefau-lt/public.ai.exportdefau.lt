---
name: trim-skills
description: >-
  Shrink skill descriptions and bodies, and retire skills a newer model no
  longer needs. Use when the user asks to trim or clean up skills, or a new
  Claude model is out. After you create or edit any skill in other work, end
  your reply with one line suggesting trim-skills for it, and do not start it
  yourself.
---

# Trim skills

Every listed skill puts its description into each session. A skill the model no longer needs still costs context and can steer it worse than its default. This run shrinks skills and proposes which ones can go.

The scope follows from what the user names:

- Nothing: the user's own config, steps 1 to 6.
- One or more skills, by name or by path: read "Skill scope" below first.
- A repository or a PR: read "Repository scope" below first. It changes steps 1, 2, 5 and 6.

Two scripts do the counting. They need Python 3.9 or newer and git:

- `INV` is `python3 -B "${CLAUDE_SKILL_DIR}/scripts/skill_inventory.py"`. It reads the active config folder and its transcripts. When the user keeps a second config folder, for example for a work account, add `--usage-from <folder>`. Otherwise a skill used only there looks unused.
- `DIFF` is `python3 -B "${CLAUDE_SKILL_DIR}/scripts/trim_diff.py" <checkout> --base <commit>`. It compares every changed skill with the commit from before the run, uncommitted edits included.

## 1. Inventory

Run `INV`. Per skill it prints the source, the load status, the description size, the body and reference length in words, the uses with the last date, the date an own skill entered git, and flags. The header names the start of the usage window. Don't recount what the script counts.

Note the current commit as the base for `DIFF`. When the config folder is not in git, copy its `skills/` folder to a temporary git repository and commit it there. Make the edits in that copy, and copy them back after the user approves the report.

Skip every skill with source `vendored`: it is a copy of someone else's skill, and the next sync overwrites an edit.

Done when you have the table and the base commit.

## 2. Retire first

Deleting a skill saves more than trimming it, so judge every own skill (source `own`) before you edit any. Sort its content into three kinds:

- Specific to the user: conventions, paths, accounts, hosts and choices the model cannot know.
- Deterministic: scripts in the skill, and hooks, skills or rules that name it. `INV --deps` lists the files that name each skill.
- General know-how that the current model already applies without being told.

A skill that is mostly general know-how is a no-op candidate. A skill with 0 uses is a disuse candidate only when its `added` date and the start of the usage window are both at least 30 days old. A skill that something else names is a dependency: retiring it breaks that hook or skill, so cite the hit as evidence against retiring. Open the hit first when the name is also an ordinary word.

Retire options, strongest first:

1. Delete the skill folder, and its `skillOverrides` key when it has one.
2. Set `disable-model-invocation: true`: the description leaves the context, and the user can still type `/<name>`.
3. Set the skill to `name-only` in `skillOverrides` in `settings.json`: only the name stays listed.

Only propose: the user picks what goes, because a deleted skill can take a convention with it. Ask with one `AskUserQuestion` call, `multiSelect: true`, and one option per candidate, at most 4 per question. The label is the skill name. The option description gives the uses, the last use, the `added` date and any dependency hit. Before you delete a picked skill, move any convention it holds into `CLAUDE.md` or the skill that needs it.

When a no-op verdict is unsure, propose a check: one subagent run without the skill on one real task. Run it only after the user agrees, because each run costs tokens.

Done when every own skill has a verdict (keep, trim, retire with the option) and the evidence for it, and the user has answered.

## 3. Trim descriptions

Load the `writing-for-agents` skill when installed; it goes deeper on the rules in steps 3 and 4. The rules here are enough without it.

For each own skill that stays listed:

- Write what the skill does, then "Use when" with one trigger per branch: a distinct case the skill handles.
- Put the word the user is most likely to type first, and collapse synonyms into one trigger.
- Cut what the body already says; the description only has to make the skill fire.
- Quote the description, or use a `>-` block, when it contains `: ` or ` #`. YAML misreads it otherwise.

List every dropped trigger phrase per skill, so the user sees what may stop firing. Done when every description is rewritten or left on purpose.

## 4. Trim bodies

Change wording, never behavior. The goal is fewer words for the same instructions, so tightening a sentence usually beats deleting it. Delete whole sentences that:

- tell the model to do what it does by default;
- repeat `CLAUDE.md`, a rules file or another part of the skill;
- cache a lookup that one command gives, such as a file list;
- forbid something without saying what to do instead.

Split a skill only when a part has its own trigger that the user types, or another skill must call it. Move reference that only one branch needs to a sibling file behind a "read X when ..." line instead.

Tighten every sentence that stays:

- Say it directly: the instruction first, without a lead-in, hedge or restated context. "It is important to always run the tests before you commit" becomes "Run the tests before you commit."
- One idea per sentence, active voice, verbs instead of nouns made from verbs.
- Write an exception as a condition the agent can observe, such as "when the diff touches `hooks/`", not "unless it matters".
- Replace an explanation that repeats in several places with one familiar term, and use that term every time.

Keep the reasons, the gotchas, the done criteria and the user's conventions. Run the skill's own tests after editing a skill that has them. Done when every body is checked.

## 5. Recheck

1. Run `INV` again and compare the listed total with step 1. Fix every flag, or note why it stays. A `missing-path` can be a file in the project where the skill runs.
2. Run `DIFF --lines`. "Lost code" lists commands, paths and code that no file of the skill holds any more, and "Lost lines" does the same for prose. Moved text does not show up. Restore each item that carried behavior, a reason or a gotcha.
3. Read each example that you changed or moved as a reviewer: a trim is the moment to find a bug in it.

Done when each flag and each lost code item is fixed or has a reason.

## 6. Report

Write `skill-trim-<YYYY-MM-DD>.md` where the user keeps such notes, with:

- the output of `DIFF`, without `--lines`, and the listed total before and after from `INV`;
- the retire candidates with their verdict and evidence;
- the reason for each lost code item and each flag that stays;
- the dropped trigger phrases per skill;
- the `plugin` and `synced` skills with flags or high cost, as report-only.

Leave plugin skills as they are: the next update overwrites an edit in the plugin cache. `skillOverrides` has no effect on them either, so the only lever is the whole plugin in `/plugin`. Leave every edit uncommitted until the user approves the report.

## Skill scope

1. Find the folder. For a path, use that folder. For a name, run `INV <name>`, and inside another repository also `INV --repo <checkout> <name>`: each prints the row and the folder. A copy with source `own` or `repo` wins over a `plugin`, `synced` or `vendored` one. Ask the user which one is meant when both `own` and `repo` turn up.
2. Stop when the only copy is `vendored`, `plugin` or `synced`, and say where the skill can be edited instead. For a skill with source `repo`, follow the conventions, recheck and checkout points of "Repository scope".
3. Commit the skill as it is now, before the first trim, and use that commit as the base for `DIFF`. Ask first when the user has not agreed to commits. A new skill is not in an older commit, so `DIFF` cannot check it for lost text. Uncommitted edits would show up as part of the trim. For a config folder outside git, use the temporary copy from step 1.
4. Run steps 3, 4 and 5 for the named skills only. Skip step 2, because the user chose to keep them.
5. Report in the reply instead of a file: the sizes before and after, the dropped triggers, and the reason for each lost code item and flag that stays. Leave the trim uncommitted until the user approves it.

Done when every named skill is trimmed and rechecked, or has a reason why not.

## Repository scope

Other people use these skills too, so a trim must hold for people whose sessions you cannot see.

- **Inventory:** run `INV --repo <checkout>`. Edit the skills with source `repo`. `vendored` comes from `skills-lock.json` or an `UPSTREAM.json`, so also check the repository's docs for skills it syncs another way.
- **Checkout:** work in a separate worktree on its own branch, and use its base commit for `DIFF --base`.
- **Retire:** the uses are only this user's, so 0 uses is no evidence of disuse. `skillOverrides` is a personal setting, so the only options are deleting the skill and `disable-model-invocation: true`. `INV --repo <checkout> --deps` also finds the docs and manifests that name a skill.
- **Conventions:** follow the repository's language and writing rules, and keep what is specific to the team.
- **Recheck:** run the repository's own checks and tests. Update every count, list and manifest that the trim reaches.
- **Report:** write it for the user, and leave it out of the commit unless the user wants it in the repository.

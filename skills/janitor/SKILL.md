---
name: janitor
description: Find and delete what you, the agent, made while working and nobody needs any more, such as temp files, debug code, test data, branches, worktrees, containers, packages, background programs and changed settings. Use when the user types /janitor, says "clean up after yourself" or "delete your temp files", or asks what you left behind. Also use it before the final report of any task in which you made temporary things.
---

# Janitor

Find everything you made during this work that nobody needs any more, and delete it. Delete nothing else.

## Rules

- **Delete only what you can prove you made.** Proof is the command or tool call that created it, yours or a subagent's. Being new, looking temporary or being mentioned in your log is not proof. The user, other programs and other agents use this computer too.
- **Check that it is still only yours.** If anyone else changed it, added to it or uses it now, keep it or ask. That includes a branch with commits from someone else.
- **Never delete something that was there before you.** If you changed it only for your work, undo your change and leave the rest.
- **Keep the results:** commits, branches, pull requests, files and tools the user asked for, and packages the project needs to run.
- **Ask when you can't tell.** If nobody can answer, leave it and say so in the report.
- **If the user only asks what you left behind, delete nothing.** Stop after step 4 and report.
- **Leave the app you run in alone:** its logs, settings, memory, MCP servers and shells. Files you put in its folders yourself are yours.

## 1. Go through your own work

List everything you created, changed or started since the beginning, including what your subagents did: files, folders, packages, downloads, branches, containers, programs, settings and things online.

If the conversation was summarized, your memory has holes, so read the full log. Claude Code keeps it in `~/.claude/projects/`, Copilot CLI in `~/.copilot/session-state/<session id>/events.jsonl` and Codex in `~/.codex/sessions/`. It is big, so print only the commands and the paths of created files.

## 2. Search for what you forgot

`scripts/leftovers.py` is next to this file. It needs Python 3.8+ and only looks. On Windows, use `python` instead of `python3`.

```bash
python3 <this skill's folder>/scripts/leftovers.py --since 3h <every folder you worked in>
```

`--since` is when your work started: an age (`90m`, `3h`, `2d`), a time (`2026-12-23T18:00`), or a file or folder that was created then, such as your session log. Too early is better than too late.

It lists what is new in those folders, temporary folders, the home folder, settings, installed tools, caches, Docker and running programs. Look for the command behind each line:

- **`new or edited`** can be an old file that was edited, because many programs save a file by replacing it. Find out which before you delete it.
- **`older folder`** was there before and has many new things in it. If you worked there, look inside. Never delete the folder itself.
- **`Not checked`** means the script couldn't look there. Do it yourself.

## 3. Look where the script can't

- **Your edits in existing files:** debug output, test values, skipped tests and code you commented out. Read the whole diff, including what you committed. Take committed ones out with a new commit.
- **Empty folders in a Git repo.** Git doesn't show them.
- **Scheduled tasks, cron jobs and services.**
- **Global settings**, such as `git config --global`, and permissions or MCP servers you added to your own app.
- **Databases:** test rows, tables and users.
- **Online:** branches, draft pull requests, forks, gists, comments, uploads, deployments and cloud resources.
- **Other computers:** over SSH, in WSL, and in containers that stay.
- **Keys and tokens you created.** Ask the user to revoke them.

## 4. Sort

Mark everything as delete, keep or ask, and note the command that proves it is yours. Don't delete anything you still need for the rest of the task.

## 5. Delete

Use full paths and no wildcards. Never use commands that clear everything at once, like `git clean`, `git stash clear` or `docker system prune`. Work in this order:

1. **Programs**, by process ID, never by name. First check that the ID still belongs to your program.
2. **Docker:** containers, then their volumes, networks and images.
3. **Git:** `git worktree remove`, then `git branch -d`, then stashes from the highest number down, because the numbers shift. Delete a remote branch only if you pushed it, every commit on it is yours (fetch first) and no open pull request uses it.
4. **Files and folders.** Look inside a folder first, because something of the user's may be in it. A command like `mkdir -p` doesn't prove that the folder was new, so compare its creation time with your log. Delete a link itself, not what it points to.
5. **Settings:** put the old value back, then read it again and compare it exactly, including invisible characters.

If a command refuses, find out why. Force it only when you have seen what would be lost and all of it is yours.

## 6. Check

Run the script again and repeat the checks from step 3 that found something. A delete command without an error is not proof that everything is gone.

## 7. Report

In a few lines: what you deleted, what you kept and why, what the user has to decide, and what you couldn't check.

# Janitor

Your coding agent finished the task. It also left a server running, a debug script in your project and a database container you never asked for.

Janitor is a skill that makes the agent clean up after itself. The agent goes back through its own work, a small script searches the computer for what it forgot, and then it deletes only what it can prove it made.

It works in Claude Code, GitHub Copilot CLI and Codex.

## Install

**Claude Code**

```
/plugin marketplace add JonathanGrinfeld/janitor
/plugin install janitor@janitor
```

**GitHub Copilot CLI**

```bash
copilot plugin marketplace add JonathanGrinfeld/janitor
copilot plugin install janitor@janitor
```

**Codex**

```bash
codex plugin marketplace add JonathanGrinfeld/janitor
codex plugin add janitor@janitor
```

For any other agent that supports skills, copy the folder `skills/janitor` into its skills folder.

Then say "clean up after yourself". To see the list without deleting anything, ask "what did you leave behind?"

You need Python 3.8 or newer. There is nothing else to install.

## What it looks like

This is what the script finds on a made-up computer:

```
Folder /home/dana/shop
  new or edited  12-23 23:40   135 bytes  /home/dana/shop/mock_api.py  (untracked)
  worktree       12-23 23:40              /tmp/shop-compare
  branch         12-23 23:40              compare-old  (has commits that are on no remote)
  new or edited  12-23 23:40    13 bytes  /home/dana/shop/todo.md  (untracked)

Temporary files
  new or edited  12-23 23:40    44 bytes  /tmp/orders-dump.json
  new            12-23 23:40   157 bytes  /tmp/shop-compare/

Docker
  container      12-23 23:40              pg-test  (postgres:18, running)
  image          12-23 23:40      443 MB  postgres:18

Running programs
  process        12-23 23:40              PID 58  (python3 mock_api.py)
```

The agent looks for the command behind each line. It never made `todo.md`, so that file stays.

## What it finds

- **Files and folders** in your project, including those Git ignores, and in the temporary folders and your home folder
- **Git:** branches, stashes, worktrees, hooks and changed settings
- **Docker:** containers, images, volumes and networks
- **Programs** that are still running
- **Installed tools,** packages and caches
- **What a script can't see:** the skill has a checklist for debug code, test data, scheduled tasks, things online and more

## Is it safe?

- **The script only looks.** It never deletes or changes your files. On Windows it starts PowerShell to list programs, which may refresh its own cache.
- **New isn't enough.** The skill tells the agent to delete something only if it finds the command that made it, and to ask when it isn't sure.
- **No sweeping commands.** The skill forbids wildcards, `git clean` and `docker system prune`.
- **Your agent reads the list.** The script itself contacts nothing but Docker, which can be a remote server if you set it up that way. Passwords and tokens in the commands of running programs are hidden where the script recognizes them.

An agent can still make mistakes, so keep your normal permission prompts on.

## Use it without an agent

```bash
python3 skills/janitor/scripts/leftovers.py --since 3h my-project
```

`--since` takes an age (`90m`, `3h`, `2d`), a time (`2026-12-23T18:00`), or a file or folder that was created when the work started.

## Limits

- Many programs save a file by replacing it, so an edited file can look new. The list then says "new or edited".
- It searches the folders you name and the usual places, not the whole disk. Whatever it couldn't check is listed at the end.

## Tests

```bash
python3 -m unittest discover tests
```

## License

[MIT](LICENSE)

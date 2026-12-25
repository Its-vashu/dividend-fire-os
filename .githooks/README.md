# Git Hooks

This directory contains repository-managed git hooks for the investment project.

## Hooks

### `pre-commit`
Blocks new `.py` files from being added at the repository root. New Python files
must live under one of the organized directories:

- `engines/<category>/` — engine-specific modules
- `shared/` — shared utilities and libraries
- `app/` — application entry points / orchestration

A small whitelist is allowed at root (see `WHITELIST` inside the hook). Currently:

- `market_calendar.py`
- `profit_assured_engine.py`

If you genuinely need to add a new root-level `.py`, update the `WHITELIST` in
`.githooks/pre-commit` in the same commit and explain why in the commit message.

## Enabling the hooks (one-time per clone)

Git does not auto-enable hooks stored outside `.git/hooks`. Point git at this
directory with:

```bash
git config core.hooksPath .githooks
```

Run that command once inside your clone of this repo. To verify:

```bash
git config --get core.hooksPath
# should print: .githooks
```

## Making hooks executable

On macOS/Linux:

```bash
chmod +x .githooks/pre-commit
```

On Windows (Git Bash / WSL): the same `chmod +x` works. If you're on plain
PowerShell with Git for Windows, the bash shim that ships with Git will execute
the script regardless of the NTFS executable bit, so `chmod` is not strictly
required — but running it inside Git Bash is harmless and keeps parity with
Unix clones.

## Bypassing (discouraged)

`git commit --no-verify` skips all hooks. Do not use this to slip a new root
`.py` past the guard — update the whitelist instead so the rule stays honest.

"""Copy the real bundled snapshot into the Flutter app before a build.

Run from anywhere:
    python mobile/tool/sync_pack.py            # bundle your real numbers
    python mobile/tool/sync_pack.py --restore  # put the `{}` placeholder back

Copies outputs/reports/answer_pack.json (repo root) -> mobile/assets/pack/answer_pack.json.

WHY THE DESTINATION IS A TRACKED PATH. pubspec.yaml declares it as an asset, so a fresh
clone with nothing there fails the build on a missing asset before any code compiles. Git
therefore carries a placeholder `{}` at that path; pack_loader.dart parses it into an empty
pack and the screens render their empty state rather than inventing numbers (Rule #30).

Git cannot ignore a path it already tracks, so mobile/.gitignore CANNOT be what keeps the
real numbers out of a commit. This script is: after copying, it sets
`git update-index --skip-worktree` on the destination, which makes the real content
invisible to `git status` and unstageable by `git add -A`. `--restore` clears that flag and
puts the placeholder back -- do that before you share a copy of the folder, because a copy
takes the working tree, not what git tracks.

Never fetches, never guesses: if the source artifact does not exist, this script says so
and exits non-zero rather than copying nothing and leaving a stale bundle silently in
place. (Run engines/advisor/answer_pack.py to create it.)
"""
import os
import shutil
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_MOBILE = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_MOBILE)

SRC = os.path.join(_ROOT, "outputs", "reports", "answer_pack.json")
DST = os.path.join(_MOBILE, "assets", "pack", "answer_pack.json")

# Byte-for-byte what git tracks at DST, used only when git itself cannot restore it.
PLACEHOLDER = "{}\n"

# git wants a repo-root-relative, forward-slashed path, including on Windows.
_REL_DST = os.path.relpath(DST, _ROOT).replace("\\", "/")


def _git(*args):
    """(ok, combined output). Never raises -- git may be absent, or this may not be a
    checkout at all; the caller reports that honestly instead of assuming protection."""
    try:
        p = subprocess.run(("git",) + args, cwd=_ROOT, capture_output=True, text=True)
    except OSError as e:                        # git not installed / not on PATH
        return False, str(e)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def _set_skip_worktree(on: bool) -> None:
    """Report the REAL outcome. A failure here is not fatal to the copy itself, but it
    must never be reported as if the file were protected when it is not."""
    flag = "--skip-worktree" if on else "--no-skip-worktree"
    tracked, _ = _git("ls-files", "--error-unmatch", _REL_DST)
    if not tracked:
        print("SKIP-WORKTREE: NOT SET - %s is not tracked in this checkout yet." % _REL_DST)
        print("  Until the `{}` placeholder is committed at that path, git has nothing to")
        print("  flag. Your real numbers are sitting in an UNTRACKED file - check")
        print("  `git status` before you commit anything.")
        return
    ok, out = _git("update-index", flag, _REL_DST)
    if ok:
        print("SKIP-WORKTREE: %s on %s." % ("set" if on else "cleared", _REL_DST))
        if on:
            print("  Local content is now invisible to `git status` / `git add`.")
            print("  Undo with: python mobile/tool/sync_pack.py --restore")
    else:
        print("SKIP-WORKTREE: FAILED to %s - %s" % ("set" if on else "clear",
                                                    out or "no output"))
        print("  Treat the file as UNPROTECTED: it can be staged by `git add -A`.")


def restore() -> int:
    """Put the committed placeholder back and un-hide the file.

    Restores THROUGH git where possible rather than writing the bytes here: with
    core.autocrlf=true (common on Windows) git checks the placeholder out
    with CRLF endings, so writing a bare-LF `{}` leaves the file showing as ` M` in
    `git status` over a line-ending difference alone. `git checkout --` writes it with
    whatever endings this checkout expects, leaving the tree genuinely clean.
    """
    _set_skip_worktree(False)
    ok, out = _git("checkout", "--", _REL_DST)
    if ok:
        print("Restored the tracked placeholder at %s (via git checkout)." % DST)
    else:
        # Not tracked yet, or no git here at all -- write the placeholder ourselves so the
        # build still has its asset. Say which path was taken; never imply the file now
        # matches a committed state that may not even exist.
        os.makedirs(os.path.dirname(DST), exist_ok=True)
        with open(DST, "w", encoding="utf-8", newline="\n") as f:
            f.write(PLACEHOLDER)
        print("Wrote placeholder {} directly to %s." % DST)
        print("  (git checkout did not apply: %s)" % (out or "path not tracked here"))
    print("The app will now render its empty state until you re-run this script.")
    return 0


def sync() -> int:
    if not os.path.isfile(SRC):
        print("NOT FOUND: %s" % SRC)
        print("Run engines/advisor/answer_pack.py first (or the daily cron that calls it) "
              "to produce a real bundle. Nothing was copied - whatever is already at "
              "mobile/assets/pack/answer_pack.json is left untouched.")
        return 1
    os.makedirs(os.path.dirname(DST), exist_ok=True)
    shutil.copyfile(SRC, DST)
    print("Copied %s -> %s (%s bytes)." % (SRC, DST, format(os.path.getsize(DST), ",")))
    _set_skip_worktree(True)
    return 0


def main(argv) -> int:
    args = argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args and args[0] == "--restore":
        return restore()
    if args:
        print("Unknown argument: %s" % args[0])
        print("Usage: python mobile/tool/sync_pack.py [--restore]")
        return 2
    return sync()


if __name__ == "__main__":
    sys.exit(main(sys.argv))

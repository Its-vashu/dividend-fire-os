# Wealth OS — mobile

A read-only Flutter renderer of `outputs/reports/answer_pack.json` (produced by
`engines/advisor/answer_pack.py`). It exists alongside the dashboard's PWA (`app/static/`)
as the OTHER half of "get your numbers onto your phone": the PWA needs the laptop on and
both devices on the same WiFi; this app needs neither — it ships with a **bundled
snapshot**, no network call, and no credential of any kind stored on the phone. A lost
phone leaks a stale, read-only snapshot and nothing more.

## The one rule everything here follows

**Dart never computes anything about money.** Python pre-renders every string, including
the "STALE: N days old" prefix. This app's job is display only. See the banner comment at
the top of `lib/src/models/answer_pack.dart` before adding any arithmetic here — the
number belongs in the Python engine instead.

## Bundling the real data

`assets/pack/answer_pack.json` is a **tracked** path, and what git carries there is the
two-character placeholder `{}`. It has to be tracked: `pubspec.yaml` declares that exact
path as an asset, so a fresh clone with no file there fails the build on a missing asset
before a single line compiles. `pack_loader.dart` parses `{}` into an empty pack and every
screen renders its empty state — nothing is invented to fill the hole (Rule #30). So a
fresh clone builds and runs; it just has nothing to show until you sync.

To bundle your real numbers, from the repo root:

```
python mobile/tool/sync_pack.py
```

This copies `outputs/reports/answer_pack.json` → `mobile/assets/pack/answer_pack.json`. If
the source artifact doesn't exist, the script says so and exits non-zero rather than
silently leaving a stale bundle in place. To go back to the placeholder:

```
python mobile/tool/sync_pack.py --restore
```

### What keeps your real numbers out of a commit — and what doesn't

Git cannot ignore a path it already tracks, so `mobile/.gitignore` is **not** what protects
the synced copy (it used to list this path; that line both failed to protect anything and
broke a fresh clone's build, so it is gone). Two things protect it instead:

- `sync_pack.py` runs `git update-index --skip-worktree` on the file after copying, which
  makes the real content invisible to `git status` and unstageable by `git add -A`. The
  script prints whether that actually succeeded — if it prints `FAILED` or `NOT SET`, treat
  the file as unprotected and check `git status` yourself before committing.
- the workflow stages an explicit pathspec list under `outputs/` and never touches
  `mobile/`.

**Honest limit — do not read more privacy into this than the repo provides.** The SOURCE
artifact `outputs/reports/answer_pack.json` is ignored by git here (`outputs/` is in
`.gitignore`), but anyone who can open that folder can read it. A copy or zip of the folder also takes the
synced file with it. **Run `sync_pack.py --restore` before you share the folder.**

## Running tests

```
flutter analyze
flutter test
```

Both are light and safe to run anytime.

## Editing holdings from the phone

The Holdings tab has a pencil icon (a floating button, and one per row) that queues an
add / correction / removal request — it does **not** touch holdings.json, and the app
never becomes a second copy of it (Rule #66/#67). Every add/edit/delete you queue writes
straight through to one file on the phone's own storage, and the numbers above stay
exactly what the bundle already said until you actually apply the queue on the laptop.

**Why an update/delete names a symbol (+ optional broker), never "the current value":**
the bundle only ever shows an already-aggregated figure like "12 shares", which can sum
several lots across brokers — the app genuinely does not know which single lot you mean,
so pretending to would be inventing a fact it doesn't have (Rule #30). Naming the
symbol (and broker, if two lots share it) lets the laptop-side script resolve it against
the REAL current lots and refuse rather than guess if that's still ambiguous.

**Getting a queued edit onto the laptop** — the Holdings screen's "Export karo" button
shows the exact path and commands, but written out once here too:

```
adb exec-out cat "/storage/emulated/0/Android/data/com.wealthos.wealth_os/files/wealth_os_edit_queue.json" > queue_export.json
python mobile/tool/apply_edit_queue.py queue_export.json          # applies it
python mobile/tool/apply_edit_queue.py queue_export.json --dry-run  # preview only, writes nothing
```

`apply_edit_queue.py` is the **only** thing that writes holdings.json for this feature —
it validates every entry through the same `shared/holdings_store.py` the `/portfolio`
page itself uses, applies the whole batch atomically (one bad or ambiguous entry refuses
the WHOLE file, never a partial write), and prints exactly what changed. Once it's run
successfully, go back to the app and tap "Apply ho gaya" to clear the phone's queue — the
phone has no way to know the laptop actually applied it, so it never clears itself.

`queue_export.json` is gitignored — it's your real position data, and unlike
`answer_pack.json` this filename has never been tracked, so `.gitignore` actually
protects it.

## Building and installing on the phone — from scratch

Written so you can follow it on its own, years from now. If you're reading
this because you just formatted the laptop or set up a new one, do steps 1-3 first; if the
toolchain already works, skip to step 4.

**Every Flutter command from step 3 onward (`flutter build`, `flutter install`, `flutter
run`, `flutter test`, `flutter analyze`) is run from INSIDE the `mobile/` folder** (where
`pubspec.yaml` lives) — `cd mobile` first, from the repo root, or they fail with a
confusing "no pubspec.yaml found"-type error. The one exception is the Python fallback
command inside step 3 below — that one runs from the REPO ROOT, since it's not a Flutter
command at all. Each command block below is written to make clear which directory it needs.

### 1. Prerequisites (verified working versions, 28-Aug-2026)

- **Flutter 3.41.5** (stable channel), which brings **Dart 3.11.3**. Install via
  https://docs.flutter.dev/get-started/install — any Flutter 3.x should work, but if
  something here breaks on a newer Flutter, this is the version it was proven against.
- **Android SDK, API 36**. `flutter doctor` guides you through installing whatever's
  missing (accept licenses with `flutter doctor --android-licenses` if it asks).
- **A JDK** — Android Studio bundles one, and that's what this project actually built
  against (verified 28-Aug-2026: OpenJDK 21, from `C:\Program Files\Android\Android
  Studio*\jbr`). You do NOT need to install JDK 17 specifically: `android/app/build.gradle.kts`
  pins the project's own `sourceCompatibility`/`targetCompatibility`/`kotlinOptions.jvmTarget`
  to Java 17, which means the CODE compiles to Java-17-level bytecode — a newer JDK (21, or
  whatever Android Studio bundles by then) compiling to that older target is normal and
  supported. The actual risk is a JDK too OLD for Gradle itself to run on, not "the wrong
  major version" generically — if in doubt, use whatever JDK Android Studio bundled.
- Run `flutter doctor` and get every relevant line green (Android toolchain, connected
  device) before doing anything else. It tells you exactly what's missing far better than
  guessing from a build error.

### 2. Connect the phone

This app was built and installed on an Android phone over **wireless ADB** (no USB
cable needed). The phone and laptop must be on the same WiFi network.

**If wireless debugging was already paired before** (just reconnecting after a reboot):
on the phone, open Settings → Developer options → Wireless debugging — it shows an
IP address and port right there. Then:
```
adb connect <that-ip>:<that-port>
flutter devices
```

**If this is a NEW phone, or wireless debugging was reset/disabled**, reconnecting isn't
enough — you have to pair first. On the phone: Settings → Developer options → Wireless
debugging → "Pair device with pairing code". It shows a DIFFERENT ip:port plus a 6-digit
code. Then, from the laptop:
```
adb pair <pairing-ip>:<pairing-port> <6-digit-code>
adb connect <the-OTHER-ip>:<port-shown-on-the-main-wireless-debugging-screen>
flutter devices
```
(The pairing ip:port and the connect ip:port are two different things shown on two
different screens — Android's own UI labels them clearly, this just says which command
goes with which screen.)

Either way, the phone must appear in the `flutter devices` list before step 4 will work.
If it drops off mid-session, it's almost always the WiFi network changing — reconnect,
you shouldn't need to re-pair unless wireless debugging itself got toggled off.

### 3. Bundle the real data

From INSIDE `mobile/`:
```
python tool/sync_pack.py
```

Confirm it printed a real byte count, not "NOT FOUND". If it says NOT FOUND, the source
artifact doesn't exist yet — go to the REPO ROOT (`cd ..` from `mobile/`) and run:
```
python engines/advisor/answer_pack.py
```
(or wait for the daily cron that calls it automatically), then come back into `mobile/`
and re-run `python tool/sync_pack.py`. There is nothing this app can honestly show without
that artifact — building anyway just ships the empty placeholder, which renders an empty
state rather than a wrong number.

Confirm the line after the byte count says `SKIP-WORKTREE: set`. That is what stops the
real snapshot being committed; if it says `FAILED` or `NOT SET`, read the reason it prints
and check `git status` before you commit anything.

### 4. Build — DEBUG, not release

```
flutter build apk --debug
```

**Why debug, not release:** two separate things make release heavier, and neither is worth
it just to look at your own numbers. First, Flutter's own release/profile build step runs
full ahead-of-time (AOT) compilation of the Dart code to native ARM — a CPU/memory-heavy
pass that debug mode skips entirely (debug just bundles a JIT kernel snapshot). Second, a
release Android build type conventionally turns on R8 shrinking/minification, another
memory-hungry pass (this project doesn't currently enable it either way, but debug
guarantees it's off). A debug APK is fully installable and fully functional for reading
your own numbers — release only matters if this were ever distributed to someone else.

**Memory safety — read `android/gradle.properties` before you touch it.** Every setting in
there (a 1536 MB JVM heap ceiling, daemon disabled, parallel disabled, workers capped at 1)
exists because the build has to run on a laptop with 16 GB RAM or less, and an
early build attempt with the DEFAULT (unbounded, `-Xmx8G`) settings died when free RAM hit
~1.2 GB. **Do not raise these values "to make the build faster" without first confirming
free RAM is comfortably above ~3-4 GB** (check with Task Manager or
`Get-CimInstance Win32_OperatingSystem` in PowerShell). The whole point of a BOUNDED heap
is that Gradle fails cleanly with an OOM error if it runs out — recoverable, and it tells
you something. An unbounded heap instead grows until Windows itself starts thrashing,
which can freeze the entire machine and lose any unsaved work in every other open program.

**If the build fails on memory** (an OutOfMemoryError, or the machine visibly starts
slowing down / swapping): stop. Close other heavy programs (especially other Flutter/IDE/
build processes, and browser tabs) to free RAM, THEN retry the same command — don't rerun
with a bigger heap. If it fails again with real headroom free, that's a genuine bug worth
investigating properly, not something to push through by relaxing the memory limits.

### 5. Install onto the phone

```
flutter install --debug
```

or, to build, install, AND immediately launch it with live logs in one step:

```
flutter run --debug
```

`flutter run` stays attached with a hot-reload session; press `q` to detach/quit when
you're done. Either command deploys straight to the phone found in step 2 — no APK file
needs to be manually copied or sideloaded.

### 6. Sanity-check on the device

Open the app and confirm: all 5 tabs open without crashing; Home shows real answers; a
STALE answer's age is visible (not hidden); a GAP/BLOCKED answer shows no number at all;
every number names its source file. If anything looks wrong, `adb logcat` (filtered to the
app's process) shows the real Dart/Android exception rather than guessing from the UI.

## Structure

```
lib/
  main.dart                     — app entry (WealthOsApp)
  src/
    app_shell.dart              — loads the pack ONCE, wires the 5-tab bottom nav
    models/answer_pack.dart     — typed view of the JSON contract (read this first)
    data/pack_loader.dart       — asset loading; never throws, never fabricates
    theme/app_theme.dart        — colour = trust level ONLY, never good/bad
    widgets/                    — AnswerCard, StalenessBanner, EmptyState, FilteredAnswerList
    models/edit_queue.dart      — the holdings-edit QUEUE model (read its own banner)
    data/edit_queue_store.dart  — on-device queue file I/O, injectable for tests
    widgets/edit_queue_panel.dart — pending-edits panel; never folds into the totals above it
    screens/edit_holding_screen.dart — the add/correct/remove form
    screens/                    — Home, Holdings, Dividend Calendar, Health, About
tool/
  sync_pack.py                  — copies the real artifact in (see above)
  apply_edit_queue.py           — the ONLY script that writes phone edits to holdings.json
                                  (see "Editing holdings from the phone" above)
assets/pack/
  answer_pack.json              — tracked as the placeholder `{}`; sync_pack.py
                                  overwrites it locally with the real snapshot
```

### The 5 screens

- **Home** — the full answers list, exactly as the pack has them.
- **Holdings** — the position-related subset (`networth`, `sell_what`).
- **Dividend Calendar** — current + next dividend (`dividend_now`, `next_dividend`).
- **Health/Freshness** — OK/STALE/GAP/BLOCKED counts, flagged answers, `data_fresh`.
- **About/Sync** — what this app is, its data-source transparency list, `edge_truth`.

v1 has exactly one data source: the flat answer list. A themed screen is a filter over it,
and if nothing in the pack matches a screen's theme, the screen says so by name rather than
rendering a blank page or inventing content.

### Two staleness clocks, always both visible

1. Each answer's own `freshness.age_days` — shown per-card.
2. The whole bundle's own build time (`pack_freshness.generated`) — shown once per screen
   via `StalenessBanner`. A number can be fresh *inside* a bundle that is itself weeks old
   (every source was fine the day the pack last built, but the daily cron then stopped
   running) — this is what surfaces that case.

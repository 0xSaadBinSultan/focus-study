# Focus Timer and Study Dashboard

A native GTK Pomodoro timer with study topics, actual-time tracking, offline and online soundscapes, media controls, completion alerts, and a private Google Sheet mirror.

## Everyday use

Open **Focus Timer Widget** from Applications. Choose a topic from the dropdown, or press **+** to create one. The same selector is available in compact and full views. Starting focus records actual time for that topic. Pausing, resetting, skipping, or changing topics keeps the time already studied; changing topics does not reset the countdown. Breaks and paused time are excluded. A completed Pomodoro is separate from partial study time.

Open **Study Dashboard** from Applications or **⋮ → Study dashboard**. It shows today, 7-day, 30-day and all-time totals; topic time goals and status; daily activity; and recent focus intervals. Use New topic/Edit to maintain topics and goals. Select a topic and press **Use in timer** to send it to the timer without resetting a running session. Completed and archived topics retain their history. The reserved Unassigned topic contains uncategorized time and historical completed sessions. No topic is guessed for older sessions.

Goals describe time spent, not mastery. Set a topic goal to zero to omit the goal bar. CSV export uses the selected time range. Daily boundaries use America/New_York, including daylight-saving transitions.

## Accurate, restart-safe recording

The ledger is a private SQLite database with WAL journaling. A running focus interval is checkpointed every 30 seconds and on pause, reset, skip, topic change, dashboard opening, or clean widget shutdown. Stable interval IDs make crash recovery idempotent: retrying a checkpoint cannot count the same time twice. The Linux monotonic clock excludes suspend; sleeping time is not credited. After a reboot, only saved checkpoints are retained for a pre-reboot interval. A hard power loss can lose at most the uncheckpointed portion (normally under 30 seconds), while a clean restart preserves it. Legacy session durations remain estimates from the previous completed-session history.

The native dashboard is a separate, on-demand process. Closing it leaves the timer running. Network and spreadsheet generation run in short-lived worker processes, never in the timer's GTK loop.

## Native Android companion and private Google sync

The dedicated **Focus Study** Android app reads a private **Focus Study Snapshot.json** file from your existing personal Google Drive account. Install the signed APK, tap Connect Google Drive, and choose that file in Android's system picker. The phone's own Drive app handles sign-in; no PC account credentials are embedded in the APK. The app shows native topic cards, time goals, charts, activity and period filters, and keeps an offline cache. Its snapshot timestamp is always visible. Drive's document-provider caching and network availability affect refresh speed.

The PC updates the same private snapshot every five minutes while the timer runs and data changed. Sync now requests an immediate update. Tracking and the PC dashboard work fully offline. The phone is a viewing companion: edit topics on the PC. The PC dashboard's Android setup button explains the connection steps. A dedicated dashboard button is also visible in the timer heading.

With `upgrade.py --phone-only`, the phone snapshot becomes the primary cloud output and spreadsheet refresh is paused. An existing Google Sheet is retained rather than deleted. Optional spreadsheet mirroring is still supported with `sheet_enabled: true` in the private sync settings. Both mirrors keep stable file IDs, verify their app markers before updates, and add no public sharing permissions. Failed uploads retry later, with bounded backoff for temporary Google rate limits.

## Timer, audio and resizing

Defaults remain 25-minute focus, 5-minute short break and 15-minute long break after four completed focus sessions. Settings can change durations, cycle length and automatic starts. Completion gives a persistent desktop notification with Start break/Start focus and an optional soft chime. Earbud play/pause commands use MPRIS and control audio independently of the timer.

Real offline recordings repeat the selected file. Online recordings shuffle within the selected sound type and skip unavailable sources. Generated noise remains offline. **Only during focus** pauses sound during breaks or a paused timer. Audio always starts off after restart. Recording attribution is in **⋮ → Recording credits**, audio/CREDITS.md, and recordings.json.

Drag an edge or bottom-right grip to resize. The layout switches to compact controls when shrunk; **⋮ → Full controls** restores the audio controls. The compact view includes the topic selector, and size/position are remembered.

## Installation and files

Run `/usr/bin/python3 upgrade.py` as your desktop user on the existing Desktop Utility Widgets installation. The upgrader backs up affected code and preferences, stops only Focus, installs this update, adds the Study Dashboard menu entry, and restarts Focus if it was running. It preserves timer history and audio settings. Google sync is enabled only when explicitly requested with `--google-remote NAME` for an existing personal Drive remote.

Required existing packages: system Python 3, GTK3/PyGObject/Cairo, NumPy and GStreamer audio/playback/HTTP plugins. Spreadsheet workers additionally use XlsxWriter and rclone. No administrator access or package upgrade is needed on the configured PC.

- Timer state: ~/.local/state/laptop-widgets/focus.json
- Topic/interval ledger: ~/.local/state/laptop-widgets/focus-study.sqlite3
- Cloud settings and stable file ID: ~/.config/laptop-widgets/study-sync.json
- Last sync result: ~/.local/state/laptop-widgets/study-sync-status.json
- Audio preferences: ~/.config/laptop-widgets/focus-sound.json
- Private rollback copies: ~/.local/state/laptop-widgets/focus-upgrades/

Back up the ledger along with timer state. SQLite-aware backup is preferred for a live database; copy it while the timer is stopped if using a plain file copy. The cloud mirror is a progress view, not automatic two-way recovery or a replacement for the local ledger backup.

## Verification

`python3 -W ignore::DeprecationWarning -m unittest discover -s tests -v` checks timer cycles, old-state migration, audio, shuffling, topic attribution, partial sessions, suspend, restart/concurrent recovery, ledger idempotency, formulas, and cloud failure handling. GTK integration tests run against synthetic data on Xvfb and an isolated D-Bus session:

```
dbus-run-session -- env NO_AT_BRIDGE=1 GIO_USE_VFS=local PYTHONPATH=. xvfb-run -a python3 tests/ui_smoke.py ../focus-study-timer-preview.png
dbus-run-session -- env NO_AT_BRIDGE=1 GIO_USE_VFS=local PYTHONPATH=. xvfb-run -a python3 tests/study_ui.py ../focus-study-previews
```

The Rust/Python GTK microbenchmark is an indicative runtime-baseline comparison only, not a benchmark of two complete implementations. GTK and GStreamer remain native libraries in the current widget. Keeping dashboard/export work out of the idle timer avoids a rewrite and preserves tested audio and desktop behavior.

# Focus Study

A native Linux Pomodoro widget, a study dashboard, and a dedicated native Android viewing companion. Track actual focus time by topic, set effort goals, review progress, and optionally view a private Google Drive snapshot on your phone.

- Configurable focus, short breaks, and a long break after four focus sessions.
- Compact resizable widget, completion notifications, earbud media controls, offline recordings and shuffled online soundscapes.
- Restart-safe topic ledger, charts, period filters, search and CSV export in a separate on-demand desktop dashboard.
- Native Android charts and topic cards with offline caching. Android uses the system file picker and the Drive app for authentication.
- Local use needs no account. Google Drive sync is optional; no account credentials or study history are included.

## Install on Linux

On Debian/Ubuntu, install the desktop dependencies:

```sh
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 python3-numpy python3-xlsxwriter gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav
python3 desktop/install.py
```

Open **Focus Timer Widget** or **Study Dashboard** from Applications. No terminal is needed after installation. The installer preserves history and backs up replaced program files. On an existing Desktop Utility Widgets installation it uses the same Focus service and data directories. Add `--autostart` to enable login startup; otherwise open the timer when needed.

For optional private Google Drive sync, install rclone, create a personal Drive remote with `rclone config`, then run `python3 desktop/upgrade.py --google-remote REMOTE_NAME --phone-only`. This creates or updates a private snapshot; it grants no public sharing permissions. Read [desktop documentation](desktop/README.md) for data locations, privacy, audio credits, and rollback backups.

## Install on Android

Download **FocusStudy.apk** from [Releases](https://github.com/0xSaadBinSultan/focus-study/releases/latest). On Android 8.0 or newer, open the app and choose **Connect Google Drive**, then select **Focus Study Snapshot.json** in the system picker. The PC must have optional sync configured. The companion displays progress; edits remain on the PC. See [Android instructions](android/README.md).

Google Drive provider caching affects update speed. The app shows snapshot age and retains a valid offline cache. Physical-device Drive integration should be checked on your phone after installation.

## Development

Desktop verification additionally needs `python3-openpyxl`, `xvfb` and `dbus-x11` on Debian/Ubuntu. Desktop: `/usr/bin/python3 -m unittest discover -s desktop/tests -v` from the repository root with `PYTHONPATH=desktop`. GTK smoke tests use an isolated Xvfb and D-Bus session; see desktop/README.md.

Android: use JDK 21, Android SDK 35, and `cd android && ./gradlew :app:testDebugUnitTest :app:lintRelease :app:assembleRelease`. Release signing reads a private local key and is never stored in this repository; another machine produces an unsigned release until configured with its own key.

Desktop is Python/GTK3 and Android is Kotlin/Android SDK. The independent Calendar and Activity widgets have a Rust resident interface; Focus retains its tested audio, MPRIS, notifications and ledger implementation.

## License

Application code is MIT. Audio recordings have separate CC BY, CC0 or public-domain terms: see [recording credits](desktop/audio/CREDITS.md) and [catalog](desktop/recordings.json). Preserve the credits when redistributing audio. The Android Gradle wrapper is distributed under Apache 2.0; see android/gradle/WRAPPER-LICENSE.txt.

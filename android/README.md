# Focus Study — native Android companion

A small Kotlin/Android application for the native PC Study Dashboard. It displays topic time, goals, progress, daily charts and recent study activity, with a private offline cache. It has no WebView, ads, analytics, account tokens, Internet permission or broad storage permission.

## Install and connect

1. Install the signed FocusStudy.apk on an Android 8.0 or newer phone. Android may ask you to allow installation from the app used to open the APK.
2. Keep the Focus Timer running on the PC so it can publish updates to your private Google Drive.
3. Open Focus Study and tap **Connect Google Drive**.
4. In Android’s system file picker, choose Google Drive and select **Focus Study Snapshot.json**. If Drive is not listed, open the Google Drive app and sign into the same Google account used on the PC.
5. The app remembers that single read-only file connection. Press **Refresh** to request an updated copy. It also reads the file when opened and responds to provider change notifications while visible.

The PC updates the same Drive file every five minutes while the timer runs and data changed. Google Drive's Android document provider handles authentication and network access. Its caching, connectivity and refresh support determine how quickly a new PC snapshot becomes available; the app always displays the snapshot date and retains newer cached data if the provider returns an older copy.

After the first successful connection, the dashboard works offline. Views are Today at last sync, Last 7 days, Last 30 days and All time. Timezone labels and day boundaries match the PC snapshot. Search filters topics. Archived topics remain readable. Goal percentages use all-time effort and do not indicate mastery. Recent activity distinguishes historical sessions from tracked partial intervals.

This companion is a viewing app. Edit topics, goals and study status in the PC dashboard. The phone does not start, pause or remotely control the PC timer. **Disconnect this file** removes only the phone’s saved copy and file connection; it does not delete the Drive file or PC history.

## Build

The project uses Gradle Kotlin DSL, AGP 8.7.3, Kotlin 2.0.21, compile/target SDK 35, minSdk 26, and Java 17 bytecode. Use JDK 21 or another version supported by Gradle 8.9. Set the Android SDK path in an untracked local.properties file.

```
JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 ./gradlew :app:assembleDebug :app:lintDebug :app:testDebugUnitTest
```

For a release build:

```
JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 ./gradlew :app:assembleRelease :app:lintRelease :app:testDebugUnitTest
```

On the configured PC, release signing reuses a persistent key under ~/.local/state/focus-study/signing/. Neither that key nor its password is in this project or the APK. Back up the key privately to retain update compatibility. On another development machine, configure your own signing key or use the debug build.

## Data and privacy

The PC's study_mobile.py generates schema version 1. The Android parser checks that schema, time ranges, valid topics, known statuses and unique IDs before accepting a file. Files are limited to 8 MB; reads have a cancellation timeout. Malformed, unavailable or older data never replaces a valid newer cache. AtomicFile protects the cache on interrupted writes. Android backup/device-transfer rules exclude the cached study data and file permission preferences.

Snapshot fields are generated time, timezone, source day, read-only flag, topic records with per-period totals, overall time/session totals, recent daily time and recent intervals. No PC credentials are exported. Synthetic snapshots are test resources only and are excluded from the release application.

## Verification

JVM tests cover the desktop-to-Android schema, period totals, invalid versions, negative durations, duplicate topics and duration formatting. Android lint and signed APK verification are part of release validation. The release must still be installed on a physical phone to validate its particular Google Drive provider and file-picker behavior.

# AI-Z Files Expert — Android App (`apps/android/`)

A standalone, **offline-only** Android Studio Kotlin app (`minSdk 26`, `targetSdk 34`) with **zero `INTERNET` permission** in `AndroidManifest.xml`.

## Features
- **Storage Access Framework (`OpenDocumentTree`):** Users explicitly pick the folder to scan—no invasive all-files permission required.
- **Same 8 Switchable Themes:** Stored in `app/src/main/assets/themes.json` (`scifi`, `robotic`, `natural`, `oceanic`, `beachy`, `meditative`, `creative`, `river`) so users can customize colors directly.
- **Offline NSFW Masking & Double-Extension Security Guard:** Implemented in `LocalCurator.kt`.

## Build Instructions
Open `apps/android/` in Android Studio (or run `./gradlew assembleDebug` with Android SDK 34 + Gradle 8.x installed) to build the APK.

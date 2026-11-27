# Stillroom 1.1.0 for Windows

Verified on 27 November 2026 on Windows 11 x64, with WebView2 and a Ryzen 5 7600X. The per-user NSIS installer upgraded the existing 1.0 installation. Windows and the installed executable both reported version 1.1.0. All 209 runtime and model files distributed with the worker matched the installed copies by SHA-256. The 96,401,501-byte installer is unsigned.

## Installed application

The native WebView2 suite opened the installed application in isolated profiles and passed thirteen scenarios without a JavaScript exception or external web request. All actions which named, merged, separated or recycled items in the suite used disposable photographs.

| Action | Verified outcome |
| --- | --- |
| Import and browse | The visible folder form imported a 21-photo collection. Timeline thumbnails, filename search, full preview, metadata and physical folders agreed with the fixture. |
| Recognise someone on a later import | The first folder held one portrait. After it was named Jo, the entire app closed. Importing a second folder after a restart added a different portrait of Jo to that same identity. A portrait of another person appeared in a separate unnamed group. |
| Correct and name groups | A face could be separated and rejoined. An existing name appeared as the user typed. Both choosing the suggestion and entering an exact name with different capitalisation attached a group to the existing person. |
| Browse automatic tags | Tag cards showed counts, opened their matching photos, appeared in the full preview and were searchable. |
| Detect changes | Adding and removing an external file in an indexed folder updated the open timeline without a page reload. Status, photos and decisions survived closing and reopening the app. |
| Review duplicates | The single-pair action required a keeper. Bulk preview selected two disposable exact copies. Cancel preserved both. One confirmation recycled both while retaining the original, a similar image and a separate pair marked Keep both. |
| Organised import | Import created a verified dated copy. Removing that source from the app preserved the original, the managed file and the separate indexed source. |

The installed UI test and its fixture generator ship with the source. The test may be run alongside a regular Stillroom session. It uses the profile override exclusively for its own disposable library. [Tags view from the installed app](screenshots/tags-1.1.png)

```powershell
node scripts/smoke-desktop.cjs "$env:LOCALAPPDATA\Programs\Stillroom\stillroom.exe" .build/desktop-check ".build/venv/Scripts/python.exe"
```

## Engine and upgrade

- The engine suite passed 19 tests and eight subtests. The Rust test passed. Svelte reported zero errors and warnings, and the production frontend built successfully.
- The frozen worker imported seven still-image formats including HEIC. The checks covered EXIF date folders, UTF-8 filenames, exact and similar matching, recognition, tag filtering and independent imports separated by a worker restart.
- A separate upgrade check created a catalogue with the original frozen 1.0 worker and then disconnected its copy source. The 1.1 worker tagged the managed collection and retained the named person, face IDs, photo count and duplicate-review decision.
- A synthetic upgrade with 10,880 records also checked preservation of all existing face scans and assignments. The tagging pass reuses thumbnails wherever available. Exact copies share one classification.

Benchmark timings, fixture details and Windows Recycle Bin restore checks are recorded in the [performance and data integrity report](RELEASE-1.1.md). Household recognition accuracy varies with the person, pose and lighting. These checks do not establish a family-archive accuracy percentage. Review the limits of the 44-label model in the [tagging model notes](../engine/models/TAGGING.md).

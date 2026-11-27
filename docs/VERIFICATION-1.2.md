# Stillroom 1.2 album verification

The album upgrade adds local SQLite tables for albums, selected people and explicit photo choices. Photos can belong to several albums. A photo matching two selected people and a manual choice appears once in that album.

## Desktop checks

On 27 November 2026 the per-user Windows installer upgraded the existing 1.1 app to 1.2.0. The installed executable passed all 20 desktop check groups using isolated profiles. The webview reported zero JavaScript exceptions or external HTTP requests during the checks. SHA-256 checks matched all 209 installed engine and model files to the release build. The unsigned 96,400,915-byte installer has SHA-256 `7c13d466a13aef687346ecc46ea6e7985bb3401b2559ee3e0abd7555700f6f3e`.

The native WebView2 suite drives the visible menus, forms and photo picker on Windows 11 x64. It uses disposable libraries and separately verifies the original file bytes. The suite covers these album workflows in addition to the 1.1 scenarios.

| Workflow | Observed result |
| --- | --- |
| Create a people album | Choosing Jo included the existing portrait immediately. After restarting, the same album was opened and a second folder was imported. The open album gained a different portrait of Jo while the unrelated portrait stayed outside it. |
| Mix manual and automatic photos | A hand-picked photo remained after renaming the album and switching off the rule. Adding from a full photo preview worked. Enabling the rule again showed one entry for a photo that qualified both ways. |
| Exclude and restore a photo | Removing a matching portrait from the album kept it excluded across a restart. Adding it manually restored it. |
| Create a manual album | Creating an album from the photo preview included the current picture. A single multi-select operation added two further pictures. |
| Delete an album | Deleting the test album preserved the second album, the timeline and the original contents of all three image files. |

An independent Chrome test using the real worker checked an 88-photo library. Three selections spanning two pages and a filename search survived until confirmation. The picker remained usable at the minimum 800 × 570 window size.

[Album index from the installed app](screenshots/albums-1.2.png) · [Album detail](screenshots/album-detail-1.2.png)

## Engine and upgrade

The engine suite passed 22 tests plus eight subtests. New tests cover real recognition across imports, changing rules, merging and splitting people, photo availability, repeat operations and rolling back an invalid batch. The frozen worker also passed the existing seven-format import, tag inference and recognition checks. Svelte reported zero errors and warnings, and the Rust host test passed.

A disposable catalogue created by the frozen 1.1 worker retained its photos, people, face and tag scans, jobs and sources when opened by the frozen 1.2 worker. The upgrade scheduled no additional recognition work. An album created after the upgrade survived another restart and included a later portrait of a selected person.

With 10,880 synthetic photo records, 6,528 face records and 20 albums, reading every album's count, cover and selected people took a median of 9.3 ms on the test PC. Reading a single album page and its total took 0.9 ms. These are warm database measurements across 21 calls, excluding rendering and image decoding.

## Repeat the desktop check

Run the command from the source directory with Node.js and a Python environment containing the engine dependencies. The test creates an isolated profile and can run alongside a regular Stillroom session.

```powershell
node scripts/smoke-desktop.cjs "$env:LOCALAPPDATA\Programs\Stillroom\stillroom.exe" .build/desktop-check ".build/venv/Scripts/python.exe"
```

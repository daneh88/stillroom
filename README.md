# Stillroom

Stillroom is a personal photo library for Windows x64. Browse a timeline, find a familiar face, see where a photo lives on disk, and compare duplicate files. All recognition, indexing and image processing run on the PC.

## Start using it

1. Run the Windows installer and open **Stillroom** from the Start menu. The app starts with an empty library. It uses Microsoft Edge WebView2, which must already be installed for offline setup.
2. Select **Import photos**. Choose **Index in place** to browse an existing folder tree. Choose the dated-folder option to make verified copies in a separate destination. Both folder fields accept pasted absolute paths. The source files stay in place.
3. Open **Timeline** to browse by capture date. Select a thumbnail for its preview, date, dimensions, size and path. **Show in Explorer** selects the original. Search accepts filenames, path fragments, ISO dates and names assigned in People.
4. In **People**, give a suggested group a name. Open it to inspect its photos, merge groups, or separate a face assigned to the wrong person. New faces can appear as indexing continues.
5. In **Folders**, select a physical directory. In **Duplicates**, switch between exact copies and visually similar photos. Compare both files, select the one to keep and confirm which other file goes to the Windows Recycle Bin. **Keep both** remembers a reviewed pair.

The library control at the foot of the sidebar shows source folders, scan progress and errors. Use it to pause, resume or rescan after changing files outside Stillroom. Removing a source stops tracking that folder and keeps files on disk.

## What gets stored

- **Originals.** In-place indexing reads existing files. Organised import creates `YYYY\MM\DD\filename.ext` below the chosen destination. It prefers the capture timestamp in EXIF and falls back to the file’s modification time. A different file with the same name gets a numbered filename. The app checks the contents before completing a copy.
- **Catalogue.** On a standard installation, `%LOCALAPPDATA%\studio.stillroom.photos` holds `catalogue.sqlite3`, thumbnails, view-sized previews and face crops. SQLite also holds names, embeddings, review decisions and outstanding scan work. To back up the catalogue, close Stillroom and copy that directory. Back up the original photo folders separately.
- **Formats.** JPEG, PNG, WebP, TIFF, BMP, GIF and HEIC/HEIF images. Animated and multi-frame files use their first still frame. The full photo view uses an orientation-corrected preview up to 2,400 px. Explorer opens the original file at its native resolution.
- **Recognition.** YuNet detects faces and SFace compares them on the CPU. Both models ship with the application. Their suggestions are editable and can be mistaken, particularly for uncertain faces, substantial age differences or poor lighting.
- **Duplicates.** Exact matching hashes the original bytes with BLAKE3. Similar matching uses a perceptual image hash with colour and aspect-ratio checks. This helps surface resized and recompressed photos. Significant crops or edits can escape matching. Recycling rechecks both versions against the files on disk.

## Build from source on Windows

Use Windows x64, the MSVC C++ build tools and Windows SDK, Rust stable for `x86_64-pc-windows-msvc`, Node.js 22.12 or newer with npm, Python 3.11 x64 and WebView2. The first build downloads toolchain dependencies. The face models, model checksums, font files and licences are included in the source.

Run in PowerShell from this project directory:

```powershell
.\scripts\build-windows.ps1
```

The script freezes the Python photo engine, installs the pinned npm dependency tree, checks the Svelte frontend and builds the Tauri NSIS installer. The standard output is `src-tauri\target\release\bundle\nsis\Stillroom_1.0.0_x64-setup.exe`. A custom `CARGO_TARGET_DIR` changes the output root. For development, prepare the worker with `.\scripts\build-windows.ps1 -EngineOnly`, run `npm ci`, then `npm run tauri -- dev`.

The Rust shell owns the window, native folder picker, media URLs and a private pipe to the packaged worker. Svelte and TypeScript render the interface. Python, SQLite, Pillow, pillow-heif, BLAKE3 and OpenCV handle files and analysis. The app uses local components and has no account, telemetry or hosted API.

## Project files

- [Identity and artwork](brand/IDENTITY.md)
- [Project plan and verification record](docs/PROJECT.md)
- [Desktop API contract](docs/API.md)
- [Model sources, checksums and licences](engine/models/README.md)
- [Release checks](docs/VERIFICATION.md)
- [Distribution components and notices](docs/COMPONENTS.md)

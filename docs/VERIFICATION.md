# Release verification

Test environment: Windows 11 x64, WebView2 158, AMD Ryzen 5 7600X and 32 GB RAM. All imports and recycle actions used disposable files.

## Installed Windows release

The final 1.0.0 per-user NSIS installer was installed on 26 November 2026. The WebView2 suite opened the installed executable with isolated application data, added 21 photos through its visible form, and recorded eight passing check groups. It observed no JavaScript exceptions or external HTTP requests from the app’s webview.

| Screen or action | Observed result |
| --- | --- |
| First launch and import | Empty library, working folder form, complete timeline and decoded thumbnails. |
| Search and preview | A filename query found its original, and the full preview loaded its JPEG and metadata. |
| Folders | The selected real directory contained the expected six files. Captions remained visible below their image covers. |
| People | The two distinct portraits of one subject were grouped. Naming, searching by name, splitting and merging worked. The test collection produced five groups. |
| Duplicates | Two exact pairs and one similar pair appeared. Recycling stayed disabled until a keeper was chosen. After confirmation the disposable file disappeared, its counterpart retained the original bytes and keeping both removed the reviewed similar pair. |
| Restart | Library contents, names, group membership and previous duplicate decisions persisted. |
| Organised copy | A second import through the form placed a byte-identical file in its expected year/month/day directory and preserved its source. |
| Source removal | Removing that source removed it from the catalogue and preserved the original, managed copy and other library source. |

Two native shell checks used a disposable folder with spaces. The Windows folder picker returned the selected path to the form. **Show in Explorer** selected the precise on-disk original, as confirmed by Explorer's selected-items collection.

The installer is unsigned. Its SHA-256 is `2fd2d40bc87838e1d2591ee70d717e7d6645d194cc0d0e853d1b7acda143fcaa`. Windows 10, machines without WebView2, and recognition accuracy across real family archives were outside this release test.

## Automated checks

- **Catalogue and face engine.** Eight Python tests exercise formats, EXIF capture dates and orientation, verified copies and collisions, pause/restart, Unicode paths and search, source removal with overlapping roots, exact/near duplicates, missing or changed files, real face inference, manual merge/split/name and persistence.
- **Desktop host.** A Rust test verifies that media requests only resolve approved cache types and positive numeric identifiers. The Svelte type and accessibility checks report zero errors and warnings. The production Vite and native release builds pass.
- **Frozen worker.** The release executable imported eight files across seven image format families (including actual HEIC). Every copied file matched the SHA-256 of its source. It generated thumbnails and previews, found exact and similar duplicates, recognised faces and preserved accented filenames and capture-date folders.
- **Windows Recycle Bin.** A separate test independently located a recycled disposable duplicate in the Windows shell, restored it, and verified that a rescan recognised it and its intact counterpart.

## Sample performance

The source worker indexed 300 local 800 × 600 JPEGs (12.51 MB) in **11.77 s**, including its CPU face pass. The collection comprised 240 procedural images and 60 variants of three portrait fixtures. Across 100 warm calls, median status latency was **0.52 ms** and median filename search returning ten records was **0.96 ms**. The measurements cover the worker’s process interface and exclude GUI rendering. Larger libraries, high-resolution originals and slower storage need separate measurement.

## Repeat the checks

Install Python 3.11 test dependencies in the build environment and run the following from the source directory:

```powershell
python -m pip install -r engine/requirements.txt pytest
python -m pytest -q tests
python scripts/verify-frozen-worker.py runtime/stillroom-engine.exe engine/models
cargo test --release --locked --manifest-path src-tauri/Cargo.toml
npm run check
```

Open a terminal with no other Stillroom window running, and pass the real installed executable to the desktop smoke script. It creates an isolated disposable library, launches WebView2, drives the UI by its visible controls, and writes screenshots and a JSON report to the specified output folder. Its fixture generator uses the supplied synthetic photographs.

```powershell
node scripts/smoke-desktop.cjs "$env:LOCALAPPDATA\Programs\Stillroom\stillroom.exe" .build/desktop-check ".build/venv/Scripts/python.exe"
```

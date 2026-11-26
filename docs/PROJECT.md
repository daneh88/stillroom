# Stillroom

Stillroom is a local Windows desktop photo library. The deliverable is an installable Windows x64 app and its buildable source. Its first launch opens an empty library and lets the owner choose what to index. No account or hosted service is needed.

## Product and implementation plan

1. Preserve the mockups’ warm paper, forest green and editorial typography. Finish an original small-size app mark, a vector wordmark and lockup, colour system, local fonts and a short usage guide.
2. Build a Tauri 2 Windows shell with a Svelte and TypeScript frontend. Use a single bundled CPU worker, communicating over local process pipes, for SQLite, image codecs, hashing and OpenCV. Package both processes, fonts and face models together. The worker starts its scan threads on demand.
3. Support two import modes. Index a selected existing folder in place, or copy its images into a separate destination using capture-date folders. Verify copied contents, preserve source files, avoid collisions, and allow interrupted work to resume. Track progress, pause, resume and rescan. Account for unavailable folders and damaged images. Target JPEG, PNG, WebP, TIFF, BMP, GIF and HEIC/HEIF still images.
4. Create a searchable timeline, a physical folder browser, full-photo previews with metadata, and an empty-library experience. Load images on demand. Provide exact and visually similar duplicate review, inspect both versions, keep both, or explicitly recycle an individual duplicate using Windows’ Recycle Bin.
5. Detect and match faces locally with YuNet and SFace. Provide group inspection, naming, merging and correction. Keep decisions across restarts and rescans. Expose model and scan errors.
6. Test with isolated generated photos and copies. Verify exact and near matches, metadata dates, safe import/collisions, restart and rescan, recognition and manual corrections. Drive the packaged app through WebView2 on Windows, including visible first launch, import, photos, people and duplicate actions. Build and smoke-test the Windows distribution. Record actual results and limits here and in the README.

## Internal interface

The UI calls Tauri `api` with `{method, params}` (camelCase JSON). The Rust host forwards newline-delimited JSON on private stdin/stdout to one bundled worker, using `{id,method,params}` / `{id,result}` or `{id,error}`. Native folder selection uses Tauri command `pick_folder`; releasing the dialog returns a string or null. Media URLs are available from the UI helper for `thumb/{photoId}`, `preview/{photoId}` and `face/{faceId}`. Cache files are `thumbs/{id}.jpg`, `previews/{id}.jpg` and `faces/{id}.jpg` inside application data. Call `photo` before displaying a full preview. The worker entry accepts `--data-dir PATH` and `--models-dir PATH`. See `API.md`.

## Verification record

Objective: a usable, branded, offline Windows application implementing the four mockup screens.

Last verified on 26 November 2026: the final Windows x64 installer installed and passed all eight end-to-end check groups in the native WebView2 client. The installed worker and models match their release inputs. Eight engine tests, the Rust media-path test and the frozen seven-format import test passed. The Svelte production build reports zero errors or warnings. The actual Windows folder picker and Explorer selection were also exercised. See [release verification](VERIFICATION.md).

Release status: version 1.0.0 complete. No outstanding acceptance blockers. The source and Windows installer are available alongside the project. Changes made to personal libraries in normal use are stored separately from the application installation.

# Stillroom

Stillroom is a Windows x64 desktop application for organising photos stored on local disks. A new library starts empty. The owner chooses which folders to index or copy. All image processing, recognition and catalogue management run on the PC.

## Product

The interface uses warm paper and forest green, an original stacked-photo mark, Instrument Serif headings and DM Sans controls. The catalogue has six views.

| View | Purpose |
| --- | --- |
| Timeline | Browse by capture date, search the library, inspect a preview and reveal its original in Explorer. |
| Albums | Mix hand-picked photos with rules that include current and future photos of selected people. |
| People | Review face groups, name new people, assign matches to existing people, merge groups and separate incorrect matches. |
| Tags | Browse locally recognised visual subjects and filter photos by tag. Contextual suggestions are labelled in the interface. |
| Folders | Browse the real directories containing the indexed or managed originals. |
| Duplicates | Review exact and similar pairs individually or preview and recycle verified exact copies in bulk. |

Indexing in place preserves existing folder structure. Organised import verifies copies, handles filename collisions and creates capture-date folders. The jobs support pause, resume and restart. The library activity panel lists sources and scan errors. [User guide](../README.md) · [Brand identity](../brand/IDENTITY.md)

## Implementation

The Tauri 2 host owns the Windows window, native folder picker, Explorer integration and local media protocol. Svelte and TypeScript render the views. The Rust host and bundled Python worker exchange newline-delimited JSON over private process pipes. SQLite stores the catalogue and review decisions. OpenCV runs YuNet and SFace. ONNX Runtime runs the bundled TinyCLIP image encoder on the CPU. Tags are cached per image content hash and model version.

The worker emits `library-changed` with a revision and the affected domains. The host forwards that event to the local WebView2 client. The UI subscribes before loading current status, combines notifications received close together and retains changes that arrive during an in-flight request. A progress-only event updates status without querying the photo grid. An idle window has no status polling timer.

Windows filesystem notifications monitor available **Index in place** roots recursively while the desktop application is open. The watcher coalesces related events and queues a rescan of the affected root. Use **Rescan folders** for changes made while Stillroom was closed or after reconnecting an unavailable source. Dated imports remain explicit. To watch a managed destination independently, add that destination as an indexed root.

Exact bulk recycling takes a preview token, processes a frozen list in batches and rechecks the original files on disk. Files protected by **Keep both** are preserved. The completion response includes skipped files and errors. The API contract describes the catalogue operations, events and local media URLs. [Desktop API](API.md)

## Verification record

Stillroom 1.5 includes dismissed people, reversible face decisions, smart albums, local backup and restore, movies and Live Photos, and opt-in phone transfer. The timeline supports continuous scrolling, layout and date controls, favourites, archive, stacks and date correction. Albums export to folders or ZIP files. Settings includes Windows OCR and appearance controls. [1.5 Windows verification](VERIFICATION-1.5.md)

The 1.0 Windows installer passed the original desktop scenarios, including import, face correction, duplicate review, restart, the native folder picker and Explorer selection. [1.0 release verification](VERIFICATION.md)

On 27 November 2026 the 1.1 production frontend passed type checks and built with zero Svelte warnings. A Chrome client connected to the real isolated worker exercised suggested and typed identity assignment, tag filtering and search, filesystem notifications, frozen bulk previews and changes arriving during an in-flight request. A 14-file clean-up recycled 13 verified copies and skipped a file whose contents changed after preview. The measured idle window made zero catalogue calls over five seconds. The 1.1 release record tracks packaged Windows checks and their limits. [1.1 release verification](VERIFICATION-1.1.md)

Version 1.2 adds albums. SQLite stores each album’s chosen people, manually added photos and explicit removals. Membership follows current face assignments, including after a person is merged. The album grid listens for photo, people and album changes. [1.2 release verification](VERIFICATION-1.2.md)

Version 1.3 adds a review of unnamed faces from a named person’s page. Existing named groups provide the starting examples. Confirmed suggestions supply additional examples for future imports. [1.3 face matching and verification](VERIFICATION-1.3.md)

Version 1.4 adds a live count of unseen suggested matches and a per-person bulk confirmation preview. Opening a review records which suggestions were shown. Accepting the preview saves eligible assignments together and updates people-based albums. [1.4 release verification](VERIFICATION-1.4.md)

The comparison records features implemented in Stillroom and ideas for future releases. [Feature comparison](GOOGLE-PHOTOS.md)

# Distribution components

The Windows installer includes the desktop host, web interface, Python runtime, native codecs, face models and visual-tag model. The desktop uses Microsoft Edge WebView2 installed on Windows. Build-time package resolution is recorded in `src-tauri/Cargo.lock`, `package-lock.json` and `engine/requirements.txt`.

| Component | Use | Upstream |
| --- | --- | --- |
| Tauri | Native Windows window, process isolation and local media protocol | [tauri](https://github.com/tauri-apps/tauri) |
| Svelte | Packaged user interface | [svelte](https://github.com/sveltejs/svelte) |
| CPython and SQLite | Local worker and catalogue | [www.python.org](https://www.python.org/) and [sqlite.org](https://sqlite.org/) |
| Pillow and pillow-heif | Metadata, previews and still-image decoding | [Pillow](https://github.com/python-pillow/Pillow) and [pillow_heif](https://github.com/bigcat88/pillow_heif) |
| OpenCV and NumPy | Perceptual fingerprints and CPU face inference | [opencv.org](https://opencv.org/) and [numpy.org](https://numpy.org/) |
| BLAKE3 | File-content hashes | [BLAKE3](https://github.com/BLAKE3-team/BLAKE3) |
| Send2Trash and pywin32 | Windows shell recycling | [send2trash](https://github.com/arsenetar/send2trash) and [pywin32](https://github.com/mhammond/pywin32) |
| YuNet and SFace | Face detection and feature extraction | See the pinned versions and notices in [the models directory](../engine/models/README.md). |
| TinyCLIP ViT-8M/16 | Local visual tags from photograph pixels and precomputed label vectors | [Pinned model, preparation, hashes and licence](../engine/models/TAGGING.md) |
| ONNX Runtime | CPU inference for the bundled TinyCLIP vision encoder | [Microsoft ONNX Runtime](https://github.com/microsoft/onnxruntime) |
| GeoNames cities1000 | Offline town, region and country names for photo locations (`engine/models/places.tsv.gz`, built by `scripts/prepare-places.py`) | [GeoNames](https://www.geonames.org/), CC BY 4.0. See [the notice](../engine/models/PLACES.md). |
| world-atlas and topojson-client | Offline world map outlines, derived from Natural Earth (public domain) | [world-atlas](https://github.com/topojson/world-atlas) and [topojson-client](https://github.com/topojson/topojson-client), ISC |
| watchdog | Native filesystem change events from indexed folders | [watchdog](https://github.com/gorakhargosh/watchdog) |
| Instrument Serif and DM Sans | Display and interface fonts | [instrumentserif](https://github.com/google/fonts/tree/main/ofl/instrumentserif) and [dmsans](https://github.com/google/fonts/tree/main/ofl/dmsans) |

Font notices are in `brand/licences`. Model licences sit beside the weights. The Windows distribution includes wheel-supplied notices under `engine/_internal/licences`, including the image codecs’ upstream notices.

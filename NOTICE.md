# Stillroom notices

Copyright © 2026 The Stillroom authors.

Stillroom is free software. You can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License or (at your option) any later version. The full text is in [`LICENSE`](LICENSE).

Stillroom is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY, without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.

## Third-party components

The Windows installer bundles the components listed in [docs/COMPONENTS.md](docs/COMPONENTS.md). Each keeps its own licence, and the installer carries the licence texts in its `licences`, `models` and `engine\_internal\licences` folders. The ones that need attribution or carry conditions are listed here.

| Component | Licence | Notes |
| --- | --- | --- |
| GeoNames place names (`engine/models/places.tsv.gz`) | CC BY 4.0 | Data © GeoNames, https://www.geonames.org/. Extracted and reduced by `scripts/prepare-places.py`. See [PLACES.md](engine/models/PLACES.md). |
| World map outlines (world-atlas, from Natural Earth) | ISC; Natural Earth is public domain | |
| YuNet face detector | MIT | OpenCV Zoo. See [engine/models](engine/models/README.md). |
| SFace face recogniser | Apache 2.0 | OpenCV Zoo. See [engine/models](engine/models/README.md). |
| TinyCLIP ViT-8M/16 image encoder | MIT | Microsoft Research. See [TAGGING.md](engine/models/TAGGING.md). |
| Instrument Serif and DM Sans fonts | SIL Open Font License 1.1 | See `brand/licences`. |
| libheif and libde265 (via pillow-heif) | LGPL 3.0 | Dynamically linked DLLs that can be replaced. |
| x265 (via pillow-heif) | GPL 2.0 or later | `libheif` links to it at load time, so the DLL ships although Stillroom only decodes HEIC. Source: https://github.com/Multicorewareinc/x265/tree/4.3 |
| MinGW-w64 runtime (via pillow-heif) | GPL 3.0 with GCC Runtime Library Exception; MIT and BSD | |

The GPL requires that whoever distributes a binary also makes the corresponding source available. Each Stillroom release publishes its own source archive. For the GPL and LGPL libraries above, the source is available at the upstream tags named in pillow-heif's `LICENSES_bundled.txt`, which the installer includes.

The face, tag and place data describe photographs only on the PC where Stillroom runs. Stillroom does not send them anywhere.

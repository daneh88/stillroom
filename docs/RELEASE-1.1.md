# Stillroom 1.1 verification

## Processing performance

On a Windows PC with a Ryzen 5 7600X and 32 GB RAM, the 1.1 worker completed a 48-image import in **8.13–8.92 seconds**, including CPU face recognition and visual tagging. The previous worker completed the same import in **12.99–13.51 seconds**. The two-run averages give a 36% reduction in elapsed time on this fixture.

| Measurement | Previous worker, runs 1 and 2 | 1.1 worker, runs 1 and 2 |
| --- | ---: | ---: |
| Whole import | 13.51 s / 12.99 s | 8.92 s / 8.13 s |
| Indexing and thumbnails | 2.04 s / 1.80 s | 0.92 s / 0.86 s |
| Analysis including image reads | 11.44 s / 11.16 s | 7.95 s / 7.20 s |
| Face detection and embedding extraction within analysis | 3.26 s / 3.30 s | 4.52 s / 3.96 s |
| Visual classification within analysis | — | 1.27 s / 1.17 s |

The input contained 44 distinct JPEGs plus four exact copies. Each file measured 4,000 × 3,000 pixels, giving 12 megapixels per image and 120.6 MB in total. Source photographs came from synthetic app and test fixtures. They were resized, cropped, given a small amount of seeded pixel noise, and encoded at JPEG quality 90. All four trials used the same bytes and fresh temporary catalogues on a local drive. The previous and new versions ran alternately through the worker’s normal JSON interface.

Classification and face inference overlap, so their individual timings include some of the same wall time. The new detector performed 44 runs and found two people on this fixture. The previous detector performed 48 runs and found none. The additional foreground-face pass explains some of the increased detection time. Decoder downsampling, parallel thumbnail preparation and reuse of results for exact copies reduced the overall time.

These measurements exclude fixture generation, application startup, GUI rendering and installer time. They establish behaviour on one machine and one small, warm-filesystem JPEG fixture. Other codecs, storage devices, photo contents and library sizes will give different results.

### Similarity lookup at catalogue scale

A separate SQLite microbenchmark populated 10,880 synthetic photo records and their perceptual-hash buckets. Across 22 lookups, both query plans returned the same 266 candidate records. The median lookup fell from **81.45 ms to 0.051 ms** by reading the indexed hash buckets first and then fetching the matching photo IDs. That measurement covers the candidate lookup within indexing.

## Bulk recycling

Automated catalogue tests exercised multiple exact-copy groups, verified keeper preference, a stale preview token, a file created after preview, an image with different encoding, an unavailable keeper, a new **Keep both** decision, and a file whose bytes changed while its size and timestamp stayed the same. The remaining eligible files could still be recycled. Retrying a finished batch preserved its result. [Catalogue tests](../tests/test_catalogue.py)

An independent Windows Shell check fed three equal JPEGs through the real worker. It recycled two, retained the third and verified that both removed items appeared in the Windows Recycle Bin. Invoking Explorer’s Restore returned both files to their original directory.

## Upgrade and tag backfill

The upgrade test used a previously indexed copy-mode library with three photo entries, two distinct file hashes, a saved person name and a disconnected source directory. Starting the upgraded worker produced two thumbnail reads, three completed progress items, zero reads from originals and zero face-inference calls. The person and face IDs survived. Searching for the football tag returned both exact copies, with their original filenames. [Catalogue tests](../tests/test_catalogue.py)

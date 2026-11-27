# Stillroom 1.4 suggested matches

Open **People** and choose a name under **New suggested matches**. The badge counts unseen suggestions across people. One face can initially be suggested for two people. Opening a review shows unseen faces first and marks only the displayed suggestions as seen. A seen face stays available for a decision. The read state survives a restart. [People notice](screenshots/match-notice-1.4.png)

Choose **Accept all** in one person’s review to see their name and the full eligible count. Confirmation includes suggestions beyond the current page. When two faces in one photo could be the same person, both stay in individual review. The worker checks the preview again before saving it. Each accepted face becomes an example for future imports and can bring the photo into albums that follow that person. [Bulk confirmation](screenshots/accept-all-1.4.png)

## Windows checks

The Windows desktop checks used a disposable library and portraits derived from the existing synthetic test fixtures. A first import produced one suggestion. Opening the review cleared the badge and left the face pending. A later import produced 105 unseen suggestions, bringing the pending total to 106. After the first 16 were displayed and Stillroom was restarted, the notice opened 16 different unseen faces. Cancelling the bulk preview left all 106 pending. Accepting the preview cleared the badge and the automatic album contained the original portrait and all 106 accepted photos.

The engine tests also exercised a batch of 157 eligible faces, later arrivals, changed assignments, newly ambiguous group shots, a database commit failure, and retrying after a subsequent correction. The seven-format frozen-worker check covered the local codecs, face recognition and visual tags. The compact interface was exercised in Chrome at 800 × 570 with 148 synthetic suggestions.

On 27 November 2026 the installed WebView2 app passed all 26 desktop check groups with zero JavaScript exceptions or external WebView requests. All 35 engine tests, 16 subtests and the Rust host test passed. Svelte reported zero errors and warnings. A separate event-stream check on the frozen worker observed a notification after each committed manual decision and a single notification for a newly displayed page. A repeated acknowledgement emitted no event.

The per-user installer upgraded version 1.3 and reopened the existing catalogue. All rows across 15 tables matched the pre-upgrade SQLite backup, including face assignments, confirmed examples, dismissals, album rules and photos. SQLite integrity and foreign-key checks passed. The migration queued zero scans and marked zero suggestions as seen.

The 209 installed worker and model files matched the build by SHA-256. The installed desktop binary also matched the release host with Tauri’s NSIS bundle marker. The unsigned 96,436,661-byte installer has SHA-256 `f9ff36c69889d541673430f17c40e896d52ec3cbe6560d853ef469d5ebaa4961`.

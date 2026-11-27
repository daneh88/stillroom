# Stillroom 1.3 face matching

Open **People**, choose a named person and select **Find more photos of this person**. Stillroom compares saved face measurements from that person's group with faces in unnamed groups. The review shows a crop, filename and capture date. Select a crop to inspect the full photo.

**Confirm** moves the selected face into the named group and saves a reference for future imports. An album following that person then includes the photo according to its existing rules. **Dismiss** remembers who the face was rejected for. Separating an incorrect face from a named group also records that correction.

## How examples are used

The upgrade seeds references from existing named groups. Versions through 1.2 recorded group membership without distinguishing individual approvals, so a starting group can contain past automatic assignments. Naming a group or explicitly merging a group into a named person supplies examples from that group. An individually confirmed face supplies its own example. A new automatic match joins the person’s photos and albums without becoming a new reference on its own.

The matcher compares each incoming face with the distinct available reference measurements for each named person. Earlier photos, recent photos and the examples in between can all contribute. It keeps the strongest match for each person, then checks its absolute score and the margin over competitors. This uses the bundled SFace model and requires no model download, retraining or new detection pass over the library.

Review uses a lower similarity threshold than automatic assignment. The worker only suggests a currently unnamed face, filters out unavailable photos, honours dismissals and skips photos in which the chosen person is already present. Accepting a suggestion affects one face, including when its former unnamed group holds several people. Existing album exclusions still apply.

## Comparison with 1.2

A disposable collection used five image files derived from synthetic portraits. Both versions saw the same sequence of imports and the same three faces assigned to Jo before the final import. The last image resembled the confirmed middle example more closely than the first or latest portrait. The frozen 1.2 worker left it outside Jo’s group. The 1.3 worker matched it and the automatic album acquired the fourth portrait. This fixture exercises the effect of the selected references. It does not measure accuracy across children’s ages.

## Windows release

On 27 November 2026 the per-user installer upgraded the existing 1.2 installation and reopened the catalogue. A private SQLite backup taken just before installation matched all pre-existing rows in twelve tables covering photos, face and tag scans, assignments, sources, reviews and albums. Every previously named face was seeded as a reference. No recognition job was queued.

The installed WebView2 client passed 23 end-to-end check groups using disposable libraries. The three new groups exercised inspecting a suggestion, confirming only one face from a two-face unnamed group, dismissing the second through a restart, and matching the next import against the confirmed example. The suite recorded zero JavaScript exceptions or external HTTP requests. [Installed review screen](screenshots/face-suggestions-1.3.png)

All 27 engine tests, eight subtests and the Rust host test passed. Svelte reported zero errors and warnings. The frozen worker passed the seven-format codec and independent-import recognition checks. The 209 installed engine and model files matched the build by SHA-256. The unsigned 96,410,155-byte installer has SHA-256 `c0e06636dc424fe2ea176ec08a2f5dc2cec0134c974453267470bbb7513353a6`.

To repeat the complete UI scenario with the installed worker, run the following from the source directory. The suite creates separate disposable profiles.

```powershell
node scripts/smoke-desktop.cjs "$env:LOCALAPPDATA\Programs\Stillroom\stillroom.exe" .build/desktop-check ".build/venv/Scripts/python.exe"
```

# Stillroom 1.5 for Windows

## Face suggestion ranking in 1.5.5

**Supported by examples** is a subset of weaker matches for individual review. It requires the same person to lead the visual comparison and have three confirmed reference pictures with cosine scores of at least 0.50, 0.48 and 0.46. The best qualifying reference must lead every other named person by at least 0.045. Matching file hashes, near-identical photo fingerprints and nearly identical face measurements are excluded when selecting these examples. Each reference crop opens its source picture.

An earlier face rejection for the same person can move a weaker candidate down the list if the rejected face scores at least 0.52 and exceeds the best positive example by at least 0.035. A whole-photo dismissal does not identify an individual face as a negative example. The supported shortlist also checks for this contrary evidence.

The desktop test uses controlled face measurements to put one candidate just below the strong threshold. It opens a supporting original and dismisses the candidate. Separate fixtures exercise real face recognition and explicitly confirming the name on an automatically assigned portrait. These regression cases test the review behaviour. Accuracy on previously unnamed family photos requires the owner’s decisions.

On 27 November 2026 the release passed 51 Windows desktop checks, 64 engine tests, 26 subtests and both Rust tests. Svelte reported zero errors and warnings. After installation, the application reopened and the contents of all 28 checked catalogue tables and views matched the pre-upgrade backup.

## Person covers and unnamed face rescans in 1.5.4

The cover picker shows the original picture and the face crop used for the portrait. The desktop test chooses a different cover, reopens the library, checks the People card and then switches the profile back to automatic. Engine tests cover offline originals, reassigned faces, merged identities and backup restoration.

The rescan compares existing unnamed faces with every named person who has reference faces. The desktop test opens weaker candidates, confirms one and checks that its new reference promotes another to a strong match. It then finds the strong match again after it has been seen and verifies that dismissing it removes it from the next scan. A larger fixture exercises seven pages of ranked results.

On 27 November 2026 the packaged Windows app passed 49 desktop checks. The engine passed 60 tests and 21 subtests, Rust passed both host tests and Svelte reported zero errors and warnings. The installed host and all 211 engine and model files matched the tested build. All rows in the 27 checked catalogue tables and views matched the pre-upgrade backup.

## Dismissing a photo in 1.5.3

The suggestion review offers **Dismiss face** for one detection and **Dismiss photo** for a picture in which the named person does not appear. The latter records the person and the file’s content hash. It covers every face in the photo, exact copies already in the library and identical files imported later. Other people’s reviews remain available. An immediate **Undo** reverses the photo decision and preserves earlier face decisions. Cropped or re-encoded versions can be reviewed separately.

The Windows release build passed 45 desktop check groups using disposable libraries. The suggestion review test dismissed a group photo, imported a renamed copy, then restarted the app. Both files stayed out of both match tiers for the selected person and remained available to review for another person. The engine passed 55 tests and 18 subtests. Svelte reported zero errors and warnings.

## Suggestion review in 1.5.2

The Windows desktop suite reviews a photo with two detected faces. One face is a possible match for two named people. Clicking **Ignore this face** removes it from both reviews. **Undo** makes it available again. A second ignore persists after restarting. The other face in the photo and another photo from the same unnamed group remain available, and the original file retains its exact bytes.

The review opens on **Strong matches** even when only weaker matches exist. A bulk acceptance scenario assigns 106 strong matches and leaves the weaker match for individual review. An engine test also keeps a strong match out of bulk acceptance when another face in the same photo could be that person. [Suggestion controls](screenshots/suggestion-controls-1.5.2.png)

On 27 November 2026 the installed 1.5.2 release passed all 43 desktop check groups and Svelte reported zero errors and warnings. The engine passed 53 tests and 18 subtests. After upgrading from 1.5.1, a comparison with the verified pre-upgrade backup found identical rows across 25 catalogue tables and views, including album membership and past face decisions.

## Group naming in 1.5.1

The desktop regression opens an unnamed group from its card or profile, saves a new name, then checks the remaining naming queue. It also assigns groups to an existing person by clicking a suggestion and by typing the same name. In each case the next visible **Name group** button receives keyboard focus. After the final group, focus moves to the **People** heading.

## Installed 1.5.0 release

On 27 November 2026, the Windows x64 installer upgraded a working 1.4 library. A verified SQLite backup was taken before the upgrade. After reopening through the installed application, all rows in 16 existing catalogue tables matched the backup, including face assignments, album choices, duplicate decisions and seen suggestions. Database integrity and foreign-key checks passed. The upgrade left no scan jobs queued.

The installed application passed 42 desktop check groups in disposable libraries. These comprised 28 library and people checks, six timeline checks, five settings and storage checks, and three video and phone checks. The engine passed 50 tests and 16 subtests. The Rust host passed both tests. Svelte reported zero errors and warnings. All 211 installed engine and model files matched their build hashes, and the installed host matched the release build with its NSIS bundle marker.

The installer is 97,341,296 bytes. Its SHA-256 is `5a42522981322ab5ad8159ad5fd9bfe3aeec66fe879ee223d1e95c68d575a810`.

## People

The release scenarios use disposable portraits. Dismissing a group removes it from **Needs a name** and from candidates for named people. **Dismissed people** restores it. The original photos remain visible. A separate test accepts 106 faces, corrects one to another person in the photo viewer and undoes the remaining batch. History records decisions made with version 1.5. Earlier versions did not store the information needed to reconstruct the original assignments. A manually placed face tag works in albums without fabricating a recognition measurement.

## Timeline and appearance

A synthetic catalogue with 1,400 photos exercises windowed scrolling, all three grid sizes, day headings and continuous layout. Tests jump to an older year, scroll from that position and import a photo predating the collection while the app is open. They also cover favourites, archive, smart rules, stacks and date changes that survive a rescan. The dark appearance is verified after restarting the app. [Dark timeline](screenshots/timeline-dark-1.5.png)

## Backup, export and search

The Windows WebView2 suite creates an image containing a printed football fixture, enables text indexing and finds it through the search field. It creates a date-based album and compares its ZIP export with the original file bytes. It backs up the library with originals, cancels a prepared restore, then restores on a fresh profile. The recovered album rule, text index, thumbnail, relocated original and restart are checked. Additional engine tests exercise disconnected destinations and interrupted restores.

## Video and phone import

A generated H.264 MP4 plays and seeks. A short Apple-marked H.264 MOV plays from its paired still and the viewer returns to the still when playback ends. A mobile-sized browser uploads actual files through a temporary pairing session. The library updates while open and the receiver closes on request. The phone test uses the loopback interface. Playback of other encodings, including HEVC, depends on the Windows and WebView2 codecs. A physical handset and home router were outside the test setup.

## Repeat the desktop checks

Run these in the source directory with the Python environment used by the build. Each command creates a disposable library.

```powershell
$exe = "$env:LOCALAPPDATA\Programs\Stillroom\stillroom.exe"
$python = ".build/venv/Scripts/python.exe"
node scripts/smoke-desktop.cjs $exe .build/check-desktop $python
node scripts/smoke-timeline.cjs $exe .build/check-timeline $python
node scripts/smoke-library-tools.cjs $exe .build/check-library $python
node scripts/smoke-media.cjs $exe .build/check-media
```

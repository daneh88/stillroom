# Stillroom

**A photo library for Windows that keeps everything on your PC.** Stillroom works like an online photo service, with a timeline, people, places, memories, albums and duplicate clean-up, but it needs no account, cloud or server. Face recognition, text recognition, tagging and place names all run locally, and nothing is sent anywhere.

![Stillroom's Timeline in dark mode, with a row of memory cards above the photos](docs/screenshots/timeline-memories-1.7.png)

**[Download the Windows installer](https://github.com/daneh88/stillroom/releases/latest)** for Windows x64. Stillroom is free and open source under the [GNU GPL v3](LICENSE).

The rest of this page is the user guide for Stillroom 1.7.

## Start your library

Open **Stillroom** from the Start menu after running the Windows installer. Select **Import photos**, then choose a source folder with **Browse…** or paste its absolute path.

- **Index in place** reads an existing folder tree. New, changed, moved and removed images in a connected indexed folder trigger a background rescan while Stillroom is open.
- **Create dated folders** makes verified copies under a separate destination in `YYYY\MM\DD` folders. Capture time comes from EXIF when available, with the file’s modification time as the fallback. Different contents with the same filename receive a numbered name. The source files stay in place.

Open **Local library** at the foot of the sidebar for progress, errors, source removal, pause, resume and **Rescan folders**. Use a rescan after an offline edit, after reconnecting a drive, or to import newly added files from a dated-copy source. A dated-copy destination receives automatic change notifications only when you also add it as an **Index in place** source. Removing a library source keeps its files on disk.

For a phone import, open **Import photos → From phone** and choose a receiving folder. Open the address on a phone on the same trusted home network, enter the eight-digit pairing code and choose the files to send. This is a local HTTP transfer. The session lasts 30 minutes and **Stop transfer** closes it earlier. The receiving folder is indexed automatically.

## Find photos

- **Timeline** scrolls continuously through the library. Under **Layout**, choose small, medium or large tiles, a continuous grid or day headings, and optional stacks of similar shots. Use the date slider or month list to jump across years. Open a stack to choose its top pick. The star saves a favourite. **Select** lets you archive, unarchive or change the catalogue date for multiple items. The collection menu opens Favourites and Archive.
- **Search** with **Ctrl K** for filenames, paths, dates, named people or automatic tags. Under **Settings → Text inside photos**, enable local text indexing to search words on screenshots, signs and documents. Windows supplies the OCR language. The first pass runs in the background after import and previously checked content is reused.
- **People** shows named groups and faces that need review. Choose **Name group**, type part of an existing name and select the matching person. After you name an unnamed group, Stillroom returns to **Needs a name** with the next group ready. Saving the same name with different capitalisation or surrounding spaces also assigns the group to that person. For older libraries with several people who share a name, select the intended suggestion explicitly. Open a person to edit their name, merge groups, or use **Review face matches** and **Separate** to correct an assignment.
- **Tags** lists locally recognised subjects. Select a tag to see matching photos, or choose a tag from the photo preview. Examples include *Beach*, *Football* and *Dogs*. *Holiday* is marked as a suggestion because travel context is inferred. Some photos receive no tag.
- **Folders** shows physical directories and filenames. Choose a folder to inspect its contents. The library updates open views when a scan or an edit changes their contents.

## Memories and places

- **Memories** appear as a row of cards at the top of the Timeline when you view all photos, and the **Memories** page in the sidebar collects them: *On this day* in earlier years (or the same week when the day has none), this time of year *over the years*, named people *through the years*, trips away from home and the *best of each year*. Open a card for a full-screen story that moves on by itself. Pause it, step through it with the arrow keys, view all its photos as a grid, or choose **Hide this memory** to remove it for good. Archived photos, screenshots, documents and near-identical shots are left out.
- **Places** shows photos with a location as thumbnail pins on a world map that works offline. Scroll or pinch to zoom, select a pin to list its photos, or choose a country or town from the side panel. Searching the library for a town, region or country also finds its photos. The photo preview names the place a photo was taken; select the name to open it on the map.
- **Set location.** On the Timeline, choose **Select**, pick photos and choose **Set location** to search for a town and save it, or choose **Remove location**. A location you set is kept when the folder is rescanned.
- Locations are read from photo EXIF and from iPhone and Android videos. Photos indexed by an earlier version are checked again in the background; this adds locations and repairs dates that had fallen back to the file's modified time. The Places page reports photos it couldn't read, which are tried again the next time Stillroom starts. Town names come from the bundled GeoNames list (CC BY 4.0), and nothing is sent anywhere.

## Find more photos of a person

To choose the portrait shown for a named person, open their profile in **People** and choose **Choose cover photo**. Pick a photo that already belongs to them and save it. Select **Choose automatically** in the picker to switch back.

Choose **People → Rescan unnamed faces** to compare the faces already found in your library with everyone you’ve named. This includes unnamed faces in group photos where someone else is already named. Open a name under **Strong matches**, **Supported by examples** or **All weaker matches**. Previous dismissals still apply. A scan alone never assigns a name.

In **People**, open a named person and choose **Find more photos of this person**. **Strong matches** shows faces with a high similarity score and a clear lead over other named people. Choose **Supported by examples** for weaker candidates that resemble three different confirmed photos of the same person and have a clear lead over other named people. The three reference crops open their original photos. **All weaker matches** includes the full list. Candidates that look distinctly more like an earlier face you rejected for that person appear further down. Both weaker views use individual review.

Click a crop to see the full photo. **Confirm** assigns that face to the person and makes it an example for future imports. To confirm a face that was named automatically or as part of a group, open **People in photo**, select the face and choose **Confirm this is [name]**.

- **Dismiss face** skips that face for the person you’re reviewing. Another face from the same group photo can still appear.
- **Dismiss photo** skips every face in that picture for this person, including exact copies of the file. Other people can still be suggested in the same picture. A cropped or re-encoded version can appear separately.
- **Ignore this face** skips that detection for everyone.

The photo stays in your library. Use **Undo** immediately after dismissing a photo or ignoring a face to reverse that action.

The **People** badge counts unseen strong matches. Open **New suggested matches** to see those faces first. Bulk acceptance applies to strong matches across all pages. Check the name and count before confirming. If several faces in one photo could be that person, choose the correct face individually.

Stillroom uses faces already grouped under a name as starting examples when upgrading an older library. Confirming photos from different ages and appearances gives the matcher more examples for that person. Albums following the person update when you confirm a match.

Use **Dismiss** on an unnamed group to remove it from **Needs a name** and future suggestions for named people. **Dismissed people** lets you bring it back. The pictures stay in your timeline. A separately detected group for the same stranger may need its own dismissal.

Open **People → Recently accepted** to inspect new single or bulk decisions and undo one face or a whole batch. Later corrections are preserved. History starts with decisions made in version 1.5. Open a photo to correct a detected face directly or place a tag on a missed face. A manually placed tag adds the person to the photo and their albums.

## Make an album

Open **Albums** and create an album. Choose **Any selected person** or **Everyone together**, optional date boundaries and one or more visual tags. The date and tag rules also work on their own. All selected tags must be present. The rule applies to the existing library and future imports. You can also save a rule from **Timeline → Filters**.

Use **Add photos** inside an album to select pictures by hand. You can also open a photo anywhere in the library and choose **Add to album**. Manual choices and people rules work together. A photo appears once in each album even if it qualifies in several ways.

You can rename an album or change its people later. A manually added photo stays when you change a people rule. Removing a photo from the album hides it from that album until you add it back. Deleting an album removes its organisation and preserves all the photos on disk.

**Export album** copies the originals to a new ordinary folder or ZIP. A paired Live Photo includes its motion file. Exports can be opened without Stillroom.

## Review duplicates

In **Duplicates**, **Exact copies** compares original file contents. **Similar photos** finds visual matches, including some resized or recompressed versions. Select the file you want to keep, choose **Recycle other copy**, then confirm the paths. **Keep both** remembers the pair.

For bulk clean-up, open **Exact copies → Review all exact copies**. The preview shows the number and size of files eligible for recycling, plus up to eight example file choices. Stillroom protects every file involved in a previous **Keep both** decision. It then prefers a copy in an organised library, followed by the earliest file added. Confirm **Recycle … files** to send the verified extra copies to the Windows Recycle Bin. Similar photos stay in place. The completion summary reports files recycled, files skipped and any recorded errors. The size describes the files sent to the Recycle Bin. Windows reclaims space when those files are removed from the bin.

## Storage and formats

- **Backup and restore.** Choose **Settings → Back up**, choose a destination such as an external drive, and decide whether to include originals. Each backup is verified before publication. For a new PC, include originals, then use **Restore → Inspect backup → Restore originals to a new folder** on the new machine. With a catalogue-only backup, reconnect your original folders at the same paths. Restoring keeps the previous catalogue in the application's backups directory.
- **Appearance.** Settings offers **Light**, **Dark** and **Follow Windows**. The preference is retained when you reopen the app.
- **Images.** JPEG, PNG, WebP, TIFF, BMP, GIF and HEIC/HEIF still images are supported. Multi-frame files use the first frame. The orientation-corrected preview is up to 2,400 px.
- **Movies.** MP4, MOV, M4V and WebM files appear on the timeline and play with the codecs available to Windows and WebView2. Supported Apple motion companions play from the still photo. Use **Rescan folders** to discover movies in folders first indexed in older versions. Face and subject recognition operate on still images.
- **Analysis.** YuNet detects faces, SFace compares them and TinyCLIP supplies visual tags. The models run locally on the CPU. Face matches and subject predictions can be mistaken. BLAKE3 identifies exact contents. Perceptual hashes, colour and aspect ratio help identify similar images. Heavy crops and edits can escape matching.

## Build from source on Windows

Use Windows x64, the MSVC C++ build tools and Windows SDK, Rust stable for `x86_64-pc-windows-msvc`, Node.js 22.12 or newer with npm, Python 3.11 x64 and Microsoft Edge WebView2. WebView2 must already be installed for offline setup. The first source build downloads toolchain dependencies. The models, checksums, fonts and licences are included in the source.

Run this command in PowerShell from the project directory.

```powershell
.\scripts\build-windows.ps1
```

The script freezes the Python worker, installs the pinned npm dependency tree, checks the Svelte frontend and builds the Tauri NSIS installer. Its standard output is `src-tauri\target\release\bundle\nsis\Stillroom_1.7.0_x64-setup.exe`. A custom `CARGO_TARGET_DIR` changes the output root. For development, prepare the worker with `.\scripts\build-windows.ps1 -EngineOnly`, run `npm ci`, then `npm run tauri -- dev`.

## Licence

Stillroom is free software under the GNU General Public License, version 3 or later. See [LICENSE](LICENSE) and the [third-party notices](NOTICE.md). To help, read [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md).

## Project files

- [Project and implementation record](docs/PROJECT.md)
- [1.5 Windows verification](docs/VERIFICATION-1.5.md)
- [1.4 suggested matches and verification](docs/VERIFICATION-1.4.md)
- [1.3 face matching and verification](docs/VERIFICATION-1.3.md)
- [1.2 release verification](docs/VERIFICATION-1.2.md)
- [1.1 release verification](docs/VERIFICATION-1.1.md)
- [Google Photos feature comparison](docs/GOOGLE-PHOTOS.md)
- [Desktop API contract](docs/API.md)
- [Identity and artwork](brand/IDENTITY.md)
- [Model sources, checksums and licences](engine/models/README.md)
- [Distribution components and notices](docs/COMPONENTS.md)

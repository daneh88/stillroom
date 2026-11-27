# Stillroom 1.4

Stillroom is an offline photo library for Windows x64. Browse photos by date, person, physical folder or visual tag. Review exact copies in bulk and compare similar images side by side. The photo files, catalogue, face recognition and automatic tagging stay on your PC.

## Start your library

Open **Stillroom** from the Start menu after running the Windows installer. Select **Import photos**, then choose a source folder with **Browse…** or paste its absolute path.

- **Index in place** reads an existing folder tree. New, changed, moved and removed images in a connected indexed folder trigger a background rescan while Stillroom is open.
- **Create dated folders** makes verified copies under a separate destination in `YYYY\MM\DD` folders. Capture time comes from EXIF when available, with the file’s modification time as the fallback. Different contents with the same filename receive a numbered name. The source files stay in place.

Open **Local library** at the foot of the sidebar for progress, errors, source removal, pause, resume and **Rescan folders**. Use a rescan after an offline edit, after reconnecting a drive, or to import newly added files from a dated-copy source. A dated-copy destination receives automatic change notifications only when you also add it as an **Index in place** source. Removing a library source keeps its files on disk.

## Find photos

- **Timeline** groups photos by capture date. Select one for a larger preview, its date, dimensions, file size and path. **Show in Explorer** selects the original file. Press **Ctrl K** to search filenames, paths, dates, named people or automatic tags.
- **People** shows named groups and faces that need review. Choose **Name group**, type part of an existing name and select the matching person. Saving the same name with different capitalisation or surrounding spaces also assigns the group to that person. For older libraries with several people who share a name, select the intended suggestion explicitly. Open a person to edit their name, merge groups, or use **Review face matches** and **Separate** to correct an assignment.
- **Tags** lists locally recognised subjects. Select a tag to see matching photos, or choose a tag from the photo preview. Examples include *Beach*, *Football* and *Dogs*. *Holiday* is marked as a suggestion because travel context is inferred. Some photos receive no tag.
- **Folders** shows physical directories and filenames. Choose a folder to inspect its contents. The library updates open views when a scan or an edit changes their contents.

## Find more photos of a person

In **People**, open a named person and choose **Find more photos of this person**. The review uses saved face measurements to find possible matches among unnamed faces. Select a face crop to inspect the full photo and its date. **Confirm** adds that face to the person and makes it an example for future imports. **Dismiss** records your choice for that face and person. Other faces in the same picture or unnamed group keep their existing assignments.

The **People** badge counts unseen suggestions. Open **New suggested matches** or choose a person's name in that section to see their unseen faces first. Opening a review marks the suggestions shown on that page as seen. They remain available under **Suggested matches** until you confirm or dismiss them.

To accept a person's suggestions together, choose **Accept all** and check the name and count before confirming. This includes matches beyond the current page. If several faces in one photo could be that person, choose the correct face individually.

Stillroom uses faces already grouped under a name as starting examples when upgrading an older library. Confirming photos from different ages and appearances gives the matcher more examples for that person. Albums following the person update when you confirm a match.

## Make an album

Open **Albums** and create an album. Give it a name and, if you want automatic additions, choose one or more people. A photo joins the album when Stillroom recognises **any** selected person. The rule applies to the existing library and to future imports as face recognition finishes.

Use **Add photos** inside an album to select pictures by hand. You can also open a photo anywhere in the library and choose **Add to album**. Manual choices and people rules work together. A photo appears once in each album even if it qualifies in several ways.

You can rename an album or change its people later. A manually added photo stays when you change a people rule. Removing a photo from the album hides it from that album until you add it back. Deleting an album removes its organisation and preserves all the photos on disk.

## Review duplicates

In **Duplicates**, **Exact copies** compares original file contents. **Similar photos** finds visual matches, including some resized or recompressed versions. Select the file you want to keep, choose **Recycle other copy**, then confirm the paths. **Keep both** remembers the pair.

For bulk clean-up, open **Exact copies → Review all exact copies**. The preview shows the number and size of files eligible for recycling, plus up to eight example file choices. Stillroom protects every file involved in a previous **Keep both** decision. It then prefers a copy in an organised library, followed by the earliest file added. Confirm **Recycle … files** to send the verified extra copies to the Windows Recycle Bin. Similar photos stay in place. The completion summary reports files recycled, files skipped and any recorded errors. The size describes the files sent to the Recycle Bin. Windows reclaims space when those files are removed from the bin.

## Storage and formats

- **Catalogue.** On a standard installation, `%LOCALAPPDATA%\studio.stillroom.photos` holds `catalogue.sqlite3`, thumbnails, previews and face crops. SQLite holds names, embeddings, tags, review decisions and scan work. Close Stillroom and back up this directory to preserve its catalogue and your annotations. Back up your original photo folders separately.
- **Images.** JPEG, PNG, WebP, TIFF, BMP, GIF and HEIC/HEIF still images are supported. Multi-frame files use the first frame. The orientation-corrected preview is up to 2,400 px.
- **Analysis.** YuNet detects faces, SFace compares them and TinyCLIP supplies visual tags. The models run locally on the CPU. Face matches and subject predictions can be mistaken. BLAKE3 identifies exact contents. Perceptual hashes, colour and aspect ratio help identify similar images. Heavy crops and edits can escape matching.

## Build from source on Windows

Use Windows x64, the MSVC C++ build tools and Windows SDK, Rust stable for `x86_64-pc-windows-msvc`, Node.js 22.12 or newer with npm, Python 3.11 x64 and Microsoft Edge WebView2. WebView2 must already be installed for offline setup. The first source build downloads toolchain dependencies. The models, checksums, fonts and licences are included in the source.

Run this command in PowerShell from the project directory.

```powershell
.\scripts\build-windows.ps1
```

The script freezes the Python worker, installs the pinned npm dependency tree, checks the Svelte frontend and builds the Tauri NSIS installer. Its standard output is `src-tauri\target\release\bundle\nsis\Stillroom_1.4.0_x64-setup.exe`. A custom `CARGO_TARGET_DIR` changes the output root. For development, prepare the worker with `.\scripts\build-windows.ps1 -EngineOnly`, run `npm ci`, then `npm run tauri -- dev`.

## Project files

- [Project and implementation record](docs/PROJECT.md)
- [1.4 suggested matches and verification](docs/VERIFICATION-1.4.md)
- [1.3 face matching and verification](docs/VERIFICATION-1.3.md)
- [1.2 release verification](docs/VERIFICATION-1.2.md)
- [1.1 release verification](docs/VERIFICATION-1.1.md)
- [Google Photos feature comparison](docs/GOOGLE-PHOTOS.md)
- [Desktop API contract](docs/API.md)
- [Identity and artwork](brand/IDENTITY.md)
- [Model sources, checksums and licences](engine/models/README.md)
- [Distribution components and notices](docs/COMPONENTS.md)

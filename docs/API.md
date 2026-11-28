# Desktop API

The frontend calls the Tauri command `api` with `{method,params}`. The Rust host forwards the request to one local worker over UTF-8 JSON lines. Every request has an integer `id` and receives either `{id,result}` or `{id,error}`. Photo, face, person and source IDs are positive integers. Paths with identical contents retain distinct photo IDs.

| Method | Parameters | Result |
| --- | --- | --- |
| `status` | `{}` | `{total,roots,job,people,exact,similar}` |
| `import` | `{path,mode,destination?}` | `{ok:true}` queues a selected source. Modes are `index` and `copy`. Copy mode requires a separate destination directory. |
| `remove_root` | `{id}` | `{ok:true}` stops tracking a source and preserves files and overlapping source memberships. |
| `rescan`, `pause`, `resume` | `{}` | `{ok:true}` |
| `photos` | `{query?,folder?,person?,tag?,album?,offset?,limit?,order?}` | `{items:Photo[],total}` with a default page of 100 and maximum of 300. Ordering accepts `newest` and `oldest`. An album ID filters by its current members and combines with the other filters. |
| `photo` | `{id}` | Photo with a prepared preview and `tags:PhotoTag[]` |
| `folders` | `{}` | `[{path,count}]` |
| `tags` | `{}` | `[{name,count,inferred}]` across available files |
| `duplicates` | `{kind,offset?,limit?}` | `{items:[{a:Photo,b:Photo}],total}`. Kind accepts `exact` and `similar`. |
| `keep_both` | `{a,b}` | `{ok:true}` records a reviewed pair. |
| `recycle` | `{id,keepId}` | `{ok:true}` after validating the two files and moving the selected file to the Windows Recycle Bin. |
| `bulk_exact_preview` | `{}` | `{token,count,bytes,groups,protected,samples:[{keeper:Photo,remove:Photo}]}` |
| `bulk_exact_recycle` | `{token,limit?}` | `{done,total,processed,recycled,skipped,bytes,errors:string[]}` |
| `people` | `{}` | `[{id,name,faceId,coverFaceId,count}]`. The effective cover is `faceId`. A null `coverFaceId` means automatic. An empty name indicates an unnamed group. |
| `person_faces` | `{id}` | `[{id,photoId,name,captured}]` for available photos assigned to this person. |
| `set_person_cover` | `{id,faceId}` | Saves a face assigned to the named person as their portrait. Pass null to restore automatic selection. Returns `{ok:true}`. |
| `rescan_unnamed_faces` | `{}` | Compares eligible unnamed faces with current named profiles. Returns `{scannedFaces,scannedPhotos,namedProfiles,strongTotal,weakerTotal,supportedTotal,totalNew,people:[{id,strongCount,weakerCount,supportedCount,newCount}]}`. Match totals count person–face pairs. Supported is a subset of weaker. Reading the results preserves assignments and notification state. |
| `face_suggestions` | `{id,strength?,limit?,offset?,newFirst?,retainFaceIds?}` | Ranked candidates for one named person, as `{items:[{faceId,photoId,photoHash,sourcePersonId,name,captured,strength}],total,strongTotal,weakerTotal,exampleCount}`. The selected strength is `strong` (default), `weaker` or `supported`. A supported response includes `supportedTotal` and three `supportingExamples:[{faceId,photoId}]` on each item. Pass a zero-based offset to page through the ranked results. |
| `match_suggestion_summary` | `{}` | `{totalNew,totalPending,people:[{id,newCount,count}]}` counts current strong matches per named person. |
| `mark_match_suggestions_seen` | `{id,faceIds}` | `{ok:true,marked}` records which of up to 100 shown faces are still candidates for this person. |
| `preview_match_batch` | `{id}` | `{token,id,count,conflicts}` freezes the eligible strong matches for one named person across all pages. |
| `accept_match_batch` | `{id,token}` | `{accepted,skipped}` confirms the still-eligible members of the preview together. |
| `review_face_suggestion` | `{id,faceId,sourcePersonId,decision,photoHash?,undoToken?}` | Use `confirm` to assign the face, `dismiss` to skip it for this person, `ignore` to skip the detection for everyone, or `unignore` to undo that ignore. These return `{ok:true}`. For `dismiss_photo`, pass the displayed file’s `photoHash` to skip its contents for this person. The response also includes an `undoToken`. Pass the hash and token with `undo_dismiss_photo` to undo that decision. |
| `name_person` | `{id,name}` | `{ok:true,id}` returns the resulting person ID. Entering an existing unambiguous name merges the group into that person. An ambiguous existing name returns an error. |
| `merge_people` | `{sourceId,targetId}` | `{ok:true}` |
| `split_face` | `{faceId}` | `{ok:true}` assigns the face to a new unnamed group. |
| `albums` | `{}` | `[{id,name,count,coverId,personIds}]` sorted by album name and then ID. |
| `create_album` | `{name,personIds?,photoIds?}` | `{id}` creates the album and saves initial people and manually selected photos in one transaction. |
| `update_album` | `{id,name,personIds}` | `{id}` replaces the name and people rules and retains all manual choices. |
| `album_add`, `album_remove` | `{id,photoIds}` | `{ok:true}` explicitly includes or excludes the specified photos in one album. |
| `delete_album` | `{id}` | `{ok:true}` removes the album and its rules. Originals stay in the catalogue and on disk. |

`Photo` contains `id,name,path,folder,captured,width,height,bytes,format`. Capture time is local ISO date/time. `PhotoTag` contains `name,inferred,score`. The score is a cosine-similarity value. A broad inferred tag such as Holiday expresses a visual suggestion. A named tag filter uses case-insensitive equality. Text queries support substrings in paths, dates, person names and tag names.

Each source in `status.roots` has `id,path,mode,destination,lastError`. Job state is `idle`, `running`, `paused` or `error`. The job also reports `phase,done,total,errors,message`. Progress counts refer to the current phase. The tag upgrade scans cached thumbnails and shares classifications across files with the same content digest.

## Face suggestions

`id` identifies the named person being reviewed. The maximum result limit is 100. The response gives the total for the selected strength, totals for both strengths across the library and the number of distinct available reference faces. A strong match needs a cosine similarity of at least 0.52 and a lead of at least 0.035 over every other named person. Weaker matches use the existing review floor of 0.38 and allow a competing person to score up to 0.035 higher. Every candidate identifies its current unnamed group. The worker checks eligibility and group membership again when saving a decision.

Confirmation moves a single face and adds an individual reference. A face dismissal belongs to the named person and the measured face. A photo dismissal belongs to the named person and the file’s content hash. It applies to both review strengths, notification counts, bulk acceptance and automatic assignments when importing an exact copy. Undoing it preserves independent face decisions. Review changes emit a people change so open views can update.

The summary counts strong matches. A close call can appear under multiple people's weaker matches. Seen suggestions remain pending until the owner acts or the underlying match changes. Opening the People overview leaves this state intact. A client entering from a notification can pass `newFirst:true` to prioritise unseen suggestions and supply up to 100 currently displayed face IDs in `retainFaceIds` to keep eligible cards in place during live updates.

A bulk preview counts eligible faces and separately reports the number of faces that need individual review because multiple candidates for that person share a photo. Acceptance checks the original face, photo, measurement, source group and eligibility again before applying any assignments. Each accepted face becomes a confirmed reference. Changed or unavailable candidates are skipped. Matches discovered after the preview require another decision. Tokens last an hour in the current worker and the last 16 previews are retained. Repeating a committed token within that window returns its original receipt.

## Albums

Album names accept 1–200 characters after trimming. Each album has its own positive ID. Its members include the available photos explicitly added and the available photos containing any selected person. A photo with multiple matching faces appears once. The newest member supplies the cover, with higher photo IDs breaking capture-time ties. An empty album returns a null cover.

Person matches use current face assignments. Existing and newly recognised photos appear automatically. Renaming a person preserves the rule, merging groups transfers their rules to the surviving identity, and separating a face updates membership according to its new group. Removing a photo from an album saves an exclusion even if the person still matches. Adding the photo again clears that exclusion and includes it independently of future people-rule changes. Hidden or disconnected photos return when their catalogue IDs become available again.

Creating an album or editing a selection validates all submitted IDs. An unavailable photo or a deleted person causes the entire operation to roll back. Duplicate IDs and repeated add or remove operations are safe. The library stores album membership in SQLite.

## Exact-copy cleanup

The preview freezes the eligible file IDs, their content digests and the keeper for each group. It includes up to eight example removals. `count` and `bytes` cover the full plan. Bytes describe selected files. Filesystem compression, hard links and Recycle Bin retention affect space use.

Both endpoints of any existing **Keep both** decision are protected. Keepers are chosen from protected files first, organised-import files next, and then by the earliest catalogue ID. A fresh preview replaces the previous token. Tokens last for an hour after their most recent use and belong to the current worker process.

For progress updates, pass `limit:12` and reuse the same token until `done`. Totals are cumulative. Each operation verifies the current bytes of both files and keeps the retained file open with a Windows sharing lock. A missing keeper, newly protected candidate, hard link, changed file or shell failure produces a skip. The result includes up to twelve diagnostics. Repeating a completed token returns its final result.

## Live updates and native commands

The 1.5 worker adds the following operations. The existing album, photo and person IDs remain valid across an upgrade.

| Area | Operations and behaviour |
| --- | --- |
| People | `set_person_hidden {id,hidden}` changes an unnamed group's visibility. `hidden_people` lists dismissed groups. `recently_accepted` and `accepted_batch_items` page through recorded decisions. `undo_face_acceptance {id,faceId?}` reverses eligible decisions in one batch. `photo_people`, `correct_photo_face` and `add_manual_face` support the full-photo editor. For a measured named face without individual confirmation, `photo_people` returns `canConfirmExample:true`. Saving the same identity via `correct_photo_face` records an individually confirmed reference, including for a group or legacy assignment. |
| Timeline | `timeline_index` returns dates, ordered IDs and optional stacks for the current query. `timeline_items` retrieves details by ID. `set_photo_flag` sets favourite or archive state, `set_stack_pick` changes the cover and `correct_photo_dates` records non-destructive date corrections. |
| Smart rules | Album writes and timeline filters accept `personIds`, `peopleMode` (any/all), `tags`, `dateFrom` and `dateTo`. Dates are inclusive. All selected tags are required. A manual include or exclusion takes precedence over the album rule. |
| Local OCR | `ocr_configure {enabled}` controls local text indexing. `ocr_status` reports progress and recognition errors. Existing photo queries can search indexed words. |
| Storage | `library_backup`, `library_restore` and `album_export` start background transfers. `storage_status` returns progress, errors or a completion receipt. `backup_info` reads a backup manifest. `apply_restore` opens a prepared catalogue. `cancel_prepared_restore` discards a preparation before application begins. A backup made by a newer Stillroom (a higher catalogue schema version) is refused before anything is copied. |
| Phone and video | `phone_start {path}`, `phone_status` and `phone_stop` control an explicitly opened transfer session. The local movie protocol serves byte ranges through a catalogue ID. |

## Places and memories

Version 1.7 adds the following operations. Everything runs offline: place names come from the bundled GeoNames list in `engine/models/places.tsv.gz`.

| Method | Parameters | Result |
| --- | --- | --- |
| `map_points` | `{}` | `{points:[[id,lat,lon,favourite,placeId]]}` for every visible located photo, newest first. Arrays keep the payload small for large libraries. |
| `map_labels` | `{}` | `{cities:[[name,lat,lon,population]]}` for towns of 40,000 people or more, largest first, used for map labels. |
| `places_summary` | `{}` | `{countries:[{country,country_code,n,lat,lon,cover}],places:[{id,label,town,region,country,n,lat,lon,cover}],missing,pending,unreadable}`. `places` holds at most 300 towns. `missing` counts visible photos without a location, `pending` counts photos the background check has not read yet, and `unreadable` counts photos it could not read this session; those are retried when Stillroom next starts. |
| `place_search` | `{text}` | `{library:[{id,label,lat,lon,n}],world:[{name,region,country,lat,lon,label,…}]}`. `library` holds places that already have photos (from 2 characters); `world` holds gazetteer matches. |
| `set_location` | `{photoIds,lat,lon}` or `{photoIds,clear:true}` | `{ok:true,count}`. Saves a manual location for up to 5,000 photos, or removes it. A manual location survives rescans of the same file contents. |
| `memories` | `{today?}` | `{today,strip:MemoryCard[],groups:[{title,cards:MemoryCard[]}]}`. `today` is `YYYY-MM-DD` and defaults to the PC's date. Groups are *On this day*, *People*, *Trips* and *Years*. The worker reuses the last answer until a commit changes the catalogue. |
| `hide_memory` | `{key}` | `{ok:true}`. Hides one memory permanently. |

`MemoryCard` contains `key,kind,title,subtitle,coverId,photoIds,count,dateFrom,dateTo` and, for trips on their anniversary week, `anniversary`. `kind` is `on-this-day`, `over-the-years`, `people`, `trip` or `year`. A card holds at most 40 photos; archived photos, screenshots, documents, videos and near-identical frames are left out.

`photos` and `timeline_index` also accept `place` (a place ID), `bounds` (`[south,west,north,east]`, which may cross the date line), `country` and `located:false`. Text search matches place names. `photo` includes `location:{lat,lon,label,source,placeId}` or null, where `source` is `exif`, `video` or `manual`.

The native command `window_material {dark}` applies Windows 11 Mica behind the window and returns `"mica"`, or an empty string where Mica is unavailable.

The desktop starts the worker with `--events`. Interleaved `library-changed` events carry `{revision,domains}`. The Rust host delivers these through Tauri. Revisions increase within a worker session. Domains are `status`, `photos`, `folders`, `duplicates`, `people`, `tags`, `albums`, `timeline`, `text_index`, `phone`, `person_covers`, `match_notice`, `places` and `memories`. Album views react to album edits, photo availability and people changes. The People badge also responds to changes in review read state. The client subscribes before its initial status read. Committed changes are coalesced while work is active.

The native folder picker returns an absolute directory path or null. `reveal_photo` opens the containing directory in Explorer using a catalogue photo ID. The local media protocol serves `thumb/{photoId}`, `preview/{photoId}` and `face/{faceId}`. Call `photo` to prepare a preview before displaying it.

The worker watches indexed sources while the desktop is open. Its internal `rescan_root` request takes `{id}` and returns `{ok:true,queued}`. A busy or missing source yields `queued:false`. Copy sources are imported explicitly.

## Catalogue schema version

The catalogue stores its schema version in SQLite's `PRAGMA user_version` (`engine/schema_version.py`). Version 1 is the Stillroom 1.7 schema, and catalogues from earlier releases read as 0 and are stamped on open. A worker that finds a higher version opens nothing, changes nothing and answers every request with an error that names the problem, so the desktop shows it instead of relaunching the worker. New tables added with `CREATE TABLE IF NOT EXISTS` need no new version; bump it only when an older Stillroom would misread the catalogue.

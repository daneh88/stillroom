"""Stillroom's private UTF-8 JSON-lines process entry point."""

import argparse
from contextlib import closing
import json
import sys
import threading
from pathlib import Path
import storage

from catalogue import Catalogue, connect
import people_review
from changes import ChangeStream
from watcher import SourceWatcher

MUTATIONS = {
    "ocr_configure": ("text_index",),
    "phone_start": ("folders", "phone"),
    "set_photo_flag": ("timeline",),
    "correct_photo_dates": ("photos", "albums"),
    "set_stack_pick": ("timeline",),
    **{
        method: ("people", "match_notice") for method in people_review.WRITES - {"set_person_cover"}
    },
    "set_person_cover": ("person_covers",),
    "import": ("folders",),
    "remove_root": ("photos", "folders", "people", "tags", "duplicates"),
    "pause": (),
    "resume": (),
    "rescan": (),
    "keep_both": ("duplicates",),
    "recycle": ("photos", "folders", "people", "tags", "duplicates"),
    "bulk_exact_recycle": ("photos", "folders", "people", "tags", "duplicates"),
    "name_person": ("people", "match_notice"),
    "merge_people": ("people", "match_notice"),
    "split_face": ("people", "match_notice"),
    "review_face_suggestion": ("people", "match_notice"),
    "accept_match_batch": ("people", "match_notice"),
    "mark_match_suggestions_seen": ("match_notice",),
    "set_location": ("places", "photos", "memories"),
    "hide_memory": ("memories",),
    "create_album": ("albums",),
    "update_album": ("albums",),
    "delete_album": ("albums",),
    "album_add": ("albums",),
    "album_remove": ("albums",),
}


def refuse(write, message):
    for line in sys.stdin:
        try:
            request_id = json.loads(line).get("id")
        except (ValueError, AttributeError):
            request_id = None
        write({"id": request_id, "error": message})


def main():
    parser = argparse.ArgumentParser(description="Stillroom local photo catalogue")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--models-dir", required=True)
    parser.add_argument("--events", action="store_true")
    args = parser.parse_args()
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    output_lock = threading.Lock()

    def write(value):
        with output_lock:
            print(json.dumps(value, ensure_ascii=False, separators=(",", ":")), flush=True)

    stream = ChangeStream(write) if args.events else None
    storage.apply_pending(Path(args.data_dir), startup=True)
    try:
        library = Catalogue(
            args.data_dir, args.models_dir, on_change=stream.mark if stream else None
        )
    except ValueError as error:
        # A catalogue this build must not open (for example one from a newer Stillroom).
        # Stay up and explain on every request, so the desktop shows why instead of
        # relaunching a worker that exits straight away.
        refuse(write, str(error))
        return
    watcher = SourceWatcher(library) if stream else None
    try:
        for line in sys.stdin:
            request_id = None
            try:
                message = json.loads(line)
                request_id = message["id"]
                params = message.get("params") or {}
                if not isinstance(params, dict):
                    raise ValueError("Expected a parameter object.")
                method = message["method"]
                if method == "apply_restore":
                    if not (library.data / "restore-pending.json").is_file():
                        raise ValueError("Prepare a verified restore first.")
                    with closing(connect(library.database)) as check:
                        storage.idle(library, check)
                    storage.prepare_application(library.data)
                    if watcher:
                        watcher.close()
                    library.close()
                    if library.thread.is_alive():
                        raise RuntimeError(
                            "The scan is still closing. Reopen Stillroom to finish the restore."
                        )
                    storage.apply_pending(library.data)
                    library = Catalogue(
                        args.data_dir, args.models_dir, on_change=stream.mark if stream else None
                    )
                    watcher = SourceWatcher(library) if stream else None
                    if stream:
                        stream.mark(
                            "photos",
                            "people",
                            "albums",
                            "tags",
                            "duplicates",
                            "folders",
                            "match_notice",
                        )
                    result = {"ok": True}
                else:
                    result = library.request(method, params)
                if watcher and method in ("import", "phone_start", "remove_root", "rescan"):
                    watcher.refresh_sources()
                if (
                    stream
                    and method in MUTATIONS
                    and (method != "mark_match_suggestions_seen" or result["marked"])
                ):
                    stream.mark(*MUTATIONS[method])
                reply = {"id": request_id, "result": result}
            except Exception as error:
                reply = {"id": request_id, "error": str(error) or type(error).__name__}
            write(reply)
    finally:
        if watcher:
            watcher.close()
        library.close()
        if stream:
            stream.close()


if __name__ == "__main__":
    main()

"""Stillroom's private UTF-8 JSON-lines process entry point."""
import argparse
import json
import sys

from catalogue import Catalogue


def main():
    parser = argparse.ArgumentParser(description="Stillroom local photo catalogue")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--models-dir", required=True)
    args = parser.parse_args()
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    library = Catalogue(args.data_dir,args.models_dir)
    try:
        for line in sys.stdin:
            request_id = None
            try:
                message = json.loads(line)
                request_id = message["id"]
                params = message.get("params") or {}
                if not isinstance(params,dict):
                    raise ValueError("Expected a parameter object.")
                result = library.request(message["method"],params)
                reply = {"id":request_id,"result":result}
            except Exception as error:
                reply = {"id":request_id,"error":str(error) or type(error).__name__}
            print(json.dumps(reply,ensure_ascii=False,separators=(",",":")),flush=True)
    finally:
        library.close()


if __name__ == "__main__":
    main()

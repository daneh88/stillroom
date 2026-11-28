"""The method names the desktop host allows must match the ones the engine routes."""

import re
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect

# Handled by worker.py before it reaches the catalogue.
WORKER_ONLY = {"apply_restore"}
# Called by the folder watcher inside the worker, never by the desktop.
ENGINE_ONLY = {"rescan_root"}


def host_methods():
    source = (ROOT / "src-tauri" / "src" / "main.rs").read_text(encoding="utf8")
    block = re.search(r"const METHODS: &\[&str\] = &\[(.*?)\];", source, re.S).group(1)
    return set(re.findall(r'"([a-z_]+)"', block))


class DispatchContractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = Catalogue(Path(tmp.name) / "data", ROOT / "engine" / "models")
        self.addCleanup(self.library.close)

    def test_every_host_method_has_one_engine_route(self):
        routed = set(self.library.routes)
        self.assertEqual(host_methods() - WORKER_ONLY, routed - ENGINE_ONLY)
        self.assertFalse(WORKER_ONLY & routed)
        self.assertFalse(ENGINE_ONLY & host_methods())

    def test_unknown_method_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Unknown library operation"):
            self.library.request("drop_everything", {})

    def paused(self):
        with closing(connect(self.library.database)) as db:
            return db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0]

    def test_pause_without_a_waiting_scan_changes_nothing(self):
        self.library.request("pause", {})
        self.assertEqual(self.paused(), "0")


if __name__ == "__main__":
    unittest.main()

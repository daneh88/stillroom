"""Files on drives without a Recycle Bin are never deleted permanently."""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import catalogue


@unittest.skipUnless(os.name == "nt", "Windows Recycle Bin rules")
class RecycleGuardTests(unittest.TestCase):
    def guard(self, drive, settings=(0, None), size=1000):
        import win32file
        with mock.patch.object(win32file, "GetDriveType", return_value=drive), \
             mock.patch.object(win32file, "GetVolumeNameForVolumeMountPoint", return_value=r"\\?\Volume{x}" + "\\"), \
             mock.patch.object(catalogue, "_bitbucket_settings", return_value=settings):
            catalogue.recycle_supported(r"E:\Photos\a.jpg", size)

    def test_fixed_drive_with_recycle_bin_is_allowed(self):
        import win32file
        self.guard(win32file.DRIVE_FIXED, (0, 5000))

    def test_network_removable_and_disabled_bins_are_refused(self):
        import win32file
        for drive, settings, size in ((win32file.DRIVE_REMOTE, (0, None), 1),
                                      (win32file.DRIVE_REMOVABLE, (0, None), 1),
                                      (win32file.DRIVE_FIXED, (1, 5000), 1),
                                      (win32file.DRIVE_FIXED, (0, 1), 2 * 1024 * 1024)):
            with self.subTest(drive=drive, settings=settings), self.assertRaises(ValueError):
                self.guard(drive, settings, size)


if __name__ == "__main__":
    unittest.main()

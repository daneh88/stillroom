"""Shared pytest setup for the engine tests."""

from pathlib import Path
import tempfile

# Windows can report the temp folder in 8.3 short form (C:\Users\RUNNER~1\...), as GitHub's
# runners do. The catalogue stores fully resolved paths, so tests that build expected paths
# from the temp folder must start from the same resolved form.
tempfile.tempdir = str(Path(tempfile.gettempdir()).resolve())

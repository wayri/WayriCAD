"""Exercise lazy imports through the hyphenated name KiCad assigns on disk."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
import tempfile
import zipfile

import build_pcm
from tools.validate_packages import validate_runtime


class RuntimePackagingTests(unittest.TestCase):
    def test_isolated_native_filter(self):
        plugin = Path(build_pcm.__file__).parent / "component_arranger_plugin"
        metadata = json.loads((plugin / "metadata.json").read_bytes())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive_path, _ = build_pcm.create_plugin_zip(
                plugin, metadata["versions"][0]["version"], root, metadata)
            with zipfile.ZipFile(archive_path) as archive:
                validate_runtime(archive)
                archive.extractall(root)
            name = metadata["identifier"].replace(".", "_")
            (root / "plugins").rename(root / name)
            subprocess.run([sys.executable, "-I", "-S", "-B", "-c", """
import importlib, sys, types
sys.path.insert(0, sys.argv[1])
sys.modules['wx'] = types.SimpleNamespace(Dialog=object)
layout = importlib.import_module(sys.argv[2] + '.wayricad_runtime.layout')
assert layout.filter_names(['D[0]', 'D[1]', 'GND'], 'D[*]') == ['D[0]', 'D[1]']
assert layout.filter_names(['D[0]', 'GND'], 'D[0]') == ['D[0]']
""", folder, name], cwd=folder, check=True)

    def test_incomplete_runtime_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(Path(folder) / "partial.zip", "w") as archive:
                archive.writestr("plugins/wayricad_runtime/layout.py", "")
                with self.assertRaisesRegex(ValueError, "net_filter.py"):
                    validate_runtime(archive)

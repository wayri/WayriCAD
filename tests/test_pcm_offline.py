import hashlib
from pathlib import Path
import tempfile
import unittest

from tools.install_suite import verify_bundle
from tools.validate_packages import check_pcm_limits


class OfflineTests(unittest.TestCase):
    def test_pcm_boundaries(self):
        limits = [20480, 10485760, 104857600]
        check_pcm_limits(*limits)
        for i in range(3):
            sizes = limits.copy()
            sizes[i] += 1
            with self.assertRaises(ValueError):
                check_pcm_limits(*sizes)

    def test_incomplete_or_changed_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'example.zip'
            path.write_bytes(b'sample')
            checks = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()}
            verify_bundle([path], checks)
            with self.assertRaises(ValueError):
                verify_bundle([], checks)
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                verify_bundle([path], checks)

"""Independently installed viewers retain their audited upstream artifacts."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import unittest


ROOT = Path(__file__).resolve().parents[1]
class WebViewDistributionTests(unittest.TestCase):
    def test_independent_assets_match_declared_release_and_licenses(self):
        for package, filename, entry, version, commit, kind, digest in (
            ('review_comments_plugin', 'REVIEW-PIN.json', 'kivi-viewer.js', '2.0.3',
             'bc2c06003c07347ff832fc0e5414deab9b009963', 'release',
             '869b7e070f0e9199fd22b5834640d63b7d40538fa875d604e67beb444b606b31'),
            ('portable_web_export_plugin', 'PINNED-DISTRIBUTION.json', 'kicad-webview.min.js', '2.0.3',
             'bc2c06003c07347ff832fc0e5414deab9b009963', 'release',
             '869b7e070f0e9199fd22b5834640d63b7d40538fa875d604e67beb444b606b31'),
        ):
            with self.subTest(package=package):
                base = ROOT / package / 'vendor/kicad-webview'
                pin = json.loads((base / filename).read_text(encoding='utf-8'))
                self.assertEqual(pin['version'], version)
                self.assertEqual(pin.get('source_commit', pin.get('sourceCommit')), commit)
                self.assertEqual(pin.get('distribution_kind', pin.get('distributionKind')), kind)
                self.assertEqual(pin.get('source_archive_sha256', pin.get('upstreamArchiveSHA256')), digest)
                self.assertEqual(pin.get('source_url', pin.get('matchingSourceURL')),
                                 'https://github.com/wayri/kicad-webview/tree/'+commit)
                records = pin['files']
                if isinstance(records, list):
                    self.assertEqual(len(records), len({record['path'] for record in records}))
                    records = {record['path']: record for record in records}
                self.assertIn(entry, records)
                for required in ('LICENSE', 'LICENSING.md', 'THIRD-PARTY-NOTICES.md',
                                 'THREE-LICENSE', 'FZSTD-LICENSE', 'SOURCE-PROVENANCE.json'):
                    self.assertIn(required, records)
                for name, record in records.items():
                    path = PurePosixPath(name)
                    self.assertFalse(path.is_absolute())
                    self.assertNotIn('..', path.parts)
                    self.assertNotIn('node_modules', path.parts)
                    self.assertNotIn('fixtures', path.parts)
                    data = (base / path).read_bytes()
                    self.assertEqual(len(data), record['bytes'], name)
                    self.assertEqual(hashlib.sha256(data).hexdigest(), record['sha256'], name)
                self.assertIn('Mozilla Public License Version 2.0', (base / 'LICENSE').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

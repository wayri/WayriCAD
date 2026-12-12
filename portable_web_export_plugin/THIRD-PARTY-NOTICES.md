# Third-party notices

Portable Web Export embeds an unmodified prebuilt distribution of **KiCad WebView**:

- Source: <https://github.com/wayri/kicad-webview>
- Pinned build: official 2.0.3 GitHub release
- License: Mozilla Public License 2.0
- Matching source: <https://github.com/wayri/kicad-webview/tree/bc2c06003c07347ff832fc0e5414deab9b009963>
- Artifact: <https://github.com/wayri/kicad-webview/releases/download/v2.0.3/wayrisignals-kicad-webview-2.0.3.tgz>
- Archive SHA-256: `869b7e070f0e9199fd22b5834640d63b7d40538fa875d604e67beb444b606b31`
- Local integration inventory: `vendor/kicad-webview/PINNED-DISTRIBUTION.json`

The integration inventory records the verified npm archive and the retained files from package/dist.
Retained upstream notices are unmodified and include historical source links;
the exact matching source for this build is the immutable commit above. The archived Pocket
source-available license is historical provenance, not an additional restriction
on the MPL-2.0 release (see upstream `LICENSING.md`). No demo designs or optional
integration dependency trees are included in this subset.

The packaged `vendor/kicad-webview/` directory and every generated HTML document must preserve the viewer's `LICENSE`, `LICENSING.md`, `THIRD-PARTY-NOTICES.md`, dependency/model notices and `SOURCE-PROVENANCE.json`. Those files, not this summary, are authoritative.

KiCad project designs and model assets retain their own licenses. Export only material you are authorized to distribute. This plugin does not grant rights to the user's design or its linked models.

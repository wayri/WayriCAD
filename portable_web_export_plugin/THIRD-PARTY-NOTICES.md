# Third-party notices

Portable Web Export embeds an unmodified prebuilt distribution of **KiCad WebView**:

- Source: <https://github.com/wayri/kicad-webview>
- Pinned build: official 1.2.6 GitHub release
- License: Mozilla Public License 2.0
- Matching source: <https://github.com/wayri/kicad-webview/tree/48a5ee0da7216f09cd6e38de4129bd8c22554877>
- Artifact: <https://github.com/wayri/kicad-webview/releases/download/v1.2.6/kicad-webview-1.2.6.zip>
- Archive SHA-256: `bba4e433e37218ee6a43fd7ce5c465b7e5e1e97a7e05723c06b565e086fe5780`
- Local integration inventory: `vendor/kicad-webview/PINNED-DISTRIBUTION.json`

The integration inventory records the verified ZIP and retained files. The upstream
`RELEASE.json` is bundled unchanged.
Retained upstream notices are unmodified and include historical source links;
the exact matching source for this build is the immutable commit above. The archived Pocket
source-available license is historical provenance, not an additional restriction
on the MPL-2.0 release (see upstream `LICENSING.md`). No demo designs or optional
integration dependency trees are included in this subset.

The packaged `vendor/kicad-webview/` directory and every generated HTML document must preserve the viewer's `LICENSE`, `LICENSING.md`, `THIRD-PARTY-NOTICES.md`, dependency/model notices and `SOURCE-PROVENANCE.json`. Those files, not this summary, are authoritative.

KiCad project designs and model assets retain their own licenses. Export only material you are authorized to distribute. This plugin does not grant rights to the user's design or its linked models.

"""Vendor the reviewed runtime and notices from the official WebView npm archive."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

VERSION = "2.0.3"
SOURCE_COMMIT = "bc2c06003c07347ff832fc0e5414deab9b009963"
ARCHIVE_SHA256 = "869b7e070f0e9199fd22b5834640d63b7d40538fa875d604e67beb444b606b31"
ASSET_URL = "https://github.com/wayri/kicad-webview/releases/download/v2.0.3/wayrisignals-kicad-webview-2.0.3.tgz"
FILES = (
    "kicad-webview.min.js", "LICENSE", "LICENSING.md", "THIRD-PARTY-NOTICES.md",
    "THREE-LICENSE", "FZSTD-LICENSE", "SPIKE-ENGINE-NOTICE.md", "SOURCE-PROVENANCE.json",
    "licenses/Pocket-KiView-Source-Available-1.0.txt", "API-STABILITY.md",
    "EXPAND-MODE.md", "LARGE-PROJECTS.md", "PANELS-AND-INSETS.md", "VIEW-LINKS.md",
    "WAYRICAD-RESULTS.md",
)


def pin(archive, destination, review):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Archive does not match the reviewed WebView release.")
    payloads = {}
    with tarfile.open(archive, "r:gz") as source:
        metadata = json.load(source.extractfile("package/package.json"))
        if metadata["version"] != VERSION or metadata["name"] != "@wayrisignals/kicad-webview":
            raise ValueError("Unexpected upstream package.")
        for name in (*FILES, "kivi-viewer.js"):
            member = source.getmember("package/dist/" + name)
            if not member.isfile() or member.size > 8 * 1024 * 1024:
                raise ValueError("Unexpected upstream asset: " + name)
            payloads[name] = source.extractfile(member).read()


    records = {}
    for name in ("kivi-viewer.js", *FILES[1:10]):
        data = payloads[name]
        path = review / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        records[name] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    review_pin = dict(schema="wayricad.review-viewer-pin/v1", version=VERSION, license="MPL-2.0",
                      source_archive_url=ASSET_URL, source_archive_sha256=ARCHIVE_SHA256,
                      source_url="https://github.com/wayri/kicad-webview/tree/" + SOURCE_COMMIT,
                      source_commit=SOURCE_COMMIT, distribution_kind="release",
                      note="Unmodified full ESM and notices from package/dist.", files=records)
    (review / "REVIEW-PIN.json").write_text(json.dumps(review_pin, indent=2) + "\n", encoding="utf-8", newline="\n")
    del payloads["kivi-viewer.js"]

    manifest = dict(schema=1, kind="wayricad-integration-pin", version=VERSION,
                    upstreamAssetURL=ASSET_URL, upstreamArchiveSHA256=ARCHIVE_SHA256,
                    matchingSourceURL="https://github.com/wayri/kicad-webview/tree/" + SOURCE_COMMIT,
                    sourceCommit=SOURCE_COMMIT, distributionKind="release",
                    note="Integration-authored inventory of the retained upstream release assets.",
                    legalContext="Upstream legal text is retained verbatim.",
                    files=[])
    for name, data in sorted(payloads.items()):
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        manifest["files"].append(dict(path=name, sourcePath="package/dist/"+name, bytes=len(data),
                                      sha256=hashlib.sha256(data).hexdigest()))
    (destination / "PINNED-DISTRIBUTION.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    manifest = pin(args.archive, root / "portable_web_export_plugin/vendor/kicad-webview",
                   root / "review_comments_plugin/vendor/kicad-webview")
    print("Pinned", len(manifest["files"]), "release assets at", SOURCE_COMMIT)

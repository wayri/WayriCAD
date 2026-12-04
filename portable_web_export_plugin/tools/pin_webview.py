"""Vendor the reviewed runtime and notices from the official WebView ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

VERSION = "1.2.6"
SOURCE_COMMIT = "48a5ee0da7216f09cd6e38de4129bd8c22554877"
ARCHIVE_SHA256 = "bba4e433e37218ee6a43fd7ce5c465b7e5e1e97a7e05723c06b565e086fe5780"
ASSET_URL = "https://github.com/wayri/kicad-webview/releases/download/v1.2.6/kicad-webview-1.2.6.zip"
FILES = (
    "kicad-webview.min.js", "LICENSE", "LICENSING.md", "THIRD-PARTY-NOTICES.md",
    "THREE-LICENSE", "FZSTD-LICENSE", "SPIKE-ENGINE-NOTICE.md", "SOURCE-PROVENANCE.json",
    "licenses/Pocket-KiView-Source-Available-1.0.txt", "API-STABILITY.md",
    "EXPAND-MODE.md", "LARGE-PROJECTS.md", "PANELS-AND-INSETS.md", "VIEW-LINKS.md",
    "RELEASE-1.2.6.md",
)


def pin(archive, destination):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Archive does not match the reviewed WebView release.")
    payloads = {}
    with ZipFile(archive) as source:
        receipt = source.read("RELEASE.json")
        release = json.loads(receipt)
        if release["version"] != VERSION or release["revision"] != SOURCE_COMMIT:
            raise ValueError("Unexpected upstream release identity.")
        upstream = {item["path"]: item for item in release["files"]}
        for name in FILES:
            member = source.getinfo(name)
            if member.is_dir() or member.file_size > 8*1024*1024:
                raise ValueError("Unexpected upstream asset: " + name)
            data = source.read(member)
            record = upstream[name]
            if len(data) != record["bytes"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
                raise ValueError("Upstream release checksum mismatch: " + name)
            payloads[name] = data
        if hashlib.sha256(payloads["LICENSE"]).hexdigest() != release["licenseSHA256"]:
            raise ValueError("Upstream license checksum mismatch.")
        payloads["RELEASE.json"] = receipt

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
        manifest["files"].append(dict(path=name, sourcePath=name, bytes=len(data),
                                      sha256=hashlib.sha256(data).hexdigest()))
    (destination / "PINNED-DISTRIBUTION.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    manifest = pin(args.archive, Path(__file__).resolve().parents[1] / "vendor" / "kicad-webview")
    print("Pinned", len(manifest["files"]), "release assets at", SOURCE_COMMIT)

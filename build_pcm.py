import argparse
import copy
import datetime
import hashlib
import json
import os
import zipfile
from io import BytesIO
from pathlib import Path


PCM_DIR = "pcm"
RELEASES_DIR = "releases"

DEFAULT_BRANCH = os.environ.get("WAYRICAD_BRANCH", "develop")
DEFAULT_RELEASE_TAG = os.environ.get("WAYRICAD_RELEASE_TAG", "5.5.0")

REPO_OWNER = "wayri"
REPO_NAME = "WayriCAD"
GITHUB_PROFILE = "https://github.com/wayri"
REPO_HOMEPAGE = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"
REPO_URL_BASE = f"{REPO_HOMEPAGE}/releases/download"

PCM_SCHEMA = "https://go.kicad.org/pcm/schemas/v2"
SUPPORTED_RUNTIMES = {"swig", "ipc"}

# Fixed zip entry timestamp so identical inputs produce byte-identical
# archives (zipfile.writestr otherwise embeds the current time, which
# makes every rebuild change package/resource hashes and dirty the feed).
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def zip_entry(name, compress_type=zipfile.ZIP_STORED, mode=0o644):
    info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_TIME)
    info.compress_type = compress_type
    info.external_attr = mode << 16
    info.create_system = 3
    return info

# KiCad PCM v1 uses the older SPDX spelling for this license.
PCM_LICENSE_ALIASES = {
    "GPL-3.0-only": "GPL-3.0",
}


def calculate_sha256(file_path):
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for byte_block in iter(lambda: f.read(1024 * 1024), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path, data):
    path = Path(path)
    tmp_path = path.with_suffix(path.suffix + ".tmp")

    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.write("\n")

    os.replace(tmp_path, path)


def discover_plugins(base_path):
    return sorted(
        path
        for path in base_path.iterdir()
        if path.is_dir() and (path / "metadata.json").exists()
    )


def plugin_files(plugin_path):
    """Yield distributable production files in deterministic order."""
    excluded = {"__pycache__", ".git", ".vscode", ".pytest_cache", "tests",
                "tools", "scripts", "docs", "examples", "node_modules"}
    if plugin_path.name in {"protocol_constraint_composer_plugin", "quick_therm_plugin"}:
        excluded -= {"docs", "examples"}
    if plugin_path.name in {"bom_studio_plugin", "manufacturing_readiness_plugin", "heater_designer_plugin", "quick_pi_plugin"}:
        excluded.discard("examples")
    for root, dirs, files in os.walk(plugin_path):
        dirs[:] = sorted(d for d in dirs if d not in excluded and not d.startswith("."))
        for name in sorted(files):
            if name.startswith(".") or name.endswith((".pyc", ".pyo", ".log")):
                continue
            source = Path(root) / name
            if source.relative_to(plugin_path).as_posix() == "__init__.py":
                continue
            yield source


def bundle_assistant_backends(archive, base_path):
    """Place inert providers beside this package's private shared runtime."""
    for backend in discover_plugins(base_path):
        if backend.name == "suite_assistant_plugin":
            continue
        prefix = "plugins/" + backend.name + "/"
        for source in plugin_files(backend):
            relative = source.relative_to(backend).as_posix()
            if relative == "plugin.json":
                continue
            archive.writestr(zip_entry(prefix + relative,
                                       compress_type=zipfile.ZIP_DEFLATED), source.read_bytes())
        version = load_json(backend / "metadata.json")["versions"][0]["version"]
        initializer = ('"""Backend package; editor actions are not registered here."""\n'
                       + "__version__ = " + repr(version) + "\n")
        archive.writestr(zip_entry(prefix + "__init__.py", compress_type=zipfile.ZIP_DEFLATED),
                         initializer)
        if not (backend / "LICENSE").is_file():
            archive.writestr(zip_entry(prefix + "LICENSE"), (base_path / "LICENSE").read_bytes())


def normalize_runtime(version_info):
    """Normalize old runtime names to KiCad PCM v1 runtime values."""
    normalized = dict(version_info)

    if normalized.get("runtime") == "action-plugin":
        normalized["runtime"] = "swig"

    runtime = normalized.get("runtime", "swig")
    if runtime not in SUPPORTED_RUNTIMES:
        raise ValueError(
            f"Unsupported KiCad PCM runtime: {runtime!r}. "
            f"Expected one of {sorted(SUPPORTED_RUNTIMES)}."
        )

    normalized["runtime"] = runtime
    return normalized


def normalize_author(author, plugin_path):
    """Ensure author data satisfies KiCad PCM v1."""
    if not isinstance(author, dict):
        raise ValueError(f"{plugin_path}: 'author' must be a JSON object.")

    normalized = copy.deepcopy(author)

    name = normalized.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{plugin_path}: 'author.name' is required.")

    contact = normalized.get("contact")
    if contact is None:
        contact = {}
    elif not isinstance(contact, dict):
        raise ValueError(
            f"{plugin_path}: 'author.contact' must be a JSON object."
        )

    # All WayriCAD packages use the same repository maintainer.
    if not contact:
        contact = {"github": GITHUB_PROFILE}

    normalized["contact"] = contact
    return normalized


def normalize_license(license_name, plugin_path):
    if not isinstance(license_name, str) or not license_name.strip():
        raise ValueError(f"{plugin_path}: 'license' is required.")

    normalized = PCM_LICENSE_ALIASES.get(license_name, license_name)

    if normalized != license_name:
        print(
            f"  Normalized PCM license for {plugin_path.name}: "
            f"{license_name!r} -> {normalized!r}"
        )

    return normalized


def require_string(metadata, key, plugin_path):
    value = metadata.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{plugin_path}: required string field {key!r} is missing."
        )
    return value


def normalize_metadata(metadata, plugin_path, branch):
    """
    Return PCM-safe metadata without changing the source dictionary.

    The same normalized metadata is used for pcm/pkgs.json and for the
    metadata.json embedded in each generated package ZIP.
    """
    if not isinstance(metadata, dict):
        raise ValueError(
            f"{plugin_path}: metadata.json root must be an object."
        )

    normalized = copy.deepcopy(metadata)
    normalized["$schema"] = PCM_SCHEMA

    for key in (
        "name",
        "description",
        "description_full",
        "identifier",
        "type",
        "license",
    ):
        require_string(normalized, key, plugin_path)

    normalized["author"] = normalize_author(
        normalized.get("author"),
        plugin_path,
    )

    normalized["license"] = normalize_license(
        normalized["license"],
        plugin_path,
    )

    versions = normalized.get("versions")

    if not isinstance(versions, list) or not versions:
        raise ValueError(
            f"{plugin_path}: 'versions' must be a non-empty array."
        )

    normalized_versions = []

    for index, version in enumerate(versions):

        if not isinstance(version, dict):
            raise ValueError(
                f"{plugin_path}: versions[{index}] must be a JSON object."
            )

        version = normalize_runtime(version)

        if (
            not isinstance(version.get("version"), str)
            or not version["version"].strip()
        ):
            raise ValueError(
                f"{plugin_path}: versions[{index}].version is required."
            )

        if (
            not isinstance(version.get("status"), str)
            or not version["status"].strip()
        ):
            raise ValueError(
                f"{plugin_path}: versions[{index}].status is required."
            )

        if (
            not isinstance(version.get("kicad_version"), str)
            or not version["kicad_version"].strip()
        ):
            raise ValueError(
                f"{plugin_path}: versions[{index}].kicad_version is required."
            )

        normalized_versions.append(version)

    normalized["versions"] = normalized_versions

    resources = normalized.get("resources")

    if resources is None:
        resources = {}

    elif not isinstance(resources, dict):
        raise ValueError(
            f"{plugin_path}: 'resources' must be a JSON object."
        )

    resources = copy.deepcopy(resources)

    resources.setdefault(
        "homepage",
        REPO_HOMEPAGE,
    )

    # IMPORTANT:
    #
    # KiCad does NOT use a per-package URL here for icons shown in
    # Plugin and Content Manager.
    #
    # Those icons come from the separate repository-level resources.zip.
    #
    # The package itself will still contain:
    #
    #     resources/icon.png
    #
    # for use after installation.
    resources.pop("icon", None)

    normalized["resources"] = resources

    return normalized


def get_pcm_icon_bytes(icon_path):
    """
    Return a 64x64 PNG icon suitable for KiCad PCM.

    Pillow is preferred. If Pillow is unavailable or conversion fails,
    the original PNG is returned.
    """

    icon_path = Path(icon_path)

    if not icon_path.exists():
        return None

    try:
        from PIL import Image

        with Image.open(icon_path) as image:

            image = image.convert("RGBA").resize(
                (64, 64),
                Image.Resampling.LANCZOS,
            )

            buffer = BytesIO()

            image.save(
                buffer,
                format="PNG",
                optimize=True,
            )

            return buffer.getvalue()

    except Exception as exc:

        print(
            f"  Warning: could not normalize {icon_path}: {exc}. "
            "Using the original PNG."
        )

        return icon_path.read_bytes()


def create_repository_resources_zip(
    plugin_paths,
    metadata_by_path,
    output_dir,
):
    """
    Create KiCad's repository-level resources.zip.

    THIS is what supplies icons in Plugin and Content Manager before a
    package is installed.

    KiCad expects icons inside the ZIP using:

        <package-identifier>/icon.png

    Examples:

        wayricad.extract.pins/icon.png
        wayricad.fanout.generator/icon.png
        wayricad.via.stitching/icon.png
    """

    output_dir = Path(output_dir)

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    zip_path = output_dir / "resources.zip"

    icon_count = 0

    with zipfile.ZipFile(
        zip_path,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as zipf:

        for plugin_path in plugin_paths:

            metadata = metadata_by_path[plugin_path]

            identifier = metadata["identifier"]

            icon_path = plugin_path / "icon.png"

            icon_bytes = get_pcm_icon_bytes(icon_path)

            if icon_bytes is None:

                print(
                    f"  Warning: no PCM icon found for {identifier}: "
                    f"{icon_path}"
                )

                continue

            # ZIP filenames MUST use forward slashes,
            # including when building under Windows.

            archive_name = f"{identifier}/icon.png"

            zipf.writestr(
                zip_entry(archive_name),
                icon_bytes,
            )

            icon_count += 1

    if icon_count == 0:

        zip_path.unlink(
            missing_ok=True
        )

        raise RuntimeError(
            "No plugin icons were found; refusing to create an empty "
            "repository resources.zip."
        )

    print(
        f"Created repository resources archive: "
        f"{zip_path} ({icon_count} icons)"
    )

    return zip_path, icon_count


def create_plugin_zip(
    plugin_path,
    version,
    output_dir,
    metadata,
):
    """
    Create one KiCad PCM plugin archive.

    Archive layout:

        metadata.json

        plugins/
            ...

        resources/
            icon.png
    """

    output_dir = Path(output_dir)

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    zip_filename = (
        f"WayriCAD-{plugin_path.name.removesuffix('_plugin').replace('_', '-')}-{version}-PCM.zip"
    )

    zip_path = (
        output_dir / zip_filename
    )

    print(
        f"Zipping {plugin_path} -> {zip_path}"
    )

    with zipfile.ZipFile(
        zip_path,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as zipf:

        #
        # metadata.json
        #
        # Write NORMALIZED metadata, not the original source metadata.
        #
        # This guarantees:
        #
        #   author.contact
        #   normalized license
        #   normalized runtime
        #
        # are also correct inside the downloadable package.
        #

        normalized_metadata_text = (
            json.dumps(
                metadata,
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )

        zipf.writestr(
            zip_entry("metadata.json"),
            normalized_metadata_text,
        )

        #
        # Plugin files
        #

        for file_path in plugin_files(plugin_path):
            if file_path.name == "metadata.json":
                continue
            archive_name = (Path("plugins") / file_path.relative_to(plugin_path)).as_posix()
            zipf.writestr(zip_entry(archive_name, compress_type=zipfile.ZIP_DEFLATED),
                          file_path.read_bytes())

        if plugin_path.name == "suite_assistant_plugin":
            bundle_assistant_backends(zipf, plugin_path.parent)

        if metadata.get("versions", [{}])[0].get("runtime") == "swig":
            # Native action plugins own registration; do not route through IPC discovery.
            initializer = (plugin_path / "__init__.py").read_text(encoding="utf-8")
        else:
            initializer = ("\"\"\"KiCad menu bridge.\"\"\"\n"
                + "__version__ = " + repr(version) + "\n"
                "from pathlib import Path\nimport sys\n"
                "_root = Path(__file__).resolve().parent\n"
                "if str(_root) not in sys.path: sys.path.insert(0, str(_root))\n"
                "from wayricad_runtime.legacy_menu import register\nregister(__name__, _root)\n")
        zipf.writestr(
            zip_entry("plugins/__init__.py", compress_type=zipfile.ZIP_DEFLATED),
            initializer,
        )

        # Native UIs also import runtime helpers lazily. Keep one payload for
        # both launch modes so a development checkout cannot mask missing files.
        runtime_root = Path(__file__).resolve().parent / "wayricad_runtime"
        if plugin_path.name == "planar_magnetics_plugin":
            # Pure solver and geometry sources only. Keep installed packages independent.
            for folder, modules in {
                "quick_pi_plugin": ("solver", "barrel", "series_models",
                                    "load_results", "package_contacts", "analytics", "fusing"),
                "signal_integrity_advisor_plugin": ("crosstalk",),
                "quick_therm_plugin": ("thermal_volume",),
                "quick_emerge_plugin": ("field_vectors",),
            }.items():
                for module in modules:
                    source = plugin_path.parent / folder / (module + ".py")
                    zipf.writestr(zip_entry("plugins/advanced/_engines/" + source.name,
                                            compress_type=zipfile.ZIP_DEFLATED), source.read_bytes())

        runtime_sources = sorted(
            p for p in runtime_root.rglob("*") if p.is_file() and (
                p.suffix in (".py", ".md")
                or (p.is_relative_to(runtime_root / "assets" / "thermoelectric")
                    and p.suffix in (".js", ".html", ".txt", ".png"))
                or p.name == "THERMOELECTRIC_3D.html"
            )
        )
        for source in runtime_sources:
            name = "plugins/wayricad_runtime/" + source.relative_to(runtime_root).as_posix()
            zipf.writestr(zip_entry(name, compress_type=zipfile.ZIP_DEFLATED), source.read_bytes())
        zipf.writestr(zip_entry("plugins/wayricad_runtime/LICENSE"),
                      (runtime_root.parent / "LICENSE").read_bytes())

        if plugin_path.name == "extract_pins_plugin":
            # The automation CLI advertises suite analyses, so its ZIP includes their pure backends.
            backends = {
                "harness_workbench_plugin": ("analysis.py", "report.py"),
                "protocol_constraint_composer_plugin": ("analysis.py",),
                "manufacturing_readiness_plugin": ("analysis.py",),
                "heater_designer_plugin": ("analysis.py", "materials.py", "patterns.py"),
                "quick_pi_plugin/decoupling": ("analysis.py",),
                "signal_integrity_advisor_plugin/return_path": ("analysis.py", "diff_pairs.py"),
                "planar_magnetics_plugin": ("analysis.py", "magnetic_circuit.py"),
                "signal_integrity_advisor_plugin/test_points": ("fixture.py",),
            }
            for folder, filenames in sorted(backends.items()):
                for filename in filenames:
                    source = Path(__file__).resolve().parent / folder / filename
                    zipf.writestr(zip_entry(f"plugins/_suite_backends/{folder}/{filename}",
                                           compress_type=zipfile.ZIP_DEFLATED), source.read_bytes())
        license_path = plugin_path / "LICENSE"
        if not license_path.exists():
            license_path = Path(__file__).resolve().parent / "LICENSE"
            zipf.writestr(zip_entry("plugins/LICENSE"), license_path.read_bytes())

        # Installed-package icon
        #

        icon_bytes = get_pcm_icon_bytes(
            plugin_path / "icon.png"
        )

        if icon_bytes is not None:

            zipf.writestr(
                zip_entry(
                    "resources/icon.png",
                    compress_type=zipfile.ZIP_DEFLATED,
                ),
                icon_bytes,
            )

    return (
        zip_path,
        zip_filename,
    )


def calculate_install_size(zip_path):

    with zipfile.ZipFile(
        zip_path,
        "r",
    ) as zipf:

        return sum(
            info.file_size
            for info
            in zipf.infolist()
        )


def validate_feed(packages_data):
    """
    Catch common PCM feed errors before publishing.

    This is deliberately strict about the errors we already encountered.
    """

    if not isinstance(
        packages_data,
        dict,
    ):
        raise ValueError(
            "packages feed root must be a JSON object."
        )

    packages = packages_data.get(
        "packages"
    )

    if not isinstance(
        packages,
        list,
    ):
        raise ValueError(
            "packages feed must contain a 'packages' array."
        )

    identifiers = set()

    for index, package in enumerate(
        packages
    ):

        prefix = (
            f"/packages/{index}"
        )

        if not isinstance(
            package,
            dict,
        ):
            raise ValueError(
                f"{prefix}: package must be a JSON object."
            )

        identifier = package.get(
            "identifier"
        )

        if (
            not isinstance(
                identifier,
                str,
            )
            or not identifier.strip()
        ):
            raise ValueError(
                f"{prefix}/identifier: required."
            )

        if identifier in identifiers:

            raise ValueError(
                f"{prefix}/identifier: "
                f"duplicate identifier "
                f"{identifier!r}."
            )

        identifiers.add(
            identifier
        )

        #
        # Author validation
        #

        author = package.get(
            "author"
        )

        if not isinstance(
            author,
            dict,
        ):
            raise ValueError(
                f"{prefix}/author: "
                "must be an object."
            )

        if (
            not isinstance(
                author.get("name"),
                str,
            )
            or not author["name"].strip()
        ):
            raise ValueError(
                f"{prefix}/author/name: required."
            )

        contact = author.get(
            "contact"
        )

        if (
            not isinstance(
                contact,
                dict,
            )
            or not contact
        ):

            raise ValueError(
                f"{prefix}/author/contact: "
                "required by KiCad PCM v1."
            )

        #
        # License validation
        #

        license_name = package.get(
            "license"
        )

        if license_name in PCM_LICENSE_ALIASES:

            raise ValueError(
                f"{prefix}/license: "
                f"unnormalized license "
                f"{license_name!r}; "
                f"expected "
                f"{PCM_LICENSE_ALIASES[license_name]!r}."
            )

        #
        # Versions
        #

        versions = package.get(
            "versions"
        )

        if (
            not isinstance(
                versions,
                list,
            )
            or not versions
        ):

            raise ValueError(
                f"{prefix}/versions: "
                "must be a non-empty array."
            )

        seen_versions = set()

        for v_index, version in enumerate(
            versions
        ):

            v_prefix = (
                f"{prefix}/versions/{v_index}"
            )

            if not isinstance(
                version,
                dict,
            ):

                raise ValueError(
                    f"{v_prefix}: "
                    "must be an object."
                )

            version_name = version.get(
                "version"
            )

            if (
                not isinstance(
                    version_name,
                    str,
                )
                or not version_name.strip()
            ):

                raise ValueError(
                    f"{v_prefix}/version: required."
                )

            if version_name in seen_versions:

                raise ValueError(
                    f"{v_prefix}/version: "
                    f"duplicate version "
                    f"{version_name!r}."
                )

            seen_versions.add(
                version_name
            )

            runtime = version.get(
                "runtime"
            )

            if runtime not in SUPPORTED_RUNTIMES:

                raise ValueError(
                    f"{v_prefix}/runtime: "
                    f"{runtime!r} is invalid."
                )

            for required_key in (
                "download_sha256",
                "download_size",
                "download_url",
                "install_size",
                "platforms",
            ):

                if required_key not in version:

                    raise ValueError(
                        f"{v_prefix}/{required_key}: "
                        "required in generated feed."
                    )


def parse_args():

    parser = argparse.ArgumentParser(
        description=(
            "Build WayriCAD KiCad PCM packages "
            "and repository metadata."
        )
    )

    parser.add_argument(
        "--release-tag",
        default=DEFAULT_RELEASE_TAG,
        help=(
            "GitHub release tag WITHOUT "
            "the leading 'v'. "
            f"Default: {DEFAULT_RELEASE_TAG}"
        ),
    )

    parser.add_argument(
        "--branch",
        default=DEFAULT_BRANCH,
        help=(
            "Branch used for raw "
            "pcm/pkgs.json. "
            f"Default: {DEFAULT_BRANCH}"
        ),
    )

    parser.add_argument(
        "--clean-feed",
        action="store_true",
        help=(
            "Ignore existing pcm/pkgs.json "
            "version history and rebuild "
            "the feed from only the current "
            "metadata versions."
        ),
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Build disposable current-source PCM ZIPs in this directory without changing releases/ or pcm/.",
    )

    return parser.parse_args()


def main():

    args = parse_args()

    release_tag = (
        args.release_tag.removeprefix("v")
    )

    branch = args.branch

    base_path = Path(".")

    if args.output_dir is not None:
        if args.clean_feed:
            raise ValueError("--clean-feed cannot be used with --output-dir.")
        output_dir = args.output_dir.resolve()
        if output_dir == (Path(__file__).resolve().parent / RELEASES_DIR).resolve():
            raise ValueError("Use the default build for releases/; --output-dir is for disposable ZIPs.")
        plugin_paths = discover_plugins(base_path)
        if not plugin_paths:
            raise RuntimeError("No plugin directories containing metadata.json found.")
        for plugin_path in plugin_paths:
            metadata = normalize_metadata(
                load_json(plugin_path / "metadata.json"), plugin_path, branch
            )
            archive_path, _ = create_plugin_zip(
                plugin_path, metadata["versions"][0]["version"], output_dir, metadata
            )
            with zipfile.ZipFile(archive_path) as archive:
                corrupt_entry = archive.testzip()
                if corrupt_entry is not None:
                    raise ValueError(f"Corrupt entry in {archive_path}: {corrupt_entry}")
                if metadata["versions"][0]["runtime"] == "ipc":
                    manifest = json.loads(archive.read("plugins/plugin.json"))
                    if manifest.get("identifier") != metadata["identifier"]:
                        raise ValueError(f"Plugin identifier mismatch in {archive_path}")
                elif "plugins/plugin.json" in archive.namelist():
                    raise ValueError("SWIG packages must not enable IPC discovery")
        print(f"Built {len(plugin_paths)} disposable PCM ZIPs in {output_dir}")
        return

    pcm_dir = Path(
        PCM_DIR
    )

    releases_dir = Path(
        RELEASES_DIR
    )

    pcm_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    releases_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    packages_file = (
        pcm_dir / "pkgs.json"
    )

    repo_file = (
        pcm_dir / "repo.json"
    )

    packages_data = {
        "packages": []
    }

    #
    # Load existing package history
    #

    if (
        packages_file.exists()
        and not args.clean_feed
    ):

        try:

            existing = load_json(
                packages_file
            )

            if (
                isinstance(existing, dict)
                and isinstance(
                    existing.get("packages"),
                    list,
                )
            ):

                packages_data = existing

            elif isinstance(
                existing,
                list,
            ):

                #
                # Migration from older
                # root-array feeds.
                #

                packages_data[
                    "packages"
                ] = existing

            else:

                print(
                    f"Warning: ignoring malformed "
                    f"existing {packages_file}; "
                    "rebuilding feed."
                )

        except Exception as exc:

            print(
                f"Warning: could not read "
                f"existing {packages_file}: "
                f"{exc}. Rebuilding feed."
            )

    #
    # Discover plugins
    #

    plugin_paths = discover_plugins(
        base_path
    )

    if not plugin_paths:

        raise RuntimeError(
            "No plugin directories "
            "containing metadata.json found."
        )

    #
    # Normalize source metadata
    #

    metadata_by_path = {}

    active_identifiers = set()

    for plugin_path in plugin_paths:

        source_metadata = load_json(
            plugin_path
            / "metadata.json"
        )

        metadata = normalize_metadata(
            source_metadata,
            plugin_path,
            branch,
        )

        identifier = metadata[
            "identifier"
        ]

        if identifier in active_identifiers:

            raise ValueError(
                f"Duplicate plugin identifier: "
                f"{identifier!r}"
            )

        active_identifiers.add(
            identifier
        )

        metadata_by_path[
            plugin_path
        ] = metadata

    #
    # Filesystem is authoritative for
    # which packages still exist.
    #

    packages_list = [
        package
        for package
        in packages_data["packages"]
        if package.get("identifier")
        in active_identifiers
    ]

    #
    # Normalize retained historical
    # runtime values.
    #

    for package in packages_list:

        versions = package.get(
            "versions",
            [],
        )

        if not isinstance(
            versions,
            list,
        ):
            versions = []

        package["versions"] = [
            normalize_runtime(version)
            for version
            in versions
        ]

    existing_by_id = {
        package.get("identifier"):
        package

        for package
        in packages_list

        if package.get("identifier")
    }

    #
    # Build every current package
    #

    for plugin_path in plugin_paths:

        metadata = metadata_by_path[
            plugin_path
        ]

        identifier = metadata[
            "identifier"
        ]

        current_version = (
            metadata["versions"][0]
        )

        version = current_version[
            "version"
        ]

        (
            zip_path,
            zip_filename,
        ) = create_plugin_zip(
            plugin_path,
            version,
            releases_dir,
            metadata,
        )

        file_size = os.path.getsize(
            zip_path
        )

        sha256 = calculate_sha256(
            zip_path
        )

        install_size = calculate_install_size(
            zip_path
        )

        version_info = normalize_runtime(
            current_version
        )

        version_info.update(
            {
                "download_sha256":
                    sha256,

                "download_size":
                    file_size,

                "download_url":
                    (
                        f"{REPO_URL_BASE}/"
                        f"v{release_tag}/"
                        f"{zip_filename}"
                    ),

                "install_size":
                    install_size,

                "platforms": current_version.get("platforms", ["windows", "linux", "macos"]),
            }
        )

        package = {

            "name":
                metadata["name"],

            "description":
                metadata["description"],

            "description_full":
                metadata["description_full"],

            "identifier":
                identifier,

            "type":
                metadata["type"],

            "author":
                metadata["author"],

            "license":
                metadata["license"],

            "resources":
                metadata["resources"],

            "versions": [
                version_info
            ],
        }

        existing_package = (
            existing_by_id.get(
                identifier
            )
        )

        if existing_package is not None:

            versions = (
                existing_package.setdefault(
                    "versions",
                    [],
                )
            )

            if not isinstance(
                versions,
                list,
            ):

                versions = []

                existing_package[
                    "versions"
                ] = versions

            replaced = False

            for (
                index,
                existing_version,
            ) in enumerate(versions):

                if (
                    existing_version.get(
                        "version"
                    )
                    == version
                ):

                    versions[index] = (
                        version_info
                    )

                    replaced = True

                    break

            if not replaced:

                versions.insert(
                    0,
                    version_info,
                )

            #
            # Source metadata is authoritative
            # for ALL package-level fields.
            #
            # This fixes the previous bug where
            # author/license/type could remain stale.
            #

            for key in (
                "name",
                "description",
                "description_full",
                "identifier",
                "type",
                "author",
                "license",
                "resources",
            ):

                existing_package[
                    key
                ] = copy.deepcopy(
                    package[key]
                )

        else:

            packages_list.append(
                package
            )

            existing_by_id[
                identifier
            ] = package

        print(
            f"Updated package "
            f"{identifier} ({version})"
        )

    packages_data[
        "packages"
    ] = packages_list

    #
    # Validate before publishing anything.
    #

    validate_feed(
        packages_data
    )

    #
    # Write package feed
    #

    atomic_write_json(
        packages_file,
        packages_data,
    )

    print(
        f"Updated {packages_file}"
    )

    #
    # ================================================================
    #
    # IMPORTANT:
    #
    # This is the part the previous file was missing.
    #
    # KiCad's Plugin and Content Manager needs a separate
    # repository-level resources.zip to display icons for packages
    # that are not yet installed.
    #
    # ================================================================
    #

    (
        resources_zip,
        resources_icon_count,
    ) = create_repository_resources_zip(
        plugin_paths,
        metadata_by_path,
        releases_dir,
    )

    packages_timestamp = int(
        datetime.datetime.now(
            datetime.timezone.utc
        ).timestamp()
    )

    resources_sha256 = (
        calculate_sha256(
            resources_zip
        )
    )

    packages_url = (
        f"https://raw.githubusercontent.com/"
        f"{REPO_OWNER}/"
        f"{REPO_NAME}/"
        f"{branch}/"
        f"pcm/pkgs.json"
        f"?t={packages_timestamp}"
    )

    #
    # Repository descriptor
    #

    repository = {

        # KiCad chooses the repository validator using this integer, not
        # $schema. Omitting it silently selects v1 even in KiCad 10.
        "schema_version": 2,

        "$schema":
            PCM_SCHEMA,

        "name":
            "WayriCAD Plugin Repository",

        "maintainer": {

            "name":
                "Wayri (Yawar)",

            "contact": {
                "github":
                    GITHUB_PROFILE,
            },
        },

        "packages": {

            "sha256": calculate_sha256(packages_file),

            "url":
                packages_url,

            "update_timestamp":
                packages_timestamp,
        },

        #
        # THIS section tells KiCad where
        # the repository icon archive lives.
        #

        "resources": {

            "url":
                (
                    f"{REPO_URL_BASE}/"
                    f"v{release_tag}/"
                    f"resources.zip"
                ),

            "sha256":
                resources_sha256,

            "update_timestamp":
                packages_timestamp,
        },
    }

    atomic_write_json(
        repo_file,
        repository,
    )

    print(
        f"Updated {repo_file}"
    )

    print(
        f"Packages: "
        f"{len(packages_list)}"
    )

    print(
        f"Release tag: "
        f"v{release_tag}"
    )

    print(
        f"Branch: {branch}"
    )

    print(
        f"Repository icons: "
        f"{resources_icon_count}"
    )

    print(
        f"Repository resources: "
        f"{resources_zip}"
    )

    print()

    print(
        "PCM build completed successfully."
    )


if __name__ == "__main__":
    main()

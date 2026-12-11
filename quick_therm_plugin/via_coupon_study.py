"""Build and solve an explicit, reviewed via coupon for native inspection."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .thermal_via_volume import build_via_coupon, via_profile
from .thermal_volume import solve_mesh_file


def _write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run_via_coupon(source, output):
    """Publish a complete native-openable result directory after a successful solve."""
    source = Path(source)
    output = Path(output).absolute()
    if source.stat().st_size > 256 * 1024:
        raise ValueError("Via coupon configuration exceeds 256 KiB.")
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new via results directory.")
    config = json.loads(source.read_text(encoding="utf-8-sig"))
    if (not isinstance(config, dict) or set(config) != {"via", "layers", "settings"}
            or not isinstance(config["via"], dict) or not isinstance(config["settings"], dict)
            or not isinstance(config["layers"], list)
            or not all(isinstance(layer, dict) for layer in config["layers"])):
        raise ValueError("Supply a via object, ordered layers, and a settings object.")
    mesh, geometry, indices = build_via_coupon(config["via"], config["layers"], **config["settings"])
    with TemporaryDirectory(prefix=".quicktherm-via-", dir=output.parent) as scratch:
        staged = Path(scratch) / "result"
        staged.mkdir()
        mesh_path = staged / "mesh.npz"
        result_path = staged / "temperatures.npz"
        np.savez_compressed(mesh_path, **mesh, material_names=np.asarray(geometry["material_names"]))
        evidence = solve_mesh_file(mesh_path, result_path)
        with np.load(result_path, allow_pickle=False) as result:
            profile = via_profile(mesh, geometry, indices, result["temperatures_c"])
        _write_json(staged / "geometry.json", geometry)
        _write_json(staged / "via-profiles.json",
                    {"mesh_sha256": evidence["mesh_sha256"], "via_profiles": [profile]})
        _write_json(staged / "evidence.json", evidence)
        output.mkdir()
        published = []
        try:
            for artifact in staged.iterdir():
                target = output / artifact.name
                artifact.rename(target)
                published.append(target)
        except OSError:
            for target in published:
                target.unlink()
            output.rmdir()
            raise
    return evidence

"""Geometry-aware routed-path measurement and first-order RLC estimates."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

class _DeferredRLC:
    """Load the unchanged numerical backend only when a calculation needs it."""
    def __init__(self):
        import threading
        self._lock = threading.RLock()
        self._module = None

    def _load(self):
        with self._lock:
            if self._module is None:
                import importlib
                try:
                    if not __package__:
                        raise ImportError('Direct-file measurement loader')
                    module = importlib.import_module('.rlc_model', __package__)
                except ImportError:
                    # Direct-file loaders used by tests/automation have no package.
                    import importlib.util
                    spec = importlib.util.spec_from_file_location(
                        '_wayricad_rlc_model', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rlc_model.py'))
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                self._module = module
            return self._module

    def __getattr__(self, name):
        return getattr(self._load(), name)

    def __setattr__(self, name, value):
        if name.startswith('_'):
            object.__setattr__(self, name, value)
        else:
            setattr(self._load(), name, value)

    def __delattr__(self, name):
        delattr(self._load(), name)


_rlc = _DeferredRLC()
_CONSTANTS = ('EPS0', 'MU0', 'COPPER_RESISTIVITY')


def __getattr__(name):
    if name in _CONSTANTS:
        return getattr(_rlc, name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def __dir__():
    return sorted(set(globals()) | set(_CONSTANTS))


def mm(value: Any) -> float:
    return float(value) / 1_000_000.0


@dataclass
class StackupInfo:
    copper_thickness_mm: float = 0.0
    dielectric_height_mm: float = 0.0
    relative_permittivity: float = 0.0
    reference_layer: str = "F.Cu"
    source: str = "KiCad stackup/unavailable"


@dataclass
class StackupLayer:
    """Normalized stackup row across KiCad API versions."""

    name: str
    kind: str = "unknown"
    thickness_mm: float = 0.0
    dielectric_height_mm: float = 0.0
    relative_permittivity: float = 0.0
    material: str = ""
    loss_tangent: float = 0.0


@dataclass
class PathMeasurement:
    net_name: str
    start_pad: str
    end_pad: str
    length_mm: float = 0.0
    resistance_ohm: float = 0.0
    capacitance_pf: float = 0.0
    inductance_nh: float = 0.0
    impedance_ohm: float = 0.0
    layer_changes: int = 0
    via_count: int = 0
    track_count: int = 0
    zone_count: int = 0
    layers: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    reference_layer: str = ""
    stackup_source: str = ""
    dielectric_height_mm: float = 0.0
    relative_permittivity: float = 0.0
    copper_thickness_mm: float = 0.0
    average_width_mm: float = 0.0
    width_to_height: float = 0.0
    effective_permittivity: float = 0.0
    impedance_model: str = ""
    resistance_ac_ohm: float = 0.0
    propagation_delay_ns: float = 0.0
    screening_delay_ns: Optional[float] = None
    screening_z0_ohm: Optional[float] = None
    screening_status: str = "UNAVAILABLE"
    screening_model: str = ""
    screening_notes: List[str] = field(default_factory=list)
    board_items: List[Any] = field(default_factory=list, repr=False)
    status: str = "disconnected"
    impedance_valid: bool = False
    segments: List[Dict[str, Any]] = field(default_factory=list)
    ground_nets: List[str] = field(default_factory=list)
    zone_area_mm2: float = 0.0
    overlap_area_mm2: float = 0.0
    blockers: List[Dict[str, Any]] = field(default_factory=list)
    route_topology: Dict[str, Any] = field(default_factory=dict)
    routing_intent: Dict[str, Any] = field(default_factory=dict)

    def quantity_coverage(self) -> Dict[str, Any]:
        """Describe modeled subtotals and complete totals without changing legacy values."""
        quantities = ("resistance_ohm", "resistance_ac_ohm", "capacitance_pf",
                      "inductance_nh", "propagation_delay_ns")
        coverage = {}
        for key in quantities:
            values = [row[key] for row in self.segments if row.get(key) is not None
                      and (key != "inductance_nh" or row.get("kind") != "via")]
            subtotal = sum(values) if values else None
            omitted = len(self.segments) - len(values)
            coverage[key] = dict(modeled_subtotal=subtotal,
                complete_total=subtotal if self.status == "ok" and not omitted else None,
                modeled_section_count=len(values), omitted_section_count=omitted)
        via_terms = [row["inductance_nh"] for row in self.segments
                     if row.get("kind") == "via" and row.get("inductance_nh") is not None]
        if via_terms:
            coverage["inductance_nh"]["isolated_via_partial_subtotal_nh"] = sum(via_terms)
        return coverage

    @staticmethod
    def quantity_text(coverage, key):
        quantity = coverage[key]
        full = quantity["complete_total"]
        if full is not None:
            return f"{full:.6g}"
        subtotal = quantity["modeled_subtotal"]
        text = "Unavailable" if subtotal is None else f"{subtotal:.6g} (modeled subtotal)"
        if "isolated_via_partial_subtotal_nh" in quantity:
            isolated = quantity["isolated_via_partial_subtotal_nh"]
            text += f"; isolated via partial L {isolated:.6g} nH"
        return text

    def as_report(self) -> Dict[str, Any]:
        """Numeric JSON report without live board object references."""
        result = {key: value for key, value in vars(self).items() if key != "board_items"}
        if not self.impedance_valid:
            result["impedance_ohm"] = None
        result["quantity_coverage"] = self.quantity_coverage()
        required = ("resistance_ohm", "inductance_nh", "capacitance_pf")
        missing = [key for key in required if result["quantity_coverage"][key]["complete_total"] is None]
        result["circuit_handoff"] = dict(
            status="REVIEW_REQUIRED" if missing else "GEOMETRY_ESTIMATE",
            incomplete_quantities=missing,
            blocker_codes=sorted({item["code"] for item in self.blockers}),
        )
        result["totals_complete"] = self.status == "ok"
        result["totals_scope"] = "Modeled sections only; not a complete equivalent circuit" if self.status == "partial" else self.status
        if self.status == "disconnected":
            for key in ("length_mm", "resistance_ohm", "resistance_ac_ohm", "capacitance_pf", "inductance_nh", "propagation_delay_ns"):
                result[key] = None
        return result

    def as_dict(self) -> Dict[str, Any]:
        coverage = self.quantity_coverage()
        rows = {
            "Net": self.net_name,
            "Start Pad": self.start_pad,
            "End Pad": self.end_pad,
            "Length (mm)": f"{self.length_mm:.3f}",
            "R DC (ohm)": self.quantity_text(coverage, "resistance_ohm"),
            "R AC @ est. freq (ohm)": self.quantity_text(coverage, "resistance_ac_ohm"),
            "C (pF)": self.quantity_text(coverage, "capacitance_pf"),
            "L (nH)": self.quantity_text(coverage, "inductance_nh"),
            "Z0 estimate (ohm)": f"{self.impedance_ohm:.6g}" if self.impedance_valid else "Unknown / not a uniform transmission line",
            "Status": self.status,
            "Impedance Model": self.impedance_model or "Unresolved",
            "Avg trace width (mm)": f"{self.average_width_mm:.4g}" if self.average_width_mm else "-",
            "Width / height": f"{self.width_to_height:.4g}" if self.width_to_height else "-",
            "Effective Er": f"{self.effective_permittivity:.4g}" if self.effective_permittivity else "-",
            "Propagation delay (ns)": self.quantity_text(coverage, "propagation_delay_ns"),
            "Layer changes": str(self.layer_changes),
            "Vias": str(self.via_count),
            "Tracks": str(self.track_count),
            "Zones": str(self.zone_count),
            "Layers": ", ".join(self.layers),
            "Reference Layer Used": self.reference_layer,
            "Stackup Source": self.stackup_source,
            "Dielectric Height Used (mm)": f"{self.dielectric_height_mm:.4f}",
            "Relative Permittivity Used": f"{self.relative_permittivity:.4g}",
            "Copper Thickness Used (mm)": f"{self.copper_thickness_mm:.4f}",
            "Notes": "; ".join(self.notes),
        }
        if self.routing_intent.get('profile_name'):
            rows['KiCad tuning profile'] = self.routing_intent['profile_name']
            if self.routing_intent.get('target_impedance_ohm') is not None:
                rows['KiCad target impedance (ohm)'] = str(self.routing_intent['target_impedance_ohm'])
        if self.status == "disconnected":
            for key in ("Length (mm)", "R DC (ohm)", "R AC @ est. freq (ohm)", "C (pF)", "L (nH)", "Propagation delay (ns)"):
                rows[key] = "Unresolved"
        elif self.status == "partial":
            rows["Totals scope"] = "Modeled sections only; unresolved terms excluded"
        return rows


class TraceMeasurementEngine:
    """Measure connected PCB geometry and estimate distributed RLC values."""

    def __init__(self, board: Any) -> None:
        self.board = board
        self._geometry_cache = None
        self._stackup_cache = None
        from wayricad_runtime.project_routing_intent import ProjectRoutingIntent
        self._routing_intent = ProjectRoutingIntent(board)

    def net_names(self) -> List[str]:
        names = set()
        for footprint in self.board.GetFootprints():
            for pad in footprint.Pads():
                name = pad.GetNetname() if hasattr(pad, "GetNetname") else ""
                if name:
                    names.add(name)
        return sorted(names, key=self._natural_key)

    def pads_for_net(self, net_name: str) -> List[str]:
        result = []
        for footprint in self.board.GetFootprints():
            for pad in footprint.Pads():
                if hasattr(pad, "GetNetname") and pad.GetNetname() == net_name:
                    result.append(f"{footprint.GetReference()}.{pad.GetNumber()}")
        return sorted(result, key=self._natural_key)

    def stackup(self, reference_layer: str = "F.Cu") -> StackupInfo:
        info = StackupInfo(reference_layer=reference_layer)
        layer = next((item for item in self.stackup_layers() if item.name == reference_layer), None)
        if layer:
            info.copper_thickness_mm = layer.thickness_mm or info.copper_thickness_mm
            info.dielectric_height_mm = layer.dielectric_height_mm or info.dielectric_height_mm
            info.relative_permittivity = layer.relative_permittivity or info.relative_permittivity
            info.source = "KiCad board stackup"
        return info

    def stackup_layers(self) -> List[StackupLayer]:
        """Read all board stackup layers with fallbacks for KiCad API variants."""
        if self._stackup_cache is not None:
            return self._stackup_cache
        # The saved S-expression is the authoritative source and preserves
        # dielectric rows that some SWIG versions omit from GetStackup().
        saved_rows = self._stackup_from_board_file()
        if saved_rows:
            self._stackup_cache = saved_rows
            return saved_rows
        settings = getattr(self.board, "GetStackupSettings", lambda: None)()
        raw = None
        if settings is not None:
            getter = getattr(settings, "GetStackup", None)
            if callable(getter):
                try:
                    raw = getter()
                except Exception:
                    raw = None
        rows: List[StackupLayer] = []
        if isinstance(raw, dict):
            iterable = raw.items()
        elif isinstance(raw, (list, tuple)):
            iterable = ((self._value(item, "name", "layer", default=""), item) for item in raw)
        else:
            iterable = ()
        for name, properties in iterable:
            name = str(name or self._value(properties, "name", "layer", default=""))
            if not name:
                continue
            kind = str(self._value(properties, "type", "layer_type", default="unknown"))
            thickness = self._number(self._value(properties, "thickness", "thickness_mm", default=0.0))
            if thickness > 10.0:
                thickness /= 1000.0
            er = self._number(self._value(properties, "epsilon_r", "er", "dielectric_constant", default=0.0))
            dielectric = self._number(self._value(properties, "dielectric_height", "height", "dielectric_mm", default=0.0))
            if dielectric > 10.0:
                dielectric /= 1000.0
            rows.append(StackupLayer(name=name, kind=kind, thickness_mm=thickness, dielectric_height_mm=dielectric, relative_permittivity=er, material=str(self._value(properties, "material", "material_name", default="")), loss_tangent=self._number(self._value(properties, "loss_tangent", "tan_delta", default=0.0))))
        if not rows:
            names = []
            for track in getattr(self.board, "GetTracks", lambda: [])():
                if hasattr(track, "GetLayer"):
                    names.append(self._layer_name(track.GetLayer()))
            for name in sorted(set(names), key=self._natural_key):
                rows.append(StackupLayer(name=name, kind="routed", thickness_mm=0.035))
        self._stackup_cache = rows
        return rows

    def _stackup_from_board_file(self) -> List[StackupLayer]:
        """Parse KiCad's stackup S-expression when the SWIG API is opaque."""
        path = str(getattr(self.board, "GetFileName", lambda: "")())
        if not path or not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            return []
        return self._stackup_from_text(text)

    def _stackup_from_text(self, text: str) -> List[StackupLayer]:
        start = text.find("(stackup")
        if start < 0:
            return []
        block = self._balanced_block(text, start)
        rows = []
        cursor = 0
        while True:
            layer_start = block.find("(layer", cursor)
            if layer_start < 0:
                break
            layer = self._balanced_block(block, layer_start)
            cursor = layer_start + len(layer)
            name_match = re.match(r'\(layer\s+(?:"([^"]+)"|([^\s()]+))', layer)
            if not name_match:
                continue
            name = name_match.group(1) or name_match.group(2)
            def token(key: str, default: str = "") -> str:
                match = re.search(rf'\({key}\s+(?:"([^"]*)"|([^\s()]+))', layer)
                return (match.group(1) or match.group(2)) if match else default
            kind = token("type", "unknown")
            thickness = self._number(token("thickness", "0"))
            er = self._number(token("epsilon_r", "0"))
            rows.append(StackupLayer(
                name=name,
                kind=kind,
                thickness_mm=thickness,
                dielectric_height_mm=thickness if "copper" not in kind.lower() and not name.endswith(".Cu") else 0.0,
                relative_permittivity=er,
                material=token("material"),
                loss_tangent=self._number(token("loss_tangent", "0")),
            ))
        return rows

    @staticmethod
    def _balanced_block(text: str, start: int) -> str:
        depth = 0
        quoted = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if quoted:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
                continue
            if char == '"':
                quoted = True
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return text[start:index + 1]
        return text[start:]

    def dielectric_to_reference(self, signal_layer: str, reference_layer: str) -> Tuple[float, float]:
        rows = self.stackup_layers()
        indices = {row.name: index for index, row in enumerate(rows)}
        if signal_layer not in indices or reference_layer not in indices:
            return 0.0, 0.0
        low, high = sorted((indices[signal_layer], indices[reference_layer]))
        dielectrics = [row for row in rows[low + 1:high] if "copper" not in row.kind.lower() and not row.name.endswith(".Cu")]
        if not dielectrics:
            return 0.0, 0.0
        thicknesses = [row.thickness_mm if row.thickness_mm != 0 else row.dielectric_height_mm for row in dielectrics]
        if any(not math.isfinite(value) or value <= 0 for value in thicknesses):
            return 0.0, 0.0
        if any(not math.isfinite(row.relative_permittivity) or row.relative_permittivity < 1 for row in dielectrics):
            return 0.0, 0.0
        total = sum(thicknesses)
        weighted_er = sum(value * row.relative_permittivity for value, row in zip(thicknesses, dielectrics)) / total
        return total, weighted_er

    def _screening_section(self, kind, layer, length, width=0.0, copper=0.0, end_layer=None):
        """Estimate travel time from saved stackup under ideal-plane assumptions.

        This estimate does not verify copper coverage or solve discontinuities.
        Width, thickness and length are millimetres; returned delay is ns and
        section impedance is ohms. Unknown material data remains unavailable.
        """
        answer = {"screening_delay_ns": None, "screening_z0_ohm": None,
                  "screening_status": "UNAVAILABLE", "screening_model": "Saved stackup unavailable"}
        rows = self.stackup_layers()
        indices = {row.name: index for index, row in enumerate(rows)}
        copper_names = [row.name for row in rows if row.name.endswith(".Cu")]
        if layer not in copper_names or not math.isfinite(length) or length < 0:
            return answer
        def dielectric_rows(a, b):
            lo, hi = sorted((indices[a], indices[b]))
            material = [r for r in rows[lo + 1:hi] if not r.name.endswith(".Cu") and "copper" not in r.kind.lower()]
            values = [(r.thickness_mm or r.dielectric_height_mm, r.relative_permittivity) for r in material]
            if not values or any(not math.isfinite(h) or h <= 0 or not math.isfinite(er) or er < 1 for h, er in values):
                return None
            return values
        if kind == "via":
            if end_layer not in indices or end_layer == layer:
                return answer
            values = dielectric_rows(layer, end_layer)
            if values is None:
                return answer
            # Scale the traversed dielectric optical length to the actual barrel
            # length, including copper-layer centre offsets. This is only a
            # first-order propagation estimate, not a via equivalent circuit.
            root_er = sum(h * math.sqrt(er) for h, er in values) / sum(h for h, _ in values)
            answer.update(screening_delay_ns=length * root_er / 299.792458,
                          screening_status="APPROXIMATE",
                          screening_model="Via travel time: saved traversed dielectric optical-length average; no discontinuity model")
            return answer
        if kind != "track":
            answer["screening_model"] = "Zone spreading is not a uniform transmission line"
            return answer
        index = copper_names.index(layer)
        outer = index in (0, len(copper_names) - 1)
        neighbours = ([copper_names[1 if index == 0 else index - 1]] if outer and len(copper_names) > 1
                      else copper_names[max(0,index - 1):index] + copper_names[index + 1:index + 2])
        values = [dielectric_rows(layer, neighbour) for neighbour in neighbours]
        if not values or any(value is None for value in values):
            return answer
        materials = [entry for value in values for entry in value]
        ers = [er for _, er in materials]
        if max(ers) - min(ers) > 0.01 * max(ers):
            answer["screening_model"] = "Stratified dielectric requires a multilayer field model"
            return answer
        er = sum(h * e for h, e in materials) / sum(h for h, _ in materials)
        heights = [sum(h for h, _ in value) for value in values]
        if outer:
            if copper <= 0 or width <= 0:
                return answer
            try:
                model = _rlc.solve(width, heights[0], copper, er, length, 0.0, "microstrip")
            except ValueError:
                return answer
            answer.update(screening_delay_ns=model["propagation_delay_ns"], screening_z0_ohm=model["z0_ohm"],
                          screening_status="APPROXIMATE",
                          screening_model="Ideal microstrip: adjacent copper assumed continuous reference; lateral copper and coupling omitted")
        else:
            answer.update(screening_delay_ns=length * math.sqrt(er) / 299.792458,
                          screening_status="APPROXIMATE",
                          screening_model="Homogeneous embedded trace: bulk dielectric travel time; ideal adjacent planes")
            if len(heights) == 2 and abs(heights[0] - heights[1]) <= .01 * max(heights) and copper > 0 and width > 0:
                try:
                    model = _rlc.solve(width, sum(heights), copper, er, length, 0.0, "stripline")
                    answer["screening_z0_ohm"] = model["z0_ohm"]
                    answer["screening_model"] += "; centred-stripline section impedance"
                except ValueError:
                    pass
        return answer

    @staticmethod
    def _block(result: PathMeasurement, code: str, message: str, action: str, **context: Any) -> None:
        blocker = {"code": code, "message": message, "action": action}
        if context:
            blocker["context"] = context
        if blocker not in result.blockers:
            result.blockers.append(blocker)

    def topology_for_layers(self, layers: Iterable[str], reference_layer: str) -> str:
        """Display topology only; measurement additionally verifies plane coverage."""
        copper = [row.name for row in self.stackup_layers() if row.name.endswith(".Cu")]
        actual = list(layers)
        return "stripline" if copper and actual and all(layer in copper[1:-1] for layer in actual) else "microstrip"

    def via_span_mm(self, layer_a, layer_b):
        rows = self.stackup_layers()
        a, b = self._layer_name(layer_a), self._layer_name(layer_b)
        indices = {row.name:index for index,row in enumerate(rows)}
        if a not in indices or b not in indices or a == b:
            raise ValueError('Via span requires two distinct saved stackup copper layers.')
        low, high = sorted((indices[a],indices[b]))
        span = rows[low:high+1]
        if (not any(not row.name.endswith('.Cu') for row in span) or
                any(row.kind == 'routed' or not math.isfinite(row.thickness_mm) or row.thickness_mm <= 0 for row in span)):
            raise ValueError('Via length is unknown: save complete physical stackup thicknesses; equal layer spacing is not assumed.')
        return sum(row.thickness_mm for row in span[1:-1])+(span[0].thickness_mm+span[-1].thickness_mm)/2

    def available_layers(self) -> List[str]:
        """Return all actual stackup/routed layers, not a hard-coded subset."""
        names = [row.name for row in self.stackup_layers()]
        return list(dict.fromkeys(names))

    @staticmethod
    def _value(obj: Any, *names: str, default: Any = "") -> Any:
        for name in names:
            if isinstance(obj, dict) and name in obj:
                return obj[name]
            value = getattr(obj, name, None)
            if value is not None:
                return value() if callable(value) else value
        return default

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _geometry(self):
        if self._geometry_cache is None:
            try:
                from .copper_path import CopperGeometry
            except ImportError:
                import importlib.util
                spec = importlib.util.spec_from_file_location("_wayricad_copper_path", os.path.join(os.path.dirname(__file__), "copper_path.py"))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                CopperGeometry = module.CopperGeometry
            self._geometry_cache = CopperGeometry(self)
        return self._geometry_cache

    def ground_nets(self) -> List[str]:
        geometry = self._geometry()
        return sorted({island["net"] for island in geometry.islands if re.search(r"(?:^|[/_+\-])(GND|AGND|DGND|PGND|SGND|VSS|GROUND)(?:$|[_\-\d])", island["net"], re.I)})

    def zone_options(self, net_name=None) -> List[Dict[str, Any]]:
        return [{"id": z["id"], "net": z["net"], "layer": self._layer_name(z["layer"]), "area_mm2": z["area_mm2"], "island": z["island"]}
                for z in self._geometry().islands if net_name is None or z["net"] == net_name]

    def zone_terminals(self, zone_id) -> List[str]:
        geometry = self._geometry()
        zone = next((z for z in geometry.islands if z["id"] == zone_id), None)
        if zone is None:
            return []
        geometry.prepare_routing(zone['net'])
        poly=zone.get('routing_poly',zone['poly'])
        return sorted([key for key, pads in geometry.pads(zone["net"]).items()
                       if any(pad.IsOnLayer(zone["layer"]) and poly.Contains(pad.GetPosition()) for pad in pads)],key=self._natural_key)

    def _new_result(self, net, start, end, reference):
        result = PathMeasurement(net_name=net, start_pad=start, end_pad=end)
        result.reference_layer = reference
        result.ground_nets = self.ground_nets()
        result.stackup_source = "Embedded board stackup (saved PCB)" if self._stackup_from_board_file() else "Default estimate; board stackup unavailable"
        result.notes = ["Ground candidates use net names and actual filled coverage, not an electrical ground certification.",
                        "No field solve: skin loss excludes roughness; return-current distribution, coupling and via antipad capacitance are unresolved."]
        return result

    def measure(self, net_name: str, start_pad: str, end_pad: str, frequency_mhz: float = 100.0, reference_layer: str = "Auto", *, saved_snapshot: bool = False) -> PathMeasurement:
        if not math.isfinite(frequency_mhz) or frequency_mhz < 0:
            raise ValueError("Frequency must be finite and non-negative.")
        if not saved_snapshot:
            self._geometry_cache = None  # live board edits must not reuse stale copper
        result = self._new_result(net_name, start_pad, end_pad, reference_layer)
        edges, notes = self._geometry().path(net_name, start_pad, end_pad)
        result.notes.extend(notes)
        if edges is None:
            self._block(result, "ROUTE_DISCONNECTED", "No connected finite-width copper path joins the selected terminals.",
                        "Check pad/net assignment, track endpoints, filled zones, and the selected zone corridor width.")
            result.notes.append("No connected finite-width path between these terminals. Check copper connectivity, zone fills and corridor width; aggregate net geometry is never substituted.")
            return result
        self._measure_edges(result, edges, frequency_mhz, reference_layer)
        result.route_topology = getattr(self._geometry(), 'path_evidence', {})
        if result.route_topology.get('branched') or result.route_topology.get('alternate_paths'):
            result.status = 'partial';result.impedance_valid = False
            self._block(result, 'ROUTE_AMBIGUOUS', 'Connected copper has branches or alternate paths; one geometric candidate was selected.',
                        'Review all branches and terminations; selected-path R/L/C is not a net-equivalent or channel impedance.')
            result.notes.append('Branched/alternate copper is not reduced to a unique electrical route or current distribution.')
        return result

    def measure_zone(self, net_name, start_pad, end_pad, zone_id, reference_layer="Auto", frequency_mhz=100., corridor_width_mm=.2):
        if not math.isfinite(frequency_mhz) or frequency_mhz < 0:
            raise ValueError("Frequency must be finite and non-negative.")
        self._geometry_cache = None
        result = self._new_result(net_name, start_pad, end_pad, reference_layer)
        if not math.isfinite(corridor_width_mm) or corridor_width_mm <= 0:
            raise ValueError("Zone corridor width must be positive and finite.")
        geometry = self._geometry()
        geometry.prepare_routing(net_name)
        zone = next((z for z in geometry.islands if z["id"] == zone_id and z["net"] == net_name), None)
        if zone is None:
            raise ValueError("Select a filled island belonging to this net.")
        pads = geometry.pads(net_name)
        result.zone_area_mm2 = zone["area_mm2"]
        if start_pad == end_pad or start_pad not in pads or end_pad not in pads:
            result.notes.append("Select two distinct pads on this zone's net.")
            return result
        if len(pads[start_pad]) != 1 or len(pads[end_pad]) != 1:
            self._block(result, 'ENDPOINT_AMBIGUOUS', 'Duplicate pad numbers do not identify unique physical zone terminals.',
                        'Choose unique physical endpoints; disconnected pad copper is not implicitly joined.')
            result.notes.append('Endpoint pad label is ambiguous; duplicate pad numbers cannot select a unique physical zone terminal.')
            return result
        # Layer-specific pad ownership is mandatory, including plated through pads.
        candidates = [(a,b) for a in pads[start_pad] for b in pads[end_pad] if a.IsOnLayer(zone["layer"]) and b.IsOnLayer(zone["layer"])]
        for pa, pb in candidates:
            a, b = (pa.GetPosition().x,pa.GetPosition().y), (pb.GetPosition().x,pb.GetPosition().y)
            route=geometry.navigation(zone,corridor_width_mm).route(a,b)
            if route:
                edges=[dict(kind="zone", layer=zone["layer"], a=p,b=q,item=zone["item"],island=zone,
                            length_mm=math.hypot(q[0]-p[0],q[1]-p[1])/1e6, width_mm=corridor_width_mm,
                            geometry="filled-copper corridor") for p,q in zip(route,route[1:])]
                self._measure_edges(result,edges,frequency_mhz,reference_layer,full_zone=True)
                result.notes.append("Zone R/L uses a finite-width terminal corridor around actual voids, including connected pad copper and thermal spokes. It is not solved spreading resistance. Plane C uses full island/reference overlap once per reference; do not treat this as a single series RLC circuit.")
                return result
        result.notes.append("Selected terminals have no connected corridor of this width on the selected island/layer. Reduce corridor width if a real narrow spoke is the bottleneck; copper gaps are never bridged.")
        return result

    def _measure_edges(self, result, edges, frequency, reference, full_zone=False):
        from wayricad_runtime.project_routing_intent import (
            profile_reference_matches, reference_preference, review_counts, track_observations,
        )
        geometry = self._geometry()
        rows = {row.name:row for row in self.stackup_layers()}
        intent = self._routing_intent.for_net(result.net_name)
        result.routing_intent = intent
        width_rules = {}
        if intent.get('profile_name'):
            result.notes.append(f"KiCad tuning profile {intent['profile_name']} · {intent['profile_status']}.")
        result.status = "ok"
        track_ids, via_ids, zone_ids = set(), set(), set()
        overlap_seen=set()
        widths, impedances = [], []
        previous_layer = None
        merged = []
        for edge in edges:
            if edge.get("kind") == "via" and merged and merged[-1].get("kind") == "via" and edge["item"].m_Uuid == merged[-1]["item"].m_Uuid:
                merged[-1] = dict(merged[-1],length_mm=merged[-1]["length_mm"]+edge["length_mm"],end_layer=edge["end_layer"])
            else:
                merged.append(edge)
        for edge in merged:
            kind = edge.get("kind")
            if kind not in ("track", "via", "zone"):
                continue
            layer = self._layer_name(edge["layer"])
            length = edge["length_mm"]
            result.length_mm += length
            if layer not in result.layers:
                result.layers.append(layer)
            if previous_layer is not None and previous_layer != layer:
                result.layer_changes += 1
                result.status = "partial"  # plated-pad transition impedance is not modeled
                self._block(result, "LAYER_TRANSITION_UNMODELED", "The path changes copper layers.",
                            "Review the transition with a via/connector field model; the route screen does not infer its discontinuity.")
            previous_layer = layer
            item = edge["item"]
            uid = str(item.m_Uuid.AsString())
            if item not in result.board_items:
                result.board_items.append(item)
            section = dict(kind=kind,layer=layer,length_mm=length,reference_layer="",reference_net="",
                           resistance_ohm=0.,inductance_nh=None,capacitance_pf=None,impedance_ohm=None,status="partial")
            section['item_uuid']=uid
            section['geometry']=edge.get('geometry','barrel' if kind=='via' else 'straight')
            if 'a' in edge:
                section['start_mm']=[v/1e6 for v in edge['a']]
                section['end_mm']=[v/1e6 for v in edge['b']]
            copper = (rows[layer].thickness_mm if layer in rows else 0.) or .035
            section['copper_thickness_mm']=copper
            section['copper_thickness_source']=('saved_stackup' if layer in rows and rows[layer].kind!='routed' and rows[layer].thickness_mm>0 else 'assumed_35um')
            result.copper_thickness_mm = copper
            section.update(self._screening_section(kind, layer, length, edge.get("width_mm", 0.0),
                           rows[layer].thickness_mm if layer in rows else 0.0,
                           self._layer_name(edge["end_layer"]) if kind == "via" else None))
            if kind == "via":
                via_ids.add(uid)
                end_layer = self._layer_name(edge["end_layer"])
                section["end_layer"] = end_layer
                section['via_geometry'] = geometry.via_evidence(edge)
                if section['via_geometry']['stub_status'] == 'candidate_extensions_unmodeled':
                    self._block(result, 'VIA_STUB_OR_BRANCH_UNMODELED', 'Physical barrel extends beyond the selected connected path span.',
                                'Review residual barrel terminations and antipads with a validated via/channel model; stub C, input impedance and resonance remain unknown.',item_uuid=uid)
                    for residual in section['via_geometry']['remaining_barrel']:
                        result.notes.append(f"Via {uid}: remaining barrel {residual['start_layer']} to {residual['end_layer']}, "
                            f"{residual['length_mm']:.6g} mm, may be an open stub or connected branch. "
                            'Termination, capacitance, input impedance and resonance are unknown; not added to series R/L.')
                previous_layer = end_layer
                result.layer_changes += 1
                if end_layer not in result.layers:
                    result.layers.append(end_layer)
                model = _rlc.via_barrel(length, edge["drill_mm"],frequency_mhz=frequency)
                section.update(drill_mm=edge['drill_mm'],plating_mm=model['plating_mm'],resistance_ac_ohm=model['resistance_ac_ohm'])
                result.resistance_ac_ohm += model['resistance_ac_ohm']
                section.update(inductance_kind="isolated_partial",return_loop_inductance_nh=None,
                               resistance_ohm=model["resistance_ohm"],inductance_nh=model["inductance_nh"],
                               model="Plated barrel: assumed 25 um plating; isolated partial inductance")
                result.status = "partial"
                self._block(result, "VIA_DISCONTINUITY_UNMODELED", "Via capacitance and return-loop inductance are unavailable.",
                            "Provide antipad, reference-transition, and return-via geometry to a 3D or validated via model.",
                            item_uuid=uid, start_layer=layer, end_layer=end_layer,
                            missing_terms=["via_capacitance", "return_loop_inductance"])
            else:
                (track_ids if kind == "track" else zone_ids).add(uid)
                width = edge["width_mm"]
                widths.append((width,length))
                section["width_mm"] = width
                section["resistance_ohm"] = _rlc.dc_resistance_per_m(width,copper) * length/1000
                section['resistance_ac_ohm']=_rlc.ac_resistance_per_m(frequency,width,copper) * length/1000
                result.resistance_ac_ohm += section['resistance_ac_ohm']
                coverage_width=width+(.002 if section['geometry'].startswith('arc') else 0.)
                preferred = reference_preference(intent, layer, reference) if kind == 'track' else ()
                declared = profile_reference_matches(geometry, edge['layer'], edge['a'], edge['b'],
                                                     coverage_width, result.net_name, preferred) if preferred else []
                if preferred:
                    section['declared_reference_layers'] = list(preferred)
                    section['reference_selection_source'] = 'kicad_tuning_profile'
                    ref = declared[0] if declared else None
                else:
                    ref = geometry.reference(edge["layer"],edge["a"],edge["b"],coverage_width,reference,result.net_name)
                if ref:
                    height, name, er, island = ref
                    if height <= 0 or er < 1:
                        section["model"] = "Reference copper found, but saved dielectric thickness/permittivity is unavailable"
                        result.status = "partial"
                        self._block(result, "STACKUP_DIELECTRIC_MISSING", "Reference copper exists but its dielectric spacing or permittivity is not saved.",
                                    "Define the physical stackup in Board Setup, including dielectric thickness and Er, then refill zones and rerun.",
                                    signal_layer=layer, reference_layer=name)
                        if kind == 'track':
                            if layer not in width_rules:
                                width_rules[layer] = self._routing_intent.width_constraint(intent, result.net_name, layer)
                            observations = track_observations(intent, section, width_rules[layer])
                            if observations:
                                section['routing_intent'] = observations
                        result.segments.append(section)
                        result.resistance_ohm += section["resistance_ohm"]
                        continue
                    section.update(reference_layer=name,reference_net=island["net"],dielectric_height_mm=height,relative_permittivity=er)
                    section["reference_nets"] = {name: island["net"]}
                    result.dielectric_height_mm = height
                    result.relative_permittivity = er
                    result.reference_layer = name if result.reference_layer in ("Auto",name) else "Multiple (see sections)"
                    if kind == "zone":
                        source_poly = edge["island"]["poly"] if full_zone else geometry.corridor(edge["a"],edge["b"],width)
                        area = geometry.overlap(source_poly,island)
                        overlap_key=(edge['island']['id'],island['id'])
                        if full_zone:
                            if overlap_key in overlap_seen:area=0.
                            overlap_seen.add(overlap_key)
                        result.overlap_area_mm2 += area
                        section.update(inductance_nh=_rlc.MU0*(height/1000)*(length/width)*1e9,
                                       capacitance_pf=_rlc.EPS0*er*(area/1e6)/(height/1000)*1e12,
                                       model="Terminal corridor R/L; parallel-plate overlap C", overlap_area_mm2=area)
                        result.status = "partial"
                        self._block(result, "ZONE_DISTRIBUTED_MODEL_UNAVAILABLE", "A filled-zone corridor is not a uniform transmission line.",
                                    "Use a field solver with the actual plane boundary and terminal geometry.", layer=layer)
                    else:
                        # Internal copper with one known plane is an asymmetric
                        # line, not automatically a symmetric stripline.
                        outer = edge["layer"] in (geometry.layers[0],geometry.layers[-1])
                        both = [] if outer else (declared if preferred else geometry.reference(
                            edge["layer"],edge["a"],edge["b"],width,"Auto",result.net_name,all_matches=True))
                        by_layer = {r[1]:r for r in both}
                        symmetric = len(by_layer) == 2 and abs(max(r[0] for r in by_layer.values())-min(r[0] for r in by_layer.values())) < .01*height and abs(max(r[2] for r in by_layer.values())-min(r[2] for r in by_layer.values())) < .01*er
                        if outer and geometry.lateral_copper_near(edge["layer"], edge["a"], edge["b"], width):
                            section["model"] = "Nearby same-layer copper: coplanar/coupled impedance unresolved"
                            result.status = "partial"
                            self._block(result, "LATERAL_COPPER_UNMODELED", "Nearby same-layer copper changes the plain microstrip field geometry.",
                                        "Measure the coplanar gap and use a validated CPW/coupled-line field model.", layer=layer, item_uuid=uid)
                        elif outer or symmetric:
                            if symmetric and not outer:
                                height = sum(r[0] for r in by_layer.values())
                                result.dielectric_height_mm = height
                                section["reference_layer"] = " + ".join(by_layer)
                                section["reference_nets"] = {key: ref[3]["net"] for key, ref in by_layer.items()}
                                section["dielectric_height_mm"] = height
                            try:
                                model = _rlc.solve(width,height,copper,er,length,frequency,"microstrip" if outer else "stripline")
                                section.update(inductance_nh=model["inductance_nh"],capacitance_pf=model["capacitance_pf"],
                                               impedance_ohm=model["z0_ohm"],propagation_delay_ns=model["propagation_delay_ns"],model=model["model"],status="ok")
                                impedances.append((model["z0_ohm"],length))
                                result.propagation_delay_ns += model["propagation_delay_ns"]
                                result.width_to_height = model["width_to_height"]
                                result.effective_permittivity = model["effective_permittivity"]
                            except ValueError as exc:
                                section["model"] = str(exc)
                                result.status = "partial"
                        else:
                            section["model"] = "Internal layer: asymmetric/multiple-plane field model unresolved"
                            result.status = "partial"
                            self._block(result, "ASYMMETRIC_INTERNAL_LINE", "The internal trace does not have two verified symmetric reference planes.",
                                        "Use a field solver or provide a validated asymmetric transmission-line model.", layer=layer)
                else:
                    result.status = "partial"
                    if preferred:
                        section['model'] = 'Declared tuning-profile reference lacks verified adjacent filled coverage'
                        self._block(result, 'PROFILE_REFERENCE_MISSING', section['model'],
                                    'Review the tuning profile and fill on every declared reference layer.',
                                    layer=layer, item_uuid=uid, reference_layers=list(preferred))
                    else:
                        section["model"] = "No adjacent named-ground filled reference covers this section"
                        self._block(result, "REFERENCE_PLANE_MISSING", "No adjacent named-ground filled copper covers this trace section.",
                                    "Refill zones and verify the intended reference-net name and continuous coverage; otherwise select an explicit reference layer for review.",
                                    layer=layer, item_uuid=uid)
                if kind == "zone":
                    result.zone_area_mm2 = max(result.zone_area_mm2,edge["island"]["area_mm2"])
            result.resistance_ohm += section["resistance_ohm"]
            unverified_net = next((name for name in section.get('reference_nets', {}).values()
                                   if name and not re.search(r'(?:^|[/_+\-])(GND|AGND|DGND|PGND|SGND|VSS|GROUND)(?:$|[_\-\d])',name,re.I)), None)
            if unverified_net:
                result.status = 'partial';section['status'] = 'partial'
                self._block(result, 'REFERENCE_ELECTRICAL_ROLE_UNVERIFIED', 'The selected reference copper is not a verified electrical return.',
                            'Verify AC return connectivity; a geometric reference layer alone is not proof.',item_uuid=uid)
                result.notes.append(f"Reference {unverified_net} on {section['reference_layer']} has an unverified electrical-return role.")
            if kind == 'track':
                if layer not in width_rules:
                    width_rules[layer] = self._routing_intent.width_constraint(intent, result.net_name, layer)
                observations = track_observations(intent, section, width_rules[layer])
                if observations:
                    section['routing_intent'] = observations
            result.inductance_nh += section["inductance_nh"] or 0.
            result.capacitance_pf += section["capacitance_pf"] or 0.
            result.segments.append(section)
        if intent:
            intent['width_review'] = review_counts(result.segments)
            for key, count in intent['width_review'].items():
                if count:
                    result.notes.append(f'{key.replace("_", " ").capitalize()}: {count}.')
        result.notes.append('AC resistance includes plated vias and wide-sheet skin diffusion with one-face excitation. Arbitrary conductor proximity, edge crowding, return-conductor loss and roughness are not solved; compare one/two-face excitation in the frequency sweep.')
        result.track_count, result.via_count, result.zone_count = len(track_ids),len(via_ids),len(zone_ids)
        if not result.segments:
            result.status = "partial"
        if widths:
            result.average_width_mm = sum(w*l for w,l in widths)/max(sum(l for _,l in widths),1e-15)
        if impedances and result.status == "ok":
            values = [z for z,_ in impedances]
            # A nonuniform route has section impedances, not one characteristic impedance.
            result.impedance_valid = max(values)-min(values) <= .01*max(values)
            if result.impedance_valid:
                result.impedance_ohm = sum(z*l for z,l in impedances)/sum(l for _,l in impedances)
            else:
                self._block(result, "NONUNIFORM_IMPEDANCE", "Modeled section impedances vary by more than 1%.",
                            "Inspect width, layer, and reference changes per section; no single Z0 is reported.")
        if result.segments and all(s.get("screening_delay_ns") is not None for s in result.segments):
            result.screening_delay_ns = sum(s["screening_delay_ns"] for s in result.segments)
            result.screening_status = "APPROXIMATE"
            result.screening_model = "Saved-stackup first-order travel time; ideal reference planes and dielectric via travel"
            result.screening_notes = ["Adjacent copper is assumed to be an ideal continuous reference plane. Actual reference coverage, return paths, pad spreading, via discontinuities and coupled-line effects are not solved.",
                                      "Screening timing is separate from verified section extraction; existing blockers remain applicable."]
            screening_z = [s.get("screening_z0_ohm") for s in result.segments]
            if all(z is not None for z in screening_z) and max(screening_z) - min(screening_z) <= .01 * max(screening_z):
                result.screening_z0_ohm = sum(s["screening_z0_ohm"] * s["length_mm"] for s in result.segments) / result.length_mm
        result.impedance_model = "Per-section geometry; see segments"
        if result.status != "ok":
            result.notes.append("R/L/C totals include modeled sections only; unresolved terms are null in the section report. They are not a complete equivalent-circuit extraction.")
        if result.via_count:
            result.notes.append("Via capacitance needs antipad/reference geometry and is unknown. Barrel plating is assumed 25 um; inductance is isolated partial L, not return-loop L.")
        result.notes.append("Routing follows existing layer transitions without moving copper. Zone corridors include connected thermal copper at the stated width; general pad spreading impedance remains unmodeled.")
        result.notes.extend(note for note in getattr(geometry, 'notes', ()) if note not in result.notes)

    def _layer_name(self, layer: Any) -> str:
        try:
            import pcbnew
            return str(pcbnew.LayerName(layer))
        except Exception:
            return str(layer or "unknown")

    @staticmethod
    def _natural_key(text: str) -> List[Any]:
        import re
        return [int(item) if item.isdigit() else item.lower() for item in re.split(r"(\d+)", str(text))]


# Retain the previous wildcard-import surface, including lazy public constants.
__all__ = [name for name in globals() if not name.startswith("_")] + list(_CONSTANTS)

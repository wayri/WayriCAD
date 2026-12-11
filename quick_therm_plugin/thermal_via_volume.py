"""Conformal first-order thermal submodels for saved circular through vias.

The same interface nodes are shared by laminate, plated wall, optional fill
and annular lands. Missing copper outside the native land diameter is not
invented. The coupon requires explicit submodel boundary conditions.
"""
from __future__ import annotations

from collections.abc import Mapping
import math

import numpy as np


MATERIAL_NAMES = ("Laminate", "Via barrel copper", "Flashed land copper", "Via fill")


def _number(raw, field, *, low=None, high=None):
    if isinstance(raw, (bool, np.bool_)):
        raise ValueError(f"{field} must be a finite number.")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number.") from exc
    if not math.isfinite(value) or (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{field} is outside the supported range.")
    return value


def build_via_coupon(via, layers, *, half_width_mm, pitch_mm, sector_count, plating_divisions=1,
                     plating_mm, dielectric_k_w_mk, copper_k_w_mk, bottom_c,
                     heat_w=None, top_c=None, side_temperatures_c=None, fill_k_w_mk=None):
    """Build a square coupon with a resolved circular wall and native lands.

    The depth input is measured down from F.Cu's exterior. Output is in KiCad
    X/Y millimetres with Z=0 at the PCB bottom, as in the coupled volume viewer.
    The side can be adiabatic or prescribed uniformly in XY at each saved
    copper depth. The bottom is prescribed. The top face has either a
    prescribed temperature or uniform heat flux across the upper copper land.
    """
    from .thermal_drills import drill_dimensions

    identifier = str(via.get("id", "")).strip()
    if via.get("kind") != "via" or not identifier:
        raise ValueError("A saved via identity is required for a conformal coupon.")
    width, length = drill_dimensions(via)
    if width != length:
        raise ValueError("Only circular through-via coupons are supported.")
    ids = [layer["id"] for layer in layers]
    if len(ids) < 2 or len(ids) != len(set(ids)) or list(via.get("span_layers", [])) != ids:
        raise ValueError("The via must span the complete ordered copper stackup.")
    if ((type(sector_count) is not int or not 8 <= sector_count <= 128 or sector_count % 8)
            or type(plating_divisions) is not int or not 1 <= plating_divisions <= 8):
        raise ValueError("Choose 8–128 sectors divisible by eight and 1–8 plating divisions.")
    half_width = _number(half_width_mm, "Coupon half-width (mm)", low=.1, high=10)
    pitch = _number(pitch_mm, "Coupon mesh pitch (mm)", low=.01, high=2)
    radius = width/2
    plating = _number(plating_mm, "Via plating (mm)", low=.001, high=.25)
    if plating >= radius:
        raise ValueError("Via plating is implausible for the saved finished hole.")
    wall_radius = radius+plating
    laminate_k = _number(dielectric_k_w_mk, "Laminate conductivity (W/m/K)", low=1e-6)
    copper_k = _number(copper_k_w_mk, "Copper conductivity (W/m/K)", low=1e-6)
    fill_k = None if fill_k_w_mk is None else _number(fill_k_w_mk, "Fill conductivity (W/m/K)", low=1e-6)
    bottom_c = _number(bottom_c, "Bottom temperature (°C)", low=-273.15)
    if (heat_w is None) == (top_c is None):
        raise ValueError("Choose upper-land heat or a fixed top temperature.")
    if heat_w is not None:
        heat_w = _number(heat_w, "Upper-land heat (W)", low=0)
    else:
        top_c = _number(top_c, "Top temperature (°C)", low=-273.15)

    flashed_ids = set(via.get("contact_layers", []))
    diameters = via.get("outer_diameters_mm", {})
    if not isinstance(diameters, Mapping) or flashed_ids - set(ids):
        raise ValueError("Invalid saved flashed-land identities.")
    strata = []
    land_radii = set()
    for layer in layers:
        mid = _number(layer["z_mm"], "Copper depth (mm)", low=0)
        half = _number(layer["thickness_mm"], "Copper thickness (mm)", low=.001)/2
        land = None
        if layer["id"] in flashed_ids:
            land = _number(diameters.get(str(layer["id"])), "Flashed land diameter (mm)", low=width)/2
            if land < wall_radius or land >= half_width:
                raise ValueError("Flashed land must contain the plated wall and fit inside the coupon.")
            land_radii.add(land)
        strata.append((mid-half, mid, mid+half, land))
    if (len(land_radii) < 1 or strata[0][3] is None or strata[-1][3] is None
            or abs(strata[0][0]) > 1e-8 or any(a[2] >= b[0] for a, b in zip(strata, strata[1:]))):
        raise ValueError("The copper stack needs exterior flashed lands and separated physical foils.")

    strata[0] = (0., *strata[0][1:])

    # Exact physical interfaces and copper midplanes are retained in every mesh.
    thickness = strata[-1][2]
    boundaries = sorted({0., thickness, *(max(0., depth) for slab in strata for depth in slab[:3])})
    depths = np.concatenate([np.linspace(start, stop, math.ceil((stop-start)/pitch)+1)[:-1]
                             for start, stop in zip(boundaries, boundaries[1:])] + [[thickness]])
    midplanes = np.array([slab[1] for slab in strata])
    if side_temperatures_c is not None:
        side_temperatures_c = [_number(value, "Side temperature (°C)", low=-273.15)
                               for value in side_temperatures_c]
        if (len(side_temperatures_c) != len(layers) or side_temperatures_c[-1] != bottom_c
                or (top_c is not None and side_temperatures_c[0] != top_c)):
            raise ValueError("Side profile must cover every copper layer and agree at fixed faces.")

    angles = 2*np.pi*np.arange(sector_count)/sector_count
    orientation = np.column_stack((np.cos(angles), np.sin(angles)))
    square_radius = half_width/np.max(np.abs(orientation), axis=1)
    radii = list(np.linspace(radius, wall_radius, plating_divisions+1))
    for outer in sorted(land_radii - {wall_radius}):
        inner = radii[-1]
        radii.extend(np.linspace(inner, outer, math.ceil((outer-inner)/pitch)+1)[1:])
    start = radii[-1]
    fractions = np.linspace(0., 1., math.ceil((float(square_radius.max())-start)/pitch)+1)[1:]
    rings = [np.full(sector_count, r) for r in radii]
    rings.extend(start + fraction*(square_radius-start) for fraction in fractions)
    z_count, ring_count = len(depths), len(rings)
    if z_count*sector_count*ring_count > 80_000:
        raise ValueError("Via coupon exceeds its 80,000-node mesh budget.")

    rings_xy = np.vstack([r[:, None]*orientation for r in rings])
    fill = fill_k is not None
    top_xy = np.vstack((rings_xy, [[0., 0.]])) if fill else rings_xy
    top_xy += [_number(via.get("x_mm"), "Via X (mm)"), _number(via.get("y_mm"), "Via Y (mm)")]
    plane_nodes = len(top_xy)
    xyz = np.column_stack((np.tile(top_xy, (z_count, 1)), np.repeat(thickness-depths, plane_nodes)))

    # Sorting each base triangle chooses the same face diagonal on both
    # sides of every vertical interior face, even across material interfaces.
    triangles = []
    rings_of_triangles = []
    for ring_index in range(ring_count-1):
        for a in range(sector_count):
            b = (a+1) % sector_count
            u, v = ring_index*sector_count+a, ring_index*sector_count+b
            U, V = u+sector_count, v+sector_count
            triangles.extend((sorted((u, U, V)), sorted((u, V, v))))
            rings_of_triangles.extend((ring_index, ring_index))
    if fill:
        for a in range(sector_count):
            triangles.append(sorted((a, (a+1) % sector_count, plane_nodes-1)))
            rings_of_triangles.append(-1)
    faces = np.asarray(triangles, dtype=np.int64)
    rings_of_triangles = np.asarray(rings_of_triangles)
    wall_faces = (rings_of_triangles >= 0) & (rings_of_triangles < plating_divisions)
    face_xy = top_xy[faces]
    edges = face_xy[:, 1:] - face_xy[:, :1]
    face_areas = np.abs(edges[:, 0, 0]*edges[:, 1, 1]-edges[:, 0, 1]*edges[:, 1, 0])/2
    radial_edges = np.max(np.asarray(rings), axis=1)

    def land_faces(land):
        if land is None:
            return np.zeros(len(faces), dtype=bool)
        return (rings_of_triangles >= plating_divisions) & (radial_edges[rings_of_triangles+1] <= land)

    packages, materials = [], []
    for index, depth in enumerate((depths[:-1]+depths[1:])/2):
        a, b, c = (faces+index*plane_nodes).T
        A, B, C = a+plane_nodes, b+plane_nodes, c+plane_nodes
        packages.append(np.stack((np.column_stack((a,b,c,A)), np.column_stack((b,c,A,B)),
                                  np.column_stack((c,A,B,C))), axis=1).reshape(-1,4))
        land = next((row[3] for row in strata if row[0] < depth < row[2]), None)
        labels = np.zeros(len(faces), dtype=np.uint8)
        labels[wall_faces] = 1
        labels[land_faces(land)] = 2
        labels[rings_of_triangles < 0] = 3
        materials.append(np.repeat(labels, 3))
    tetrahedra = np.concatenate(packages)
    material_ids = np.concatenate(materials)
    conductivities = np.array([laminate_k, copper_k, copper_k, laminate_k if fill_k is None else fill_k])
    loads = np.zeros(len(xyz))
    if heat_w is not None:
        heated = wall_faces | land_faces(strata[0][3])
        np.add.at(loads, faces[heated].ravel(), np.repeat(heat_w*face_areas[heated]/(3*face_areas[heated].sum()), 3))
    fixed = {index:bottom_c for index in range((z_count-1)*plane_nodes,z_count*plane_nodes)}
    if top_c is not None:
        fixed.update({index:top_c for index in range(plane_nodes)})
    if side_temperatures_c is not None:
        side_first = (ring_count-1)*sector_count
        profile = np.interp(depths, midplanes, side_temperatures_c)
        for index, value in enumerate(profile):
            fixed.update({index*plane_nodes+i:float(value) for i in range(side_first,side_first+sector_count)})

    mesh = dict(nodes_mm=xyz,tetrahedra=tetrahedra,conductivity_w_mk=conductivities[material_ids],
                loads_w=loads,fixed_nodes=np.array(list(fixed),dtype=np.int64),
                fixed_c=np.array(list(fixed.values())),link_nodes=np.empty((0,2),dtype=np.int64),
                link_w_k=np.empty(0),material_ids=material_ids)
    # Profile-only index arrays are retained separately from the solver contract.
    weight_sets = []
    for layer_index, (depth, slab) in enumerate(zip(midplanes, strata)):
        if slab[3] is None:
            continue
        ids_at_face = faces[land_faces(slab[3]) | wall_faces]+int(np.searchsorted(depths,depth))*plane_nodes
        weights = face_areas[land_faces(slab[3]) | wall_faces]
        weight_sets.append((layer_index, ids_at_face, weights))
    evidence = {
        "id":identifier,"position_mm":[float(via["x_mm"]),float(via["y_mm"])],
        "net":str(via.get("net","")),"bore_diameter_mm":width,"plating_mm":plating,
        "half_width_mm":half_width,"pitch_mm":pitch,"sector_count":sector_count,
        "plating_divisions":plating_divisions,"material_names":list(MATERIAL_NAMES),
        "dielectric_k_w_mk":laminate_k,"copper_k_w_mk":copper_k,"fill_k_w_mk":fill_k,
        "heat_w":heat_w,"top_c":top_c,"bottom_c":bottom_c,"side_temperatures_c":side_temperatures_c,
        "wall_cross_section_mm2":float(face_areas[wall_faces].sum()),"axial_depth_mm":depths.tolist(),
        "flashed_layers":[{"id":layer["id"],"name":layer["name"],"depth_mm":float(depth),
                           "outer_diameter_mm":2*slab[3]}
                          for layer,depth,slab in zip(layers,midplanes,strata) if slab[3] is not None],
    }
    return mesh, evidence, (plane_nodes, depths, faces[wall_faces], face_areas[wall_faces], weight_sets)


def via_profile(mesh, evidence, profile_indices, temperatures_c):
    """Return mean cross-section temperature and interval-average axial heat.

    Heat is positive toward the bottom. Integrating the element gradients
    over the copper wall volume and dividing by interval depth gives the
    mean cross-section flux in each axial interval. Lands and fill remain
    separate materials and are excluded from this wall flux.
    """
    plane_nodes, depths, wall_faces, wall_areas, land_sets = profile_indices
    temperatures = np.asarray(temperatures_c, dtype=float)
    nodes = mesh["nodes_mm"]
    if temperatures.shape != (len(nodes),) or not np.all(np.isfinite(temperatures)):
        raise ValueError("Coupon profile needs finite temperatures for every mesh node.")
    weight = wall_areas/wall_areas.sum()
    mean = [float(np.dot(weight, temperatures[wall_faces+index*plane_nodes].mean(axis=1)))
            for index in range(len(depths))]
    wall = mesh["material_ids"] == 1
    tetrahedra = mesh["tetrahedra"][wall]
    xyz = nodes[tetrahedra]*1e-3
    delta = xyz[:, 1:] - xyz[:, :1]
    field = temperatures[tetrahedra]
    gradient = np.linalg.solve(delta, (field[:, 1:]-field[:, :1])[...,None])[...,0]
    volume = np.abs(np.linalg.det(delta))/6
    axial_integrals = mesh["conductivity_w_mk"][wall]*volume*gradient[:, 2]
    axial = axial_integrals.reshape(len(depths)-1,-1).sum(axis=1)/(np.diff(depths)*1e-3)
    lands = [
        {**item,"mean_temperature_c":float(np.average(temperatures[nodes_at_face].mean(axis=1), weights=area))}
        for item, (_,nodes_at_face,area) in zip(evidence["flashed_layers"],land_sets)
    ]
    return {"id":evidence["id"],"position_mm":evidence["position_mm"],"depth_mm":depths.tolist(),
            "wall_mean_temperature_c":mean,"axial_heat_depth_mm":((depths[:-1]+depths[1:])/2).tolist(),
            "axial_wall_heat_w":axial.tolist(),"land_layers":lands}

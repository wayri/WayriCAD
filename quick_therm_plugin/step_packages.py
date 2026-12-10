"""Steady package-temperature recovery from bounded STEP tetrahedral models.

A uniformly heated solid conducts through one isothermal face. The contact
can be a single reviewed resistance or a solved network of lead, ball and
adhesive links. The board receives each part's dissipation once.
"""
from collections.abc import Mapping
import hashlib
import math
from pathlib import Path
import tempfile

_MAX_ELEMENTS = 80_000
_MAX_BYTES = 12 * 1024 * 1024
_FACES = ('min_x', 'max_x', 'min_y', 'max_y', 'min_z', 'max_z')


def _positive(value, field, *, zero=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or (value == 0 and not zero)):
        raise ValueError(f'{field} must be finite and {"nonnegative" if zero else "positive"}.')


def normalize_models(models):
    if not isinstance(models, Mapping) or len(models) > 16:
        raise ValueError('STEP package settings must map up to 16 component references to models.')
    result = {}
    for ref, row in models.items():
        if not isinstance(ref, str) or not ref or not isinstance(row, dict):
            raise ValueError('Each STEP package needs a component reference and reviewed settings.')
        required = {'file', 'sha256', 'conductivity_w_m_k', 'mesh_mm', 'contact_face'}
        if row.get('contact_mode') == 'physical':
            required.add('contact_mode')
            if 'adhesive' in row:
                required.add('adhesive')
                bond = row['adhesive']
                if not isinstance(bond, dict) or set(bond) != {
                        'width_mm', 'height_mm', 'thickness_mm', 'conductivity_w_m_k'}:
                    raise ValueError(f'{ref}: adhesive needs width, height, bond thickness and effective conductivity.')
                for field, value in bond.items():
                    _positive(value, f'{ref} adhesive {field}')
        else:
            required.update(('contact_pad_number', 'contact_r_k_per_w'))
            if not isinstance(row.get('contact_pad_number'), str) or not row['contact_pad_number'].strip():
                raise ValueError(f'{ref}: choose an exact saved pad number or use physical contacts.')
            _positive(row.get('contact_r_k_per_w'), f'{ref} contact_r_k_per_w', zero=True)
        if set(row) != required:
            raise ValueError(f'{ref}: review file, material, mesh, face and the selected contact mode.')
        key = row['sha256']
        if not isinstance(key, str) or len(key) != 64 or any(ch not in '0123456789abcdef' for ch in key):
            raise ValueError(f'{ref}: enter the reviewed STEP SHA-256.')
        for field in ('conductivity_w_m_k', 'mesh_mm'):
            _positive(row[field], f'{ref} {field}')
        if (row['contact_face'] not in _FACES or not isinstance(row['file'], str)
                or Path(row['file']).suffix.lower() not in ('.stp', '.step')):
            raise ValueError(f'{ref}: choose a STEP solid and local contact face.')
        result[ref] = dict(row)
    return result


def bind_board_contacts(settings, models, paths):
    # The isothermal package face is a solved, massless thermal node. Its
    # conductive paths carry heat according to local temperatures and R.
    path_refs = {path['definition']['reference'] for path in paths}
    storage = dict(settings.get('component_storage', {}))
    pads = dict(settings.get('source_contact_pad_numbers', {}))
    bonds = {}
    for ref, model in models.items():
        if ref in storage:
            raise ValueError(f'{ref}: clear Component heating R/C. The STEP model supplies the contact node.')
        if model.get('contact_mode') == 'physical':
            if ref in pads:
                raise ValueError(f'{ref}: clear the single-pad assignment before using physical STEP contacts.')
            if 'adhesive' in model:
                bonds[ref] = model['adhesive']
            if ref not in path_refs and ref not in bonds:
                raise ValueError(f'{ref}: add lead / solder contacts or a reviewed adhesive patch for this STEP face.')
            storage[ref] = {'temperature_kind': 'body', 'resistance_k_per_w': 0.}
        else:
            if ref in path_refs:
                raise ValueError(f'{ref}: select physical STEP contacts to use the configured lead / solder paths.')
            pad = model['contact_pad_number']
            if ref in pads and str(pads[ref]) != pad:
                raise ValueError(f'{ref}: STEP package and board input select different contact pads.')
            pads[ref] = pad
    settings['source_contact_pad_numbers'] = pads
    settings['component_storage'] = storage
    return bonds


def _tetrahedra(file, mesh_mm, face):
    try:
        import gmsh
    except (ImportError, OSError) as exc:
        raise ValueError('STEP package meshing needs the installed Gmsh Python runtime.') from exc
    import numpy as np

    if gmsh.isInitialized():
        raise ValueError('STEP package meshing requires an independent Gmsh session.')
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.option.setNumber('General.NumThreads', 1)
        gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
        gmsh.model.add('QuickTherm package')
        gmsh.model.occ.importShapes(str(file), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        solids = gmsh.model.getEntities(3)
        if len(solids) != 1:
            raise ValueError('STEP package must contain exactly one connected solid.')
        _, solid = solids[0]
        box = gmsh.model.getBoundingBox(3, solid)
        spans = [box[k+3]-box[k] for k in range(3)]
        if min(spans) <= 1e-6 or max(spans)/mesh_mm > 100 or math.prod(s/mesh_mm for s in spans) > 12_000:
            raise ValueError('STEP package extent and mesh size exceed the supported solid mesh budget.')
        gmsh.option.setNumber('Mesh.MeshSizeMin', mesh_mm)
        gmsh.option.setNumber('Mesh.MeshSizeMax', mesh_mm)
        gmsh.option.setNumber('Mesh.ElementOrder', 1)
        gmsh.option.setNumber('Mesh.MaxNumThreads3D', 1)
        axis = 'xyz'.index(face[-1])
        extreme = box[axis+(3 if face.startswith('max') else 0)]
        tolerance_mm = 1e-6
        surfaces = []
        for dim, tag in gmsh.model.getBoundary(solids, combined=True, oriented=False):
            bounds = gmsh.model.getBoundingBox(dim, tag)
            if max(abs(bounds[axis]-extreme), abs(bounds[axis+3]-extreme)) <= tolerance_mm:
                surfaces.append(tag)
        if not surfaces:
            raise ValueError('The selected STEP extreme has no planar thermal contact face.')
        gmsh.model.mesh.generate(3)
        node_tags, coordinates, _ = gmsh.model.mesh.getNodes()
        kinds, _, connectivity = gmsh.model.mesh.getElements(3, solid)
        if list(kinds) != [4] or not 1 <= len(connectivity[0]) // 4 <= _MAX_ELEMENTS:
            raise ValueError('STEP must mesh to at most 80,000 first-order tetrahedra.')
        fixed_tags = {int(tag) for surface in surfaces for tag in gmsh.model.mesh.getNodes(
            2, surface, includeBoundary=True)[0]}
        by_tag = {int(tag): index for index, tag in enumerate(node_tags)}
        tets = np.asarray([by_tag[int(tag)] for tag in connectivity[0]], dtype=int).reshape(-1,4)
        fixed = np.asarray(sorted(by_tag[tag] for tag in fixed_tags),dtype=int)
        area = math.fsum(gmsh.model.occ.getMass(2, surface) for surface in surfaces)
        return np.asarray(coordinates, dtype=float).reshape(-1,3), tets, fixed, area
    finally:
        gmsh.finalize()


def solve_step_package(model):
    """Solve a 1 W uniform body source and return peak rise relative to contact."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse.linalg import spsolve

    source = Path(model['file']).expanduser().resolve()
    with source.open('rb') as stream:
        data = stream.read(_MAX_BYTES+1)
    if len(data) > _MAX_BYTES:
        raise ValueError('STEP package is larger than the 12 MiB import limit.')
    digest = hashlib.sha256(data).hexdigest()
    if digest != model['sha256']:
        raise ValueError('STEP package changed since it was assigned. Review its source again.')
    with tempfile.TemporaryDirectory(prefix='quicktherm-step-') as scratch:
        snapshot = Path(scratch)/'package.step'
        snapshot.write_bytes(data)
        xyz, tets, fixed, face_area = _tetrahedra(snapshot, model['mesh_mm'], model['contact_face'])
    if not len(fixed) or len(fixed) >= len(xyz):
        raise ValueError('STEP mesh needs both contact nodes and free temperature nodes.')
    elements = xyz[tets] * 1e-3
    jacobian = elements[:,1:,:]-elements[:,:1,:]
    volume = np.abs(np.linalg.det(jacobian))/6.
    if not np.isfinite(volume).all() or np.any(volume <= 1e-22):
        raise ValueError('STEP mesh contains invalid or degenerate tetrahedra.')
    gradients = np.linalg.inv(jacobian).transpose(0,2,1)
    gradients = np.concatenate((-gradients.sum(axis=1,keepdims=True), gradients), axis=1)
    local = model['conductivity_w_m_k']*volume[:,None,None]*(gradients@gradients.transpose(0,2,1))
    indices = np.repeat(tets,4,axis=1).ravel()
    columns = np.tile(tets,(1,4)).ravel()
    matrix = coo_matrix((local.ravel(), (indices, columns)), shape=(len(xyz),len(xyz))).tocsr()
    adjacency = coo_matrix((np.ones(len(indices)), (indices, columns)), shape=matrix.shape).tocsr()
    if connected_components(adjacency, directed=False, return_labels=False) != 1:
        raise ValueError('STEP tetrahedra must form one connected conducting mesh.')
    loads = np.zeros(len(xyz))
    np.add.at(loads,tets.ravel(),np.repeat(volume/(4*volume.sum()),4))
    free = np.setdiff1d(np.arange(len(xyz)),fixed)
    result = np.zeros(len(xyz))
    result[free]=spsolve(matrix[free][:,free],loads[free])
    residual = matrix@result-loads
    rejection = float(-sum(residual[fixed]))
    if (not np.isfinite(result).all() or float(result.min()) < -1e-7 or
            not math.isclose(rejection, 1., abs_tol=1e-6) or
            np.max(np.abs(residual[free])) > 1e-8):
        raise ValueError('STEP conduction solution failed its temperature or heat-balance check.')
    peak = int(np.argmax(result))
    return {
        'step_filename': source.name, 'step_sha256': digest, 'contact_face': model['contact_face'],
        'contact_face_area_mm2': face_area,
        **({key: model[key] for key in ('contact_pad_number', 'contact_r_k_per_w')}
           if 'contact_pad_number' in model else {'contact_mode': 'physical'}),
        'conductivity_w_m_k': model['conductivity_w_m_k'], 'mesh_size_mm': model['mesh_mm'],
        'mesh_nodes': len(xyz), 'mesh_tetrahedra': len(tets), 'fixed_nodes': len(fixed),
        'volume_mm3': float(volume.sum()*1e9), 'peak_body_to_face_k_per_w': float(result[peak]),
        'peak_step_local_mm': xyz[peak].tolist(), 'unit_heat_outflow_w': rejection,
    }


def annotate_step_temperatures(network, packages):
    by_ref = {row['reference']: row for row in network['components']}
    for reference, model in packages.items():
        part = by_ref[reference]
        if part['source_distribution'].endswith('unresolved_annulus_proxy'):
            raise ValueError(f'{reference}: refine the STEP package board-pad contact mesh.')
        heat = part['power_w']
        if model.get('contact_mode') == 'physical':
            paths = part['package_contacts']
            face = part['component_temperature_c']
            net = math.fsum(path['heat_flow_from_package_w'] for path in paths)
            if not math.isclose(net, heat, rel_tol=1e-5, abs_tol=1e-6):
                raise ValueError(f'{reference}: contact heat does not balance package dissipation.')
            bond_area = math.fsum(path['contact_area_mm2'] for path in paths
                                  if path['definition'].get('kind') == 'adhesive')
            if bond_area > model['contact_face_area_mm2']*(1+1e-6):
                raise ValueError(f'{reference}: adhesive area exceeds the selected STEP contact face.')
            model = {**model, 'contact_ids': [path['definition']['id'] for path in paths],
                     'net_heat_from_face_w': net, 'adhesive_area_mm2': bond_area}
        else:
            face = part['board_site_c']+heat*model['contact_r_k_per_w']
        peak = face+heat*model['peak_body_to_face_k_per_w']
        part['step_package'] = {**model, 'face_temperature_c': face, 'peak_body_temperature_c': peak}
        part.update(component_model='step_solid_steady', temperature_kind='body', body_c=peak,
                    component_temperature_c=peak)
    network['assumptions'].append(
        'STEP bodies use uniform volumetric generation, a local isothermal contact face and a declared '
        'single-pad resistance or explicit parallel contacts. Other package faces are adiabatic. '
        'The shared face has uniform temperature. Contact-scale spreading and individual die hot spots '
        'are unresolved. Peak STEP body temperature '
        'is distinct from die junction temperature.')

"""Display boundaries for tetrahedral Quick studies."""
import numpy as np


def exterior_faces(nodes, tets):
    """Return outward boundary triangles, with no synthetic hull over gaps."""
    boundary = tets[:, [[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]]]
    vectors = nodes[tets[:, 1:]] - nodes[tets[:, :1]]
    volume6 = np.einsum("ij,ij->i", vectors[:, 0], np.cross(vectors[:, 1], vectors[:, 2]))
    if not np.all(np.isfinite(volume6)) or np.any(volume6 == 0):
        raise ValueError("A coupled mesh tetrahedron has no physical volume.")
    reverse = volume6 < 0
    boundary[reverse] = boundary[reverse][:, :, [0, 2, 1]]
    boundary = boundary.reshape(-1, 3)
    _, first, count = np.unique(np.sort(boundary, axis=1), axis=0, return_index=True, return_counts=True)
    if np.any(count > 2):
        raise ValueError("The volume mesh has overlapping or non-manifold boundary faces.")
    faces = boundary[first[count == 1]]
    if not len(faces):
        raise ValueError("The volume mesh does not have a displayable exterior.")
    return faces

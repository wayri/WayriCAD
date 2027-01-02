"""Component thermal resistance (theta_JA) and mutual thermal coupling matrix (Psi_ij).

Computes the exact linear sensitivity matrix Psi_ij = dT_i / dP_j (K/W) from an
assembled sparse thermal conductance matrix K (W/K) using a single sparse LU
factorization, revealing both self-heating (diagonal theta_JA) and board-coupled
crosstalk between components (off-diagonal Psi_ij).
"""
from __future__ import annotations

import math
from typing import Mapping

import numpy as np
from scipy.sparse.linalg import splu


def compute_coupling_matrix(
    conductance_matrix,
    component_weights: Mapping[str, np.ndarray],
    *,
    top_pairs: int = 12,
) -> dict:
    """Compute exact Psi_ij = dT_i / dP_j (K/W) for linear steady thermal network.

    Args:
      conductance_matrix: Sparse (n x n) SPD/invertible linear conductance matrix
        K (W/K) including board conduction + linearized convection/mount terms.
      component_weights: Mapping {ref: weight_vector} where sum(weight_vector) == 1
        represents the unit-power injection distribution (and site-average probe)
        for each component on the n thermal nodes.
    """
    refs = sorted(component_weights.keys())
    if not refs:
        return {"references": [], "matrix_k_per_w": [], "self_theta_ja_k_per_w": {}, "top_couplings": []}

    n = conductance_matrix.shape[0]
    lu = splu(conductance_matrix.tocsc())

    normalized: dict[str, np.ndarray] = {}
    for ref in refs:
        w = np.asarray(component_weights[ref], dtype=float).reshape(-1)
        if w.shape != (n,):
            raise ValueError(f"{ref}: weight vector length {w.shape[0]} != {n}.")
        total = float(np.sum(w))
        if not math.isfinite(total) or total <= 0:
            raise ValueError(f"{ref}: weight vector must have positive finite sum.")
        normalized[ref] = w / total

    m = len(refs)
    matrix = [[0.0] * m for _ in range(m)]
    self_theta: dict[str, float] = {}
    couplings: list[dict] = []

    for j, src_ref in enumerate(refs):
        delta_t = lu.solve(normalized[src_ref])
        for i, dst_ref in enumerate(refs):
            psi = float(np.dot(normalized[dst_ref], delta_t))
            matrix[i][j] = round(psi, 4)
            if i == j:
                self_theta[src_ref] = round(psi, 4)
            elif psi > 0.0:
                couplings.append({
                    "source": src_ref,
                    "target": dst_ref,
                    "coupling_k_per_w": round(psi, 4),
                })

    couplings.sort(key=lambda row: (-row["coupling_k_per_w"], row["source"], row["target"]))
    return {
        "references": refs,
        "matrix_k_per_w": matrix,
        "self_theta_ja_k_per_w": self_theta,
        "top_couplings": couplings[:top_pairs],
        "unit": "K/W",
        "meaning": "Linearized steady thermal sensitivity Psi_ij = dT_i / dP_j (K/W); diagonal is self theta_JA.",
    }

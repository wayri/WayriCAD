# WayriCAD Verification & Validation (`VALIDATION.md`)

This document records reproducible numerical verification results executed locally against closed-form analytical solutions, alongside pointers to existing module audits.

> **Scope:** Numerical verification against analytical DC/electromagnetic models checks discretization and solver implementation. It is **not** measured hardware validation or regulatory/manufacturing sign-off.

## 1. Reproducible Analytical Verification (`Quick PI`)

Command executed locally on `WayriCAD 5.5.0` (`develop`, commit `f4e472f`):

```sh
python -m quick_pi_plugin.cli --verify
```

**Recorded environment (2026-12-30):** Windows 11 · Python `3.11.5` · NumPy `2.4.2` · SciPy `1.17.1` · VTK `9.7.2` · $\rho_{\text{Cu}} = 1.724 \times 10^{-8}\,\Omega\cdot\text{m}$ at $20\,^\circ\text{C}$ · `producer_version: "5.5.0"`.

| Analytical Case | Mesh Triangles | Computed $R$ ($\Omega$) | Analytical $R$ ($\Omega$) | Rel. Error ($R$) | Energy / Current Balance | Status |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: |
| `uniform_copper_strip` | 268 | `4.925714e-03` | `4.925714e-03` | `9.84e-14` | `9.81e-14` / `1.56e-13` | PASS |
| `parallel_layers` | 1,084 | `1.641905e-03` | `1.641905e-03` | `1.39e-13` | `1.39e-13` / `2.12e-13` | PASS |
| `two_layers_series_via` | 536 | `1.093208e-02` | `1.093208e-02` | `3.72e-13` | `3.72e-13` / `2.70e-13` | PASS |
| `annulus_24` (0.8 mm) | 768 | `1.069330e-04` | `1.086788e-04` | `1.606%` | `2.53e-16` / `1.11e-15` | PASS |
| `annulus_48` (0.4 mm) | 4,080 | `1.082309e-04` | `1.086788e-04` | `0.412%` | `2.89e-14` / `2.82e-14` | PASS |
| `annulus_96` (0.2 mm) | 23,712 | `1.085677e-04` | `1.086788e-04` | `0.1023%` | `9.47e-14` / `1.15e-13` | PASS |

- **Mesh convergence check (`annulus_24 → 48 → 96`):** Both resistance error (`1.606% → 0.412% → 0.1023%`) and current-density $L_2$ error (`7.66% → 3.79% → 1.86%`) decrease monotonically under mesh refinement (`annulus_refinement.pass = true`).
- **Overall suite status:** `"pass": true` (all built-in analytical checks passed in `16 s` wall-clock).

## 2. Existing Audits, Methods & Benchmarks

- [Methods & Research](docs/METHODS_AND_RESEARCH.md) — solver formulations, assumptions, and modeling boundaries.
- [PI Reference Benchmarks](docs/PI_REFERENCE_BENCHMARKS.md) — analytical benchmark definitions and references (MIT 6.002, Elmer FEM `ConstantUnknownPotStatCurrent`, NASA GRC verification guides).
- [docs/audits/](docs/audits/) — dated validation records including `QUICK_PI_3.2_VALIDATION.md`, `ADVANCED_FANOUT_VALIDATION.md`, `ANALYSIS_INTERACTIONS_VALIDATION.md`, `2026-09-24-kicad10-local-validation.md`, and `REPOSITORY_UX_RELIABILITY_AUDIT.md`.

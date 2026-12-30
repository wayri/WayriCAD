# WayriCAD Roadmap & Maintenance Plan

This document tracks experimental plugins, speculative features, and KiCad 11 migration planning so the main [README.md](README.md) stays focused on currently usable workflows.

## 1. KiCad 11 Feature-Parity & Retirement Plan (8 Plugins)

The following eight plugins remain supported on KiCad 10 and are planned for retirement once native KiCad 11 workflows reach verified parity (including CLI automation and migration paths):

- **Via Stitching** (`via_stitching_plugin`)
- **Trace Refiner** (`trace_refiner_plugin`)
- **Copper Balancer** (`copper_balancer_plugin`)
- **Project Fusion** (`project_fusion_plugin`)
- **Variant Manager / Design Variant Workbench** (`variant_manager_plugin`)
- **Embed3D** (`embed_3d_plugin`)
- **Bulk Label Editor** (`bulk_label_editor_plugin`)
- **Constraint Studio** (`protocol_constraint_composer_plugin`)

See [docs/KICAD11_FEATURE_PARITY.md](docs/KICAD11_FEATURE_PARITY.md) (where present) for per-plugin parity criteria.

## 2. Experimental / Testing Plugins

These packages are marked as testing in PCM and remain under active refinement:

- **Quick EMerge (beta):** Exploratory antenna templates, phased arrays, and bounded saved-PCB EM studies using opt-in external EMerge runtimes.
- **WayriCAD Review:** Revision-bound review comments synced with GitHub/GitLab.
- **WayriCAD Assistant:** Local circuit-aware workflow orchestration for reviewed tool runs.

## 3. Ongoing Solver & Infrastructure Direction

- Expand analytical and open-reference (`Elmer FEM`, `Gmsh`, `Ngspice`) cross-checks in [VALIDATION.md](VALIDATION.md).
- Maintain reproducible CLI jobsets (`wayricad_runtime`) with SHA-256 provenance across KiCad 10 updates.

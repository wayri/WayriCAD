---
name: wayricad-bom-and-constraints
description: Run WayriCAD Manufacturing Readiness DFM audits, Constraint Studio protocol net-class detection, and BOM Studio health checks on saved KiCad projects. Use for release readiness, fab rule checks, net-class constraint staging, and BOM completeness audits.
---

# WayriCAD BOM, Constraints & Manufacturing Readiness Skill

Use `wayricad_mcp` tools to audit saved KiCad boards and schematics for fabrication readiness, protocol constraints, and BOM completeness without modifying native KiCad files.

## Tools & Workflows

1. **Manufacturing Readiness (`wayricad_manufacturing_readiness`)**:
   - Pass `board_path` (and optional `project_path` + `profile` such as `"jlcpcb_standard"`, `"pcbway_standard"`, `"oshpark_4layer"`).
   - Extracts `BoardMetrics` from the saved `.kicad_pcb` + `.kicad_pro` bytes (`saved_metrics`), audits against `FabricatorProfile` (`audit_metrics`), and reports pass/warn/fail checks with `source_sha256`.
   - Remind the user that automated readiness checks complement, and do not replace, native KiCad DRC and fabricator CAM review.

2. **Constraint Studio (`wayricad_constraint_detect`)**:
   - Pass `board_path` (or a list of net names) to auto-detect high-speed and power protocol net classes (`USB`, `PCIe`, `DDR`, `Ethernet`, `SPI`, `I2C`, `CAN`, `Power`) via `protocol_constraint_composer_plugin.analysis.detect_protocols`.
   - Returns proposed `Assignment` matches and previewed custom rules (`generate_rules`). Native `.kicad_dru` writes remain user-reviewed in Constraint Studio.

3. **BOM Studio (`wayricad_bom_review`)**:
   - Pass `project_dir` or `schematic_path` to inspect component counts, DNP flags, missing MPN/LCSC/manufacturer fields, and release-readiness warnings via `bom_studio_plugin`.
   - Never fabricate pricing, stock, or approved alternates.

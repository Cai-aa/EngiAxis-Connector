---
name: cad-connector
description: Parametric CAD modeling and verification rules for SolidWorks, CATIA V5, UG / Siemens NX, Creo Parametric, and EPLAN connected via EngiAxis Connector.
---

# CAD Connector Workflow (SolidWorks / CATIA V5 / Siemens NX / Creo Parametric / EPLAN)

1. Always inspect the active document, units, and feature tree before modifying geometry.
2. Follow right-hand Z-up millimeter conventions unless the target document specifies another unit system (remember SolidWorks COM APIs often operate in meters internally: `0.001 m = 1 mm`).
3. Build features in stable topological order: primary base solid -> datum bosses/cuts -> patterns -> fillets and chamfers last.
4. For Siemens NX, `NX_MCP_ALLOW_EXECUTE=1` is enabled by default for complex NXOpen modeling (spheres, patterns, custom features); prefer dedicated NX tools first and fall back to `run_python` only when no dedicated tool exists.
5. For Creo Parametric (Creo MCP v0.8.0 protocol v3, CREOSON on `127.0.0.1:9056` + optional Pro/TOOLKIT helper), start with `creo_session_health`, `creo_session_capabilities`, and `creo_session_active_model`. When `native_modeling_available` is true, use `creo_inspect_references` before native feature-tree modeling (`creo_native_part_create`, `creo_datum_plane_offset`, `creo_extrude_feature`, `creo_revolve_feature`, `creo_hole_feature`, `creo_pattern_feature`, `creo_edge_round`, `creo_edge_chamfer`, `creo_assembly_cutout`, `creo_native_part_save`) and verify the returned `feature_id`, `ACTIVE` status, and volume delta. For CREOSON dimension edits, read back via `creo_inspect_dimensions` and pass `expected_value` to `creo_edit_dimension` / `creo_edit_dimension_batch` before regenerating and calling `creo_document_save`.
6. Verify bounding-box dimensions, body count, and STEP/STL exports deterministically before reporting completion.

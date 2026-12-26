#ifndef CAD_AGENT_HUB_FEATURES_EXT_H
#define CAD_AGENT_HUB_FEATURES_EXT_H

#include <ProSection.h>
#include "json_mini.h"

/*
 * Upgraded 2D Sketch Builder hooks (shared by modeling.c for extrude/revolve/
 * assembly_cutout/helical_sweep and by features_ext.c for sweep/blend/rib/sketch).
 */

/* Returns 1 if `sec` uses an extended 2D sketch type:
 * slot, ellipse, spline, arc_polyline, or multi_loop (outer_loop + inner_loops). */
int ext_is_extended_section(const jval_t *sec);

/* Validates an extended (or standard) 2D section JSON object without modifying Creo state.
 * Returns 1 if valid, 0 otherwise (setting *err_msg). */
int ext_validate_section_json(const jval_t *sec, double len_to_mm, int require_closed, const char **err_msg);

/* Populates a ProSection with entities from an extended (or standard) 2D section JSON object. */
ProError ext_add_section_json(ProSection sec, const jval_t *sec_json, double len_to_mm, int require_closed);

/* Computes a non-coincident 2D coordinate system point outside the section bounding box
 * so ProSectionSolveRigid never creates zero-length dimensions. */
void ext_pick_noncoincident_csys_pt(const jval_t *sec_json, double len_to_mm, double out_pt[2]);

/*
 * Extended Native 3D Modeling & Datum Operations dispatcher (protocol v5).
 * Returns 1 if `op` was recognized and handled, 0 otherwise.
 */
int run_features_ext_op(const char *op, const jval_t *req);

#endif

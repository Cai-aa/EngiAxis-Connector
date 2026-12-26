#ifndef CAD_AGENT_HUB_PLASTICS_SMT_SURF_H
#define CAD_AGENT_HUB_PLASTICS_SMT_SURF_H

#include "json_mini.h"

/* Returns 1 if `op` was recognized and handled by the surfacing / FMX / sheetmetal module, 0 otherwise. */
int run_plastics_smt_surf_op(const char *op, const jval_t *req);

#endif

#ifndef CAD_AGENT_HUB_SURFACING_P1_P2_H
#define CAD_AGENT_HUB_SURFACING_P1_P2_H

#include "json_mini.h"

/* Returns 1 if `op` was recognized and handled by the P1/P2 surfacing module, 0 otherwise. */
int run_surfacing_p1_p2_op(const char *op, const jval_t *req);

#endif

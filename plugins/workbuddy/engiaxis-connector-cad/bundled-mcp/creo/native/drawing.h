#ifndef CAD_AGENT_HUB_DRAWING_H
#define CAD_AGENT_HUB_DRAWING_H

#include "json_mini.h"

/* Returns 1 if `op` was recognized and handled as a drawing operation, 0 otherwise. */
int run_drawing_op(const char *op, const jval_t *req);

#endif

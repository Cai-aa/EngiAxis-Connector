#ifndef CAD_AGENT_HUB_DFM_DRAWING_PRO_H
#define CAD_AGENT_HUB_DFM_DRAWING_PRO_H

#include "json_mini.h"

/* Returns 1 if `op` was recognized and handled as a DFM / Drawing Pro operation, 0 otherwise. */
int run_dfm_drawing_pro_op(const char *op, const jval_t *req);

#endif

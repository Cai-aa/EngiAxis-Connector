#ifndef CAD_AGENT_HUB_GEOMETRY_H
#define CAD_AGENT_HUB_GEOMETRY_H

#include <ProToolkit.h>
#include "json_mini.h"

int geometry_command(const wchar_t *command);
void run_geometry(int argc, wchar_t **argv);
int run_skeleton_json_op(const char *op, const jval_t *req);
int run_geometry_json_op(const char *op, const jval_t *req);
int valid_name(const wchar_t *text, size_t maximum);
void fail(const char *stage, ProError status, int changed);

#endif

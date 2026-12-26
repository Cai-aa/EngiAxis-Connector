#ifndef CAD_AGENT_HUB_MODELING_H
#define CAD_AGENT_HUB_MODELING_H

#include <stddef.h>
#include <wchar.h>

int modeling_json_command(int argc, wchar_t **argv);
int modeling_serve_command(int argc, wchar_t **argv);
void run_modeling_json(void);
void run_modeling_serve(void);

/* Shared JSON output sink and per-request execution hints (protocol >= 6). */
void modeling_emit_json(const char *json, size_t len);
int modeling_get_defer_repaint(void);
int modeling_get_skip_massprops(void);

#endif

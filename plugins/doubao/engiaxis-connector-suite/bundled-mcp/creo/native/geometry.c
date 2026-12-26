#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <ProArray.h>
#include <ProFeature.h>
#include <ProFeatType.h>
#include <ProMdl.h>
#include <ProModelitem.h>
#include <ProQuilt.h>
#include <ProReference.h>
#include <ProShrinkwrap.h>
#include <ProSolidBody.h>
#include <ProSplitbody.h>

#include "geometry.h"
#include "json_mini.h"
#include "modeling.h"

int geometry_command(const wchar_t *command)
{
    return wcscmp(command, L"body_create") == 0 ||
           wcscmp(command, L"body_partition") == 0 ||
           wcscmp(command, L"shrinkwrap") == 0;
}

static int parse_integer(const wchar_t *text, int maximum, int *number)
{
    wchar_t *end = NULL;
    errno = 0;
    long value = wcstol(text, &end, 10);
    if (errno || text == end || *end || value < 0 || value > maximum)
        return 0;
    *number = (int)value;
    return 1;
}

static ProError loaded_model(wchar_t *requested, ProMdlType type, ProMdl *model)
{
    ProMdlName name;
    if (!valid_name(requested, PRO_MDLNAME_SIZE - 1))
        return PRO_TK_BAD_INPUTS;
    wcscpy_s(name, PRO_MDLNAME_SIZE, requested);
    return ProMdlnameInit(name, type, model);
}

static ProError body_counts(ProSolid model, int selected_id, int *total, int *active, int *found)
{
    ProSolidBody *bodies = NULL;
    ProError status = ProSolidBodiesCollect(model, &bodies);
    *total = *active = *found = 0;
    if (status == PRO_TK_NO_ERROR && bodies)
        status = ProArraySizeGet((ProArray)bodies, total);
    for (int i = 0; status == PRO_TK_NO_ERROR && i < *total; ++i) {
        ProSolidBodyState state;
        status = ProSolidBodyStateGet(&bodies[i], &state);
        if (status == PRO_TK_NO_ERROR && state == PRO_BODY_STATE_ACTIVE)
            ++*active;
        if (bodies[i].id == selected_id)
            *found = 1;
    }
    if (bodies)
        ProArrayFree((ProArray *)&bodies);
    return status;
}

static void create_body(ProSolid part)
{
    ProSolidBody body;
    int before, total, active, found;
    ProError status = body_counts(part, -1, &before, &active, &found);
    if (status != PRO_TK_NO_ERROR) {
        fail("preflight", status, 0);
        return;
    }
    status = ProSolidBodyCreate(part, &body);
    if (status != PRO_TK_NO_ERROR) {
        fail("create_body", status, 0);
        return;
    }
    status = body_counts(part, body.id, &total, &active, &found);
    if (status != PRO_TK_NO_ERROR || !found || total != before + 1) {
        fail("readback", status == PRO_TK_NO_ERROR ? PRO_TK_GENERAL_ERROR : status, 1);
        return;
    }
    char buf[256];
    int n = snprintf(buf, sizeof(buf), "{\"ok\":true,\"body_id\":%d,\"body_count\":%d,\"active_bodies\":%d}",
                     body.id, total, active);
    if (n > 0)
        modeling_emit_json(buf, (size_t)n);
}

static ProError int_element(ProElement parent, ProElemId id, int value)
{
    ProElement element = NULL;
    ProError status = ProElementAlloc(id, &element);
    if (status == PRO_TK_NO_ERROR)
        status = ProElementIntegerSet(element, value);
    if (status == PRO_TK_NO_ERROR)
        status = ProElemtreeElementAdd(parent, NULL, element);
    if (status != PRO_TK_NO_ERROR && element)
        ProElementFree(&element);
    return status;
}

static ProError reference_element(ProElement parent, ProElemId id, ProMdl model, ProType type, int item_id)
{
    ProModelitem item;
    ProSelection selection = NULL;
    ProReference reference = NULL;
    ProElement element = NULL;
    ProError status = ProModelitemInit(model, item_id, type, &item);
    if (status == PRO_TK_NO_ERROR)
        status = ProSelectionAlloc(NULL, &item, &selection);
    if (status == PRO_TK_NO_ERROR)
        status = ProSelectionToReference(selection, &reference);
    if (status == PRO_TK_NO_ERROR)
        status = ProElementAlloc(id, &element);
    if (status == PRO_TK_NO_ERROR)
        status = ProElementReferenceSet(element, reference);
    if (status == PRO_TK_NO_ERROR)
        status = ProElemtreeElementAdd(parent, NULL, element);
    if (status != PRO_TK_NO_ERROR && element)
        ProElementFree(&element);
    if (reference)
        ProReferenceFree(reference);
    if (selection)
        ProSelectionFree(&selection);
    return status;
}

static ProError split_tree(ProSolid part, int operation, int body, ProType tool_type, int tool,
                           int region, int extend, ProElement *root)
{
    ProElement split = NULL;
    ProError status = ProElementAlloc(PRO_E_FEATURE_TREE, root);
    if (status == PRO_TK_NO_ERROR)
        status = int_element(*root, PRO_E_FEATURE_TYPE, PRO_FEAT_SPLIT_BODY);
    if (status == PRO_TK_NO_ERROR)
        status = int_element(*root, PRO_E_SPLIT_BY_OPTION, PRO_SPLIT_BY_SPLITTING_OBJ);
    if (status == PRO_TK_NO_ERROR)
        status = int_element(*root, PRO_E_SPLIT_BODY_TYPE, operation);
    if (status == PRO_TK_NO_ERROR)
        status = ProElementAlloc(PRO_E_SPLIT_BODY, &split);
    if (status == PRO_TK_NO_ERROR) {
        status = ProElemtreeElementAdd(*root, NULL, split);
        if (status != PRO_TK_NO_ERROR)
            ProElementFree(&split);
    }
    if (status == PRO_TK_NO_ERROR)
        status = reference_element(split, PRO_E_SPLIT_TARGET_BODY, (ProMdl)part, PRO_BODY, body);
    if (status == PRO_TK_NO_ERROR)
        status = reference_element(split, PRO_E_SPLIT_BODY_REF, (ProMdl)part, tool_type, tool);
    if (status == PRO_TK_NO_ERROR)
        status = int_element(split, PRO_E_SPLIT_BODY_SLICE_OPT, region);
    if (status == PRO_TK_NO_ERROR)
        status = int_element(split, PRO_E_SPLIT_TOOL_EXTEND_OPT, extend);
    return status;
}

static void partition_body(ProSolid part, int operation, int body, ProType tool_type, int tool, int region, int extend)
{
    int before, active_before, found, total, active;
    ProFeature feature;
    ProFeatStatus feature_status;
    ProErrorlist errors = {0};
    ProModelitem owner;
    ProSelection selection = NULL;
    ProElement tree = NULL;
    ProFeatureCreateOptions *options = NULL;
    ProFeatureCreateOptions no_options = PRO_FEAT_CR_NO_OPTS;
    ProError status = body_counts(part, body, &before, &active_before, &found);
    if (status != PRO_TK_NO_ERROR || !found) {
        fail("preflight", status == PRO_TK_NO_ERROR ? PRO_TK_E_NOT_FOUND : status, 0);
        return;
    }
    status = split_tree(part, operation, body, tool_type, tool, region, extend, &tree);
    if (status == PRO_TK_NO_ERROR)
        status = ProMdlToModelitem((ProMdl)part, &owner);
    if (status == PRO_TK_NO_ERROR)
        status = ProSelectionAlloc(NULL, &owner, &selection);
    if (status == PRO_TK_NO_ERROR)
        status = ProArrayAlloc(0, sizeof(no_options), 1, (ProArray *)&options);
    if (status == PRO_TK_NO_ERROR)
        status = ProArrayObjectAdd((ProArray *)&options, PRO_VALUE_UNUSED, 1, &no_options);
    int attempted = status == PRO_TK_NO_ERROR;
    if (attempted)
        status = ProFeatureWithoptionsCreate(selection, tree, options, PRO_REGEN_NO_FLAGS, &feature, &errors);
    if (options)
        ProArrayFree((ProArray *)&options);
    if (tree)
        ProElementFree(&tree);
    if (selection)
        ProSelectionFree(&selection);
    if (status != PRO_TK_NO_ERROR) {
        fail(attempted ? "partition_body" : "preflight", status, 0);
        return;
    }
    status = ProFeatureStatusGet(&feature, &feature_status);
    if (status == PRO_TK_NO_ERROR && feature_status == PRO_FEAT_ACTIVE)
        status = body_counts(part, body, &total, &active, &found);
    else if (status == PRO_TK_NO_ERROR)
        status = PRO_TK_GENERAL_ERROR;
    if (status != PRO_TK_NO_ERROR || (operation == PRO_SPLIT_BODY && active <= active_before)) {
        fail("readback", status == PRO_TK_NO_ERROR ? PRO_TK_GENERAL_ERROR : status, 1);
        return;
    }
    char buf[256];
    int n = snprintf(buf, sizeof(buf),
                     "{\"ok\":true,\"feature_id\":%d,\"body_count\":%d,\"active_bodies\":%d,"
                     "\"previous_active_bodies\":%d}",
                     feature.id, total, active, active_before);
    if (n > 0)
        modeling_emit_json(buf, (size_t)n);
}

static ProError count_surface(ProSurface surface, ProError status, ProAppData data)
{
    (void)surface;
    if (status == PRO_TK_NO_ERROR)
        ++(*(int *)data);
    return PRO_TK_NO_ERROR;
}

static ProError count_quilt(ProQuilt quilt, ProError status, ProAppData data)
{
    (void)quilt;
    if (status == PRO_TK_NO_ERROR)
        ++(*(int *)data);
    return PRO_TK_NO_ERROR;
}

static void shrinkwrap(ProSolid model, wchar_t *name, int quality, int assembly)
{
    ProSolid output = NULL;
    ProMdl existing = NULL;
    ProMdlName output_name;
    ProShrinkwrapOptions options = NULL;
    ProError status = loaded_model(name, PRO_MDL_PART, &existing);
    if (status != PRO_TK_E_NOT_FOUND) {
        fail("preflight", status == PRO_TK_NO_ERROR ? PRO_TK_E_FOUND : status, 0);
        return;
    }
    // Create a separate in-session part so the source remains available for comparison.
    wcscpy_s(output_name, PRO_MDLNAME_SIZE, name);
    status = ProShrinkwrapoptionsAlloc(assembly ? PRO_SWCREATE_MERGED_SOLID : PRO_SWCREATE_SURF_SUBSET, &options);
    if (status == PRO_TK_NO_ERROR)
        status = ProShrinkwrapoptionsQualitySet(options, quality);
    if (status == PRO_TK_NO_ERROR)
        status = ProSolidMdlnameCreate(output_name, PRO_PART, &output);
    if (status == PRO_TK_NO_ERROR)
        status = ProSolidShrinkwrapMdlnameCreate(model, output, NULL, options);
    if (options)
        ProShrinkwrapoptionsFree(options);
    int surfaces = 0, quilts = 0;
    const char *stage = status == PRO_TK_NO_ERROR ? "shrinkwrap_readback" : "shrinkwrap";
    if (status == PRO_TK_NO_ERROR) {
        if (assembly)
            status = ProSolidSurfaceVisit(output, count_surface, NULL, &surfaces);
        else
            status = ProSolidQuiltVisit(output, count_quilt, NULL, &quilts);
    }
    if (status != PRO_TK_NO_ERROR || surfaces + quilts == 0) {
        int remaining = output && ProMdlErase((ProMdl)output) != PRO_TK_NO_ERROR;
        fail(stage, status == PRO_TK_NO_ERROR ? PRO_TK_GENERAL_ERROR : status, remaining);
        return;
    }
    char buf[256];
    int n = snprintf(buf, sizeof(buf), "{\"ok\":true,\"solid_surface_count\":%d,\"quilt_count\":%d}", surfaces, quilts);
    if (n > 0)
        modeling_emit_json(buf, (size_t)n);
}

static int geom_utf8_to_wide_stem(const char *raw, wchar_t *dst, size_t cap, size_t max_len)
{
    if (!raw || !*raw)
        return 0;
    const char *dot = strrchr(raw, '.');
    size_t slen = dot ? (size_t)(dot - raw) : strlen(raw);
    if (slen == 0 || slen >= PRO_MDLNAME_SIZE)
        return 0;
    char buf[PRO_MDLNAME_SIZE];
    memcpy(buf, raw, slen);
    buf[slen] = '\0';
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, buf, -1, dst, (int)cap);
    if (n <= 0)
        return 0;
    return valid_name(dst, max_len);
}

int run_geometry_json_op(const char *op, const jval_t *req)
{
    int is_create = strcmp(op, "body_create") == 0;
    int is_part = strcmp(op, "body_partition") == 0;
    int is_wrap = strcmp(op, "shrinkwrap") == 0;
    if (!is_create && !is_part && !is_wrap)
        return 0;

    const char *mdl_str = NULL;
    wchar_t mdl_stem[PRO_MDLNAME_SIZE] = {0};
    if (!jobj_get_string(req, "model", &mdl_str) ||
        !geom_utf8_to_wide_stem(mdl_str, mdl_stem, PRO_MDLNAME_SIZE, PRO_MDLNAME_SIZE - 1)) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return 1;
    }

    ProMdlType model_type = PRO_MDL_PART;
    if (is_wrap) {
        const char *mtype_str = NULL;
        if (jobj_get_string(req, "model_type", &mtype_str)) {
            if (strcmp(mtype_str, "assembly") == 0)
                model_type = PRO_MDL_ASSEMBLY;
            else if (strcmp(mtype_str, "part") != 0) {
                fail("input", PRO_TK_BAD_INPUTS, 0);
                return 1;
            }
        } else {
            const char *dot = strrchr(mdl_str, '.');
            if (dot && _stricmp(dot, ".asm") == 0)
                model_type = PRO_MDL_ASSEMBLY;
        }
    }

    ProMdl model = NULL;
    ProError status = loaded_model(mdl_stem, model_type, &model);
    if (status != PRO_TK_NO_ERROR) {
        fail("model", status, 0);
        return 1;
    }

    if (is_create) {
        create_body((ProSolid)model);
        return 1;
    }
    if (is_wrap) {
        const char *new_str = NULL;
        wchar_t new_stem[PRO_MDLNAME_SIZE] = {0};
        int quality = 2;
        jobj_get_int(req, "quality", &quality);
        if (!jobj_get_string(req, "new_part", &new_str) ||
            !geom_utf8_to_wide_stem(new_str, new_stem, PRO_MDLNAME_SIZE, 31) ||
            quality < 1 || quality > 10 ||
            (_wcsicmp(mdl_stem, new_stem) == 0 && model_type == PRO_MDL_PART)) {
            fail("input", PRO_TK_BAD_INPUTS, 0);
            return 1;
        }
        shrinkwrap((ProSolid)model, new_stem, quality, model_type == PRO_MDL_ASSEMBLY);
        return 1;
    }

    /* body_partition */
    const char *op_str = NULL;
    const char *cutter_kind = NULL;
    int body = -1, tool = -1, region = 0, extend = 0;
    if (!jobj_get_string(req, "operation", &op_str) ||
        !jobj_get_int(req, "body_id", &body) || body < 0 ||
        !jobj_get_string(req, "cutter_type", &cutter_kind) ||
        !jobj_get_int(req, "cutter_id", &tool) || tool < 0) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return 1;
    }
    int split_op = strcmp(op_str, "split") == 0 ? PRO_SPLIT_BODY : PRO_TRIM_BODY;
    if (split_op == PRO_TRIM_BODY && strcmp(op_str, "trim") != 0) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return 1;
    }
    ProType tool_type = strcmp(cutter_kind, "quilt") == 0 ? PRO_QUILT : PRO_SURFACE;
    if (tool_type == PRO_SURFACE && strcmp(cutter_kind, "surface") != 0) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return 1;
    }
    const char *keep_str = NULL;
    if (jobj_get_string(req, "keep_region", &keep_str) && strcmp(keep_str, "second") == 0)
        region = 1;
    else
        jobj_get_int(req, "region", &region);
    jobj_get_bool(req, "extend_cutter", &extend);
    partition_body((ProSolid)model, split_op, body, tool_type, tool, region ? 1 : 0, extend ? 1 : 0);
    return 1;
}

void run_geometry(int argc, wchar_t **argv)
{
    int create = wcscmp(argv[1], L"body_create") == 0;
    int wrap = wcscmp(argv[1], L"shrinkwrap") == 0;
    ProMdl model = NULL;
    ProMdlType model_type = PRO_MDL_PART;
    if (wrap && argc == 6 && wcscmp(argv[3], L"assembly") == 0)
        model_type = PRO_MDL_ASSEMBLY;
    if ((create && argc != 3) || (wrap && argc != 6) || (!create && !wrap && argc != 9)) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return;
    }
    ProError status = loaded_model(argv[2], model_type, &model);
    if (status != PRO_TK_NO_ERROR) {
        fail("model", status, 0);
        return;
    }
    if (create) {
        create_body((ProSolid)model);
    } else if (wrap) {
        int quality;
        if ((wcscmp(argv[3], L"part") != 0 && wcscmp(argv[3], L"assembly") != 0) ||
            !valid_name(argv[4], 31) || !parse_integer(argv[5], 10, &quality) || quality < 1 ||
            (_wcsicmp(argv[2], argv[4]) == 0 && model_type == PRO_MDL_PART)) {
            fail("input", PRO_TK_BAD_INPUTS, 0);
            return;
        }
        shrinkwrap((ProSolid)model, argv[4], quality, model_type == PRO_MDL_ASSEMBLY);
    } else {
        int body, tool, region, extend;
        int op = wcscmp(argv[3], L"split") == 0 ? PRO_SPLIT_BODY : PRO_TRIM_BODY;
        ProType type = wcscmp(argv[5], L"quilt") == 0 ? PRO_QUILT : PRO_SURFACE;
        if ((op == PRO_TRIM_BODY && wcscmp(argv[3], L"trim") != 0) ||
            (type == PRO_SURFACE && wcscmp(argv[5], L"surface") != 0) ||
            !parse_integer(argv[4], 2147483647, &body) || !parse_integer(argv[6], 2147483647, &tool) ||
            !parse_integer(argv[7], 1, &region) || !parse_integer(argv[8], 1, &extend)) {
            fail("input", PRO_TK_BAD_INPUTS, 0);
            return;
        }
        partition_body((ProSolid)model, op, body, type, tool, region, extend);
    }
}

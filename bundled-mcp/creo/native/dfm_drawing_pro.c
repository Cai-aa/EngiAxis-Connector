#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <ProToolkit.h>
#include <ProAnnotation.h>
#include <ProArray.h>
#include <ProAsmcomp.h>
#include <ProAsmcomppath.h>
#include <ProContour.h>
#include <ProDimension.h>
#include <ProDrawing.h>
#include <ProDrawingView.h>
#include <ProDtlattach.h>
#include <ProDtlitem.h>
#include <ProDtlnote.h>
#include <ProDwgtable.h>
#include <ProEdge.h>
#include <ProFeatType.h>
#include <ProFeature.h>
#include <ProFit.h>
#include <ProGeomitem.h>
#include <ProGeomitemdata.h>
#include <ProMdl.h>
#include <ProMdlUnits.h>
#include <ProModelitem.h>
#include <ProNote.h>
#include <ProObjects.h>
#include <ProSelection.h>
#include <ProSolid.h>
#include <ProSolidBody.h>
#include <ProSurface.h>
#include <ProSurfacedata.h>
#include <ProUtil.h>
#include <ProWindows.h>

#include "dfm_drawing_pro.h"
#include "geometry.h"
#include "json_mini.h"
#include "modeling.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/* ========================================================================= */
/*                           Local String & JSON Helpers                     */
/* ========================================================================= */

static int dp_utf8_to_wide(const char *utf8, wchar_t *dst, size_t dst_cap)
{
    if (!utf8 || !dst || dst_cap == 0)
        return 0;
    if (utf8[0] == '\0') {
        dst[0] = L'\0';
        return 1;
    }
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, dst, (int)dst_cap) > 0;
}

static void dp_wide_to_utf8(const wchar_t *wide, char *dst, size_t dst_cap)
{
    if (!dst || dst_cap == 0)
        return;
    dst[0] = '\0';
    if (!wide || !*wide)
        return;
    WideCharToMultiByte(CP_UTF8, 0, wide, -1, dst, (int)dst_cap, NULL, NULL);
}

static void dp_emit_line(const jbuf_t *b)
{
    if (!b || b->oom || !b->data) {
        const char *err = "{\"ok\":false,\"stage\":\"memory\",\"toolkit_code\":-1,\"created\":false}";
        modeling_emit_json(err, strlen(err));
    } else {
        modeling_emit_json(b->data, b->len);
    }
}

static void dp_emit_error(const char *stage, ProError status, int changed, const char *message)
{
    jbuf_t b;
    jb_init(&b);
    jb_char(&b, '{');
    int first = 1;
    jb_key(&b, "ok", &first); jb_bool(&b, 0);
    jb_key(&b, "stage", &first); jb_str(&b, stage ? stage : "dfm_drawing_pro");
    jb_key(&b, "toolkit_code", &first); jb_int(&b, (long long)status);
    jb_key(&b, "created", &first); jb_bool(&b, changed ? 1 : 0);
    if (message && message[0]) {
        jb_key(&b, "message", &first); jb_str(&b, message);
    }
    jb_char(&b, '}');
    dp_emit_line(&b);
    jb_free(&b);
}

static int dp_strip_ext(const char *filename, wchar_t *stem_out, size_t stem_cap, ProMdlType *type_out)
{
    if (!filename || !stem_out || stem_cap < 2)
        return 0;
    char buf[256] = {0};
    size_t len = strlen(filename);
    if (len == 0 || len >= sizeof(buf))
        return 0;
    memcpy(buf, filename, len + 1);

    char *dot = strrchr(buf, '.');
    if (dot) {
        if (_stricmp(dot, ".drw") == 0) {
            if (type_out) *type_out = PRO_MDL_DRAWING;
            *dot = '\0';
        } else if (_stricmp(dot, ".prt") == 0) {
            if (type_out) *type_out = PRO_MDL_PART;
            *dot = '\0';
        } else if (_stricmp(dot, ".asm") == 0) {
            if (type_out) *type_out = PRO_MDL_ASSEMBLY;
            *dot = '\0';
        }
    }
    return dp_utf8_to_wide(buf, stem_out, stem_cap);
}

static ProError dp_resolve_solid(const jval_t *req, ProSolid *solid_out, ProMdlType *type_out, int part_only, int asm_only)
{
    ProMdl mdl = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    const jval_t *mval = jobj_get(req, "model");
    if (mval && mval->type != J_NULL) {
        const char *mstr = NULL;
        if (!jval_as_string(mval, &mstr) || !mstr[0])
            return PRO_TK_BAD_INPUTS;
        ProMdlName stem = {0};
        if (!dp_strip_ext(mstr, stem, PRO_MDLNAME_SIZE, &mtype))
            return PRO_TK_BAD_INPUTS;
        if (part_only && mtype != PRO_MDL_PART)
            return PRO_TK_INVALID_TYPE;
        if (asm_only && mtype != PRO_MDL_ASSEMBLY)
            return PRO_TK_INVALID_TYPE;
        ProError st = ProMdlnameInit(stem, (ProMdlfileType)mtype, &mdl);
        if (st != PRO_TK_NO_ERROR)
            return st;
    } else {
        ProError st = ProMdlCurrentGet(&mdl);
        if (st != PRO_TK_NO_ERROR || !mdl)
            return st == PRO_TK_NO_ERROR ? PRO_TK_E_NOT_FOUND : st;
        st = ProMdlTypeGet(mdl, &mtype);
        if (st != PRO_TK_NO_ERROR)
            return st;
        if (part_only && mtype != PRO_MDL_PART)
            return PRO_TK_INVALID_TYPE;
        if (asm_only && mtype != PRO_MDL_ASSEMBLY)
            return PRO_TK_INVALID_TYPE;
        if (mtype != PRO_MDL_PART && mtype != PRO_MDL_ASSEMBLY)
            return PRO_TK_INVALID_TYPE;
    }
    *solid_out = (ProSolid)mdl;
    if (type_out) *type_out = mtype;
    return PRO_TK_NO_ERROR;
}

static ProError dp_resolve_drawing(const jval_t *req, ProDrawing *drawing_out)
{
    const char *drawing_name = NULL;
    if (!jobj_get_string(req, "drawing", &drawing_name) || !drawing_name[0]) {
        ProMdl current = NULL;
        ProError st = ProMdlCurrentGet(&current);
        if (st != PRO_TK_NO_ERROR || !current)
            return PRO_TK_E_NOT_FOUND;
        ProMdlType mt = PRO_MDL_UNUSED;
        if (ProMdlTypeGet(current, &mt) != PRO_TK_NO_ERROR || mt != PRO_MDL_DRAWING)
            return PRO_TK_BAD_CONTEXT;
        *drawing_out = (ProDrawing)current;
        return PRO_TK_NO_ERROR;
    }
    ProMdlName stem = {0};
    ProMdlType mt = PRO_MDL_DRAWING;
    if (!dp_strip_ext(drawing_name, stem, PRO_MDLNAME_SIZE, &mt))
        return PRO_TK_BAD_INPUTS;
    ProMdl mdl = NULL;
    ProError st = ProMdlnameInit(stem, PRO_MDL_DRAWING, &mdl);
    if (st == PRO_TK_NO_ERROR && mdl)
        *drawing_out = (ProDrawing)mdl;
    return st;
}

static void dp_activate_drawing_window(ProDrawing drawing)
{
    if (!drawing) return;
    int win_id = -1;
    if (ProMdlWindowGet((ProMdl)drawing, &win_id) == PRO_TK_NO_ERROR && win_id >= 0) {
        ProWindowActivate(win_id);
    } else {
        ProMdlName stem = {0};
        if (ProMdlMdlnameGet((ProMdl)drawing, stem) == PRO_TK_NO_ERROR &&
            ProObjectwindowMdlnameCreate(stem, PRO_DRAWING, &win_id) == PRO_TK_NO_ERROR && win_id >= 0) {
            ProWindowActivate(win_id);
        }
    }
    ProMdlDisplay((ProMdl)drawing);
}

static void dp_repaint_drawing_window(ProDrawing drawing)
{
    if (!drawing) return;
    int win_id = -1;
    if (ProMdlWindowGet((ProMdl)drawing, &win_id) == PRO_TK_NO_ERROR && win_id >= 0) {
        ProWindowRepaint(win_id);
    } else {
        ProWindowRepaint(PRO_VALUE_UNUSED);
    }
}

static double dp_fallback_unit_to_mm(const char *uname)
{
    if (!uname || !*uname) return 1.0;
    if (_stricmp(uname, "mm") == 0 || _stricmp(uname, "millimeter") == 0) return 1.0;
    if (_stricmp(uname, "cm") == 0 || _stricmp(uname, "centimeter") == 0) return 10.0;
    if (_stricmp(uname, "m") == 0 || _stricmp(uname, "meter") == 0) return 1000.0;
    if (_stricmp(uname, "in") == 0 || _stricmp(uname, "inch") == 0) return 25.4;
    if (_stricmp(uname, "ft") == 0 || _stricmp(uname, "foot") == 0) return 304.8;
    if (_stricmp(uname, "micron") == 0 || _stricmp(uname, "um") == 0) return 0.001;
    if (_stricmp(uname, "mil") == 0) return 0.0254;
    return 1.0;
}

static void dp_get_length_unit_to_mm(ProMdl mdl, double *scale_out, char *unit_name, size_t unit_cap)
{
    *scale_out = 1.0;
    if (unit_name && unit_cap > 0)
        snprintf(unit_name, unit_cap, "mm");

    ProUnitsystem usys;
    ProUnititem len_unit;
    if (ProMdlPrincipalunitsystemGet(mdl, &usys) != PRO_TK_NO_ERROR)
        return;
    if (ProUnitsystemUnitGet(&usys, PRO_UNITTYPE_LENGTH, &len_unit) != PRO_TK_NO_ERROR)
        return;

    ProName wuname = {0};
    char uname[128] = {0};
    if (ProUnitNameGet(&len_unit, wuname) == PRO_TK_NO_ERROR) {
        dp_wide_to_utf8(wuname, uname, sizeof(uname));
    } else {
        ProPath expr = {0};
        if (ProUnitExpressionGet(&len_unit, expr) == PRO_TK_NO_ERROR)
            dp_wide_to_utf8(expr, uname, sizeof(uname));
    }
    if (unit_name && unit_cap > 0 && uname[0])
        snprintf(unit_name, unit_cap, "%s", uname);

    ProUnititem mm_unit;
    ProName wmm = L"mm";
    ProUnitConversion conv = {1.0, 0.0};
    if (ProUnitInit(mdl, wmm, &mm_unit) == PRO_TK_NO_ERROR &&
        ProUnitConversionCalculate(&len_unit, &mm_unit, &conv) == PRO_TK_NO_ERROR &&
        isfinite(conv.scale) && conv.scale > 0.0) {
        *scale_out = conv.scale;
    } else {
        *scale_out = dp_fallback_unit_to_mm(uname);
    }
}

static void dp_model_full_name_utf8(ProMdl mdl, ProMdlType mtype, char *out, size_t cap)
{
    ProMdlName wname = {0};
    char stem[PRO_MDLNAME_SIZE * 4] = {0};
    if (ProMdlMdlnameGet(mdl, wname) == PRO_TK_NO_ERROR)
        dp_wide_to_utf8(wname, stem, sizeof(stem));
    const char *ext = (mtype == PRO_MDL_ASSEMBLY) ? ".asm" : ((mtype == PRO_MDL_DRAWING) ? ".drw" : ".prt");
    snprintf(out, cap, "%s%s", stem, ext);
}

static double dp_vec_norm(const double v[3])
{
    return sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
}

static double dp_vec_dot(const double a[3], const double b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static void dp_vec_cross(const double a[3], const double b[3], double out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

/* ========================================================================= */
/*                    Surface Collector (Multi-Body Safe)                    */
/* ========================================================================= */

typedef struct {
    ProSolid solid;
    ProSurface *items;
    int count;
    int cap;
} surf_list_t;

static ProError dp_collect_surf_cb(ProSurface surf, ProError status, ProAppData app_data)
{
    (void)status;
    surf_list_t *list = (surf_list_t *)app_data;
    if (!surf || !list)
        return PRO_TK_NO_ERROR;
    ProBoolean is_dtm = PRO_B_FALSE;
    if (ProSurfaceIsDatumPlane(list->solid, surf, &is_dtm) == PRO_TK_NO_ERROR && is_dtm == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    int sid = -1;
    if (ProSurfaceIdGet(surf, &sid) == PRO_TK_NO_ERROR) {
        for (int i = 0; i < list->count; ++i) {
            int eid = -1;
            if (ProSurfaceIdGet(list->items[i], &eid) == PRO_TK_NO_ERROR && eid == sid)
                return PRO_TK_NO_ERROR;
        }
    }
    if (list->count >= list->cap) {
        int ncap = list->cap ? list->cap * 2 : 64;
        ProSurface *nitems = (ProSurface *)realloc(list->items, (size_t)ncap * sizeof(ProSurface));
        if (!nitems)
            return PRO_TK_OUT_OF_MEMORY;
        list->items = nitems;
        list->cap = ncap;
    }
    list->items[list->count++] = surf;
    return PRO_TK_NO_ERROR;
}

static void dp_collect_solid_surfaces(ProSolid solid, surf_list_t *list)
{
    memset(list, 0, sizeof(*list));
    list->solid = solid;
    ProSolidBody *bodies = NULL;
    if (ProSolidBodiesCollect(solid, &bodies) == PRO_TK_NO_ERROR && bodies) {
        int nb = 0;
        ProArraySizeGet((ProArray)bodies, &nb);
        for (int i = 0; i < nb; ++i) {
            ProSolidBodyState bst = PRO_BODY_STATE_NONE;
            ProBoolean is_constr = PRO_B_FALSE;
            if (ProSolidBodyStateGet(&bodies[i], &bst) == PRO_TK_NO_ERROR && bst == PRO_BODY_STATE_ACTIVE) {
                ProSolidBodyIsConstruction(&bodies[i], &is_constr);
                if (is_constr != PRO_B_TRUE) {
                    ProSolidBodySurfaceVisit(&bodies[i], dp_collect_surf_cb, list);
                }
            }
        }
        ProArrayFree((ProArray *)&bodies);
    }
    if (list->count == 0) {
        ProSolidSurfaceVisit(solid, dp_collect_surf_cb, NULL, list);
    }
}

static void dp_free_surface_list(surf_list_t *list)
{
    free(list->items);
    memset(list, 0, sizeof(*list));
}

/* ========================================================================= */
/*               1. dfm_interference_check (ProFit.h)                        */
/* ========================================================================= */

static void dp_describe_selection_comp(ProSelection sel, char *name_out, size_t name_cap, jbuf_t *path_jb)
{
    name_out[0] = '\0';
    ProAsmcomppath path;
    memset(&path, 0, sizeof(path));
    ProMdl comp_mdl = NULL;
    if (ProSelectionAsmcomppathGet(sel, &path) == PRO_TK_NO_ERROR) {
        if (ProAsmcomppathMdlGet(&path, &comp_mdl) != PRO_TK_NO_ERROR)
            comp_mdl = NULL;
        if (path_jb) {
            jb_char(path_jb, '[');
            for (int i = 0; i < path.table_num; ++i) {
                if (i > 0) jb_char(path_jb, ',');
                jb_int(path_jb, path.comp_id_table[i]);
            }
            jb_char(path_jb, ']');
        }
    } else if (path_jb) {
        jb_raw(path_jb, "[]");
    }
    if (!comp_mdl) {
        ProModelitem mitem;
        memset(&mitem, 0, sizeof(mitem));
        if (ProSelectionModelitemGet(sel, &mitem) == PRO_TK_NO_ERROR)
            comp_mdl = mitem.owner;
    }
    if (comp_mdl) {
        ProMdlType ctype = PRO_MDL_PART;
        ProMdlTypeGet(comp_mdl, &ctype);
        dp_model_full_name_utf8(comp_mdl, ctype, name_out, name_cap);
    }
}

static void op_dfm_interference_check(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_ASSEMBLY;
    ProError st = dp_resolve_solid(req, &solid, &mtype, 0, 1);
    if (st != PRO_TK_NO_ERROR || !solid) {
        dp_emit_error("model", st, 0, "dfm_interference_check requires a loaded assembly (.asm) model.");
        return;
    }

    double len_to_mm = 1.0;
    char unit_name[64] = {0};
    dp_get_length_unit_to_mm((ProMdl)solid, &len_to_mm, unit_name, sizeof(unit_name));
    double s3 = len_to_mm * len_to_mm * len_to_mm;

    int include_subasm = 0;
    jobj_get_bool(req, "include_subassemblies", &include_subasm);
    int fast_calc = 0;
    jobj_get_bool(req, "fast_calculation", &fast_calc);
    double min_vol_mm3 = 1e-4;
    jobj_get_double(req, "min_volume_mm3", &min_vol_mm3);
    if (min_vol_mm3 < 0.0) min_vol_mm3 = 0.0;

    ProFitComputeSetup setup = include_subasm ? PRO_FIT_SUB_ASSEMBLY_DETAILED : PRO_FIT_PART_DETAILED;
    ProInterferenceInfo *interf_info = NULL;
    st = ProFitGlobalinterferenceCompute(
        (ProAssembly)solid,
        setup,
        PRO_B_FALSE,
        PRO_B_FALSE,
        fast_calc ? PRO_B_TRUE : PRO_B_FALSE,
        &interf_info
    );
    if (st != PRO_TK_NO_ERROR && st != PRO_TK_E_NOT_FOUND) {
        dp_emit_error("interference_compute", st, 0, "ProFitGlobalinterferenceCompute failed.");
        return;
    }

    int raw_count = 0;
    if (interf_info)
        ProArraySizeGet((ProArray)interf_info, &raw_count);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    dp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t pairs_jb;
    jb_init(&pairs_jb);
    jb_char(&pairs_jb, '[');
    int first_pair = 1;
    int hard_count = 0;
    int touching_count = 0;
    double total_vol_mm3 = 0.0;

    for (int i = 0; i < raw_count; ++i) {
        double vol_raw = 0.0;
        int has_vol = 0;
        ProInterferenceData idata = interf_info[i].interf_data;
        ProInterferenceData local_data = NULL;
        if (!idata && interf_info[i].part_1 && interf_info[i].part_2) {
            if (ProFitInterferenceCompute(interf_info[i].part_1, interf_info[i].part_2,
                                          PRO_B_FALSE, PRO_B_FALSE, &local_data) == PRO_TK_NO_ERROR && local_data) {
                idata = local_data;
            }
        }
        if (idata) {
            if (ProFitInterferencevolumeCompute(idata, &vol_raw) == PRO_TK_NO_ERROR && isfinite(vol_raw)) {
                has_vol = 1;
            }
        }
        if (local_data)
            ProInterferenceDataFree(local_data);

        double vol_mm3 = has_vol ? fabs(vol_raw) * s3 : 0.0;
        int is_hard = (vol_mm3 > min_vol_mm3);
        if (is_hard) {
            ++hard_count;
            total_vol_mm3 += vol_mm3;
        } else {
            ++touching_count;
        }

        char comp1[PRO_MDLNAME_SIZE * 4] = {0};
        char comp2[PRO_MDLNAME_SIZE * 4] = {0};
        jbuf_t p1_jb, p2_jb;
        jb_init(&p1_jb);
        jb_init(&p2_jb);
        if (interf_info[i].part_1)
            dp_describe_selection_comp(interf_info[i].part_1, comp1, sizeof(comp1), &p1_jb);
        else
            jb_raw(&p1_jb, "[]");
        if (interf_info[i].part_2)
            dp_describe_selection_comp(interf_info[i].part_2, comp2, sizeof(comp2), &p2_jb);
        else
            jb_raw(&p2_jb, "[]");

        ProPoint3d pt1 = {0, 0, 0}, pt2 = {0, 0, 0};
        double loc_mm[3] = {0, 0, 0};
        int has_loc = 0;
        if (interf_info[i].part_1 && ProSelectionPoint3dGet(interf_info[i].part_1, pt1) == PRO_TK_NO_ERROR &&
            interf_info[i].part_2 && ProSelectionPoint3dGet(interf_info[i].part_2, pt2) == PRO_TK_NO_ERROR) {
            loc_mm[0] = 0.5 * (pt1[0] + pt2[0]) * len_to_mm;
            loc_mm[1] = 0.5 * (pt1[1] + pt2[1]) * len_to_mm;
            loc_mm[2] = 0.5 * (pt1[2] + pt2[2]) * len_to_mm;
            has_loc = 1;
        }

        if (!first_pair) jb_char(&pairs_jb, ',');
        first_pair = 0;
        jb_char(&pairs_jb, '{');
        int pf = 1;
        jb_key(&pairs_jb, "component_1", &pf); jb_str(&pairs_jb, comp1);
        jb_key(&pairs_jb, "component_2", &pf); jb_str(&pairs_jb, comp2);
        jb_key(&pairs_jb, "path_1", &pf); jb_raw(&pairs_jb, p1_jb.data ? p1_jb.data : "[]");
        jb_key(&pairs_jb, "path_2", &pf); jb_raw(&pairs_jb, p2_jb.data ? p2_jb.data : "[]");
        jb_key(&pairs_jb, "interference_volume_mm3", &pf); jb_double(&pairs_jb, vol_mm3);
        jb_key(&pairs_jb, "volume_computed", &pf); jb_bool(&pairs_jb, has_vol);
        jb_key(&pairs_jb, "classification", &pf); jb_str(&pairs_jb, is_hard ? "hard_interference" : "tangent_or_zero_volume");
        if (has_loc) {
            jb_key(&pairs_jb, "location_mm", &pf); jb_vec3(&pairs_jb, loc_mm);
        }
        jb_char(&pairs_jb, '}');
        jb_free(&p1_jb);
        jb_free(&p2_jb);
    }
    jb_char(&pairs_jb, ']');

    if (interf_info)
        ProInterferenceInfoProarrayFree(interf_info);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "model", &f); jb_str(&out, model_name);
    jb_key(&out, "length_unit", &f); jb_str(&out, unit_name);
    jb_key(&out, "has_interference", &f); jb_bool(&out, hard_count > 0);
    jb_key(&out, "interference_count", &f); jb_int(&out, hard_count);
    jb_key(&out, "touching_count", &f); jb_int(&out, touching_count);
    jb_key(&out, "raw_pair_count", &f); jb_int(&out, raw_count);
    jb_key(&out, "total_interference_volume_mm3", &f); jb_double(&out, total_vol_mm3);
    jb_key(&out, "interfering_pairs", &f); jb_raw(&out, pairs_jb.data ? pairs_jb.data : "[]");
    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);
    jb_free(&pairs_jb);
}

/* ========================================================================= */
/*         2. dfm_wall_thickness_sample (Ray-Casting + Tessellation)         */
/* ========================================================================= */

typedef struct {
    int surface_id;
    double thickness_mm;
    double location_mm[3];
    double normal[3];
} thickness_spot_t;

static int cmp_spot_thin_asc(const void *a, const void *b)
{
    double ta = ((const thickness_spot_t *)a)->thickness_mm;
    double tb = ((const thickness_spot_t *)b)->thickness_mm;
    return (ta < tb) ? -1 : ((ta > tb) ? 1 : 0);
}

static int cmp_spot_thick_desc(const void *a, const void *b)
{
    double ta = ((const thickness_spot_t *)a)->thickness_mm;
    double tb = ((const thickness_spot_t *)b)->thickness_mm;
    return (ta > tb) ? -1 : ((ta < tb) ? 1 : 0);
}

typedef struct {
    double t;
} ray_hit_t;

static int cmp_ray_hit_asc(const void *a, const void *b)
{
    double ta = ((const ray_hit_t *)a)->t;
    double tb = ((const ray_hit_t *)b)->t;
    return (ta < tb) ? -1 : ((ta > tb) ? 1 : 0);
}

static void dp_sample_surface_points(
    ProSolid solid,
    ProSurface surf,
    int grid_n,
    Pro3dPnt *pts_out,
    ProVector *norms_out,
    int max_pts,
    int *count_out
)
{
    *count_out = 0;
    ProGeomitemdata *gdata = NULL;
    if (ProSurfaceDataGet(surf, &gdata) == PRO_TK_NO_ERROR && gdata) {
        ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
        if (sdata) {
            double u0 = sdata->uv_min[0], u1 = sdata->uv_max[0];
            double v0 = sdata->uv_min[1], v1 = sdata->uv_max[1];
            if (isfinite(u0) && isfinite(u1) && isfinite(v0) && isfinite(v1) &&
                (u1 - u0) > 1e-9 && (v1 - v0) > 1e-9) {
                for (int iu = 0; iu < grid_n && *count_out < max_pts; ++iu) {
                    double fu = (iu + 0.5) / (double)grid_n;
                    for (int iv = 0; iv < grid_n && *count_out < max_pts; ++iv) {
                        double fv = (iv + 0.5) / (double)grid_n;
                        ProUvParam uv = {u0 + fu * (u1 - u0), v0 + fv * (v1 - v0)};
                        ProUvStatus uv_stat = PRO_UV_OUTSIDE;
                        if (ProSurfaceUvpntVerify(solid, surf, uv, &uv_stat) == PRO_TK_NO_ERROR &&
                            uv_stat == PRO_UV_INSIDE) {
                            ProVector xyz = {0}, d1[2], d2[3], nrm = {0};
                            if (ProSurfaceXyzdataEval(surf, uv, xyz, d1, d2, nrm) == PRO_TK_NO_ERROR) {
                                double nlen = dp_vec_norm(nrm);
                                if (nlen > 1e-9) {
                                    pts_out[*count_out][0] = xyz[0];
                                    pts_out[*count_out][1] = xyz[1];
                                    pts_out[*count_out][2] = xyz[2];
                                    norms_out[*count_out][0] = nrm[0] / nlen;
                                    norms_out[*count_out][1] = nrm[1] / nlen;
                                    norms_out[*count_out][2] = nrm[2] / nlen;
                                    (*count_out)++;
                                }
                            }
                        }
                    }
                }
            }
        }
        ProGeomitemdataFree(&gdata);
    }

    /* Fallback to surface tessellation vertices if UV grid found 0 interior points (e.g. narrow fillet/sliver) */
    if (*count_out == 0) {
        ProSurfaceTessellationInput tinput = NULL;
        ProTessellation tess = NULL;
        if (ProSurfacetessellationinputAlloc(&tinput) == PRO_TK_NO_ERROR && tinput) {
            ProSurfacetessellationinputChordheightSet(tinput, PRO_SRFTESS_CHORD_HT_DEFAULT);
            if (ProSurfaceTessellationGet(surf, tinput, &tess) == PRO_TK_NO_ERROR && tess) {
                Pro3dPnt *verts = NULL;
                ProVector *tnorms = NULL;
                int nv = 0, nn = 0;
                if (ProTessellationVerticesGet(tess, &verts) == PRO_TK_NO_ERROR && verts)
                    ProArraySizeGet((ProArray)verts, &nv);
                if (ProTessellationNormalsGet(tess, &tnorms) == PRO_TK_NO_ERROR && tnorms)
                    ProArraySizeGet((ProArray)tnorms, &nn);
                int n = (nv < nn) ? nv : nn;
                int step = (n > max_pts) ? (n / max_pts) : 1;
                if (step < 1) step = 1;
                for (int i = 0; i < n && *count_out < max_pts; i += step) {
                    double nlen = dp_vec_norm(tnorms[i]);
                    if (nlen > 1e-9) {
                        pts_out[*count_out][0] = verts[i][0];
                        pts_out[*count_out][1] = verts[i][1];
                        pts_out[*count_out][2] = verts[i][2];
                        norms_out[*count_out][0] = tnorms[i][0] / nlen;
                        norms_out[*count_out][1] = tnorms[i][1] / nlen;
                        norms_out[*count_out][2] = tnorms[i][2] / nlen;
                        (*count_out)++;
                    }
                }
                if (verts) ProArrayFree((ProArray *)&verts);
                if (tnorms) ProArrayFree((ProArray *)&tnorms);
                ProTessellationFree(tess);
            }
            ProSurfacetessellationinputFree(tinput);
        }
    }
}

static void op_dfm_wall_thickness_sample(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = dp_resolve_solid(req, &solid, &mtype, 1, 0);
    if (st != PRO_TK_NO_ERROR || !solid) {
        dp_emit_error("model", st, 0, "dfm_wall_thickness_sample requires a loaded solid part (.prt) model.");
        return;
    }

    double len_to_mm = 1.0;
    char unit_name[64] = {0};
    dp_get_length_unit_to_mm((ProMdl)solid, &len_to_mm, unit_name, sizeof(unit_name));

    double min_thresh_mm = 1.2;
    double max_thresh_mm = 5.0;
    int grid_n = 4;
    int max_samples = 400;
    jobj_get_double(req, "min_thickness_mm", &min_thresh_mm);
    jobj_get_double(req, "max_thickness_mm", &max_thresh_mm);
    jobj_get_int(req, "samples_per_axis", &grid_n);
    jobj_get_int(req, "max_samples", &max_samples);
    if (grid_n < 1) grid_n = 1;
    if (grid_n > 8) grid_n = 8;
    if (max_samples < 10) max_samples = 10;
    if (max_samples > 2000) max_samples = 2000;

    surf_list_t surfs;
    dp_collect_solid_surfaces(solid, &surfs);
    if (surfs.count == 0) {
        dp_free_surface_list(&surfs);
        dp_emit_error("geometry", PRO_TK_E_NOT_FOUND, 0, "Solid part has no active solid surfaces.");
        return;
    }

    double eps_u = (len_to_mm > 0.0) ? (1e-3 / len_to_mm) : 1e-3;
    int total_points_tested = 0;
    int valid_rays = 0;
    double min_t = 1e30, max_t = 0.0, sum_t = 0.0;
    double min_loc[3] = {0, 0, 0}, max_loc[3] = {0, 0, 0};

    enum { MAX_SPOTS = 256 };
    thickness_spot_t *thin_spots = (thickness_spot_t *)calloc(MAX_SPOTS, sizeof(thickness_spot_t));
    thickness_spot_t *thick_spots = (thickness_spot_t *)calloc(MAX_SPOTS, sizeof(thickness_spot_t));
    int thin_total = 0, thick_total = 0;
    int thin_stored = 0, thick_stored = 0;

    ProSelection *sel_arr = NULL;
    Pro3dPnt face_pts[64];
    ProVector face_norms[64];

    for (int si = 0; si < surfs.count && total_points_tested < max_samples; ++si) {
        ProSurface surf = surfs.items[si];
        int sid = -1;
        ProSurfaceIdGet(surf, &sid);

        int n_face = 0;
        int remain = max_samples - total_points_tested;
        int face_cap = remain < 64 ? remain : 64;
        dp_sample_surface_points(solid, surf, grid_n, face_pts, face_norms, face_cap, &n_face);

        for (int pi = 0; pi < n_face && total_points_tested < max_samples; ++pi) {
            total_points_tested++;
            ProRay ray;
            memcpy(ray.start_point, face_pts[pi], sizeof(Pro3dPnt));
            memcpy(ray.dir_vector, face_norms[pi], sizeof(ProVector));
            int raw_hits = 0;
            if (ProSolidRayIntersectionCompute((ProMdl)solid, 0.0, &ray, &sel_arr, &raw_hits) != PRO_TK_NO_ERROR ||
                raw_hits < 2 || !sel_arr) {
                continue;
            }

            ray_hit_t hits[128];
            int n_raw = 0;
            for (int hi = 0; hi < raw_hits && n_raw < 128; ++hi) {
                ProPoint3d hp;
                if (ProSelectionPoint3dGet(sel_arr[hi], hp) == PRO_TK_NO_ERROR) {
                    double dvec[3] = {
                        hp[0] - face_pts[pi][0],
                        hp[1] - face_pts[pi][1],
                        hp[2] - face_pts[pi][2]
                    };
                    hits[n_raw++].t = dp_vec_dot(dvec, face_norms[pi]);
                }
            }
            if (n_raw < 2)
                continue;
            qsort(hits, (size_t)n_raw, sizeof(ray_hit_t), cmp_ray_hit_asc);

            /* Deduplicate hits caused by hitting near an edge */
            double dedup_t[128];
            int n_dedup = 0;
            for (int hi = 0; hi < n_raw; ++hi) {
                if (n_dedup == 0 || fabs(hits[hi].t - dedup_t[n_dedup - 1]) > eps_u) {
                    dedup_t[n_dedup++] = hits[hi].t;
                }
            }
            if (n_dedup < 2)
                continue;

            int i0 = -1;
            double best_abs = 1e30;
            for (int hi = 0; hi < n_dedup; ++hi) {
                double a = fabs(dedup_t[hi]);
                if (a < best_abs) {
                    best_abs = a;
                    i0 = hi;
                }
            }
            if (i0 < 0 || best_abs > (10.0 * eps_u + 1e-2))
                continue;

            double thick_u = -1.0;
            if ((n_dedup % 2) == 0) {
                int partner = (i0 % 2 == 0) ? (i0 + 1) : (i0 - 1);
                if (partner >= 0 && partner < n_dedup)
                    thick_u = fabs(dedup_t[partner] - dedup_t[i0]);
            } else if (i0 > 0) {
                /* Fallback along inward normal (-normal) when odd grazing hit occurs */
                thick_u = fabs(dedup_t[i0] - dedup_t[i0 - 1]);
            }
            if (thick_u <= eps_u || !isfinite(thick_u))
                continue;

            double thick_mm = thick_u * len_to_mm;
            double loc_mm[3] = {
                face_pts[pi][0] * len_to_mm,
                face_pts[pi][1] * len_to_mm,
                face_pts[pi][2] * len_to_mm
            };

            valid_rays++;
            sum_t += thick_mm;
            if (thick_mm < min_t) {
                min_t = thick_mm;
                memcpy(min_loc, loc_mm, sizeof(min_loc));
            }
            if (thick_mm > max_t) {
                max_t = thick_mm;
                memcpy(max_loc, loc_mm, sizeof(max_loc));
            }
            if (thick_mm < min_thresh_mm) {
                thin_total++;
                if (thin_spots && thin_stored < MAX_SPOTS) {
                    thin_spots[thin_stored].surface_id = sid;
                    thin_spots[thin_stored].thickness_mm = thick_mm;
                    memcpy(thin_spots[thin_stored].location_mm, loc_mm, sizeof(loc_mm));
                    memcpy(thin_spots[thin_stored].normal, face_norms[pi], sizeof(double) * 3);
                    thin_stored++;
                }
            }
            if (thick_mm > max_thresh_mm) {
                thick_total++;
                if (thick_spots && thick_stored < MAX_SPOTS) {
                    thick_spots[thick_stored].surface_id = sid;
                    thick_spots[thick_stored].thickness_mm = thick_mm;
                    memcpy(thick_spots[thick_stored].location_mm, loc_mm, sizeof(loc_mm));
                    memcpy(thick_spots[thick_stored].normal, face_norms[pi], sizeof(double) * 3);
                    thick_stored++;
                }
            }
        }
    }

    if (thin_spots && thin_stored > 1)
        qsort(thin_spots, (size_t)thin_stored, sizeof(thickness_spot_t), cmp_spot_thin_asc);
    if (thick_spots && thick_stored > 1)
        qsort(thick_spots, (size_t)thick_stored, sizeof(thickness_spot_t), cmp_spot_thick_desc);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    dp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "model", &f); jb_str(&out, model_name);
    jb_key(&out, "length_unit", &f); jb_str(&out, unit_name);
    jb_key(&out, "surface_count", &f); jb_int(&out, surfs.count);
    jb_key(&out, "sample_count", &f); jb_int(&out, total_points_tested);
    jb_key(&out, "valid_ray_count", &f); jb_int(&out, valid_rays);
    if (valid_rays > 0) {
        jb_key(&out, "min_thickness_mm", &f); jb_double(&out, min_t);
        jb_key(&out, "max_thickness_mm", &f); jb_double(&out, max_t);
        jb_key(&out, "avg_thickness_mm", &f); jb_double(&out, sum_t / (double)valid_rays);
        jb_key(&out, "uniformity_ratio", &f); jb_double(&out, (min_t > 1e-6) ? (max_t / min_t) : 0.0);
        jb_key(&out, "min_location_mm", &f); jb_vec3(&out, min_loc);
        jb_key(&out, "max_location_mm", &f); jb_vec3(&out, max_loc);
    } else {
        jb_key(&out, "min_thickness_mm", &f); jb_raw(&out, "null");
        jb_key(&out, "max_thickness_mm", &f); jb_raw(&out, "null");
        jb_key(&out, "avg_thickness_mm", &f); jb_raw(&out, "null");
        jb_key(&out, "uniformity_ratio", &f); jb_raw(&out, "null");
    }
    jb_key(&out, "thin_threshold_mm", &f); jb_double(&out, min_thresh_mm);
    jb_key(&out, "thick_threshold_mm", &f); jb_double(&out, max_thresh_mm);
    jb_key(&out, "thin_spots_count", &f); jb_int(&out, thin_total);
    jb_key(&out, "thick_sink_spots_count", &f); jb_int(&out, thick_total);

    jb_key(&out, "thin_spots", &f);
    jb_char(&out, '[');
    int limit_thin = thin_stored > 20 ? 20 : thin_stored;
    for (int i = 0; i < limit_thin; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int tf = 1;
        jb_key(&out, "surface_id", &tf); jb_int(&out, thin_spots[i].surface_id);
        jb_key(&out, "thickness_mm", &tf); jb_double(&out, thin_spots[i].thickness_mm);
        jb_key(&out, "location_mm", &tf); jb_vec3(&out, thin_spots[i].location_mm);
        jb_key(&out, "normal", &tf); jb_vec3(&out, thin_spots[i].normal);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_key(&out, "thick_sink_spots", &f);
    jb_char(&out, '[');
    int limit_thick = thick_stored > 20 ? 20 : thick_stored;
    for (int i = 0; i < limit_thick; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int tf = 1;
        jb_key(&out, "surface_id", &tf); jb_int(&out, thick_spots[i].surface_id);
        jb_key(&out, "thickness_mm", &tf); jb_double(&out, thick_spots[i].thickness_mm);
        jb_key(&out, "location_mm", &tf); jb_vec3(&out, thick_spots[i].location_mm);
        jb_key(&out, "normal", &tf); jb_vec3(&out, thick_spots[i].normal);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);
    free(thin_spots);
    free(thick_spots);
    dp_free_surface_list(&surfs);
}

/* ========================================================================= */
/*          3. dfm_draft_undercut_check (Surface Normal vs Pull Dir)         */
/* ========================================================================= */

typedef struct {
    int surface_id;
    double draft_deg;
    double min_draft_deg;
    double max_draft_deg;
    double area_mm2;
    double location_mm[3];
    double normal[3];
    int occluded_undercut;
} draft_face_item_t;

static void op_dfm_draft_undercut_check(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = dp_resolve_solid(req, &solid, &mtype, 1, 0);
    if (st != PRO_TK_NO_ERROR || !solid) {
        dp_emit_error("model", st, 0, "dfm_draft_undercut_check requires a loaded solid part (.prt) model.");
        return;
    }

    double len_to_mm = 1.0;
    char unit_name[64] = {0};
    dp_get_length_unit_to_mm((ProMdl)solid, &len_to_mm, unit_name, sizeof(unit_name));
    double s2 = len_to_mm * len_to_mm;

    double pull[3] = {0.0, 0.0, 1.0};
    const jval_t *pval = jobj_get(req, "pull_direction");
    if (pval && pval->type == J_ARRAY && pval->u.array.count == 3) {
        double tmp[3];
        if (jval_as_double(pval->u.array.items[0], &tmp[0]) &&
            jval_as_double(pval->u.array.items[1], &tmp[1]) &&
            jval_as_double(pval->u.array.items[2], &tmp[2])) {
            double pnorm = dp_vec_norm(tmp);
            if (pnorm > 1e-9) {
                pull[0] = tmp[0] / pnorm;
                pull[1] = tmp[1] / pnorm;
                pull[2] = tmp[2] / pnorm;
            }
        }
    }

    double min_draft_deg = 1.0;
    jobj_get_double(req, "min_draft_deg", &min_draft_deg);
    if (min_draft_deg < 0.0) min_draft_deg = 0.0;
    int bidirectional = 0;
    jobj_get_bool(req, "bidirectional", &bidirectional);

    surf_list_t surfs;
    dp_collect_solid_surfaces(solid, &surfs);
    if (surfs.count == 0) {
        dp_free_surface_list(&surfs);
        dp_emit_error("geometry", PRO_TK_E_NOT_FOUND, 0, "Solid part has no active solid surfaces.");
        return;
    }

    /* Histogram bins: <-15, [-15,-1), [-1,0), [0,min_draft), [min_draft,5), >=5 */
    int bin_neg_steep = 0, bin_neg_shallow = 0, bin_zero = 0, bin_low_pos = 0, bin_good = 0, bin_cap = 0;
    int zero_total = 0, undercut_total = 0;

    enum { MAX_FLAGS = 64 };
    draft_face_item_t zero_faces[MAX_FLAGS];
    draft_face_item_t undercut_faces[MAX_FLAGS];
    int zero_stored = 0, undercut_stored = 0;

    ProSelection *sel_arr = NULL;
    Pro3dPnt pts[32];
    ProVector norms[32];
    double eps_u = (len_to_mm > 0.0) ? (1e-2 / len_to_mm) : 1e-2;

    for (int si = 0; si < surfs.count; ++si) {
        ProSurface surf = surfs.items[si];
        int sid = -1;
        ProSurfaceIdGet(surf, &sid);
        double area_u = 0.0;
        ProSurfaceAreaEval(surf, &area_u);
        double area_mm2 = (isfinite(area_u) && area_u > 0.0) ? (area_u * s2) : 0.0;

        int n_pts = 0;
        dp_sample_surface_points(solid, surf, 3, pts, norms, 16, &n_pts);
        if (n_pts == 0)
            continue;

        double f_min = 90.0, f_max = -90.0, f_sum = 0.0;
        int has_zero = 0, has_undercut = 0, has_occluded = 0;
        double zero_loc[3] = {0}, zero_nrm[3] = {0};
        double und_loc[3] = {0}, und_nrm[3] = {0};

        for (int pi = 0; pi < n_pts; ++pi) {
            double d = dp_vec_dot(norms[pi], pull);
            if (d > 1.0) d = 1.0;
            if (d < -1.0) d = -1.0;
            double ang = asin(d) * (180.0 / M_PI);
            if (ang < f_min) f_min = ang;
            if (ang > f_max) f_max = ang;
            f_sum += ang;

            if (fabs(ang) >= 85.0) {
                bin_cap++;
                /* Downward facing cap in single-pull mode: ray check along +pull for overhang ceiling */
                if (!bidirectional && ang <= -85.0) {
                    ProRay ray;
                    ray.start_point[0] = pts[pi][0] + eps_u * pull[0];
                    ray.start_point[1] = pts[pi][1] + eps_u * pull[1];
                    ray.start_point[2] = pts[pi][2] + eps_u * pull[2];
                    memcpy(ray.dir_vector, pull, sizeof(ProVector));
                    int raw_hits = 0;
                    if (ProSolidRayIntersectionCompute((ProMdl)solid, 0.0, &ray, &sel_arr, &raw_hits) == PRO_TK_NO_ERROR &&
                        raw_hits > 0 && sel_arr) {
                        for (int hi = 0; hi < raw_hits; ++hi) {
                            ProPoint3d hp;
                            if (ProSelectionPoint3dGet(sel_arr[hi], hp) == PRO_TK_NO_ERROR) {
                                double dv[3] = {hp[0] - pts[pi][0], hp[1] - pts[pi][1], hp[2] - pts[pi][2]};
                                if (dp_vec_dot(dv, pull) > 5.0 * eps_u) {
                                    has_undercut = 1;
                                    has_occluded = 1;
                                    und_loc[0] = pts[pi][0] * len_to_mm;
                                    und_loc[1] = pts[pi][1] * len_to_mm;
                                    und_loc[2] = pts[pi][2] * len_to_mm;
                                    memcpy(und_nrm, norms[pi], sizeof(double) * 3);
                                    break;
                                }
                            }
                        }
                    }
                }
                continue;
            }

            double eff_ang = bidirectional ? fabs(ang) : ang;
            if (eff_ang < -15.0) bin_neg_steep++;
            else if (eff_ang < -0.05) bin_neg_shallow++;
            else if (fabs(ang) < 0.05) bin_zero++;
            else if (eff_ang < min_draft_deg) bin_low_pos++;
            else bin_good++;

            if (fabs(ang) < min_draft_deg) {
                if (!has_zero) {
                    has_zero = 1;
                    zero_loc[0] = pts[pi][0] * len_to_mm;
                    zero_loc[1] = pts[pi][1] * len_to_mm;
                    zero_loc[2] = pts[pi][2] * len_to_mm;
                    memcpy(zero_nrm, norms[pi], sizeof(double) * 3);
                }
            }

            if (!bidirectional && ang < -0.05 && ang > -85.0) {
                if (!has_undercut) {
                    has_undercut = 1;
                    und_loc[0] = pts[pi][0] * len_to_mm;
                    und_loc[1] = pts[pi][1] * len_to_mm;
                    und_loc[2] = pts[pi][2] * len_to_mm;
                    memcpy(und_nrm, norms[pi], sizeof(double) * 3);
                }
            } else if (bidirectional) {
                /* Bidirectional 2-plate parting: if ray escapes along NEITHER +pull NOR -pull, face is trapped undercut */
                int blocked_pos = 0, blocked_neg = 0;
                ProRay ray;
                ray.start_point[0] = pts[pi][0] + eps_u * norms[pi][0];
                ray.start_point[1] = pts[pi][1] + eps_u * norms[pi][1];
                ray.start_point[2] = pts[pi][2] + eps_u * norms[pi][2];
                memcpy(ray.dir_vector, pull, sizeof(ProVector));
                int raw_hits = 0;
                if (ProSolidRayIntersectionCompute((ProMdl)solid, 0.0, &ray, &sel_arr, &raw_hits) == PRO_TK_NO_ERROR &&
                    raw_hits > 0 && sel_arr) {
                    for (int hi = 0; hi < raw_hits; ++hi) {
                        ProPoint3d hp;
                        if (ProSelectionPoint3dGet(sel_arr[hi], hp) == PRO_TK_NO_ERROR) {
                            double dv[3] = {hp[0] - ray.start_point[0], hp[1] - ray.start_point[1], hp[2] - ray.start_point[2]};
                            double t = dp_vec_dot(dv, pull);
                            if (t > 5.0 * eps_u) blocked_pos = 1;
                            if (t < -5.0 * eps_u) blocked_neg = 1;
                        }
                    }
                }
                if (blocked_pos && blocked_neg && !has_undercut) {
                    has_undercut = 1;
                    has_occluded = 1;
                    und_loc[0] = pts[pi][0] * len_to_mm;
                    und_loc[1] = pts[pi][1] * len_to_mm;
                    und_loc[2] = pts[pi][2] * len_to_mm;
                    memcpy(und_nrm, norms[pi], sizeof(double) * 3);
                }
            }
        }

        double avg_ang = f_sum / (double)n_pts;
        if (has_zero) {
            zero_total++;
            if (zero_stored < MAX_FLAGS) {
                zero_faces[zero_stored].surface_id = sid;
                zero_faces[zero_stored].draft_deg = avg_ang;
                zero_faces[zero_stored].min_draft_deg = f_min;
                zero_faces[zero_stored].max_draft_deg = f_max;
                zero_faces[zero_stored].area_mm2 = area_mm2;
                memcpy(zero_faces[zero_stored].location_mm, zero_loc, sizeof(zero_loc));
                memcpy(zero_faces[zero_stored].normal, zero_nrm, sizeof(zero_nrm));
                zero_faces[zero_stored].occluded_undercut = 0;
                zero_stored++;
            }
        }
        if (has_undercut) {
            undercut_total++;
            if (undercut_stored < MAX_FLAGS) {
                undercut_faces[undercut_stored].surface_id = sid;
                undercut_faces[undercut_stored].draft_deg = avg_ang;
                undercut_faces[undercut_stored].min_draft_deg = f_min;
                undercut_faces[undercut_stored].max_draft_deg = f_max;
                undercut_faces[undercut_stored].area_mm2 = area_mm2;
                memcpy(undercut_faces[undercut_stored].location_mm, und_loc, sizeof(und_loc));
                memcpy(undercut_faces[undercut_stored].normal, und_nrm, sizeof(und_nrm));
                undercut_faces[undercut_stored].occluded_undercut = has_occluded;
                undercut_stored++;
            }
        }
    }

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    dp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "model", &f); jb_str(&out, model_name);
    jb_key(&out, "pull_direction", &f); jb_vec3(&out, pull);
    jb_key(&out, "min_draft_deg", &f); jb_double(&out, min_draft_deg);
    jb_key(&out, "bidirectional", &f); jb_bool(&out, bidirectional);
    jb_key(&out, "surface_count", &f); jb_int(&out, surfs.count);
    jb_key(&out, "zero_draft_count", &f); jb_int(&out, zero_total);
    jb_key(&out, "undercut_count", &f); jb_int(&out, undercut_total);

    jb_key(&out, "draft_distribution", &f);
    jb_char(&out, '{');
    int df = 1;
    jb_key(&out, "negative_steep_lt_neg15", &df); jb_int(&out, bin_neg_steep);
    jb_key(&out, "negative_shallow_neg15_to_0", &df); jb_int(&out, bin_neg_shallow);
    jb_key(&out, "zero_vertical_lt_0_05", &df); jb_int(&out, bin_zero);
    jb_key(&out, "insufficient_positive", &df); jb_int(&out, bin_low_pos);
    jb_key(&out, "sufficient_draft", &df); jb_int(&out, bin_good);
    jb_key(&out, "cap_faces_gt_85", &df); jb_int(&out, bin_cap);
    jb_char(&out, '}');

    jb_key(&out, "zero_draft_faces", &f);
    jb_char(&out, '[');
    for (int i = 0; i < zero_stored; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int zf = 1;
        jb_key(&out, "surface_id", &zf); jb_int(&out, zero_faces[i].surface_id);
        jb_key(&out, "draft_deg", &zf); jb_double(&out, zero_faces[i].draft_deg);
        jb_key(&out, "min_draft_deg", &zf); jb_double(&out, zero_faces[i].min_draft_deg);
        jb_key(&out, "area_mm2", &zf); jb_double(&out, zero_faces[i].area_mm2);
        jb_key(&out, "location_mm", &zf); jb_vec3(&out, zero_faces[i].location_mm);
        jb_key(&out, "normal", &zf); jb_vec3(&out, zero_faces[i].normal);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_key(&out, "undercut_faces", &f);
    jb_char(&out, '[');
    for (int i = 0; i < undercut_stored; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int uf = 1;
        jb_key(&out, "surface_id", &uf); jb_int(&out, undercut_faces[i].surface_id);
        jb_key(&out, "draft_deg", &uf); jb_double(&out, undercut_faces[i].draft_deg);
        jb_key(&out, "min_draft_deg", &uf); jb_double(&out, undercut_faces[i].min_draft_deg);
        jb_key(&out, "area_mm2", &uf); jb_double(&out, undercut_faces[i].area_mm2);
        jb_key(&out, "occluded_overhang", &uf); jb_bool(&out, undercut_faces[i].occluded_undercut);
        jb_key(&out, "location_mm", &uf); jb_vec3(&out, undercut_faces[i].location_mm);
        jb_key(&out, "normal", &uf); jb_vec3(&out, undercut_faces[i].normal);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);
    dp_free_surface_list(&surfs);
}

/* ========================================================================= */
/*         4. dfm_corner_and_feature_check (Internal Corners & Health)       */
/* ========================================================================= */

typedef struct {
    int edge_id;
    double angle_deg;
    double length_mm;
    double location_mm[3];
} sharp_corner_t;

typedef struct {
    int surface_id;
    double radius_mm;
    double location_mm[3];
    const char *kind;
} small_radius_t;

typedef struct {
    ProSolid solid;
    double len_to_mm;
    int seen_edges[4096];
    int seen_count;
    sharp_corner_t corners[64];
    int corner_stored;
    int corner_total;
} edge_corner_ctx_t;

static ProError dp_edge_corner_cb(ProEdge edge, ProError status, ProAppData app_data)
{
    (void)status;
    edge_corner_ctx_t *ctx = (edge_corner_ctx_t *)app_data;
    if (!edge || !ctx)
        return PRO_TK_NO_ERROR;

    int eid = -1;
    if (ProEdgeIdGet(edge, &eid) != PRO_TK_NO_ERROR || eid < 0)
        return PRO_TK_NO_ERROR;

    for (int i = 0; i < ctx->seen_count; ++i) {
        if (ctx->seen_edges[i] == eid)
            return PRO_TK_NO_ERROR;
    }
    if (ctx->seen_count < 4096)
        ctx->seen_edges[ctx->seen_count++] = eid;

    ProEdge e1 = NULL, e2 = NULL;
    ProSurface f1 = NULL, f2 = NULL;
    if (ProEdgeNeighborsGet(edge, &e1, &e2, &f1, &f2) != PRO_TK_NO_ERROR || !f1 || !f2 || f1 == f2)
        return PRO_TK_NO_ERROR;

    ProVector xyz = {0}, d1 = {0}, d2 = {0}, edir = {0};
    if (ProEdgeXyzdataEval(edge, 0.5, xyz, d1, d2, edir) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;

    ProUvParam uv1 = {0}, uv2 = {0};
    if (ProSurfaceParamEval(ctx->solid, f1, xyz, uv1) != PRO_TK_NO_ERROR ||
        ProSurfaceParamEval(ctx->solid, f2, xyz, uv2) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;

    ProVector p1 = {0}, s1_d1[2], s1_d2[3], n1 = {0};
    ProVector p2 = {0}, s2_d1[2], s2_d2[3], n2 = {0};
    if (ProSurfaceXyzdataEval(f1, uv1, p1, s1_d1, s1_d2, n1) != PRO_TK_NO_ERROR ||
        ProSurfaceXyzdataEval(f2, uv2, p2, s2_d1, s2_d2, n2) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;

    double len1 = dp_vec_norm(n1), len2 = dp_vec_norm(n2), ldir = dp_vec_norm(edir);
    if (len1 < 1e-9 || len2 < 1e-9 || ldir < 1e-9)
        return PRO_TK_NO_ERROR;
    for (int k = 0; k < 3; ++k) {
        n1[k] /= len1;
        n2[k] /= len2;
        edir[k] /= ldir;
    }

    /* If normals already match within 5 degrees, edge is smooth/filleted */
    double ndot = dp_vec_dot(n1, n2);
    if (ndot > 0.996)
        return PRO_TK_NO_ERROR;

    /* Find tangent direction in face f1 pointing into interior of f1 */
    double tangent[3];
    dp_vec_cross(n1, edir, tangent);
    double tnorm = dp_vec_norm(tangent);
    if (tnorm < 1e-9)
        return PRO_TK_NO_ERROR;
    tangent[0] /= tnorm;
    tangent[1] /= tnorm;
    tangent[2] /= tnorm;

    double eps = 0.05 / (ctx->len_to_mm > 0.0 ? ctx->len_to_mm : 1.0);
    ProVector test_plus = {xyz[0] + eps * tangent[0], xyz[1] + eps * tangent[1], xyz[2] + eps * tangent[2]};
    ProUvParam uv_test = {0};
    ProUvStatus uv_stat = PRO_UV_OUTSIDE;
    double into_f1[3] = {tangent[0], tangent[1], tangent[2]};
    if (ProSurfaceParamEval(ctx->solid, f1, test_plus, uv_test) == PRO_TK_NO_ERROR &&
        ProSurfaceUvpntVerify(ctx->solid, f1, uv_test, &uv_stat) == PRO_TK_NO_ERROR &&
        uv_stat != PRO_UV_INSIDE) {
        into_f1[0] = -tangent[0];
        into_f1[1] = -tangent[1];
        into_f1[2] = -tangent[2];
    }

    /* Concave internal corner: stepping into f1 moves toward outward normal n2 */
    if (dp_vec_dot(into_f1, n2) > 0.08) {
        double edge_len_u = 0.0;
        ProEdgeLengthEval(edge, &edge_len_u);
        double clen_mm = isfinite(edge_len_u) ? (edge_len_u * ctx->len_to_mm) : 0.0;
        double clamped = ndot < -1.0 ? -1.0 : (ndot > 1.0 ? 1.0 : ndot);
        double corner_ang = 180.0 - acos(clamped) * (180.0 / M_PI);
        ctx->corner_total++;
        if (ctx->corner_stored < 64) {
            ctx->corners[ctx->corner_stored].edge_id = eid;
            ctx->corners[ctx->corner_stored].angle_deg = corner_ang;
            ctx->corners[ctx->corner_stored].length_mm = clen_mm;
            ctx->corners[ctx->corner_stored].location_mm[0] = xyz[0] * ctx->len_to_mm;
            ctx->corners[ctx->corner_stored].location_mm[1] = xyz[1] * ctx->len_to_mm;
            ctx->corners[ctx->corner_stored].location_mm[2] = xyz[2] * ctx->len_to_mm;
            ctx->corner_stored++;
        }
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProSurface surf;
    edge_corner_ctx_t *ectx;
} contour_ctx_t;

static ProError dp_contour_visit_cb(ProContour contour, ProError status, ProAppData app_data)
{
    (void)status;
    contour_ctx_t *cctx = (contour_ctx_t *)app_data;
    if (!cctx || !contour)
        return PRO_TK_NO_ERROR;
    ProContourEdgeVisit(cctx->surf, contour, dp_edge_corner_cb, NULL, cctx->ectx);
    return PRO_TK_NO_ERROR;
}

static void op_dfm_corner_and_feature_check(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = dp_resolve_solid(req, &solid, &mtype, 1, 0);
    if (st != PRO_TK_NO_ERROR || !solid) {
        dp_emit_error("model", st, 0, "dfm_corner_and_feature_check requires a loaded solid part (.prt) model.");
        return;
    }

    double len_to_mm = 1.0;
    char unit_name[64] = {0};
    dp_get_length_unit_to_mm((ProMdl)solid, &len_to_mm, unit_name, sizeof(unit_name));

    double min_radius_mm = 0.5;
    jobj_get_double(req, "min_radius_mm", &min_radius_mm);
    if (min_radius_mm <= 0.0) min_radius_mm = 0.5;

    surf_list_t surfs;
    dp_collect_solid_surfaces(solid, &surfs);

    edge_corner_ctx_t *ectx = (edge_corner_ctx_t *)calloc(1, sizeof(edge_corner_ctx_t));
    if (!ectx) {
        dp_free_surface_list(&surfs);
        dp_emit_error("memory", PRO_TK_OUT_OF_MEMORY, 0, "Out of memory.");
        return;
    }
    ectx->solid = solid;
    ectx->len_to_mm = len_to_mm;

    small_radius_t small_radii[64];
    int small_stored = 0, small_total = 0;

    for (int si = 0; si < surfs.count; ++si) {
        ProSurface surf = surfs.items[si];
        contour_ctx_t cctx;
        cctx.surf = surf;
        cctx.ectx = ectx;
        ProSurfaceContourVisit(surf, dp_contour_visit_cb, NULL, &cctx);

        int sid = -1;
        ProSurfaceIdGet(surf, &sid);
        ProGeomitemdata *gdata = NULL;
        if (ProSurfaceDataGet(surf, &gdata) == PRO_TK_NO_ERROR && gdata) {
            ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
            if (sdata && (sdata->type == PRO_SRF_CYL || sdata->type == PRO_SRF_TORUS)) {
                double r_u = 0.0;
                const char *kind = "cylinder";
                if (sdata->type == PRO_SRF_CYL) {
                    r_u = fabs(sdata->srf_shape.cylinder.radius);
                } else {
                    r_u = fabs(sdata->srf_shape.torus.radius2);
                    kind = "torus_fillet";
                }
                double r_mm = r_u * len_to_mm;
                if (r_mm > 1e-4 && r_mm < min_radius_mm) {
                    ProUvParam uv = {
                        0.5 * (sdata->uv_min[0] + sdata->uv_max[0]),
                        0.5 * (sdata->uv_min[1] + sdata->uv_max[1])
                    };
                    ProVector xyz = {0}, d1[2], d2[3], nrm = {0};
                    if (ProSurfaceXyzdataEval(surf, uv, xyz, d1, d2, nrm) == PRO_TK_NO_ERROR) {
                        double nlen = dp_vec_norm(nrm);
                        int is_concave = 1;
                        if (nlen > 1e-9) {
                            double nu[3] = {nrm[0] / nlen, nrm[1] / nlen, nrm[2] / nlen};
                            if (sdata->type == PRO_SRF_CYL) {
                                const double *orig = sdata->srf_shape.cylinder.origin;
                                const double *ax = sdata->srf_shape.cylinder.e3;
                                double dv[3] = {xyz[0] - orig[0], xyz[1] - orig[1], xyz[2] - orig[2]};
                                double proj = dp_vec_dot(dv, ax);
                                double rad[3] = {dv[0] - proj * ax[0], dv[1] - proj * ax[1], dv[2] - proj * ax[2]};
                                /* Outward normal pointing toward axis indicates concave (internal) cylinder/fillet */
                                is_concave = (dp_vec_dot(nu, rad) < 0.0);
                            } else if (sdata->type == PRO_SRF_TORUS) {
                                const double *orig = sdata->srf_shape.torus.origin;
                                const double *e1 = sdata->srf_shape.torus.e1;
                                const double *e2 = sdata->srf_shape.torus.e2;
                                double r1 = sdata->srf_shape.torus.radius1;
                                double dv[3] = {xyz[0] - orig[0], xyz[1] - orig[1], xyz[2] - orig[2]};
                                double u1 = dp_vec_dot(dv, e1), u2 = dp_vec_dot(dv, e2);
                                double plen = sqrt(u1 * u1 + u2 * u2);
                                if (plen > 1e-9) {
                                    double ring_pt[3] = {
                                        orig[0] + r1 * (u1 / plen) * e1[0] + r1 * (u2 / plen) * e2[0],
                                        orig[1] + r1 * (u1 / plen) * e1[1] + r1 * (u2 / plen) * e2[1],
                                        orig[2] + r1 * (u1 / plen) * e1[2] + r1 * (u2 / plen) * e2[2]
                                    };
                                    double rad_m[3] = {xyz[0] - ring_pt[0], xyz[1] - ring_pt[1], xyz[2] - ring_pt[2]};
                                    is_concave = (dp_vec_dot(nu, rad_m) < 0.0);
                                }
                            }
                        }
                        if (is_concave) {
                            small_total++;
                            if (small_stored < 64) {
                                small_radii[small_stored].surface_id = sid;
                                small_radii[small_stored].radius_mm = r_mm;
                                small_radii[small_stored].location_mm[0] = xyz[0] * len_to_mm;
                                small_radii[small_stored].location_mm[1] = xyz[1] * len_to_mm;
                                small_radii[small_stored].location_mm[2] = xyz[2] * len_to_mm;
                                small_radii[small_stored].kind = kind;
                                small_stored++;
                            }
                        }
                    }
                }
            }
            ProGeomitemdataFree(&gdata);
        }
    }

    /* Check failed and suppressed features */
    int *failed_ids = NULL, *co_failed_ids = NULL, *co_x_failed_ids = NULL;
    int n_failed = 0;
    if (ProSolidFailedfeaturesList(solid, &failed_ids, &co_failed_ids, &co_x_failed_ids) == PRO_TK_NO_ERROR && failed_ids) {
        ProArraySizeGet((ProArray)failed_ids, &n_failed);
    }

    int *feat_ids = NULL;
    ProFeatStatus *feat_stats = NULL;
    int n_feats = 0;
    int suppressed_ids[128];
    int n_suppressed = 0;
    if (ProArrayAlloc(0, sizeof(int), 1, (ProArray *)&feat_ids) == PRO_TK_NO_ERROR &&
        ProArrayAlloc(0, sizeof(ProFeatStatus), 1, (ProArray *)&feat_stats) == PRO_TK_NO_ERROR) {
        if (ProSolidFeatstatusGet(solid, &feat_ids, &feat_stats, &n_feats) == PRO_TK_NO_ERROR) {
            for (int i = 0; i < n_feats; ++i) {
                if (feat_stats[i] == PRO_FEAT_SUPPRESSED && n_suppressed < 128) {
                    suppressed_ids[n_suppressed++] = feat_ids[i];
                }
            }
        }
    }

    /* Bounding box & volume */
    Pro3dPnt outline[2];
    memset(outline, 0, sizeof(outline));
    double bbox_mm[3] = {0, 0, 0};
    if (ProSolidOutlineGet(solid, outline) == PRO_TK_NO_ERROR) {
        bbox_mm[0] = fabs(outline[1][0] - outline[0][0]) * len_to_mm;
        bbox_mm[1] = fabs(outline[1][1] - outline[0][1]) * len_to_mm;
        bbox_mm[2] = fabs(outline[1][2] - outline[0][2]) * len_to_mm;
    }

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    dp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "model", &f); jb_str(&out, model_name);
    jb_key(&out, "length_unit", &f); jb_str(&out, unit_name);
    jb_key(&out, "min_radius_threshold_mm", &f); jb_double(&out, min_radius_mm);
    jb_key(&out, "bbox_mm", &f); jb_vec3(&out, bbox_mm);
    jb_key(&out, "sharp_internal_corner_count", &f); jb_int(&out, ectx->corner_total);
    jb_key(&out, "small_radius_count", &f); jb_int(&out, small_total);
    jb_key(&out, "failed_feature_count", &f); jb_int(&out, n_failed);
    jb_key(&out, "suppressed_feature_count", &f); jb_int(&out, n_suppressed);

    jb_key(&out, "sharp_internal_corners", &f);
    jb_char(&out, '[');
    for (int i = 0; i < ectx->corner_stored; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int cf = 1;
        jb_key(&out, "edge_id", &cf); jb_int(&out, ectx->corners[i].edge_id);
        jb_key(&out, "angle_deg", &cf); jb_double(&out, ectx->corners[i].angle_deg);
        jb_key(&out, "length_mm", &cf); jb_double(&out, ectx->corners[i].length_mm);
        jb_key(&out, "location_mm", &cf); jb_vec3(&out, ectx->corners[i].location_mm);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_key(&out, "small_radii", &f);
    jb_char(&out, '[');
    for (int i = 0; i < small_stored; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int rf = 1;
        jb_key(&out, "surface_id", &rf); jb_int(&out, small_radii[i].surface_id);
        jb_key(&out, "radius_mm", &rf); jb_double(&out, small_radii[i].radius_mm);
        jb_key(&out, "kind", &rf); jb_str(&out, small_radii[i].kind);
        jb_key(&out, "location_mm", &rf); jb_vec3(&out, small_radii[i].location_mm);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_key(&out, "failed_feature_ids", &f);
    jb_char(&out, '[');
    for (int i = 0; i < n_failed && failed_ids; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_int(&out, failed_ids[i]);
    }
    jb_char(&out, ']');

    jb_key(&out, "suppressed_feature_ids", &f);
    jb_char(&out, '[');
    for (int i = 0; i < n_suppressed; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_int(&out, suppressed_ids[i]);
    }
    jb_char(&out, ']');

    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);

    if (failed_ids) ProArrayFree((ProArray *)&failed_ids);
    if (co_failed_ids) ProArrayFree((ProArray *)&co_failed_ids);
    if (co_x_failed_ids) ProArrayFree((ProArray *)&co_x_failed_ids);
    if (feat_ids) ProArrayFree((ProArray *)&feat_ids);
    if (feat_stats) ProArrayFree((ProArray *)&feat_stats);
    free(ectx);
    dp_free_surface_list(&surfs);
}

/* ========================================================================= */
/*               5. drawing_clean_view_scale_notes                           */
/* ========================================================================= */

static int dp_is_section_or_detail_label(const wchar_t *line)
{
    if (!line || !*line) return 0;
    if (wcsstr(line, L"截面") != NULL || wcsstr(line, L"剖") != NULL ||
        wcsstr(line, L"局部") != NULL || wcsstr(line, L"向") != NULL)
        return 1;
    /* Case-insensitive ASCII check */
    wchar_t upper[256] = {0};
    size_t n = wcslen(line);
    if (n >= 255) n = 255;
    for (size_t i = 0; i < n; ++i) upper[i] = towupper(line[i]);
    return wcsstr(upper, L"SECTION") != NULL || wcsstr(upper, L"DETAIL") != NULL || wcsstr(upper, L"VIEW") != NULL;
}

static int dp_is_view_scale_line(const wchar_t *line)
{
    if (!line || !*line) return 0;
    if (dp_is_section_or_detail_label(line))
        return 0;
    int has_digit = 0;
    size_t n = wcslen(line);
    for (size_t i = 0; i < n; ++i) {
        if (iswdigit(line[i])) {
            has_digit = 1;
            break;
        }
    }
    if (!has_digit || n >= 40)
        return 0;
    if (wcsstr(line, L"比例") != NULL)
        return 1;
    wchar_t upper[256] = {0};
    if (n >= 255) n = 255;
    for (size_t i = 0; i < n; ++i) upper[i] = towupper(line[i]);
    return wcsstr(upper, L"SCALE") != NULL;
}

static void op_drawing_clean_view_scale_notes(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = dp_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        dp_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    dp_activate_drawing_window(drawing);

    int target_sheet = 0;
    jobj_get_int(req, "sheet", &target_sheet);
    int keep_section_labels = 1;
    jobj_get_bool(req, "keep_section_labels", &keep_section_labels);
    const char *mode = "hide";
    jobj_get_string(req, "mode", &mode);
    int do_delete = (_stricmp(mode, "delete") == 0);

    int num_sheets = 1;
    ProDrawingSheetsCount(drawing, &num_sheets);
    if (num_sheets < 1) num_sheets = 1;

    int notes_scanned = 0, notes_hidden = 0, notes_modified = 0, kept_section = 0;

    jbuf_t items_jb;
    jb_init(&items_jb);
    jb_char(&items_jb, '[');
    int first_item = 1;

    int s_start = (target_sheet > 0) ? target_sheet : 1;
    int s_end = (target_sheet > 0 && target_sheet <= num_sheets) ? target_sheet : num_sheets;

    for (int s = s_start; s <= s_end; ++s) {
        ProDtlnote *notes = NULL;
        if (ProDrawingDtlnotesCollect(drawing, NULL, s, &notes) != PRO_TK_NO_ERROR || !notes)
            continue;
        int n_notes = 0;
        ProArraySizeGet((ProArray)notes, &n_notes);
        for (int ni = 0; ni < n_notes; ++ni) {
            ProDwgtable tbl_dummy;
            int tbl_r = 0, tbl_c = 0;
            if (ProDtlnoteTableCellGet(&notes[ni], &tbl_dummy, &tbl_r, &tbl_c) == PRO_TK_NO_ERROR)
                continue; /* Never touch table cells */
            notes_scanned++;
            ProDtlnotedata ndata = NULL;
            if (ProDtlnoteDataGet(&notes[ni], NULL, PRODISPMODE_NUMERIC, &ndata) != PRO_TK_NO_ERROR || !ndata)
                continue;

            ProDtlnoteline *lines = NULL;
            if (ProDtlnotedataLinesCollect(ndata, &lines) != PRO_TK_NO_ERROR || !lines) {
                ProDtlnotedataFree(ndata);
                continue;
            }
            int nl = 0;
            ProArraySizeGet((ProArray)lines, &nl);

            int has_scale_line = 0;
            int has_other_line = 0;
            int has_section_line = 0;
            wchar_t line_bufs[32][PRO_LINE_SIZE];
            int line_is_scale[32] = {0};
            int kept_lines = 0;

            for (int li = 0; li < nl && li < 32; ++li) {
                line_bufs[li][0] = L'\0';
                ProDtlnotetext *texts = NULL;
                if (ProDtlnotelineTextsCollect(lines[li], &texts) == PRO_TK_NO_ERROR && texts) {
                    int nt = 0;
                    ProArraySizeGet((ProArray)texts, &nt);
                    for (int ti = 0; ti < nt; ++ti) {
                        ProLine seg = {0};
                        if (ProDtlnotetextStringGet(texts[ti], seg) == PRO_TK_NO_ERROR && seg[0]) {
                            wcsncat_s(line_bufs[li], PRO_LINE_SIZE, seg, _TRUNCATE);
                        }
                    }
                    ProArrayFree((ProArray *)&texts);
                }
                if (dp_is_section_or_detail_label(line_bufs[li])) {
                    has_section_line = 1;
                    has_other_line = 1;
                } else if (dp_is_view_scale_line(line_bufs[li])) {
                    has_scale_line = 1;
                    line_is_scale[li] = 1;
                } else if (line_bufs[li][0]) {
                    has_other_line = 1;
                }
            }

            if (has_scale_line) {
                if (!has_other_line) {
                    /* Pure scale note -> hide or delete */
                    ProError op_st = do_delete ? ProDtlnoteDelete(&notes[ni], NULL) : ProDtlnoteRemove(&notes[ni]);
                    if (op_st != PRO_TK_NO_ERROR && !do_delete) {
                        ProAnnotation annot = {PRO_NOTE, notes[ni].id, notes[ni].owner};
                        op_st = ProDrawingAnnotationErase(drawing, &annot);
                    }
                    if (op_st == PRO_TK_NO_ERROR) {
                        notes_hidden++;
                        if (!first_item) jb_char(&items_jb, ',');
                        first_item = 0;
                        jb_char(&items_jb, '{');
                        int rf = 1;
                        jb_key(&items_jb, "note_id", &rf); jb_int(&items_jb, notes[ni].id);
                        jb_key(&items_jb, "sheet", &rf); jb_int(&items_jb, s);
                        jb_key(&items_jb, "action", &rf); jb_str(&items_jb, do_delete ? "deleted" : "hidden");
                        jb_key(&items_jb, "text", &rf); jb_wstr(&items_jb, line_bufs[0]);
                        jb_char(&items_jb, '}');
                    }
                } else if (has_section_line && keep_section_labels) {
                    /* Mixed section label + scale line -> strip only scale line, preserve section label */
                    kept_section++;
                    ProDtlnotedata new_ndata = NULL;
                    if (ProDtlnotedataAlloc((ProMdl)drawing, &new_ndata) == PRO_TK_NO_ERROR && new_ndata) {
                        ProDtlattach attach = NULL;
                        if (ProDtlnotedataAttachmentGet(ndata, &attach) == PRO_TK_NO_ERROR && attach) {
                            ProDtlnotedataAttachmentSet(new_ndata, attach);
                            ProDtlattachFree(attach);
                        }
                        ProTextStyle tstyle = NULL;
                        int has_style = (ProDtlnotedataTextStyleGet(ndata, &tstyle) == PRO_TK_NO_ERROR && tstyle);
                        const wchar_t *first_kept = NULL;
                        for (int li = 0; li < nl && li < 32; ++li) {
                            if (line_is_scale[li] || !line_bufs[li][0])
                                continue;
                            if (!first_kept)
                                first_kept = line_bufs[li];
                            ProDtlnotetext ntxt = NULL;
                            ProDtlnoteline nline = NULL;
                            ProDtlnotetextAlloc(&ntxt);
                            ProDtlnotetextStringSet(ntxt, line_bufs[li]);
                            if (has_style) ProDtlnotetextStyleSet(ntxt, tstyle);
                            ProDtlnotelineAlloc(&nline);
                            ProDtlnotelineTextAdd(nline, ntxt);
                            ProDtlnotedataLineAdd(new_ndata, nline);
                            kept_lines++;
                        }
                        if (has_style) ProTextStyleFree(&tstyle);
                        ProDtlnotedataDisplayedSet(new_ndata, PRO_B_TRUE);
                        if (kept_lines > 0 && ProDtlnoteModify(&notes[ni], NULL, new_ndata) == PRO_TK_NO_ERROR) {
                            ProDtlnoteShow(&notes[ni]);
                            notes_modified++;
                            if (!first_item) jb_char(&items_jb, ',');
                            first_item = 0;
                            jb_char(&items_jb, '{');
                            int rf = 1;
                            jb_key(&items_jb, "note_id", &rf); jb_int(&items_jb, notes[ni].id);
                            jb_key(&items_jb, "sheet", &rf); jb_int(&items_jb, s);
                            jb_key(&items_jb, "action", &rf); jb_str(&items_jb, "stripped_scale_line_kept_section");
                            jb_key(&items_jb, "kept_text", &rf); jb_wstr(&items_jb, first_kept ? first_kept : line_bufs[0]);
                            jb_char(&items_jb, '}');
                        }
                        ProDtlnotedataFree(new_ndata);
                    }
                }
            } else if (has_section_line) {
                kept_section++;
            }

            ProArrayFree((ProArray *)&lines);
            ProDtlnotedataFree(ndata);
        }
        ProArrayFree((ProArray *)&notes);
    }
    jb_char(&items_jb, ']');

    dp_repaint_drawing_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "notes_scanned", &f); jb_int(&out, notes_scanned);
    jb_key(&out, "notes_hidden", &f); jb_int(&out, notes_hidden);
    jb_key(&out, "notes_modified", &f); jb_int(&out, notes_modified);
    jb_key(&out, "kept_section_labels", &f); jb_int(&out, kept_section);
    jb_key(&out, "cleaned_items", &f); jb_raw(&out, items_jb.data ? items_jb.data : "[]");
    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);
    jb_free(&items_jb);
}

/* ========================================================================= */
/*          6. drawing_auto_fill_enterprise_title_block                      */
/* ========================================================================= */

static void dp_normalize_label_utf8(const char *src, char *dst, size_t cap)
{
    size_t j = 0;
    for (size_t i = 0; src && src[i] && j + 1 < cap; ++i) {
        unsigned char c = (unsigned char)src[i];
        if (c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == ':' || c == '.' || c == '_')
            continue;
        /* Strip UTF-8 fullwidth colon ： (EF BC 9A) and ideographic space (E3 80 80) */
        if (c == 0xEF && (unsigned char)src[i + 1] == 0xBC && (unsigned char)src[i + 2] == 0x9A) {
            i += 2;
            continue;
        }
        if (c == 0xE3 && (unsigned char)src[i + 1] == 0x80 && (unsigned char)src[i + 2] == 0x80) {
            i += 2;
            continue;
        }
        dst[j++] = (c < 0x80) ? (char)toupper(c) : (char)c;
    }
    dst[j] = '\0';
}

typedef struct {
    const char *norm_label;
    const char *field_key;
} tb_alias_t;

static const tb_alias_t TB_ALIASES[] = {
    {"图号", "drawing_no"},
    {"代号", "drawing_no"},
    {"图样代号", "drawing_no"},
    {"零件图号", "drawing_no"},
    {"DRAWINGNO", "drawing_no"},
    {"DWGNO", "drawing_no"},
    {"PARTNO", "drawing_no"},
    {"PARTNUMBER", "drawing_no"},
    {"DOCNO", "drawing_no"},
    {"名称", "part_name"},
    {"图样名称", "part_name"},
    {"零件名称", "part_name"},
    {"TITLE", "part_name"},
    {"PARTNAME", "part_name"},
    {"DESCRIPTION", "part_name"},
    {"材料", "material"},
    {"材质", "material"},
    {"MATERIAL", "material"},
    {"MATL", "material"},
    {"比例", "scale"},
    {"SCALE", "scale"},
    {"重量", "weight"},
    {"质量", "weight"},
    {"净重", "weight"},
    {"WEIGHT", "weight"},
    {"MASS", "weight"},
    {"WT", "weight"},
    {"设计", "designer"},
    {"制图", "designer"},
    {"DRAWN", "designer"},
    {"DRAWNBY", "designer"},
    {"DESIGNER", "designer"},
    {"审核", "reviewer"},
    {"校对", "reviewer"},
    {"CHECKED", "reviewer"},
    {"CHECKEDBY", "reviewer"},
    {"REVIEWER", "reviewer"},
    {"批准", "approver"},
    {"APPROVED", "approver"},
    {"APPROVEDBY", "approver"},
    {"日期", "date"},
    {"DATE", "date"},
    {"单位", "company"},
    {"制图单位", "company"},
    {"COMPANY", "company"},
    {"版本", "revision"},
    {"版次", "revision"},
    {"REV", "revision"},
    {"REVISION", "revision"},
    {"标准", "standard"},
    {"STANDARD", "standard"},
    {"页码", "sheet"},
    {"SHEET", "sheet"},
};

static const char *dp_match_tb_field(const char *raw_text)
{
    char norm[256];
    dp_normalize_label_utf8(raw_text, norm, sizeof(norm));
    if (!norm[0])
        return NULL;
    for (size_t i = 0; i < sizeof(TB_ALIASES) / sizeof(TB_ALIASES[0]); ++i) {
        if (strcmp(norm, TB_ALIASES[i].norm_label) == 0)
            return TB_ALIASES[i].field_key;
    }
    /* Support bilingual multi-line header cells like "图号\nDRAWING NO" (joined with '\n' or ' ') */
    if (raw_text && (strchr(raw_text, '\n') != NULL || strchr(raw_text, '/') != NULL)) {
        char copy[512];
        snprintf(copy, sizeof(copy), "%s", raw_text);
        char *ctx_tok = NULL;
        char *tok = strtok_s(copy, "\r\n/", &ctx_tok);
        while (tok) {
            char sub[256];
            dp_normalize_label_utf8(tok, sub, sizeof(sub));
            for (size_t i = 0; i < sizeof(TB_ALIASES) / sizeof(TB_ALIASES[0]); ++i) {
                if (sub[0] && strcmp(sub, TB_ALIASES[i].norm_label) == 0)
                    return TB_ALIASES[i].field_key;
            }
            tok = strtok_s(NULL, "\r\n/", &ctx_tok);
        }
    }
    return NULL;
}

static void dp_read_cell_utf8(ProDwgtable *tbl, int col, int row, ProParamMode mode, char *out, size_t cap)
{
    out[0] = '\0';
    ProWstring *clines = NULL;
    if (ProDwgtableCelltextGet(tbl, col, row, mode, &clines) == PRO_TK_NO_ERROR && clines) {
        int nc = 0;
        ProArraySizeGet((ProArray)clines, &nc);
        for (int li = 0; li < nc; ++li) {
            char line_u[512] = {0};
            if (clines[li] && clines[li][0]) {
                dp_wide_to_utf8(clines[li], line_u, sizeof(line_u));
                if (out[0]) strncat_s(out, cap, "\n", _TRUNCATE);
                strncat_s(out, cap, line_u, _TRUNCATE);
            }
        }
        ProWstringproarrayFree(clines);
    }
}

static const char *dp_lookup_field_value(const jval_t *fields_obj, const char *field_key)
{
    const char *v = NULL;
    if (jobj_get_string(fields_obj, field_key, &v) && v[0])
        return v;
    if (strcmp(field_key, "weight") == 0) {
        if (jobj_get_string(fields_obj, "mass", &v) && v[0]) return v;
        if (jobj_get_string(fields_obj, "mass_str", &v) && v[0]) return v;
    } else if (strcmp(field_key, "scale") == 0) {
        if (jobj_get_string(fields_obj, "scale_label", &v) && v[0]) return v;
    } else if (strcmp(field_key, "sheet") == 0) {
        if (jobj_get_string(fields_obj, "sheet_label", &v) && v[0]) return v;
    }
    return NULL;
}

static void op_drawing_auto_fill_enterprise_title_block(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = dp_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        dp_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    dp_activate_drawing_window(drawing);

    const jval_t *fields_obj = jobj_get(req, "fields");
    if (!fields_obj || fields_obj->type != J_OBJECT) {
        dp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "fields object is required.");
        return;
    }

    int target_sheet = 0;
    jobj_get_int(req, "sheet", &target_sheet);
    int overwrite_existing = 1;
    jobj_get_bool(req, "overwrite_existing", &overwrite_existing);
    int preserve_parametric = 0;
    jobj_get_bool(req, "preserve_parametric", &preserve_parametric);

    ProDwgtable *tables = NULL;
    st = ProDrawingTablesCollect(drawing, &tables);
    if (st != PRO_TK_NO_ERROR || !tables) {
        dp_emit_error("tables", st == PRO_TK_NO_ERROR ? PRO_TK_E_NOT_FOUND : st, 0,
                      "No tables found in the drawing.");
        return;
    }
    int n_tables = 0;
    ProArraySizeGet((ProArray)tables, &n_tables);

    jbuf_t filled_jb;
    jb_init(&filled_jb);
    jb_char(&filled_jb, '[');
    int first_fill = 1;
    int tables_scanned = 0;
    int filled_count = 0;

    for (int ti = 0; ti < n_tables; ++ti) {
        int rows = 0, cols = 0, tsheet = 0;
        ProDwgtableRowsCount(&tables[ti], &rows);
        ProDwgtableColumnsCount(&tables[ti], &cols);
        ProDwgtableSegSheetGet(&tables[ti], 0, &tsheet);
        if (target_sheet > 0 && tsheet > 0 && tsheet != target_sheet)
            continue;
        if (rows < 1 || cols < 1 || rows > 60 || cols > 40)
            continue;
        tables_scanned++;

        int modified_this_table = 0;
        for (int r = 1; r <= rows; ++r) {
            for (int c = 1; c <= cols; ++c) {
                char cell_txt[512] = {0};
                dp_read_cell_utf8(&tables[ti], c, r, PRODWGTABLE_NORMAL, cell_txt, sizeof(cell_txt));
                const char *fkey = dp_match_tb_field(cell_txt);
                if (!fkey)
                    continue;
                const char *new_val = dp_lookup_field_value(fields_obj, fkey);
                if (!new_val || !new_val[0])
                    continue;

                /* Locate target value cell: prefer right (c+1, r), then below (c, r+1), then above (c, r-1) */
                int vc = -1, vr = -1;
                int cand[3][2] = {{c + 1, r}, {c, r + 1}, {c, r - 1}};
                for (int ci = 0; ci < 3; ++ci) {
                    int tc = cand[ci][0], tr = cand[ci][1];
                    if (tc < 1 || tc > cols || tr < 1 || tr > rows)
                        continue;
                    char adj_txt[512] = {0};
                    dp_read_cell_utf8(&tables[ti], tc, tr, PRODWGTABLE_NORMAL, adj_txt, sizeof(adj_txt));
                    if (dp_match_tb_field(adj_txt) != NULL)
                        continue;
                    vc = tc;
                    vr = tr;
                    break;
                }
                if (vc < 1 || vr < 1)
                    continue;

                char prev_norm[512] = {0}, prev_full[512] = {0};
                dp_read_cell_utf8(&tables[ti], vc, vr, PRODWGTABLE_NORMAL, prev_norm, sizeof(prev_norm));
                dp_read_cell_utf8(&tables[ti], vc, vr, PRODWGTABLE_FULL, prev_full, sizeof(prev_full));

                if (preserve_parametric && strchr(prev_full, '&') != NULL)
                    continue;
                if (!overwrite_existing && prev_norm[0] != '\0' && strchr(prev_norm, '&') == NULL)
                    continue;

                wchar_t wnew[512] = {0};
                if (!dp_utf8_to_wide(new_val, wnew, 512))
                    continue;
                ProWstring *lines_arr = NULL;
                if (ProArrayAlloc(1, sizeof(ProWstring), 1, (ProArray *)&lines_arr) != PRO_TK_NO_ERROR || !lines_arr)
                    continue;
                lines_arr[0] = wnew;
                ProError est = ProDwgtableTextEnter(&tables[ti], vc, vr, lines_arr);
                if (est != PRO_TK_NO_ERROR && prev_full[0] != '\0') {
                    ProDtlnote old_note;
                    if (ProDwgtableCellNoteGet(&tables[ti], vc, vr, &old_note) == PRO_TK_NO_ERROR) {
                        ProDtlnoteDelete(&old_note, NULL);
                        est = ProDwgtableTextEnter(&tables[ti], vc, vr, lines_arr);
                    }
                }
                ProArrayFree((ProArray *)&lines_arr);
                if (est == PRO_TK_NO_ERROR) {
                    modified_this_table = 1;
                    filled_count++;
                    if (!first_fill) jb_char(&filled_jb, ',');
                    first_fill = 0;
                    jb_char(&filled_jb, '{');
                    int ff = 1;
                    jb_key(&filled_jb, "table_id", &ff); jb_int(&filled_jb, tables[ti].id);
                    jb_key(&filled_jb, "field", &ff); jb_str(&filled_jb, fkey);
                    jb_key(&filled_jb, "label_text", &ff); jb_str(&filled_jb, cell_txt);
                    jb_key(&filled_jb, "label_cell", &ff);
                    jb_char(&filled_jb, '['); jb_int(&filled_jb, c); jb_char(&filled_jb, ','); jb_int(&filled_jb, r); jb_char(&filled_jb, ']');
                    jb_key(&filled_jb, "value_cell", &ff);
                    jb_char(&filled_jb, '['); jb_int(&filled_jb, vc); jb_char(&filled_jb, ','); jb_int(&filled_jb, vr); jb_char(&filled_jb, ']');
                    jb_key(&filled_jb, "previous_text", &ff); jb_str(&filled_jb, prev_norm);
                    jb_key(&filled_jb, "new_text", &ff); jb_str(&filled_jb, new_val);
                    jb_char(&filled_jb, '}');
                }
            }
        }
        if (modified_this_table) {
            ProDwgtableDisplay(&tables[ti]);
        }
    }
    jb_char(&filled_jb, ']');
    ProArrayFree((ProArray *)&tables);

    if (filled_count > 0) {
        ProDrawingTablesUpdate(drawing);
        dp_repaint_drawing_window(drawing);
    }

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, filled_count > 0);
    jb_key(&out, "tables_scanned", &f); jb_int(&out, tables_scanned);
    jb_key(&out, "filled_count", &f); jb_int(&out, filled_count);
    jb_key(&out, "filled_cells", &f); jb_raw(&out, filled_jb.data ? filled_jb.data : "[]");
    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);
    jb_free(&filled_jb);
}

/* ========================================================================= */
/*              7. drawing_consolidate_duplicate_dims                        */
/* ========================================================================= */

typedef struct {
    ProDimension dim;
    ProDimensiontype dtype;
    ProFeattype owner_ftype;
    ProView view;
    char view_name[PRO_NAME_SIZE * 4];
    double value;
    double upper_tol;
    double lower_tol;
    wchar_t text0[PRO_LINE_SIZE];
    int is_thread;
    int grouped;
} dup_dim_entry_t;

typedef struct {
    ProDrawing drawing;
    const char *target_view;
    int hole_only;
    dup_dim_entry_t *items;
    int count;
    int cap;
} dup_dim_collect_ctx_t;

static ProError dp_dup_dim_visit_cb(ProDimension *dim, ProError status, ProAppData app_data)
{
    (void)status;
    dup_dim_collect_ctx_t *ctx = (dup_dim_collect_ctx_t *)app_data;
    if (!ctx || !dim)
        return PRO_TK_NO_ERROR;

    ProBoolean disp = PRO_B_FALSE;
    if (ProDrawingDimensionIsDisplayed(ctx->drawing, dim, &disp) != PRO_TK_NO_ERROR || disp != PRO_B_TRUE)
        return PRO_TK_NO_ERROR;

    ProView dv = NULL;
    if (ProDrawingDimensionViewGet(ctx->drawing, dim, &dv) != PRO_TK_NO_ERROR || !dv)
        return PRO_TK_NO_ERROR;

    ProName vname_w = {0};
    char vname[PRO_NAME_SIZE * 4] = {0};
    if (ProDrawingViewNameGet(ctx->drawing, dv, vname_w) == PRO_TK_NO_ERROR)
        dp_wide_to_utf8(vname_w, vname, sizeof(vname));
    if (ctx->target_view && ctx->target_view[0] && _stricmp(vname, ctx->target_view) != 0)
        return PRO_TK_NO_ERROR;

    ProDimensiontype dtype = PRODIMTYPE_UNKNOWN;
    ProDimensionTypeGet(dim, &dtype);

    ProFeature owner_feat;
    ProFeattype owner_ftype = PRO_FEAT_FIRST_FEAT;
    if (ProDimensionOwnerfeatureGet(dim, &owner_feat) == PRO_TK_NO_ERROR)
        ProFeatureTypeGet(&owner_feat, &owner_ftype);

    wchar_t text0[PRO_LINE_SIZE] = {0};
    wchar_t **wlines = NULL;
    if (ProDimensionTextWstringsGet(dim, &wlines) == PRO_TK_NO_ERROR && wlines) {
        int nl = 0;
        ProArraySizeGet((ProArray)wlines, &nl);
        if (nl > 0 && wlines[0])
            wcsncpy_s(text0, PRO_LINE_SIZE, wlines[0], _TRUNCATE);
        ProWstringproarrayFree(wlines);
    }

    int is_thread = (text0[0] == L'M' && iswdigit(text0[1])) ? 1 : 0;
    int is_hole_dim = (dtype == PRODIMTYPE_DIAMETER || owner_ftype == PRO_FEAT_HOLE ||
                       wcsstr(text0, L"Ø") != NULL || wcsstr(text0, L"Φ") != NULL ||
                       wcsstr(text0, L"∅") != NULL || is_thread);
    if (ctx->hole_only && !is_hole_dim)
        return PRO_TK_NO_ERROR;

    double val = 0.0, upper = 0.0, lower = 0.0;
    if (ProDimensionDisplayedValueGet(dim, &val) != PRO_TK_NO_ERROR)
        ProDimensionValueGet(dim, &val);
    ProDimensionToleranceGet(dim, &upper, &lower);
    if (!isfinite(val) || val <= 1e-4)
        return PRO_TK_NO_ERROR;

    for (int i = 0; i < ctx->count; ++i) {
        if (ctx->items[i].dim.id == dim->id && ctx->items[i].dim.type == dim->type &&
            ctx->items[i].dim.owner == dim->owner)
            return PRO_TK_NO_ERROR;
    }

    if (ctx->count >= ctx->cap) {
        int ncap = ctx->cap ? ctx->cap * 2 : 128;
        dup_dim_entry_t *nitems = (dup_dim_entry_t *)realloc(ctx->items, (size_t)ncap * sizeof(dup_dim_entry_t));
        if (!nitems)
            return PRO_TK_OUT_OF_MEMORY;
        ctx->items = nitems;
        ctx->cap = ncap;
    }
    dup_dim_entry_t *e = &ctx->items[ctx->count++];
    memset(e, 0, sizeof(*e));
    e->dim = *dim;
    e->dtype = dtype;
    e->owner_ftype = owner_ftype;
    e->view = dv;
    snprintf(e->view_name, sizeof(e->view_name), "%s", vname);
    e->value = val;
    e->upper_tol = upper;
    e->lower_tol = lower;
    wcscpy_s(e->text0, PRO_LINE_SIZE, text0);
    e->is_thread = is_thread;
    return PRO_TK_NO_ERROR;
}

static void op_drawing_consolidate_duplicate_dims(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = dp_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        dp_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    dp_activate_drawing_window(drawing);

    const char *target_view = NULL;
    jobj_get_string(req, "view", &target_view);
    int hole_only = 1;
    jobj_get_bool(req, "hole_diameters_only", &hole_only);
    const char *mult_sym = "×";
    jobj_get_string(req, "multiplier_symbol", &mult_sym);
    wchar_t wmult[8] = L"×";
    if (mult_sym && mult_sym[0])
        dp_utf8_to_wide(mult_sym, wmult, 8);

    dup_dim_collect_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.drawing = drawing;
    ctx.target_view = target_view;
    ctx.hole_only = hole_only;

    ProDrawingDimensionVisit(drawing, PRO_DIMENSION, dp_dup_dim_visit_cb, NULL, &ctx);
    ProDrawingDimensionVisit(drawing, PRO_REF_DIMENSION, dp_dup_dim_visit_cb, NULL, &ctx);
    ProSolid *solids = NULL;
    if (ProDrawingSolidsCollect(drawing, &solids) == PRO_TK_NO_ERROR && solids) {
        int ns = 0;
        ProArraySizeGet((ProArray)solids, &ns);
        for (int si = 0; si < ns; ++si) {
            ProSolidDimensionVisit(solids[si], PRO_B_FALSE, dp_dup_dim_visit_cb, NULL, &ctx);
            ProSolidDimensionVisit(solids[si], PRO_B_TRUE, dp_dup_dim_visit_cb, NULL, &ctx);
        }
        ProArrayFree((ProArray *)&solids);
    }

    jbuf_t cons_jb;
    jb_init(&cons_jb);
    jb_char(&cons_jb, '[');
    int first_cons = 1;
    int groups_consolidated = 0;
    int dims_erased = 0;

    for (int i = 0; i < ctx.count; ++i) {
        if (ctx.items[i].grouped)
            continue;

        int group_idx[128];
        int gcount = 0;
        group_idx[gcount++] = i;
        ctx.items[i].grouped = 1;

        for (int j = i + 1; j < ctx.count && gcount < 128; ++j) {
            if (ctx.items[j].grouped)
                continue;
            if (ctx.items[j].view != ctx.items[i].view)
                continue;
            if (ctx.items[j].dtype != ctx.items[i].dtype)
                continue;
            if (ctx.items[j].is_thread != ctx.items[i].is_thread)
                continue;
            if (fabs(ctx.items[j].value - ctx.items[i].value) > 1e-3)
                continue;
            if (fabs(ctx.items[j].upper_tol - ctx.items[i].upper_tol) > 1e-4 ||
                fabs(ctx.items[j].lower_tol - ctx.items[i].lower_tol) > 1e-4)
                continue;
            ctx.items[j].grouped = 1;
            group_idx[gcount++] = j;
        }

        if (gcount < 2)
            continue;

        ProDimension *primary = &ctx.items[i].dim;
        int erased_ids[128];
        int erased_here = 0;
        for (int g = 1; g < gcount; ++g) {
            ProDimension *dup = &ctx.items[group_idx[g]].dim;
            ProAnnotation annot;
            memset(&annot, 0, sizeof(annot));
            annot.id = dup->id;
            annot.type = dup->type;
            annot.owner = dup->owner;
            if (ProDrawingAnnotationErase(drawing, &annot) == PRO_TK_NO_ERROR) {
                erased_ids[erased_here++] = dup->id;
                dims_erased++;
            }
        }

        int total_count = erased_here + 1;
        if (total_count >= 2) {
            ProLine prefix_w = {0};
            swprintf(prefix_w, PRO_LINE_SIZE, L"%d%ls", total_count, wmult);
            /* Format primary callout cleanly via prefix (or text wstrings fallback) */
            ProLine cur_prefix = {0};
            ProDimensionPrefixGet(primary, cur_prefix);
            if (wcschr(cur_prefix, L'×') == NULL && wcschr(cur_prefix, L'X') == NULL && wcschr(cur_prefix, L'x') == NULL) {
                ProLine full_prefix_w = {0};
                swprintf(full_prefix_w, PRO_LINE_SIZE, L"%ls%ls", prefix_w, cur_prefix);
                if (ProDimensionPrefixSet(primary, full_prefix_w) != PRO_TK_NO_ERROR) {
                    wchar_t combined[PRO_LINE_SIZE] = {0};
                    swprintf(combined, PRO_LINE_SIZE, L"%ls%ls", prefix_w,
                             ctx.items[i].text0[0] ? ctx.items[i].text0 : L"@D");
                    wchar_t **new_arr = NULL;
                    if (ProArrayAlloc(1, sizeof(wchar_t *), 1, (ProArray *)&new_arr) == PRO_TK_NO_ERROR && new_arr) {
                        new_arr[0] = combined;
                        ProDimensionTextWstringsSet(primary, new_arr);
                        ProArrayFree((ProArray *)&new_arr);
                    }
                }
            }
            ProDrawingViewRegenerate(drawing, ctx.items[i].view);

            char callout_str[128] = {0};
            if (ctx.items[i].is_thread) {
                char t_u[64] = {0};
                dp_wide_to_utf8(ctx.items[i].text0, t_u, sizeof(t_u));
                snprintf(callout_str, sizeof(callout_str), "%d%s%s", total_count, mult_sym, t_u);
            } else if (ctx.items[i].dtype == PRODIMTYPE_DIAMETER ||
                       wcsstr(ctx.items[i].text0, L"Ø") != NULL ||
                       wcsstr(ctx.items[i].text0, L"Φ") != NULL ||
                       wcsstr(ctx.items[i].text0, L"∅") != NULL) {
                snprintf(callout_str, sizeof(callout_str), "%d%sØ%.6g", total_count, mult_sym, ctx.items[i].value);
            } else {
                snprintf(callout_str, sizeof(callout_str), "%d%s%.6g", total_count, mult_sym, ctx.items[i].value);
            }

            groups_consolidated++;
            if (!first_cons) jb_char(&cons_jb, ',');
            first_cons = 0;
            jb_char(&cons_jb, '{');
            int cf = 1;
            jb_key(&cons_jb, "view", &cf); jb_str(&cons_jb, ctx.items[i].view_name);
            jb_key(&cons_jb, "primary_dim_id", &cf); jb_int(&cons_jb, primary->id);
            jb_key(&cons_jb, "count", &cf); jb_int(&cons_jb, total_count);
            jb_key(&cons_jb, "value", &cf); jb_double(&cons_jb, ctx.items[i].value);
            jb_key(&cons_jb, "formatted_callout", &cf); jb_str(&cons_jb, callout_str);
            jb_key(&cons_jb, "erased_dim_ids", &cf);
            jb_char(&cons_jb, '[');
            for (int e = 0; e < erased_here; ++e) {
                if (e > 0) jb_char(&cons_jb, ',');
                jb_int(&cons_jb, erased_ids[e]);
            }
            jb_char(&cons_jb, ']');
            jb_char(&cons_jb, '}');
        }
    }
    jb_char(&cons_jb, ']');
    free(ctx.items);

    dp_repaint_drawing_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, dims_erased > 0);
    jb_key(&out, "dimensions_scanned", &f); jb_int(&out, ctx.count);
    jb_key(&out, "groups_consolidated", &f); jb_int(&out, groups_consolidated);
    jb_key(&out, "dimensions_erased", &f); jb_int(&out, dims_erased);
    jb_key(&out, "consolidated_callouts", &f); jb_raw(&out, cons_jb.data ? cons_jb.data : "[]");
    jb_char(&out, '}');
    dp_emit_line(&out);
    jb_free(&out);
    jb_free(&cons_jb);
}

/* ========================================================================= */
/*                           Dispatcher                                      */
/* ========================================================================= */

int run_dfm_drawing_pro_op(const char *op, const jval_t *req)
{
    if (!op || !req)
        return 0;
    if (strcmp(op, "dfm_interference_check") == 0) {
        op_dfm_interference_check(req);
        return 1;
    }
    if (strcmp(op, "dfm_wall_thickness_sample") == 0) {
        op_dfm_wall_thickness_sample(req);
        return 1;
    }
    if (strcmp(op, "dfm_draft_undercut_check") == 0) {
        op_dfm_draft_undercut_check(req);
        return 1;
    }
    if (strcmp(op, "dfm_corner_and_feature_check") == 0) {
        op_dfm_corner_and_feature_check(req);
        return 1;
    }
    if (strcmp(op, "drawing_clean_view_scale_notes") == 0) {
        op_drawing_clean_view_scale_notes(req);
        return 1;
    }
    if (strcmp(op, "drawing_auto_fill_enterprise_title_block") == 0) {
        op_drawing_auto_fill_enterprise_title_block(req);
        return 1;
    }
    if (strcmp(op, "drawing_consolidate_duplicate_dims") == 0) {
        op_drawing_consolidate_duplicate_dims(req);
        return 1;
    }
    return 0;
}

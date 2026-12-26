#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <Pro2dEntdef.h>
#include <ProArray.h>
#include <ProBodyOpts.h>
#include <ProCollect.h>
#include <ProContour.h>
#include <ProContourdata.h>
#include <ProCrvcollection.h>
#include <ProCsys.h>
#include <ProCurvedata.h>
#include <ProD3Elem.h>
#include <ProDrawing.h>
#include <ProDrawingView.h>
#include <ProDtlentity.h>
#include <ProDtlitem.h>
#include <ProDtlnote.h>
#include <ProDtmCsys.h>
#include <ProDtmPln.h>
#include <ProDwgtable.h>
#include <ProEdge.h>
#include <ProEdgedata.h>
#include <ProElemId.h>
#include <ProElement.h>
#include <ProElempath.h>
#include <ProExtrude.h>
#include <ProFeatForm.h>
#include <ProFeatIntr.h>
#include <ProFeatType.h>
#include <ProFeature.h>
#include <ProFlatSrf.h>
#include <ProFlexMove.h>
#include <ProFlexOffset.h>
#include <ProFlxmdlOpts.h>
#include <ProGeomitem.h>
#include <ProGeomitemdata.h>
#include <ProIntfimport.h>
#include <ProItemerr.h>
#include <ProMdl.h>
#include <ProMdlUnits.h>
#include <ProMerge.h>
#include <ProModelitem.h>
#include <ProObjects.h>
#include <ProQuilt.h>
#include <ProReference.h>
#include <ProRegularUnbend.h>
#include <ProSecdim.h>
#include <ProSecerror.h>
#include <ProSection.h>
#include <ProSelection.h>
#include <ProSheetmetal.h>
#include <ProSmtDrvSurf.h>
#include <ProSmtFlangeWall.h>
#include <ProSmtFlatWall.h>
#include <ProSmtFlattenForm.h>
#include <ProSolid.h>
#include <ProSolidBody.h>
#include <ProSolidify.h>
#include <ProSrfcollection.h>
#include <ProStdSection.h>
#include <ProSurface.h>
#include <ProSurfacedata.h>
#include <ProThicken.h>
#include <ProTrim.h>
#include <ProUtil.h>
#include <ProUvStat.h>
#include <ProView.h>
#include <ProWindows.h>

#include "geometry.h"
#include "json_mini.h"
#include "modeling.h"
#include "plastics_smt_surf.h"
#include "surfacing_p1_p2.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define PSS_MAX_POLY_PTS 1024
#define PSS_MAX_SURFS    2048
#define PSS_MAX_RISKY    64

/* ========================================================================= */
/*                    Local String, JSON & Error Helpers                     */
/* ========================================================================= */

static int pss_utf8_to_wide(const char *utf8, wchar_t *dst, size_t dst_cap)
{
    if (!utf8 || !dst || dst_cap == 0)
        return 0;
    if (utf8[0] == '\0') {
        dst[0] = L'\0';
        return 1;
    }
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, dst, (int)dst_cap) > 0;
}

static void pss_wide_to_utf8(const wchar_t *wide, char *dst, size_t dst_cap)
{
    if (!dst || dst_cap == 0)
        return;
    dst[0] = '\0';
    if (!wide || !*wide)
        return;
    WideCharToMultiByte(CP_UTF8, 0, wide, -1, dst, (int)dst_cap, NULL, NULL);
}

static const char *pss_feat_status_name(ProFeatStatus st)
{
    switch (st) {
    case PRO_FEAT_ACTIVE:              return "ACTIVE";
    case PRO_FEAT_INACTIVE:            return "INACTIVE";
    case PRO_FEAT_FAMTAB_SUPPRESSED:   return "FAMTAB_SUPPRESSED";
    case PRO_FEAT_SIMP_REP_SUPPRESSED: return "SIMP_REP_SUPPRESSED";
    case PRO_FEAT_PROG_SUPPRESSED:     return "PROG_SUPPRESSED";
    case PRO_FEAT_SUPPRESSED:          return "SUPPRESSED";
    case PRO_FEAT_UNREGENERATED:       return "UNREGENERATED";
    default:                           return "INVALID";
    }
}

static const char *pss_srf_type_name(ProSrftype t)
{
    switch (t) {
    case PRO_SRF_PLANE:   return "plane";
    case PRO_SRF_CYL:     return "cylinder";
    case PRO_SRF_CONE:    return "cone";
    case PRO_SRF_TORUS:   return "torus";
    case PRO_SRF_REV:     return "revolved";
    case PRO_SRF_TABCYL:  return "tabcyl";
    case PRO_SRF_RUL:     return "ruled";
    case PRO_SRF_COONS:   return "coons";
    case PRO_SRF_FIL:     return "fillet";
    case PRO_SRF_SPL:     return "spline";
    case PRO_SRF_B_SPL:   return "b_spline";
    case PRO_SRF_CYL_SPL: return "cyl_spline";
    case PRO_SRF_SPL2DER: return "spline_2der";
    default:              return "other";
    }
}

static void pss_emit_json(jbuf_t *b)
{
    if (!b || b->oom || !b->data) {
        const char *err = "{\"ok\":false,\"stage\":\"memory\",\"toolkit_code\":-1,\"created\":false}";
        modeling_emit_json(err, strlen(err));
    } else {
        modeling_emit_json(b->data, b->len);
    }
}

static void pss_emit_error_ex(
    const char *stage,
    ProError code,
    int created,
    const char *message,
    const ProErrorlist *errors,
    int feature_id,
    const char *feature_status,
    unsigned int status_flags
)
{
    jbuf_t b;
    jb_init(&b);
    jb_char(&b, '{');
    int first = 1;
    jb_key(&b, "ok", &first); jb_bool(&b, 0);
    jb_key(&b, "stage", &first); jb_str(&b, stage ? stage : "error");
    jb_key(&b, "toolkit_code", &first); jb_int(&b, (int)code);
    jb_key(&b, "created", &first); jb_bool(&b, created);
    if (message && *message) {
        jb_key(&b, "message", &first); jb_str(&b, message);
    }
    if (feature_id >= 0) {
        jb_key(&b, "feature_id", &first); jb_int(&b, feature_id);
    }
    if (feature_status && *feature_status) {
        jb_key(&b, "feature_status", &first); jb_str(&b, feature_status);
    }
    if (status_flags != 0) {
        jb_key(&b, "status_flags", &first); jb_uint(&b, status_flags);
    }
    if (errors && errors->error_number > 0 && errors->error_list) {
        jb_key(&b, "error_items", &first);
        jb_char(&b, '[');
        for (int i = 0; i < errors->error_number; ++i) {
            if (i > 0) jb_char(&b, ',');
            jb_raw(&b, "{\"elem_id\":");
            jb_int(&b, errors->error_list[i].err_item_id);
            jb_raw(&b, ",\"error\":");
            jb_int(&b, (int)errors->error_list[i].error);
            jb_char(&b, '}');
        }
        jb_char(&b, ']');
    }
    jb_char(&b, '}');
    pss_emit_json(&b);
    jb_free(&b);
}

static void pss_emit_error(const char *stage, ProError code, int created, const char *message)
{
    pss_emit_error_ex(stage, code, created, message, NULL, -1, NULL, 0);
}

/* ========================================================================= */
/*                  Model, Units, Volume & Receipt Helpers                   */
/* ========================================================================= */

static int pss_parse_model_spec(const char *raw, ProMdlName stem_out, ProMdlType *type_out)
{
    if (!raw || !*raw)
        return 0;
    size_t len = strlen(raw);
    if (len >= PRO_MDLNAME_SIZE)
        return 0;
    char stem[PRO_MDLNAME_SIZE];
    ProMdlType mtype = PRO_MDL_PART;
    const char *dot = strrchr(raw, '.');
    if (dot) {
        if (_stricmp(dot, ".prt") == 0) {
            mtype = PRO_MDL_PART;
        } else if (_stricmp(dot, ".asm") == 0) {
            mtype = PRO_MDL_ASSEMBLY;
        } else {
            return 0;
        }
        size_t slen = (size_t)(dot - raw);
        if (slen == 0 || slen >= PRO_MDLNAME_SIZE)
            return 0;
        memcpy(stem, raw, slen);
        stem[slen] = '\0';
    } else {
        memcpy(stem, raw, len + 1);
    }
    if (!pss_utf8_to_wide(stem, stem_out, PRO_MDLNAME_SIZE))
        return 0;
    if (!valid_name(stem_out, PRO_MDLNAME_SIZE - 1))
        return 0;
    if (type_out) *type_out = mtype;
    return 1;
}

static ProError pss_resolve_solid(const jval_t *req, ProSolid *solid_out, ProMdlType *type_out, int part_only)
{
    ProMdl mdl = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    const jval_t *mval = jobj_get(req, "model");
    if (mval && mval->type != J_NULL) {
        const char *mstr = NULL;
        if (!jval_as_string(mval, &mstr))
            return PRO_TK_BAD_INPUTS;
        ProMdlName stem;
        if (!pss_parse_model_spec(mstr, stem, &mtype))
            return PRO_TK_BAD_INPUTS;
        if (part_only && mtype != PRO_MDL_PART)
            return PRO_TK_BAD_INPUTS;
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
        if (mtype != PRO_MDL_PART && mtype != PRO_MDL_ASSEMBLY)
            return PRO_TK_INVALID_TYPE;
    }
    *solid_out = (ProSolid)mdl;
    if (type_out) *type_out = mtype;
    return PRO_TK_NO_ERROR;
}

static void pss_model_full_name_utf8(ProMdl mdl, ProMdlType mtype, char *out, size_t cap)
{
    ProMdlName wname = {0};
    char stem[PRO_MDLNAME_SIZE * 4] = {0};
    if (ProMdlMdlnameGet(mdl, wname) == PRO_TK_NO_ERROR)
        pss_wide_to_utf8(wname, stem, sizeof(stem));
    const char *ext = (mtype == PRO_MDL_ASSEMBLY) ? ".asm" : ".prt";
    snprintf(out, cap, "%s%s", stem, ext);
}

static void pss_get_len_to_mm(ProMdl mdl, double *scale_out, char *unit_name, size_t unit_cap)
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
    if (ProUnitNameGet(&len_unit, wuname) == PRO_TK_NO_ERROR)
        pss_wide_to_utf8(wuname, uname, sizeof(uname));
    if (unit_name && unit_cap > 0 && uname[0])
        snprintf(unit_name, unit_cap, "%s", uname);

    ProUnititem mm_unit;
    ProName wmm = L"mm";
    ProUnitConversion conv = {1.0, 0.0};
    if (ProUnitInit(mdl, wmm, &mm_unit) == PRO_TK_NO_ERROR &&
        ProUnitConversionCalculate(&len_unit, &mm_unit, &conv) == PRO_TK_NO_ERROR &&
        isfinite(conv.scale) && conv.scale > 0.0) {
        *scale_out = conv.scale;
    } else if (_stricmp(uname, "in") == 0 || _stricmp(uname, "inch") == 0) {
        *scale_out = 25.4;
    } else if (_stricmp(uname, "cm") == 0) {
        *scale_out = 10.0;
    } else if (_stricmp(uname, "m") == 0) {
        *scale_out = 1000.0;
    }
}

typedef struct {
    ProSolid solid;
    int found;
    ProName name;
    ProModelitem gitem;
} pss_csys_ctx_t;

static ProError pss_find_csys_visit(ProCsys csys, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    pss_csys_ctx_t *ctx = (pss_csys_ctx_t *)app_data;
    ProGeomitem gitem;
    if (ProCsysToGeomitem(ctx->solid, csys, &gitem) == PRO_TK_NO_ERROR) {
        ctx->gitem = gitem;
        if (ProModelitemNameGet((ProModelitem *)&gitem, ctx->name) == PRO_TK_NO_ERROR && ctx->name[0]) {
            ctx->found = 1;
            return PRO_TK_USER_ABORT;
        }
        ProFeature owner;
        if (ProGeomitemFeatureGet(&gitem, &owner) == PRO_TK_NO_ERROR &&
            ProModelitemNameGet((ProModelitem *)&owner, ctx->name) == PRO_TK_NO_ERROR && ctx->name[0]) {
            ctx->found = 1;
            return PRO_TK_USER_ABORT;
        }
        ctx->found = 1;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static ProError pss_read_volume_mm3(ProSolid solid, double len_to_mm, double *vol_mm3, int *has_solid)
{
    if (modeling_get_skip_massprops()) {
        if (vol_mm3) *vol_mm3 = 0.0;
        if (has_solid) *has_solid = 1;
        return PRO_TK_NO_ERROR;
    }
    ProMassProperty mp;
    memset(&mp, 0, sizeof(mp));
    double s3 = len_to_mm * len_to_mm * len_to_mm;

    ProError st = ProSolidMassPropertyWithDensityGet(solid, NULL, PRO_MP_DENS_USE_IF_MISSING, 1.0, &mp);
    if (st != PRO_TK_NO_ERROR) {
        pss_csys_ctx_t cctx;
        memset(&cctx, 0, sizeof(cctx));
        cctx.solid = solid;
        ProSolidCsysVisit(solid, pss_find_csys_visit, NULL, &cctx);
        if (cctx.found && cctx.name[0]) {
            st = ProSolidMassPropertyWithDensityGet(solid, cctx.name, PRO_MP_DENS_USE_IF_MISSING, 1.0, &mp);
        }
    }
    if (st == PRO_TK_NO_ERROR && isfinite(mp.volume) && mp.volume >= 0.0) {
        if (vol_mm3) *vol_mm3 = mp.volume * s3;
        if (has_solid) *has_solid = (mp.volume > 0.0) ? 1 : 0;
        return PRO_TK_NO_ERROR;
    }

    ProSolidBody *bodies = NULL;
    if (ProSolidBodiesCollect(solid, &bodies) == PRO_TK_NO_ERROR && bodies) {
        int bcount = 0;
        double sum_vol = 0.0;
        int any_ok = 0, any_active = 0;
        if (ProArraySizeGet((ProArray)bodies, &bcount) == PRO_TK_NO_ERROR) {
            for (int i = 0; i < bcount; ++i) {
                ProSolidBodyState bst = PRO_BODY_STATE_NONE;
                if (ProSolidBodyStateGet(&bodies[i], &bst) == PRO_TK_NO_ERROR && bst == PRO_BODY_STATE_ACTIVE) {
                    any_active = 1;
                    ProMassProperty bmp;
                    memset(&bmp, 0, sizeof(bmp));
                    if (ProSolidBodyMassPropertyGet(&bodies[i], NULL, &bmp) == PRO_TK_NO_ERROR &&
                        isfinite(bmp.volume) && bmp.volume >= 0.0) {
                        sum_vol += bmp.volume;
                        any_ok = 1;
                    }
                }
            }
        }
        ProArrayFree((ProArray *)&bodies);
        if (any_ok || !any_active) {
            if (vol_mm3) *vol_mm3 = sum_vol * s3;
            if (has_solid) *has_solid = (sum_vol > 0.0) ? 1 : 0;
            return PRO_TK_NO_ERROR;
        }
    }
    if (vol_mm3) *vol_mm3 = 0.0;
    if (has_solid) *has_solid = 0;
    return PRO_TK_NO_ERROR;
}

/* ========================================================================= */
/*                       Element Tree Builder Helpers                        */
/* ========================================================================= */

static ProError pss_elem_add_int(ProElement parent, ProElemId id, int value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementIntegerSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError pss_elem_add_bool(ProElement parent, ProElemId id, ProBoolean value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementBooleanSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError pss_elem_add_double(ProElement parent, ProElemId id, double value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementDoubleSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError pss_elem_add_wstr(ProElement parent, ProElemId id, const wchar_t *value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementWstringSet(elem, (wchar_t *)value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError pss_elem_add_compound(ProElement parent, ProElemId id, ProElement *out)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) {
        ProElementFree(&elem);
        elem = NULL;
    }
    if (out) *out = elem;
    return st;
}

static ProError pss_elem_add_item_ref(ProElement parent, ProElemId id, const ProModelitem *item)
{
    ProSelection sel = NULL;
    ProReference ref = NULL;
    ProElement elem = NULL;
    ProError st = ProSelectionAlloc(NULL, (ProModelitem *)item, &sel);
    if (st == PRO_TK_NO_ERROR) st = ProSelectionToReference(sel, &ref);
    if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementReferenceSet(elem, ref);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    if (ref) ProReferenceFree(ref);
    if (sel) ProSelectionFree(&sel);
    return st;
}

static ProError pss_elem_add_collection(ProElement parent, ProElemId id, ProCollection coll)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(elem, coll);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError pss_elem_set_or_add_int(ProElement parent, ProElemId id, int value)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    ProError st = ProElempathAlloc(&path);
    if (st != PRO_TK_NO_ERROR)
        return st;
    st = ProElempathDataSet(path, &item, 1);
    ProElement existing = NULL;
    if (st == PRO_TK_NO_ERROR && ProElemtreeElementGet(parent, path, &existing) == PRO_TK_NO_ERROR && existing) {
        st = ProElementIntegerSet(existing, value);
        ProElempathFree(&path);
        return st;
    }
    ProElempathFree(&path);
    return pss_elem_add_int(parent, id, value);
}

static ProError pss_elem_set_or_add_double(ProElement parent, ProElemId id, double value)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    ProError st = ProElempathAlloc(&path);
    if (st != PRO_TK_NO_ERROR)
        return st;
    st = ProElempathDataSet(path, &item, 1);
    ProElement existing = NULL;
    if (st == PRO_TK_NO_ERROR && ProElemtreeElementGet(parent, path, &existing) == PRO_TK_NO_ERROR && existing) {
        st = ProElementDoubleSet(existing, value);
        ProElempathFree(&path);
        return st;
    }
    ProElempathFree(&path);
    return pss_elem_add_double(parent, id, value);
}

static ProError pss_elem_get_or_add_compound(ProElement parent, ProElemId id, ProElement *out)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    ProError st = ProElempathAlloc(&path);
    if (st != PRO_TK_NO_ERROR)
        return st;
    st = ProElempathDataSet(path, &item, 1);
    ProElement existing = NULL;
    if (st == PRO_TK_NO_ERROR && ProElemtreeElementGet(parent, path, &existing) == PRO_TK_NO_ERROR && existing) {
        ProElempathFree(&path);
        *out = existing;
        return PRO_TK_NO_ERROR;
    }
    ProElempathFree(&path);
    return pss_elem_add_compound(parent, id, out);
}

static ProError pss_elem_get_by_path2(ProElement root, ProElemId id1, ProElemId id2, ProElement *out)
{
    ProElempath path = NULL;
    ProElempathItem items[2];
    items[0].type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    items[0].path_item.elem_id = (int)id1;
    items[1].type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    items[1].path_item.elem_id = (int)id2;
    ProError st = ProElempathAlloc(&path);
    if (st == PRO_TK_NO_ERROR) st = ProElempathDataSet(path, items, 2);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementGet(root, path, out);
    if (path) ProElempathFree(&path);
    return st;
}

static ProError pss_create_feature_opts(
    ProSolid solid,
    ProElement tree,
    ProFeatureCreateOptions opt,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    ProModelitem owner;
    ProSelection model_sel = NULL;
    ProFeatureCreateOptions *opts = NULL;
    ProError st = ProMdlToModelitem((ProMdl)solid, &owner);
    if (st == PRO_TK_NO_ERROR) st = ProSelectionAlloc(NULL, &owner, &model_sel);
    if (st == PRO_TK_NO_ERROR) st = ProArrayAlloc(0, sizeof(ProFeatureCreateOptions), 1, (ProArray *)&opts);
    if (st == PRO_TK_NO_ERROR) st = ProArrayObjectAdd((ProArray *)&opts, PRO_VALUE_UNUSED, 1, &opt);
    if (st == PRO_TK_NO_ERROR) {
        st = ProFeatureWithoptionsCreate(model_sel, tree, opts, PRO_REGEN_NO_RESOLVE_MODE, feat_out, errors_out);
    }
    if (opts) ProArrayFree((ProArray *)&opts);
    if (model_sel) ProSelectionFree(&model_sel);
    return st;
}

static ProError pss_redefine_feature_opts(
    ProFeature *feat,
    ProElement tree,
    ProFeatureCreateOptions opt,
    ProErrorlist *errors_out
)
{
    ProFeatureCreateOptions *opts = NULL;
    ProError st = ProArrayAlloc(0, sizeof(ProFeatureCreateOptions), 1, (ProArray *)&opts);
    if (st == PRO_TK_NO_ERROR) st = ProArrayObjectAdd((ProArray *)&opts, PRO_VALUE_UNUSED, 1, &opt);
    if (st == PRO_TK_NO_ERROR) {
        st = ProFeatureWithoptionsRedefine(NULL, feat, tree, opts, PRO_REGEN_NO_RESOLVE_MODE, errors_out);
    }
    if (opts) ProArrayFree((ProArray *)&opts);
    return st;
}

static void pss_delete_feature_silent(ProSolid solid, int feat_id)
{
    int *ids = NULL;
    ProFeatureDeleteOptions *dopts = NULL;
    ProFeatureDeleteOptions dopt = PRO_FEAT_DELETE_CLIP;
    if (ProArrayAlloc(0, sizeof(int), 1, (ProArray *)&ids) == PRO_TK_NO_ERROR &&
        ProArrayAlloc(0, sizeof(ProFeatureDeleteOptions), 1, (ProArray *)&dopts) == PRO_TK_NO_ERROR) {
        if (ProArrayObjectAdd((ProArray *)&ids, PRO_VALUE_UNUSED, 1, &feat_id) == PRO_TK_NO_ERROR &&
            ProArrayObjectAdd((ProArray *)&dopts, PRO_VALUE_UNUSED, 1, &dopt) == PRO_TK_NO_ERROR) {
            ProFeatureWithoptionsDelete(solid, ids, dopts, PRO_REGEN_NO_RESOLVE_MODE);
        }
    }
    if (ids) ProArrayFree((ProArray *)&ids);
    if (dopts) ProArrayFree((ProArray *)&dopts);
}

typedef struct {
    int feature_id;
    char feature_status[64];
    char feature_name[PRO_NAME_SIZE * 4];
    unsigned int status_flags;
    double volume_before_mm3;
    double volume_after_mm3;
    double delta_volume_mm3;
} pss_receipt_t;

static int pss_get_item_name_utf8(ProModelitem *item, char *out, size_t cap)
{
    out[0] = '\0';
    ProName wname = {0};
    if (ProModelitemNameGet(item, wname) == PRO_TK_NO_ERROR && wname[0]) {
        pss_wide_to_utf8(wname, out, cap);
        return 1;
    }
    if (ProModelitemDefaultnameGet(item, wname) == PRO_TK_NO_ERROR && wname[0]) {
        pss_wide_to_utf8(wname, out, cap);
        return 1;
    }
    return 0;
}

static int pss_verify_receipt(
    ProSolid solid,
    ProFeature *feat,
    double len_to_mm,
    double vol_before_mm3,
    int require_solid,
    pss_receipt_t *receipt
)
{
    memset(receipt, 0, sizeof(*receipt));
    receipt->feature_id = feat->id;
    receipt->volume_before_mm3 = vol_before_mm3;

    ProError regen_st = ProSolidRegenerate(solid, PRO_REGEN_NO_RESOLVE_MODE);
    ProFeatStatus fstat = PRO_FEAT_INVALID;
    unsigned int fflags = 0;
    ProFeatureStatusGet(feat, &fstat);
    ProFeatureStatusflagsGet(feat, &fflags);
    const char *fstat_str = pss_feat_status_name(fstat);

    if (regen_st != PRO_TK_NO_ERROR) {
        pss_emit_error_ex("regenerate", regen_st, 1,
                          "ProSolidRegenerate failed after feature creation.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    ProBoolean is_incomplete = PRO_B_FALSE;
    if (ProFeatureIsIncomplete(feat, &is_incomplete) == PRO_TK_NO_ERROR && is_incomplete == PRO_B_TRUE) {
        pss_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                          "Created feature remains incomplete after regeneration.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    unsigned int bad_mask = PRO_FEAT_STAT_FAILED | PRO_FEAT_STAT_CHILD_OF_FAILED |
                            PRO_FEAT_STAT_CHILD_OF_EXT_FAILED | PRO_FEAT_STAT_UNREGENERATED |
                            PRO_FEAT_STAT_INACTIVE;
    if (fstat != PRO_FEAT_ACTIVE || (fflags & bad_mask) != 0) {
        pss_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                          "Feature is not ACTIVE or has regeneration failure flags.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    double vol_after = 0.0;
    int has_solid = 0;
    pss_read_volume_mm3(solid, len_to_mm, &vol_after, &has_solid);
    if (require_solid && !has_solid) {
        pss_emit_error_ex("readback", PRO_TK_GENERAL_ERROR, 1,
                          "Solid volume is zero after creating a solid feature.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    receipt->status_flags = fflags;
    snprintf(receipt->feature_status, sizeof(receipt->feature_status), "%s", fstat_str);
    pss_get_item_name_utf8((ProModelitem *)feat, receipt->feature_name, sizeof(receipt->feature_name));
    receipt->volume_after_mm3 = vol_after;
    receipt->delta_volume_mm3 = vol_after - vol_before_mm3;
    if (!modeling_get_defer_repaint())
        ProWindowRepaint(PRO_VALUE_UNUSED);
    return 1;
}

static void pss_append_receipt(jbuf_t *b, int *first, const char *model_name, const pss_receipt_t *r)
{
    jb_key(b, "model", first); jb_str(b, model_name);
    jb_key(b, "feature_id", first); jb_int(b, r->feature_id);
    if (r->feature_name[0]) {
        jb_key(b, "feature_name", first); jb_str(b, r->feature_name);
    }
    jb_key(b, "feature_status", first); jb_str(b, r->feature_status);
    jb_key(b, "volume_before_mm3", first); jb_double(b, r->volume_before_mm3);
    jb_key(b, "volume_after_mm3", first); jb_double(b, r->volume_after_mm3);
    jb_key(b, "delta_volume_mm3", first); jb_double(b, r->delta_volume_mm3);
}

/* ========================================================================= */
/*          1. surface_check_shellability (Principal Curvature Audit)        */
/* ========================================================================= */

typedef struct {
    int surface_id;
    ProSrftype srf_type;
    double min_radius_mm;
    double critical_pt_mm[3];
    int is_fail;
} pss_risky_surf_t;

typedef struct {
    ProSolid solid;
    double len_to_mm;
    double target_thickness_mm;
    int dir_mode; /* 0 = inward, 1 = outward, 2 = both */
    int uv_samples;
    int surfaces_evaluated;
    int uv_points_evaluated;
    double min_concave_radius_mm;  /* limiting radius opposing offset */
    double min_convex_radius_mm;   /* opposite curvature side */
    double min_overall_radius_mm;
    int critical_surface_id;
    double critical_pt_mm[3];
    pss_risky_surf_t risky[PSS_MAX_RISKY];
    int risky_count;
} pss_shell_check_ctx_t;

static void pss_eval_single_surface(ProSurface surf, pss_shell_check_ctx_t *ctx)
{
    if (!surf || !ctx)
        return;
    int surf_id = -1;
    if (ProSurfaceIdGet(surf, &surf_id) != PRO_TK_NO_ERROR || surf_id < 0)
        return;

    ProGeomitemdata *gdata = NULL;
    if (ProSurfaceDataGet(surf, &gdata) != PRO_TK_NO_ERROR || !gdata)
        return;
    ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
    ProSrftype stype = PRO_SRF_NONE;
    ProUvParam uv_min = {0.0, 0.0}, uv_max = {1.0, 1.0};
    ProSurfaceOrient orient = PRO_SURF_ORIENT_NONE;
    if (!sdata || ProSurfacedataGet(sdata, &stype, uv_min, uv_max, &orient, NULL, NULL) != PRO_TK_NO_ERROR) {
        ProGeomitemdataFree(&gdata);
        return;
    }
    ProGeomitemdataFree(&gdata);

    ctx->surfaces_evaluated++;
    if (stype == PRO_SRF_PLANE)
        return; /* Planar faces have zero curvature (infinite radius) */

    double du = uv_max[0] - uv_min[0];
    double dv = uv_max[1] - uv_min[1];
    if (!isfinite(du) || !isfinite(dv) || fabs(du) < 1e-12 || fabs(dv) < 1e-12)
        return;

    int n = ctx->uv_samples;
    double surf_min_lim_r = 1e12;
    double surf_crit_pt[3] = {0.0, 0.0, 0.0};

    for (int iu = 0; iu < n; ++iu) {
        double fu = (n == 1) ? 0.5 : (0.04 + 0.92 * ((double)iu / (double)(n - 1)));
        double u = uv_min[0] + fu * du;
        for (int iv = 0; iv < n; ++iv) {
            double fv = (n == 1) ? 0.5 : (0.04 + 0.92 * ((double)iv / (double)(n - 1)));
            double v = uv_min[1] + fv * dv;
            ProUvParam uv = {u, v};
            ProUvStatus uv_stat = PRO_UV_OUTSIDE;
            if (ProSurfaceUvpntVerify(ctx->solid, surf, uv, &uv_stat) == PRO_TK_NO_ERROR &&
                uv_stat == PRO_UV_OUTSIDE) {
                continue;
            }

            double k_max = 0.0, k_min = 0.0;
            ProVector dirs[2];
            if (ProSurfacePrincipalCrvtEval(surf, uv, &k_max, &k_min, dirs) != PRO_TK_NO_ERROR)
                continue;

            ProVector xyz = {0}, d1[2] = {{0}}, d2[3] = {{0}}, normal = {0};
            int has_xyz = (ProSurfaceXyzdataEval(surf, uv, xyz, d1, d2, normal) == PRO_TK_NO_ERROR);
            ctx->uv_points_evaluated++;

            /* Compute second fundamental form signs relative to outward normal `normal` */
            double ks[2] = {k_max, k_min};
            int signs[2] = {0, 0};
            if (has_xyz) {
                double nlen = sqrt(normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]);
                if (nlen > 1e-12) {
                    /* Mean curvature sign from L*G - 2*M*F + N*E */
                    double E = d1[0][0] * d1[0][0] + d1[0][1] * d1[0][1] + d1[0][2] * d1[0][2];
                    double F = d1[0][0] * d1[1][0] + d1[0][1] * d1[1][1] + d1[0][2] * d1[1][2];
                    double G = d1[1][0] * d1[1][0] + d1[1][1] * d1[1][1] + d1[1][2] * d1[1][2];
                    double L = (d2[0][0] * normal[0] + d2[0][1] * normal[1] + d2[0][2] * normal[2]) / nlen;
                    double M = (d2[1][0] * normal[0] + d2[1][1] * normal[1] + d2[1][2] * normal[2]) / nlen;
                    double N = (d2[2][0] * normal[0] + d2[2][1] * normal[1] + d2[2][2] * normal[2]) / nlen;
                    double denom = E * G - F * F;
                    if (denom > 1e-16) {
                        double twoH = (E * N - 2.0 * F * M + G * L) / denom;
                        double K = (L * N - M * M) / denom;
                        double disc = twoH * twoH - 4.0 * K;
                        if (disc < 0.0) disc = 0.0;
                        double sdisc = sqrt(disc);
                        double kn1 = 0.5 * (twoH + sdisc);
                        double kn2 = 0.5 * (twoH - sdisc);
                        /* Match magnitudes with ProSurfacePrincipalCrvtEval */
                        if (fabs(fabs(kn1) - fabs(k_max)) + fabs(fabs(kn2) - fabs(k_min)) <=
                            fabs(fabs(kn2) - fabs(k_max)) + fabs(fabs(kn1) - fabs(k_min))) {
                            signs[0] = (kn1 < 0.0) ? -1 : 1;
                            signs[1] = (kn2 < 0.0) ? -1 : 1;
                        } else {
                            signs[0] = (kn2 < 0.0) ? -1 : 1;
                            signs[1] = (kn1 < 0.0) ? -1 : 1;
                        }
                    }
                }
            }

            for (int ki = 0; ki < 2; ++ki) {
                double ak = fabs(ks[ki]);
                if (!isfinite(ak) || ak < 1e-9)
                    continue;
                double r_mm = ctx->len_to_mm / ak;
                if (r_mm < ctx->min_overall_radius_mm)
                    ctx->min_overall_radius_mm = r_mm;

                /* Determine whether this principal curvature shrinks under the requested offset:
                   - Shelling inward (-normal): centers of curvature inside solid (kn < 0) shrink (R -> R - t).
                   - Thickening outward (+normal): centers of curvature outside solid (kn > 0) shrink (R -> R - t).
                   - Symmetric ('both'): both sides shrink by t/2 (or check against full target_thickness_mm). */
                int opposes_offset = 1;
                if (signs[ki] != 0) {
                    if (ctx->dir_mode == 0)      opposes_offset = (signs[ki] < 0);
                    else if (ctx->dir_mode == 1) opposes_offset = (signs[ki] > 0);
                    else                         opposes_offset = 1;
                }

                if (opposes_offset) {
                    if (r_mm < ctx->min_concave_radius_mm) {
                        ctx->min_concave_radius_mm = r_mm;
                        ctx->critical_surface_id = surf_id;
                        if (has_xyz) {
                            ctx->critical_pt_mm[0] = xyz[0] * ctx->len_to_mm;
                            ctx->critical_pt_mm[1] = xyz[1] * ctx->len_to_mm;
                            ctx->critical_pt_mm[2] = xyz[2] * ctx->len_to_mm;
                        }
                    }
                    if (r_mm < surf_min_lim_r) {
                        surf_min_lim_r = r_mm;
                        if (has_xyz) {
                            surf_crit_pt[0] = xyz[0] * ctx->len_to_mm;
                            surf_crit_pt[1] = xyz[1] * ctx->len_to_mm;
                            surf_crit_pt[2] = xyz[2] * ctx->len_to_mm;
                        }
                    }
                } else {
                    if (r_mm < ctx->min_convex_radius_mm)
                        ctx->min_convex_radius_mm = r_mm;
                }
            }
        }
    }

    double eff_thick = (ctx->dir_mode == 2) ? (0.5 * ctx->target_thickness_mm) : ctx->target_thickness_mm;
    if (surf_min_lim_r <= 1.25 * eff_thick && ctx->risky_count < PSS_MAX_RISKY) {
        pss_risky_surf_t *rs = &ctx->risky[ctx->risky_count++];
        rs->surface_id = surf_id;
        rs->srf_type = stype;
        rs->min_radius_mm = surf_min_lim_r;
        memcpy(rs->critical_pt_mm, surf_crit_pt, sizeof(surf_crit_pt));
        rs->is_fail = (surf_min_lim_r <= eff_thick + 1e-6) ? 1 : 0;
    }
}

static ProError pss_shell_surf_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status == PRO_TK_NO_ERROR)
        pss_eval_single_surface(surf, (pss_shell_check_ctx_t *)app_data);
    return PRO_TK_NO_ERROR;
}

static ProError pss_shell_quilt_surf_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status == PRO_TK_NO_ERROR)
        pss_eval_single_surface(surf, (pss_shell_check_ctx_t *)app_data);
    return PRO_TK_NO_ERROR;
}

static ProError pss_shell_quilt_visit(ProQuilt quilt, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ProBoolean is_bkp = PRO_B_FALSE, is_int = PRO_B_FALSE;
    if (ProQuiltIsBackupgeometry(quilt, &is_bkp) == PRO_TK_NO_ERROR && is_bkp == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    if (ProQuiltIsInternal(quilt, &is_int) == PRO_TK_NO_ERROR && is_int == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    ProQuiltSurfaceVisit(quilt, pss_shell_quilt_surf_visit, NULL, app_data);
    return PRO_TK_NO_ERROR;
}

static void op_surface_check_shellability(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = pss_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    double target_thickness_mm = 0.0;
    if (!jobj_get_double(req, "target_thickness_mm", &target_thickness_mm) || target_thickness_mm <= 0.0) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "surface_check_shellability requires target_thickness_mm > 0.");
        return;
    }

    const char *dir_str = "inward";
    jobj_get_string(req, "shell_direction", &dir_str);
    int dir_mode = 0;
    if (_stricmp(dir_str, "inward") == 0) dir_mode = 0;
    else if (_stricmp(dir_str, "outward") == 0) dir_mode = 1;
    else if (_stricmp(dir_str, "both") == 0) dir_mode = 2;
    else {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "shell_direction must be inward, outward, or both.");
        return;
    }

    int uv_samples = 9;
    jobj_get_int(req, "uv_samples", &uv_samples);
    if (uv_samples < 3) uv_samples = 3;
    if (uv_samples > 31) uv_samples = 31;

    double len_to_mm = 1.0;
    char unit_name[64] = {0};
    pss_get_len_to_mm((ProMdl)solid, &len_to_mm, unit_name, sizeof(unit_name));

    pss_shell_check_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.solid = solid;
    ctx.len_to_mm = len_to_mm;
    ctx.target_thickness_mm = target_thickness_mm;
    ctx.dir_mode = dir_mode;
    ctx.uv_samples = uv_samples;
    ctx.min_concave_radius_mm = 1e12;
    ctx.min_convex_radius_mm = 1e12;
    ctx.min_overall_radius_mm = 1e12;
    ctx.critical_surface_id = -1;

    int quilt_id = -1;
    const jval_t *sids = jobj_get(req, "surface_ids");
    if (sids && sids->type == J_ARRAY && sids->u.array.count > 0) {
        for (size_t i = 0; i < sids->u.array.count; ++i) {
            int sid = -1;
            if (!jval_as_int(sids->u.array.items[i], &sid) || sid < 0) {
                pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid surface_id in surface_ids.");
                return;
            }
            ProSurface surf = NULL;
            if (ProSurfaceInit((ProMdl)solid, sid, &surf) != PRO_TK_NO_ERROR || !surf) {
                pss_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Requested surface_id was not found.");
                return;
            }
            pss_eval_single_surface(surf, &ctx);
        }
    } else if (jobj_get_int(req, "quilt_id", &quilt_id) && quilt_id >= 0) {
        ProQuilt qlt = NULL;
        if (ProQuiltInit(solid, quilt_id, &qlt) != PRO_TK_NO_ERROR || !qlt) {
            pss_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Requested quilt_id was not found.");
            return;
        }
        ProQuiltSurfaceVisit(qlt, pss_shell_quilt_surf_visit, NULL, &ctx);
    } else {
        ProSolidBody *bodies = NULL;
        int visited_any_body = 0;
        if (ProSolidBodiesCollect(solid, &bodies) == PRO_TK_NO_ERROR && bodies) {
            int bcount = 0;
            if (ProArraySizeGet((ProArray)bodies, &bcount) == PRO_TK_NO_ERROR) {
                for (int i = 0; i < bcount; ++i) {
                    ProSolidBodyState bst = PRO_BODY_STATE_NONE;
                    if (ProSolidBodyStateGet(&bodies[i], &bst) == PRO_TK_NO_ERROR && bst == PRO_BODY_STATE_ACTIVE) {
                        ProSolidBodySurfaceVisit(&bodies[i], pss_shell_surf_visit, &ctx);
                        visited_any_body = 1;
                    }
                }
            }
            ProArrayFree((ProArray *)&bodies);
        }
        if (!visited_any_body) {
            ProSolidSurfaceVisit(solid, pss_shell_surf_visit, NULL, &ctx);
        }
        ProSolidQuiltVisit(solid, pss_shell_quilt_visit, NULL, &ctx);
    }

    double eff_thick = (dir_mode == 2) ? (0.5 * target_thickness_mm) : target_thickness_mm;
    int has_curv = (ctx.min_concave_radius_mm < 1e11);
    int shellable = (!has_curv || ctx.min_concave_radius_mm > eff_thick + 1e-6) ? 1 : 0;
    double max_safe = has_curv ? (0.95 * ctx.min_concave_radius_mm * (dir_mode == 2 ? 2.0 : 1.0)) : 1e6;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    jb_key(&out, "model", &first); jb_str(&out, model_name);
    jb_key(&out, "shellable", &first); jb_bool(&out, shellable);
    jb_key(&out, "target_thickness_mm", &first); jb_double(&out, target_thickness_mm);
    jb_key(&out, "shell_direction", &first); jb_str(&out, dir_str);
    jb_key(&out, "surfaces_evaluated", &first); jb_int(&out, ctx.surfaces_evaluated);
    jb_key(&out, "uv_samples_evaluated", &first); jb_int(&out, ctx.uv_points_evaluated);
    jb_key(&out, "all_planar", &first); jb_bool(&out, !has_curv && ctx.min_overall_radius_mm >= 1e11);
    if (has_curv) {
        jb_key(&out, "min_concave_radius_mm", &first); jb_double(&out, ctx.min_concave_radius_mm);
        jb_key(&out, "max_safe_thickness_mm", &first); jb_double(&out, max_safe);
        jb_key(&out, "critical_surface_id", &first); jb_int(&out, ctx.critical_surface_id);
        jb_key(&out, "critical_point_mm", &first); jb_vec3(&out, ctx.critical_pt_mm);
    } else {
        jb_key(&out, "min_concave_radius_mm", &first); jb_raw(&out, "null");
        jb_key(&out, "max_safe_thickness_mm", &first); jb_raw(&out, "null");
    }
    if (ctx.min_convex_radius_mm < 1e11) {
        jb_key(&out, "min_convex_radius_mm", &first); jb_double(&out, ctx.min_convex_radius_mm);
    }
    if (ctx.min_overall_radius_mm < 1e11) {
        jb_key(&out, "min_overall_radius_mm", &first); jb_double(&out, ctx.min_overall_radius_mm);
    }

    jb_key(&out, "risky_surfaces", &first);
    jb_char(&out, '[');
    for (int i = 0; i < ctx.risky_count; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int rf = 1;
        jb_key(&out, "surface_id", &rf); jb_int(&out, ctx.risky[i].surface_id);
        jb_key(&out, "surface_type", &rf); jb_str(&out, pss_srf_type_name(ctx.risky[i].srf_type));
        jb_key(&out, "min_radius_mm", &rf); jb_double(&out, ctx.risky[i].min_radius_mm);
        jb_key(&out, "critical_point_mm", &rf); jb_vec3(&out, ctx.risky[i].critical_pt_mm);
        jb_key(&out, "severity", &rf); jb_str(&out, ctx.risky[i].is_fail ? "fail" : "warn");
        jb_char(&out, '}');
    }
    jb_char(&out, ']');
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          2. quilt_thicken_or_solidify (ProThicken.h / ProSolidify.h)      */
/* ========================================================================= */

typedef struct {
    int found;
    int quilt_id;
} pss_first_quilt_ctx_t;

static ProError pss_find_first_quilt_visit(ProQuilt quilt, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ProBoolean is_bkp = PRO_B_FALSE, is_int = PRO_B_FALSE;
    if (ProQuiltIsBackupgeometry(quilt, &is_bkp) == PRO_TK_NO_ERROR && is_bkp == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    if (ProQuiltIsInternal(quilt, &is_int) == PRO_TK_NO_ERROR && is_int == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    int qid = -1;
    if (ProQuiltIdGet(quilt, &qid) == PRO_TK_NO_ERROR && qid >= 0) {
        pss_first_quilt_ctx_t *ctx = (pss_first_quilt_ctx_t *)app_data;
        ctx->found = 1;
        ctx->quilt_id = qid;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static ProError pss_feat_quilt_visit(ProGeomitem *gitem, ProError status, ProAppData app_data)
{
    if (status == PRO_TK_NO_ERROR && gitem && gitem->type == PRO_QUILT) {
        pss_first_quilt_ctx_t *ctx = (pss_first_quilt_ctx_t *)app_data;
        ctx->found = 1;
        ctx->quilt_id = gitem->id;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static void op_quilt_thicken_or_solidify(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = pss_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *operation = "thicken";
    jobj_get_string(req, "operation", &operation);
    int is_thicken = (_stricmp(operation, "thicken") == 0);
    int is_solidify = (_stricmp(operation, "solidify") == 0);
    if (!is_thicken && !is_solidify) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "operation must be 'thicken' or 'solidify'.");
        return;
    }

    const char *mode_str = "protrusion";
    jobj_get_string(req, "mode", &mode_str);
    int feat_type = PRO_FEAT_PROTRUSION;
    int is_cut = 0;
    if (_stricmp(mode_str, "protrusion") == 0) {
        feat_type = PRO_FEAT_PROTRUSION;
    } else if (_stricmp(mode_str, "cut") == 0) {
        feat_type = PRO_FEAT_CUT;
        is_cut = 1;
    } else if (is_solidify && _stricmp(mode_str, "patch") == 0) {
        feat_type = PRO_FEAT_PATCH;
    } else {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid mode for thicken/solidify.");
        return;
    }

    double thickness_mm = 0.0;
    if (is_thicken) {
        if (!jobj_get_double(req, "thickness_mm", &thickness_mm) || thickness_mm <= 0.0) {
            pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "thicken operation requires thickness_mm > 0.");
            return;
        }
    }

    int quilt_id = -1, feat_ref_id = -1;
    if (!jobj_get_int(req, "quilt_id", &quilt_id) || quilt_id < 0) {
        if (jobj_get_int(req, "feature_id", &feat_ref_id) && feat_ref_id >= 0) {
            ProFeature qfeat;
            if (ProFeatureInit(solid, feat_ref_id, &qfeat) == PRO_TK_NO_ERROR) {
                pss_first_quilt_ctx_t qctx = {0, -1};
                ProFeatureGeomitemVisit(&qfeat, PRO_QUILT, pss_feat_quilt_visit, NULL, &qctx);
                if (qctx.found) quilt_id = qctx.quilt_id;
            }
        }
        if (quilt_id < 0) {
            pss_first_quilt_ctx_t qctx = {0, -1};
            ProSolidQuiltVisit(solid, pss_find_first_quilt_visit, NULL, &qctx);
            if (qctx.found) quilt_id = qctx.quilt_id;
        }
    }
    if (quilt_id < 0) {
        pss_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "No user quilt found on part for thicken/solidify.");
        return;
    }

    ProModelitem qitem;
    st = ProModelitemInit((ProMdl)solid, quilt_id, PRO_QUILT, &qitem);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("reference", st, 0, "Failed to initialize ProQuilt reference.");
        return;
    }

    const char *side_str = "side_one";
    jobj_get_string(req, "side", &side_str);

    const char *name_utf8 = NULL;
    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &name_utf8) && *name_utf8) {
        if (!pss_utf8_to_wide(name_utf8, wname, PRO_NAME_SIZE) || !valid_name(wname, PRO_NAME_SIZE - 1)) {
            pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm((ProMdl)solid, &len_to_mm, NULL, 0);
    double vol_before = 0.0;
    pss_read_volume_mm3(solid, len_to_mm, &vol_before, NULL);

    ProElement tree = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (is_thicken) {
        int side_opt = PRO_THICKEN_SIDE_ONE;
        if (_stricmp(side_str, "side_two") == 0) side_opt = PRO_THICKEN_SIDE_TWO;
        else if (_stricmp(side_str, "both_sides") == 0) side_opt = PRO_THICKEN_BOTH_SIDES;

        const char *offs_str = "normal_to_surface";
        jobj_get_string(req, "offset_method", &offs_str);
        int offs_opt = (_stricmp(offs_str, "auto_scale") == 0)
            ? PRO_OFFS_METH_AUTOSCALE : PRO_OFFS_METH_NORMTOSURF;

        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, feat_type);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_FORM, PRO_USE_SURFS);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEAT_FORM_ALWAYS_THIN, PRO_THIN);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(tree, PRO_E_STD_USEQLT_QLT, &qitem);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_THICKEN_TYPE, feat_type);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_STD_USEQLT_SIDE, side_opt);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_double(tree, PRO_E_THICKNESS, thickness_mm / len_to_mm);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_SRF_OFFS_METHOD, offs_opt);
        if (st == PRO_TK_NO_ERROR && has_name) st = pss_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    } else {
        int side_opt = (_stricmp(side_str, "side_two") == 0)
            ? PRO_SOLIDIFY_SIDE_TWO : PRO_SOLIDIFY_SIDE_ONE;
        int form_val = (feat_type == PRO_FEAT_PATCH) ? PRO_NOTYPE : PRO_USE_SURFS;
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, feat_type);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_FORM, form_val);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(tree, PRO_E_PATCH_QUILT, &qitem);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_PATCH_TYPE, feat_type);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_PATCH_MATERIAL_SIDE, side_opt);
        if (st == PRO_TK_NO_ERROR && has_name) st = pss_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR) {
        st = pss_create_feature_opts(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    }
    if (tree) ProElementFree(&tree);

    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error_ex(is_thicken ? "quilt_thicken" : "quilt_solidify", st, 0,
                          "Failed to create thicken/solidify feature from quilt.", &errors, -1, NULL, 0);
        return;
    }

    pss_receipt_t receipt;
    if (!pss_verify_receipt(solid, &feat, len_to_mm, vol_before, (feat_type == PRO_FEAT_PROTRUSION), &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    pss_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "operation", &first); jb_str(&out, is_thicken ? "thicken" : "solidify");
    jb_key(&out, "mode", &first); jb_str(&out, mode_str);
    jb_key(&out, "quilt_id", &first); jb_int(&out, quilt_id);
    if (is_thicken) {
        jb_key(&out, "thickness_mm", &first); jb_double(&out, thickness_mm);
    }
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          3. FMX Primitives: fmx_offset_surfaces & fmx_move_surfaces       */
/* ========================================================================= */

static int pss_parse_surf_ids(const jval_t *req, const char *key, int *ids_out, int *count_out)
{
    *count_out = 0;
    const jval_t *arr = jobj_get(req, key);
    if (!arr || arr->type != J_ARRAY || arr->u.array.count == 0 || arr->u.array.count > PSS_MAX_SURFS)
        return 0;
    for (size_t i = 0; i < arr->u.array.count; ++i) {
        int id = -1;
        if (!jval_as_int(arr->u.array.items[i], &id) || id < 0)
            return 0;
        ids_out[i] = id;
    }
    *count_out = (int)arr->u.array.count;
    return 1;
}

static ProError pss_build_surf_collection(ProSolid solid, const int *surf_ids, int count, ProCollection *coll_out)
{
    *coll_out = NULL;
    ProCollection coll = NULL;
    ProSrfcollinstr instr = NULL;
    ProError st = ProSrfcollectionAlloc(&coll);
    if (st == PRO_TK_NO_ERROR) st = ProSrfcollinstrAlloc(PRO_SURFCOLL_SINGLE_SURF, PRO_B_FALSE, &instr);
    if (st == PRO_TK_NO_ERROR) st = ProSrfcollinstrIncludeSet(instr, PRO_B_TRUE);
    for (int i = 0; st == PRO_TK_NO_ERROR && i < count; ++i) {
        ProModelitem item;
        ProSelection sel = NULL;
        ProReference ref = NULL;
        ProSrfcollref sref = NULL;
        st = ProModelitemInit((ProMdl)solid, surf_ids[i], PRO_SURFACE, &item);
        if (st == PRO_TK_NO_ERROR) st = ProSelectionAlloc(NULL, &item, &sel);
        if (st == PRO_TK_NO_ERROR) st = ProSelectionToReference(sel, &ref);
        if (st == PRO_TK_NO_ERROR) st = ProSrfcollrefAlloc(PRO_SURFCOLL_REF_SINGLE, ref, &sref);
        if (st == PRO_TK_NO_ERROR) st = ProSrfcollinstrReferenceAdd(instr, sref);
        if (st != PRO_TK_NO_ERROR && sref) ProSrfcollrefFree(sref);
        if (ref) ProReferenceFree(ref);
        if (sel) ProSelectionFree(&sel);
    }
    if (st == PRO_TK_NO_ERROR) st = ProSrfcollectionInstructionAdd(coll, instr);
    if (st != PRO_TK_NO_ERROR && instr) ProSrfcollinstrFree(instr);
    if (st != PRO_TK_NO_ERROR && coll) {
        ProCollectionFree(&coll);
        coll = NULL;
    }
    *coll_out = coll;
    return st;
}

static void op_fmx_offset_surfaces(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = pss_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int surf_ids[PSS_MAX_SURFS];
    int n_surfs = 0;
    if (!pss_parse_surf_ids(req, "surface_ids", surf_ids, &n_surfs)) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "fmx_offset_surfaces requires a non-empty surface_ids array.");
        return;
    }

    double offset_mm = 0.0;
    if (!jobj_get_double(req, "offset_mm", &offset_mm) || !isfinite(offset_mm) || fabs(offset_mm) < 1e-6) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "fmx_offset_surfaces requires a nonzero finite offset_mm.");
        return;
    }

    int attach_geom = 1, recreate_rounds = 1, propagate_tangency = 1, flip_dir = 0;
    jobj_get_bool(req, "attach_geometry", &attach_geom);
    jobj_get_bool(req, "recreate_rounds", &recreate_rounds);
    jobj_get_bool(req, "propagate_tangency", &propagate_tangency);
    jobj_get_bool(req, "flip_direction", &flip_dir);

    const char *name_utf8 = NULL;
    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &name_utf8) && *name_utf8) {
        if (!pss_utf8_to_wide(name_utf8, wname, PRO_NAME_SIZE) || !valid_name(wname, PRO_NAME_SIZE - 1)) {
            pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm((ProMdl)solid, &len_to_mm, NULL, 0);
    double vol_before = 0.0;
    pss_read_volume_mm3(solid, len_to_mm, &vol_before, NULL);

    ProCollection surf_coll = NULL;
    st = pss_build_surf_collection(solid, surf_ids, n_surfs, &surf_coll);
    if (st != PRO_TK_NO_ERROR || !surf_coll) {
        pss_emit_error("reference", st, 0, "Could not build surface collection from surface_ids.");
        return;
    }

    int dir_opt = PRO_FLXOGF_DIR_NORMAL;
    double abs_off_model = fabs(offset_mm) / len_to_mm;
    if ((offset_mm < 0.0) ^ (flip_dir != 0)) {
        dir_opt = PRO_FLXOGF_DIR_FLIP;
    }

    ProElement tree = NULL, flx_opts = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_FLX_OGF);
    if (st == PRO_TK_NO_ERROR && has_name) st = pss_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_collection(tree, PRO_E_STD_SURF_COLLECTION_APPL, surf_coll);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_double(tree, PRO_E_OGF_OFFSET_VAL, abs_off_model);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_OGF_DIR_OPT, dir_opt);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(tree, PRO_E_FLEX_OPTS_CMPND, &flx_opts);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_TRF_SEL_ATT_GEOM, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_ATTACH_GEOM, attach_geom ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_CR_RND_GEOM, recreate_rounds ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_PROPAGATE_TANGENCY, propagate_tangency ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_DFLT_CONDITIONS, PRO_FLEXMODEL_OPT_YES);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_MAINTAIN_TOPO, PRO_FLEXMODEL_OPT_NO);

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR) {
        st = pss_create_feature_opts(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    }
    if (tree) ProElementFree(&tree);
    if (surf_coll) ProCollectionFree(&surf_coll);

    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error_ex("fmx_offset", st, 0,
                          "Flexible Modeling Offset Geometry (PRO_FEAT_FLX_OGF) failed.", &errors, -1, NULL, 0);
        return;
    }

    pss_receipt_t receipt;
    if (!pss_verify_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    pss_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "offset_mm", &first); jb_double(&out, offset_mm);
    jb_key(&out, "surface_count", &first); jb_int(&out, n_surfs);
    jb_key(&out, "propagate_tangency", &first); jb_bool(&out, propagate_tangency);
    jb_key(&out, "recreate_rounds", &first); jb_bool(&out, recreate_rounds);
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

static ProError pss_add_d3_move(ProElement moves_arr, int move_type, double val)
{
    ProElement mv = NULL;
    ProError st = pss_elem_add_compound(moves_arr, PRO_E_D3ELEM_MOVE, &mv);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(mv, PRO_E_D3ELEM_MOVE_TYPE, move_type);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_double(mv, PRO_E_D3ELEM_MOVE_VALUE, val);
    return st;
}

static void op_fmx_move_surfaces(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = pss_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int surf_ids[PSS_MAX_SURFS];
    int n_surfs = 0;
    if (!pss_parse_surf_ids(req, "surface_ids", surf_ids, &n_surfs)) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "fmx_move_surfaces requires a non-empty surface_ids array.");
        return;
    }

    double tr[3] = {0.0, 0.0, 0.0};
    double rot[3] = {0.0, 0.0, 0.0};
    const jval_t *tr_val = jobj_get(req, "translation_mm");
    if (tr_val && tr_val->type == J_ARRAY && tr_val->u.array.count == 3) {
        for (int i = 0; i < 3; ++i) {
            if (!jval_as_double(tr_val->u.array.items[i], &tr[i]) || !isfinite(tr[i])) {
                pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid translation_mm [dx, dy, dz].");
                return;
            }
        }
    }
    const jval_t *rot_val = jobj_get(req, "rotation_deg");
    if (rot_val && rot_val->type == J_ARRAY && rot_val->u.array.count == 3) {
        for (int i = 0; i < 3; ++i) {
            if (!jval_as_double(rot_val->u.array.items[i], &rot[i]) || !isfinite(rot[i])) {
                pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid rotation_deg [rx, ry, rz].");
                return;
            }
        }
    }

    if (fabs(tr[0]) < 1e-7 && fabs(tr[1]) < 1e-7 && fabs(tr[2]) < 1e-7 &&
        fabs(rot[0]) < 1e-7 && fabs(rot[1]) < 1e-7 && fabs(rot[2]) < 1e-7) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Provide a nonzero translation_mm or rotation_deg.");
        return;
    }

    int attach_geom = 1, recreate_rounds = 1, propagate_tangency = 1, keep_orig = 0;
    jobj_get_bool(req, "attach_geometry", &attach_geom);
    jobj_get_bool(req, "recreate_rounds", &recreate_rounds);
    jobj_get_bool(req, "propagate_tangency", &propagate_tangency);
    jobj_get_bool(req, "keep_original", &keep_orig);

    const char *name_utf8 = NULL;
    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &name_utf8) && *name_utf8) {
        if (!pss_utf8_to_wide(name_utf8, wname, PRO_NAME_SIZE) || !valid_name(wname, PRO_NAME_SIZE - 1)) {
            pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm((ProMdl)solid, &len_to_mm, NULL, 0);
    double vol_before = 0.0;
    pss_read_volume_mm3(solid, len_to_mm, &vol_before, NULL);

    ProCollection surf_coll = NULL;
    st = pss_build_surf_collection(solid, surf_ids, n_surfs, &surf_coll);
    if (st != PRO_TK_NO_ERROR || !surf_coll) {
        pss_emit_error("reference", st, 0, "Could not build surface collection from surface_ids.");
        return;
    }

    int excl_ids[PSS_MAX_SURFS];
    int n_excl = 0;
    ProCollection excl_coll = NULL;
    if (pss_parse_surf_ids(req, "exclude_surface_ids", excl_ids, &n_excl) && n_excl > 0) {
        pss_build_surf_collection(solid, excl_ids, n_excl, &excl_coll);
    }

    /* Locate part CSYS so [dx, dy, dz] & [rx, ry, rz] apply in exact part coordinates */
    pss_csys_ctx_t cctx;
    memset(&cctx, 0, sizeof(cctx));
    cctx.solid = solid;
    ProSolidCsysVisit(solid, pss_find_csys_visit, NULL, &cctx);

    ProElement tree = NULL, moved_geom = NULL, excl_geom = NULL, d3_sets = NULL, d3_set = NULL, d3_moves = NULL, flx_opts = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_FLEXMOVE);
    if (st == PRO_TK_NO_ERROR && has_name) st = pss_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(tree, PRO_E_FLEXMOVE_MOVED_GEOMETRY, &moved_geom);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_collection(moved_geom, PRO_E_STD_SURF_COLLECTION_APPL, surf_coll);
    if (st == PRO_TK_NO_ERROR && excl_coll) {
        st = pss_elem_add_compound(moved_geom, PRO_E_FLEXMOVE_EXCLUDED_GEOMETRY, &excl_geom);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_collection(excl_geom, PRO_E_STD_SURF_COLLECTION_APPL, excl_coll);
    }
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FLEXMOVE_DEFINE_METHOD, PRO_FLEXMOVE_DEF_METHOD_3D_DRAG);

    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(tree, PRO_E_D3ELEM_SETS, &d3_sets);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(d3_sets, PRO_E_D3ELEM_SET, &d3_set);
    if (st == PRO_TK_NO_ERROR && cctx.found) {
        st = pss_elem_add_item_ref(d3_set, PRO_E_D3ELEM_PLACEMENT_REFERENCE, &cctx.gitem);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(d3_set, PRO_E_D3ELEM_ORIENTATION_REFERENCE, &cctx.gitem);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(d3_set, PRO_E_D3ELEM_LOCATION, PRO_D3_LOCATION_FIXED);
    } else if (st == PRO_TK_NO_ERROR) {
        st = pss_elem_add_int(d3_set, PRO_E_D3ELEM_LOCATION, PRO_D3_LOCATION_MOVING);
    }
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(d3_set, PRO_E_D3ELEM_MOVES, &d3_moves);
    if (st == PRO_TK_NO_ERROR && fabs(tr[0]) >= 1e-7) st = pss_add_d3_move(d3_moves, PRO_D3_MOVE_TYPE_XMOVE, tr[0] / len_to_mm);
    if (st == PRO_TK_NO_ERROR && fabs(tr[1]) >= 1e-7) st = pss_add_d3_move(d3_moves, PRO_D3_MOVE_TYPE_YMOVE, tr[1] / len_to_mm);
    if (st == PRO_TK_NO_ERROR && fabs(tr[2]) >= 1e-7) st = pss_add_d3_move(d3_moves, PRO_D3_MOVE_TYPE_ZMOVE, tr[2] / len_to_mm);

    const int rtypes[3] = {PRO_D3_MOVE_TYPE_XROTATE, PRO_D3_MOVE_TYPE_YROTATE, PRO_D3_MOVE_TYPE_ZROTATE};
    for (int i = 0; st == PRO_TK_NO_ERROR && i < 3; ++i) {
        if (fabs(rot[i]) >= 1e-7) {
            double ang = fmod(rot[i], 360.0);
            if (ang < 0.0) ang += 360.0;
            st = pss_add_d3_move(d3_moves, rtypes[i], ang);
        }
    }

    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(tree, PRO_E_FLEX_OPTS_CMPND, &flx_opts);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_TRF_SEL_ATT_GEOM, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_ATTACH_GEOM, attach_geom ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_CR_RND_GEOM, recreate_rounds ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_KEEP_ORIG_GEOM, keep_orig ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_PROPAGATE_TANGENCY, propagate_tangency ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_DFLT_CONDITIONS, PRO_FLEXMODEL_OPT_YES);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_MAINTAIN_TOPO, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(flx_opts, PRO_E_FLEX_PULL_OPTION, PRO_FLEXMODEL_PULL_NONE);

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR) {
        st = pss_create_feature_opts(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    }
    if (tree) ProElementFree(&tree);
    if (surf_coll) ProCollectionFree(&surf_coll);
    if (excl_coll) ProCollectionFree(&excl_coll);

    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error_ex("fmx_move", st, 0,
                          "Flexible Modeling Move (PRO_FEAT_FLEXMOVE) failed.", &errors, -1, NULL, 0);
        return;
    }

    pss_receipt_t receipt;
    if (!pss_verify_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    pss_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "translation_mm", &first); jb_vec3(&out, tr);
    jb_key(&out, "rotation_deg", &first); jb_vec3(&out, rot);
    jb_key(&out, "surface_count", &first); jb_int(&out, n_surfs);
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          4. Native Sheetmetal Primitives & Flat Pattern Laser DXF         */
/* ========================================================================= */

typedef struct {
    int found;
    ProModelitem item;
} pss_first_geom_ctx_t;

static ProError pss_capture_first_geom(ProGeomitem *gitem, ProError status, ProAppData app_data)
{
    if (status == PRO_TK_NO_ERROR) {
        pss_first_geom_ctx_t *ctx = (pss_first_geom_ctx_t *)app_data;
        ctx->item = *gitem;
        ctx->found = 1;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    const char *target_name;
    int found;
    ProModelitem item;
} pss_find_dtm_ctx_t;

static ProError pss_find_dtm_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    if (ProFeatureStatusGet(feat, &fst) != PRO_TK_NO_ERROR || fst != PRO_FEAT_ACTIVE)
        return PRO_TK_NO_ERROR;
    ProFeattype ftype = 0;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR || ftype != PRO_FEAT_DATUM)
        return PRO_TK_NO_ERROR;

    pss_find_dtm_ctx_t *ctx = (pss_find_dtm_ctx_t *)app_data;
    char fname[PRO_NAME_SIZE * 4] = {0};
    pss_get_item_name_utf8((ProModelitem *)feat, fname, sizeof(fname));
    pss_first_geom_ctx_t gctx = {0};
    ProFeatureGeomitemVisit(feat, PRO_SURFACE, pss_capture_first_geom, NULL, &gctx);
    if (!gctx.found)
        return PRO_TK_NO_ERROR;

    int matched = (_stricmp(fname, ctx->target_name) == 0);
    if (!matched) {
        char gname[PRO_NAME_SIZE * 4] = {0};
        pss_get_item_name_utf8(&gctx.item, gname, sizeof(gname));
        matched = (_stricmp(gname, ctx->target_name) == 0);
    }
    if (matched) {
        ctx->found = 1;
        ctx->item = gctx.item;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static int pss_find_datum_plane(ProSolid solid, const char *name, ProModelitem *out)
{
    pss_find_dtm_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.target_name = name;
    ProSolidFeatVisit(solid, pss_find_dtm_visit, NULL, &ctx);
    if (ctx.found) {
        *out = ctx.item;
        return 1;
    }
    return 0;
}

static ProError pss_create_default_datum(ProSolid solid, ProDtmplnConstrType def_type, const wchar_t *name)
{
    ProElement tree = NULL, constrs = NULL, constr = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM);
    if (st == PRO_TK_NO_ERROR && name) st = pss_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, name);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(tree, PRO_E_DTMPLN_CONSTRAINTS, &constrs);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(constrs, PRO_E_DTMPLN_CONSTRAINT, &constr);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(constr, PRO_E_DTMPLN_CONSTR_TYPE, (int)def_type);
    ProFeature feat;
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = pss_create_feature_opts(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);
    return st;
}

static void pss_switch_to_mmns(ProMdl mdl)
{
    ProUnitsystem *systems = NULL;
    if (ProMdlUnitsystemsCollect(mdl, &systems) != PRO_TK_NO_ERROR || !systems)
        return;
    int count = 0;
    if (ProArraySizeGet((ProArray)systems, &count) == PRO_TK_NO_ERROR) {
        int chosen = -1;
        for (int i = 0; i < count; ++i) {
            ProUnititem lunit;
            if (ProUnitsystemUnitGet(&systems[i], PRO_UNITTYPE_LENGTH, &lunit) == PRO_TK_NO_ERROR) {
                ProName uname = {0};
                if (ProUnitNameGet(&lunit, uname) == PRO_TK_NO_ERROR && _wcsicmp(uname, L"mm") == 0) {
                    chosen = i;
                    if (wcsstr(systems[i].name, L"mmNs") || wcsstr(systems[i].name, L"mmns"))
                        break;
                }
            }
        }
        if (chosen >= 0) {
            ProMdlPrincipalunitsystemSet(mdl, &systems[chosen], PRO_UNITCONVERT_SAME_DIMS, PRO_B_TRUE, PRO_VALUE_UNUSED);
        }
    }
    ProArrayFree((ProArray *)&systems);
}

static int pss_find_creo_template(const wchar_t *rel_name, wchar_t *full_out, size_t cap)
{
    wchar_t comm[MAX_PATH] = {0};
    DWORD n = GetEnvironmentVariableW(L"PRO_COMM_MSG_EXE", comm, MAX_PATH);
    if (n > 0 && n < MAX_PATH) {
        /* <Common Files>\x86e_win64\obj\pro_comm_msg.exe -> 3 levels up is <Common Files> */
        wchar_t buf[MAX_PATH];
        wcscpy_s(buf, MAX_PATH, comm);
        for (int k = 0; k < 3; ++k) {
            wchar_t *sl = wcsrchr(buf, L'\\');
            if (!sl) sl = wcsrchr(buf, L'/');
            if (sl) *sl = L'\0';
        }
        swprintf_s(full_out, cap, L"%s\\templates\\%s", buf, rel_name);
        if (GetFileAttributesW(full_out) != INVALID_FILE_ATTRIBUTES)
            return 1;
    }
    const wchar_t *drives[] = {L"G:", L"C:", L"D:", L"E:", L"F:"};
    for (size_t di = 0; di < sizeof(drives) / sizeof(drives[0]); ++di) {
        swprintf_s(full_out, cap, L"%s\\Program Files\\PTC\\Creo 13.4.0.0\\Common Files\\templates\\%s", drives[di], rel_name);
        if (GetFileAttributesW(full_out) != INVALID_FILE_ATTRIBUTES)
            return 1;
    }
    return 0;
}

static ProError pss_ensure_sheetmetal_part(ProSolid part)
{
    ProMdlsubtype subtype = PROMDLSTYPE_NONE;
    if (ProMdlSubtypeGet((ProMdl)part, &subtype) == PRO_TK_NO_ERROR &&
        subtype == PROMDLSTYPE_PART_SHEETMETAL) {
        return PRO_TK_NO_ERROR;
    }

    /* Convert empty solid body to sheetmetal via PRO_DTM_SRF_EMPTY_BODY_CONV (ProSmtDrvSurf.h) */
    ProSolidBody def_body;
    if (ProSolidDefaultBodyGet(part, &def_body) != PRO_TK_NO_ERROR)
        return PRO_TK_BAD_CONTEXT;
    ProModelitem bitem;
    ProError st = ProModelitemInit((ProMdl)part, def_body.id, PRO_BODY, &bitem);
    if (st != PRO_TK_NO_ERROR)
        return st;

    ProElement tree = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_DTM_SRF_TYPE, PRO_DTM_SRF_EMPTY_BODY_CONV);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(tree, PRO_E_SMT_CONV_BODY, &bitem);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_SMT_NEW_BODY_LINKED, PRO_B_TRUE);

    ProFeature feat;
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = pss_create_feature_opts(part, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);
    if (st == PRO_TK_NO_ERROR)
        ProSolidRegenerate(part, PRO_REGEN_NO_RESOLVE_MODE);
    return st;
}

typedef enum {
    PSS_SEC_RECT = 0,
    PSS_SEC_CIRCLE,
    PSS_SEC_POLY
} pss_sec_kind_t;

typedef struct {
    pss_sec_kind_t kind;
    double cx, cy, radius;
    int n_pts;
    double pts[PSS_MAX_POLY_PTS][2];
} pss_sec_spec_t;

static int pss_parse_pt2(const jval_t *v, double out[2])
{
    if (!v || v->type != J_ARRAY || v->u.array.count != 2)
        return 0;
    return jval_as_double(v->u.array.items[0], &out[0]) &&
           jval_as_double(v->u.array.items[1], &out[1]) &&
           isfinite(out[0]) && isfinite(out[1]);
}

static int pss_parse_section(const jval_t *sec, double len_to_mm, pss_sec_spec_t *out, const char **err_msg)
{
    memset(out, 0, sizeof(*out));
    double inv = 1.0 / len_to_mm;
    if (!sec || sec->type != J_OBJECT) {
        *err_msg = "Missing section object.";
        return 0;
    }
    const char *kind = NULL;
    if (!jobj_get_string(sec, "kind", &kind)) {
        *err_msg = "section.kind is required.";
        return 0;
    }
    if (strcmp(kind, "rectangle") == 0) {
        out->kind = PSS_SEC_RECT;
        double a[2], b[2], w = 0.0, h = 0.0, c[2] = {0.0, 0.0};
        const jval_t *ca = jobj_get(sec, "corner_a_mm");
        const jval_t *cb = jobj_get(sec, "corner_b_mm");
        if (ca && cb) {
            if (!pss_parse_pt2(ca, a) || !pss_parse_pt2(cb, b)) {
                *err_msg = "Invalid rectangle corner_a_mm/corner_b_mm.";
                return 0;
            }
        } else if (jobj_get_double(sec, "width_mm", &w) && jobj_get_double(sec, "height_mm", &h) && w > 1e-6 && h > 1e-6) {
            const jval_t *cv = jobj_get(sec, "center_mm");
            if (cv && !pss_parse_pt2(cv, c)) {
                *err_msg = "Invalid rectangle center_mm.";
                return 0;
            }
            a[0] = c[0] - 0.5 * w; a[1] = c[1] - 0.5 * h;
            b[0] = c[0] + 0.5 * w; b[1] = c[1] + 0.5 * h;
        } else {
            *err_msg = "Rectangle requires corner_a_mm/corner_b_mm or positive width_mm/height_mm.";
            return 0;
        }
        double minx = (a[0] < b[0] ? a[0] : b[0]) * inv;
        double maxx = (a[0] < b[0] ? b[0] : a[0]) * inv;
        double miny = (a[1] < b[1] ? a[1] : b[1]) * inv;
        double maxy = (a[1] < b[1] ? b[1] : a[1]) * inv;
        if (fabs(maxx - minx) < 1e-6 || fabs(maxy - miny) < 1e-6) {
            *err_msg = "Rectangle must have nonzero width and height.";
            return 0;
        }
        out->n_pts = 4;
        out->pts[0][0] = minx; out->pts[0][1] = miny;
        out->pts[1][0] = maxx; out->pts[1][1] = miny;
        out->pts[2][0] = maxx; out->pts[2][1] = maxy;
        out->pts[3][0] = minx; out->pts[3][1] = maxy;
        return 1;
    }
    if (strcmp(kind, "circle") == 0) {
        out->kind = PSS_SEC_CIRCLE;
        double c[2] = {0.0, 0.0}, r = 0.0, d = 0.0;
        const jval_t *cv = jobj_get(sec, "center_mm");
        if (cv && !pss_parse_pt2(cv, c)) {
            *err_msg = "Invalid circle center_mm.";
            return 0;
        }
        if (jobj_get_double(sec, "radius_mm", &r) && r > 1e-6) {
            /* ok */
        } else if (jobj_get_double(sec, "diameter_mm", &d) && d > 1e-6) {
            r = 0.5 * d;
        } else {
            *err_msg = "Circle requires positive radius_mm or diameter_mm.";
            return 0;
        }
        out->cx = c[0] * inv;
        out->cy = c[1] * inv;
        out->radius = r * inv;
        return 1;
    }
    if (strcmp(kind, "polygon") == 0 || strcmp(kind, "polyline") == 0) {
        out->kind = PSS_SEC_POLY;
        const jval_t *pts = jobj_get(sec, "points_mm");
        if (!pts || pts->type != J_ARRAY || pts->u.array.count < 3 || pts->u.array.count > PSS_MAX_POLY_PTS) {
            *err_msg = "Polygon/polyline requires points_mm with >= 3 vertices.";
            return 0;
        }
        int n = (int)pts->u.array.count;
        for (int i = 0; i < n; ++i) {
            double p[2];
            if (!pss_parse_pt2(pts->u.array.items[i], p)) {
                *err_msg = "Invalid 2D point in points_mm.";
                return 0;
            }
            out->pts[i][0] = p[0] * inv;
            out->pts[i][1] = p[1] * inv;
        }
        if (hypot(out->pts[n - 1][0] - out->pts[0][0], out->pts[n - 1][1] - out->pts[0][1]) < 1e-6)
            --n;
        if (n < 3) {
            *err_msg = "Polygon requires >= 3 distinct vertices.";
            return 0;
        }
        out->n_pts = n;
        return 1;
    }
    *err_msg = "Unsupported section.kind.";
    return 0;
}

static ProError pss_populate_and_solve_section(ProSection sec, const pss_sec_spec_t *spec)
{
    ProBoolean im_mode = PRO_B_FALSE;
    if (ProSectionIntentManagerModeGet(sec, &im_mode) == PRO_TK_NO_ERROR && im_mode == PRO_B_TRUE)
        ProSectionIntentManagerModeSet(sec, PRO_B_FALSE);

    ProError st = PRO_TK_NO_ERROR;
    if (spec->kind == PSS_SEC_CIRCLE) {
        Pro2dCircledef circ;
        memset(&circ, 0, sizeof(circ));
        circ.type = PRO_2D_CIRCLE;
        circ.center[0] = spec->cx;
        circ.center[1] = spec->cy;
        circ.radius = spec->radius;
        int ent_id = -1;
        st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&circ, &ent_id);
    } else {
        for (int i = 0; i < spec->n_pts && st == PRO_TK_NO_ERROR; ++i) {
            int j = (i + 1) % spec->n_pts;
            Pro2dLinedef line;
            memset(&line, 0, sizeof(line));
            line.type = PRO_2D_LINE;
            line.end1[0] = spec->pts[i][0];
            line.end1[1] = spec->pts[i][1];
            line.end2[0] = spec->pts[j][0];
            line.end2[1] = spec->pts[j][1];
            int ent_id = -1;
            st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&line, &ent_id);
        }
    }
    if (st != PRO_TK_NO_ERROR)
        return st;

    ProWSecerror sec_err = NULL;
    ProSecerrorAlloc(&sec_err);
    st = ProSectionAutodim(sec, &sec_err);
    if (st != PRO_TK_NO_ERROR) {
        double min_x = 0.0, min_y = 0.0;
        if (spec->kind == PSS_SEC_CIRCLE) {
            min_x = spec->cx - spec->radius;
            min_y = spec->cy - spec->radius;
        } else if (spec->n_pts > 0) {
            min_x = spec->pts[0][0];
            min_y = spec->pts[0][1];
            for (int i = 1; i < spec->n_pts; ++i) {
                if (spec->pts[i][0] < min_x) min_x = spec->pts[i][0];
                if (spec->pts[i][1] < min_y) min_y = spec->pts[i][1];
            }
        }
        Pro2dCoordSysdef csys;
        memset(&csys, 0, sizeof(csys));
        csys.type = PRO_2D_COORD_SYS;
        csys.pnt[0] = min_x - 17.3;
        csys.pnt[1] = min_y - 23.7;
        int cid = -1;
        ProSectionEntityAdd(sec, (Pro2dEntdef *)&csys, &cid);
        ProSecerrorFree(&sec_err);
        ProSecerrorAlloc(&sec_err);
        st = ProSectionSolveRigid(sec, &sec_err);
        if (st != PRO_TK_NO_ERROR) {
            if (cid >= 0) ProSectionEntityDelete(sec, cid);
            if (ProSectionIntentManagerModeSet(sec, PRO_B_TRUE) == PRO_TK_NO_ERROR &&
                ProSectionIntentManagerModeSet(sec, PRO_B_FALSE) == PRO_TK_NO_ERROR) {
                st = PRO_TK_NO_ERROR;
            }
        }
    }
    if (st == PRO_TK_NO_ERROR) {
        ProSecerrorFree(&sec_err);
        ProSecerrorAlloc(&sec_err);
        st = ProSectionRegenerate(sec, &sec_err);
    }
    if (sec_err) ProSecerrorFree(&sec_err);
    return st;
}

static ProError pss_resolve_plane_and_orient(
    ProSolid part,
    const char *plane_name,
    ProModelitem *sketch_plane,
    ProModelitem *orient_ref
)
{
    const char *pname = (plane_name && *plane_name) ? plane_name : "TOP";
    if (!pss_find_datum_plane(part, pname, sketch_plane))
        return PRO_TK_E_NOT_FOUND;

    const char *cands[3] = {"RIGHT", "FRONT", "TOP"};
    for (int i = 0; i < 3; ++i) {
        if (_stricmp(cands[i], pname) == 0)
            continue;
        if (pss_find_datum_plane(part, cands[i], orient_ref) && orient_ref->id != sketch_plane->id)
            return PRO_TK_NO_ERROR;
    }
    return PRO_TK_E_NOT_FOUND;
}

static void op_smt_part_create_and_flat_wall(const jval_t *req)
{
    const char *model_utf8 = NULL;
    if (!jobj_get_string(req, "model", &model_utf8) && !jobj_get_string(req, "name", &model_utf8)) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "smt_part_create_and_flat_wall requires model or name.");
        return;
    }

    double thickness_mm = 0.0;
    if (!jobj_get_double(req, "thickness_mm", &thickness_mm) || thickness_mm <= 0.0) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "thickness_mm > 0 is required.");
        return;
    }

    ProMdlName stem = {0};
    ProMdlType mtype = PRO_MDL_PART;
    if (!pss_parse_model_spec(model_utf8, stem, &mtype) || mtype != PRO_MDL_PART || wcslen(stem) > 31) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid sheetmetal part name (1-31 alphanumeric/_/- chars).");
        return;
    }

    int create_part = 1;
    jobj_get_bool(req, "create_part", &create_part);
    int display = 1;
    jobj_get_bool(req, "display", &display);

    ProSolid part = NULL;
    int created_new_part = 0;
    ProMdl existing = NULL;
    if (ProMdlnameInit(stem, PRO_MDLFILE_PART, &existing) == PRO_TK_NO_ERROR && existing) {
        part = (ProSolid)existing;
    } else {
        if (!create_part) {
            pss_emit_error("model", PRO_TK_E_NOT_FOUND, 0, "Sheetmetal part not found in session and create_part=false.");
            return;
        }
        wchar_t tmpl_path[MAX_PATH] = {0};
        if (pss_find_creo_template(L"mmns_part_sheetmetal_abs.prt", tmpl_path, MAX_PATH)) {
            ProMdl tmpl_mdl = NULL;
            if (ProMdlFiletypeLoad(tmpl_path, PRO_MDLFILE_PART, PRO_B_FALSE, &tmpl_mdl) == PRO_TK_NO_ERROR && tmpl_mdl) {
                ProMdl copied = NULL;
                if (ProMdlnameCopy(tmpl_mdl, stem, &copied) == PRO_TK_NO_ERROR && copied) {
                    part = (ProSolid)copied;
                    created_new_part = 1;
                }
            }
        }
        if (!part) {
            ProError cst = ProSolidMdlnameCreate(stem, PRO_MDLFILE_PART, &part);
            if (cst != PRO_TK_NO_ERROR || !part) {
                pss_emit_error("part_create", cst, 0, "Failed to create sheetmetal part.");
                return;
            }
            created_new_part = 1;
            pss_switch_to_mmns((ProMdl)part);
        }
    }

    ProModelitem p_tmp;
    if (!pss_find_datum_plane(part, "RIGHT", &p_tmp))
        pss_create_default_datum(part, PRO_DTMPLN_DEF_X, L"RIGHT");
    if (!pss_find_datum_plane(part, "TOP", &p_tmp))
        pss_create_default_datum(part, PRO_DTMPLN_DEF_Y, L"TOP");
    if (!pss_find_datum_plane(part, "FRONT", &p_tmp))
        pss_create_default_datum(part, PRO_DTMPLN_DEF_Z, L"FRONT");

    ProError st = pss_ensure_sheetmetal_part(part);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("smt_init", st, created_new_part, "Failed to initialize sheetmetal subtype on part.");
        return;
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm((ProMdl)part, &len_to_mm, NULL, 0);

    pss_sec_spec_t sec_spec;
    const char *sec_err = NULL;
    if (!pss_parse_section(jobj_get(req, "section"), len_to_mm, &sec_spec, &sec_err)) {
        pss_emit_error("section", PRO_TK_BAD_INPUTS, created_new_part, sec_err ? sec_err : "Invalid 2D profile section.");
        return;
    }

    const char *plane_name = "TOP";
    jobj_get_string(req, "sketch_plane", &plane_name);
    ProModelitem sketch_plane, orient_ref;
    st = pss_resolve_plane_and_orient(part, plane_name, &sketch_plane, &orient_ref);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("reference", st, created_new_part, "Could not resolve sketch_plane datum plane.");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t wfeat[PRO_NAME_SIZE] = {0};
    int has_fname = 0;
    if (jobj_get_string(req, "feature_name", &feat_name_utf8) && *feat_name_utf8) {
        if (pss_utf8_to_wide(feat_name_utf8, wfeat, PRO_NAME_SIZE) && valid_name(wfeat, PRO_NAME_SIZE - 1))
            has_fname = 1;
    }

    double vol_before = 0.0;
    pss_read_volume_mm3(part, len_to_mm, &vol_before, NULL);

    /* Build first unattached sheetmetal flat wall per ProFlatSrf.h Table 4 */
    ProElement init_tree = NULL, sec_elem = NULL, setup_plane = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_FEATURE_FORM, PRO_FLAT);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(init_tree, PRO_E_STD_SECTION, &sec_elem);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(sec_elem, PRO_E_STD_SEC_SETUP_PLANE, &setup_plane);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE, &sketch_plane);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_VIEW_DIR, PRO_SEC_VIEW_DIR_SIDE_ONE);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_DIR, PRO_SEC_ORIENT_DIR_RIGHT);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_REF, &orient_ref);
    if (st == PRO_TK_NO_ERROR && has_fname) st = pss_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, wfeat);
    if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_IS_UNATTACHED_WALL, PRO_B_TRUE);

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR) {
        st = pss_create_feature_opts(part, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, &feat, &errors);
    }
    if (init_tree) ProElementFree(&init_tree);

    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error_ex("smt_flat_wall_init", st, created_new_part,
                          "Failed to initialize sheetmetal flat wall sketch setup.", &errors, -1, NULL, 0);
        return;
    }

    ProElement ext_tree = NULL;
    st = ProFeatureElemtreeExtract(&feat, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
    if (st != PRO_TK_NO_ERROR || !ext_tree) {
        pss_delete_feature_silent(part, feat.id);
        pss_emit_error("smt_flat_wall_extract", st, created_new_part, "Failed to extract flat wall element tree.");
        return;
    }

    ProElement sketcher_elem = NULL;
    ProSection section = NULL;
    int allocated_sec = 0;
    if (pss_elem_get_by_path2(ext_tree, PRO_E_STD_SECTION, PRO_E_SKETCHER, &sketcher_elem) == PRO_TK_NO_ERROR && sketcher_elem) {
        ProAppData ptr = NULL;
        if (ProElementSpecialvalueGet(sketcher_elem, NULL, &ptr) == PRO_TK_NO_ERROR && ptr)
            section = (ProSection)ptr;
    }
    if (!section) {
        st = ProSection2DAlloc(&section);
        if (st == PRO_TK_NO_ERROR) {
            allocated_sec = 1;
            ProElement std_sec = NULL;
            st = pss_elem_get_or_add_compound(ext_tree, PRO_E_STD_SECTION, &std_sec);
            if (st == PRO_TK_NO_ERROR && !sketcher_elem) {
                st = ProElementAlloc(PRO_E_SKETCHER, &sketcher_elem);
                if (st == PRO_TK_NO_ERROR) st = ProElementSpecialvalueSet(sketcher_elem, (ProAppData)section);
                if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(std_sec, NULL, sketcher_elem);
            } else if (st == PRO_TK_NO_ERROR) {
                st = ProElementSpecialvalueSet(sketcher_elem, (ProAppData)section);
            }
        }
    }

    if (st == PRO_TK_NO_ERROR && section) {
        ProIntlist existing_ids = NULL;
        int n_existing = 0;
        ProSectionEntityIdsGet(section, &existing_ids, &n_existing);
        if (existing_ids) ProArrayFree((ProArray *)&existing_ids);
        if (n_existing < 2) {
            ProSelection ref_sel = NULL;
            if (ProSelectionAlloc(NULL, &orient_ref, &ref_sel) == PRO_TK_NO_ERROR) {
                int pid = -1;
                ProSectionEntityFromProjection(section, ref_sel, &pid);
                ProSelectionFree(&ref_sel);
            }
            const char *plane_cands[3] = {"RIGHT", "FRONT", "TOP"};
            for (int ci = 0; ci < 3; ++ci) {
                ProModelitem p2;
                if (pss_find_datum_plane(part, plane_cands[ci], &p2) &&
                    p2.id != sketch_plane.id && p2.id != orient_ref.id) {
                    ProSelection ref_sel2 = NULL;
                    if (ProSelectionAlloc(NULL, &p2, &ref_sel2) == PRO_TK_NO_ERROR) {
                        int pid2 = -1;
                        ProSectionEntityFromProjection(section, ref_sel2, &pid2);
                        ProSelectionFree(&ref_sel2);
                    }
                    break;
                }
            }
        }
        st = pss_populate_and_solve_section(section, &sec_spec);
    }

    const char *fail_stage = "smt_flat_wall_section";
    if (st == PRO_TK_NO_ERROR) {
        fail_stage = "smt_flat_wall_redefine";
        pss_elem_set_or_add_int(ext_tree, PRO_E_IS_UNATTACHED_WALL, PRO_B_TRUE);
        pss_elem_set_or_add_int(ext_tree, PRO_E_STD_DIRECTION, -1);
        pss_elem_set_or_add_double(ext_tree, PRO_E_STD_SMT_THICKNESS, thickness_mm / len_to_mm);
        pss_elem_set_or_add_int(ext_tree, PRO_E_STD_SMT_SWAP_DRV_SIDE, PRO_B_FALSE);
        /* Attempt 1: create a new linked sheetmetal body with the exact requested thickness_mm */
        ProElement body_elem = NULL;
        if (pss_elem_get_or_add_compound(ext_tree, PRO_E_BODY, &body_elem) == PRO_TK_NO_ERROR && body_elem) {
            pss_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_NEW);
        }
        pss_elem_set_or_add_int(ext_tree, PRO_E_SMT_NEW_BODY_LINKED, PRO_B_TRUE);
        memset(&errors, 0, sizeof(errors));
        st = pss_redefine_feature_opts(&feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);
        if (st != PRO_TK_NO_ERROR) {
            /* Attempt 2: fallback to template's existing default empty sheetmetal body */
            ProSolidBody def_body;
            if (ProSolidDefaultBodyGet(part, &def_body) == PRO_TK_NO_ERROR) {
                ProModelitem bitem;
                if (ProModelitemInit((ProMdl)part, def_body.id, PRO_BODY, &bitem) == PRO_TK_NO_ERROR) {
                    if (pss_elem_get_or_add_compound(ext_tree, PRO_E_BODY, &body_elem) == PRO_TK_NO_ERROR && body_elem) {
                        pss_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
                        pss_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
                    }
                }
            }
            memset(&errors, 0, sizeof(errors));
            st = pss_redefine_feature_opts(&feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);
        }
    }

    if (allocated_sec && section) ProSectionFree(&section);
    ProFeatureElemtreeFree(&feat, ext_tree);

    if (st != PRO_TK_NO_ERROR) {
        pss_delete_feature_silent(part, feat.id);
        pss_emit_error_ex(fail_stage, st, created_new_part,
                          "Failed to complete sheetmetal base flat wall.", &errors, -1, NULL, 0);
        return;
    }

    if (display) {
        int win_id = -1;
        if (ProObjectwindowMdlnameCreate(stem, PRO_PART, &win_id) == PRO_TK_NO_ERROR && win_id >= 0)
            ProWindowActivate(win_id);
        ProMdlDisplay((ProMdl)part);
    }

    pss_receipt_t receipt;
    if (!pss_verify_receipt(part, &feat, len_to_mm, vol_before, 1, &receipt))
        return;

    double actual_thick_mm = thickness_mm;
    double smt_t = 0.0;
    if (ProSmtPartThicknessValueGet(part, &smt_t) == PRO_TK_NO_ERROR && smt_t > 0.0)
        actual_thick_mm = smt_t * len_to_mm;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)part, PRO_MDL_PART, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    pss_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "created_new_part", &first); jb_bool(&out, created_new_part);
    jb_key(&out, "thickness_mm", &first); jb_double(&out, actual_thick_mm);
    jb_key(&out, "is_sheetmetal", &first); jb_bool(&out, 1);
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

static ProError pss_build_single_edge_coll(ProSolid solid, int edge_id, ProCollection *coll_out)
{
    *coll_out = NULL;
    ProCollection coll = NULL;
    ProCrvcollinstr instr = NULL;
    ProModelitem item;
    ProSelection sel = NULL;
    ProReference ref = NULL;
    ProError st = ProModelitemInit((ProMdl)solid, edge_id, PRO_EDGE, &item);
    if (st == PRO_TK_NO_ERROR) st = ProCrvcollectionAlloc(&coll);
    if (st == PRO_TK_NO_ERROR) st = ProCrvcollinstrAlloc(PRO_CURVCOLL_ADD_ONE_INSTR, &instr);
    if (st == PRO_TK_NO_ERROR) st = ProSelectionAlloc(NULL, &item, &sel);
    if (st == PRO_TK_NO_ERROR) st = ProSelectionToReference(sel, &ref);
    if (st == PRO_TK_NO_ERROR) st = ProCrvcollinstrReferenceAdd(instr, ref);
    if (st == PRO_TK_NO_ERROR) st = ProCrvcollectionInstructionAdd(coll, instr);
    if (ref) ProReferenceFree(ref);
    if (sel) ProSelectionFree(&sel);
    if (instr) ProCrvcollinstrFree(instr);
    if (st != PRO_TK_NO_ERROR && coll) {
        ProCollectionFree(&coll);
        coll = NULL;
    }
    *coll_out = coll;
    return st;
}

static void op_smt_flange_wall(const jval_t *req)
{
    ProSolid part = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = pss_resolve_solid(req, &part, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("model", st, 0, "Target sheetmetal part is not loaded in session.");
        return;
    }

    int edge_id = -1;
    if (!jobj_get_int(req, "edge_id", &edge_id) || edge_id < 0) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "smt_flange_wall requires edge_id >= 0.");
        return;
    }

    double length_mm = 0.0;
    if (!jobj_get_double(req, "length_mm", &length_mm) || length_mm <= 0.0) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "smt_flange_wall requires length_mm > 0.");
        return;
    }

    double angle_deg = 90.0;
    jobj_get_double(req, "angle_deg", &angle_deg);
    if (!isfinite(angle_deg) || fabs(angle_deg) <= 0.1 || fabs(angle_deg) >= 179.9) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "angle_deg must satisfy 0.1 < |angle_deg| < 179.9.");
        return;
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm((ProMdl)part, &len_to_mm, NULL, 0);

    double smt_t_model = 1.0 / len_to_mm;
    ProSmtPartThicknessValueGet(part, &smt_t_model);
    double bend_radius_mm = smt_t_model * len_to_mm;
    if (jobj_get_double(req, "bend_radius_mm", &bend_radius_mm)) {
        if (!isfinite(bend_radius_mm) || bend_radius_mm < 0.0) {
            pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "bend_radius_mm must be >= 0.");
            return;
        }
    }

    int flip_angle = (angle_deg < 0.0) ? 1 : 0;
    jobj_get_bool(req, "flip_direction", &flip_angle);
    double abs_angle = fabs(angle_deg);

    const char *name_utf8 = NULL;
    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &name_utf8) && *name_utf8) {
        if (!pss_utf8_to_wide(name_utf8, wname, PRO_NAME_SIZE) || !valid_name(wname, PRO_NAME_SIZE - 1)) {
            pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
            return;
        }
        has_name = 1;
    }

    ProEdge edge_h = NULL;
    st = ProEdgeInit(part, edge_id, &edge_h);
    if (st != PRO_TK_NO_ERROR || !edge_h) {
        pss_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Attachment edge_id was not found on sheetmetal part.");
        return;
    }
    double edge_len_model = 20.0 / len_to_mm;
    ProEdgeLengthEval(edge_h, &edge_len_model);

    double vol_before = 0.0;
    pss_read_volume_mm3(part, len_to_mm, &vol_before, NULL);

    /* Primary: ProSmtFlangeWall.h (PRO_SMT_WALL_TYPE_FLANGE, 2D swept single-line flange section) */
    ProCollection edge_coll = NULL;
    st = pss_build_single_edge_coll(part, edge_id, &edge_coll);
    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    const char *used_wall_type = "flange";

    if (st == PRO_TK_NO_ERROR && edge_coll) {
        ProElement init_tree = NULL, fillets = NULL, depth_cmp = NULL, d1 = NULL, d2 = NULL;
        st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_WALL);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_SMT_WALL_TYPE, PRO_SMT_WALL_TYPE_FLANGE);
        if (st == PRO_TK_NO_ERROR && has_name) st = pss_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, wname);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_SMT_FLANGE_TYPE, PRO_FLANGE_WALL_TYPE_2D_SWEPT);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_collection(init_tree, PRO_E_STD_CURVE_COLLECTION_APPL, edge_coll);
        if (st == PRO_TK_NO_ERROR) {
            st = pss_elem_add_int(init_tree, PRO_E_SMT_FLANGE_TRAJ_CRV_NORM,
                                  flip_angle ? PRO_FLANGE_TRAJ_NORM_FLIP : PRO_FLANGE_TRAJ_NORM_NO_FLIP);
        }
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(init_tree, PRO_E_SMT_FLANGE_DEPTH, &depth_cmp);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(depth_cmp, PRO_E_SMT_FLANGE_SIDE_1_DEPTH, &d1);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(d1, PRO_E_SMT_FLANGE_DEPTH_TYPE, PRO_WALL_LEN_TYPE_TO_END);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(depth_cmp, PRO_E_SMT_FLANGE_SIDE_2_DEPTH, &d2);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(d2, PRO_E_SMT_FLANGE_DEPTH_TYPE, PRO_WALL_LEN_TYPE_TO_END);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(init_tree, PRO_E_SMT_FILLETS, &fillets);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(fillets, PRO_E_SMT_FILLETS_USE_RAD, bend_radius_mm > 1e-6 ? PRO_B_TRUE : PRO_B_FALSE);
        if (st == PRO_TK_NO_ERROR && bend_radius_mm > 1e-6) {
            st = pss_elem_add_int(fillets, PRO_E_SMT_FILLETS_SIDE, PRO_BEND_RAD_INSIDE);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_double(fillets, PRO_E_SMT_FILLETS_VALUE, bend_radius_mm / len_to_mm);
        }

        if (st == PRO_TK_NO_ERROR) {
            st = pss_create_feature_opts(part, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, &feat, &errors);
        }
        if (init_tree) ProElementFree(&init_tree);
        ProCollectionFree(&edge_coll);

        if (st == PRO_TK_NO_ERROR) {
            ProElement ext_tree = NULL;
            st = ProFeatureElemtreeExtract(&feat, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
            if (st == PRO_TK_NO_ERROR && ext_tree) {
                ProElement sk_elem = NULL;
                ProSection sec = NULL;
                if (pss_elem_get_by_path2(ext_tree, PRO_E_STD_SECTION, PRO_E_SKETCHER, &sk_elem) == PRO_TK_NO_ERROR && sk_elem) {
                    ProAppData ptr = NULL;
                    if (ProElementSpecialvalueGet(sk_elem, NULL, &ptr) == PRO_TK_NO_ERROR && ptr)
                        sec = (ProSection)ptr;
                }
                if (sec) {
                    double rad = (180.0 - abs_angle) * M_PI / 180.0;
                    double len_m = length_mm / len_to_mm;
                    Pro2dLinedef seg;
                    memset(&seg, 0, sizeof(seg));
                    seg.type = PRO_2D_LINE;
                    seg.end1[0] = 0.0;
                    seg.end1[1] = 0.0;
                    seg.end2[0] = len_m * cos(rad);
                    seg.end2[1] = len_m * sin(rad);
                    int eid = -1;
                    st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&seg, &eid);
                    if (st == PRO_TK_NO_ERROR) {
                        ProWSecerror serr = NULL;
                        ProSecerrorAlloc(&serr);
                        ProSectionAutodim(sec, &serr);
                        st = ProSectionRegenerate(sec, &serr);
                        ProSecerrorFree(&serr);
                    }
                    if (st == PRO_TK_NO_ERROR) {
                        memset(&errors, 0, sizeof(errors));
                        st = pss_redefine_feature_opts(&feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);
                    }
                } else {
                    st = PRO_TK_E_NOT_FOUND;
                }
                ProFeatureElemtreeFree(&feat, ext_tree);
            }
            if (st != PRO_TK_NO_ERROR) {
                pss_delete_feature_silent(part, feat.id);
                memset(&feat, 0, sizeof(feat));
            }
        }
    }

    /* Fallback: ProSmtFlatWall.h attached flat wall (PRO_SMT_WALL_TYPE_FLAT) along the same edge */
    if (st != PRO_TK_NO_ERROR) {
        used_wall_type = "attached_flat";
        ProModelitem edge_item;
        st = ProModelitemInit((ProMdl)part, edge_id, PRO_EDGE, &edge_item);
        ProElement init_tree = NULL, ang_cmp = NULL, fillets = NULL;
        if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_WALL);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(init_tree, PRO_E_SMT_WALL_TYPE, PRO_SMT_WALL_TYPE_FLAT);
        if (st == PRO_TK_NO_ERROR && has_name) st = pss_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, wname);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(init_tree, PRO_E_SMT_FLAT_WALL_ATT_EDGE, &edge_item);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(init_tree, PRO_E_SMT_FLAT_WALL_ANGLE, &ang_cmp);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(ang_cmp, PRO_E_SMT_FLAT_WALL_ANGLE_TYPE, PRO_BND_ANGLE_VALUE);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_double(ang_cmp, PRO_E_SMT_FLAT_WALL_ANGLE_VAL, abs_angle);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(ang_cmp, PRO_E_SMT_FLAT_WALL_ANGLE_FLIP, flip_angle ? PRO_B_TRUE : PRO_B_FALSE);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(init_tree, PRO_E_SMT_FILLETS, &fillets);
        if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(fillets, PRO_E_SMT_FILLETS_USE_RAD, bend_radius_mm > 1e-6 ? PRO_B_TRUE : PRO_B_FALSE);
        if (st == PRO_TK_NO_ERROR && bend_radius_mm > 1e-6) {
            st = pss_elem_add_int(fillets, PRO_E_SMT_FILLETS_SIDE, PRO_BEND_RAD_INSIDE);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_double(fillets, PRO_E_SMT_FILLETS_VALUE, bend_radius_mm / len_to_mm);
        }

        memset(&errors, 0, sizeof(errors));
        if (st == PRO_TK_NO_ERROR)
            st = pss_create_feature_opts(part, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, &feat, &errors);
        if (init_tree) ProElementFree(&init_tree);

        if (st == PRO_TK_NO_ERROR) {
            ProElement ext_tree = NULL;
            st = ProFeatureElemtreeExtract(&feat, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
            if (st == PRO_TK_NO_ERROR && ext_tree) {
                ProElement sk_elem = NULL;
                ProSection sec = NULL;
                if (pss_elem_get_by_path2(ext_tree, PRO_E_STD_SECTION, PRO_E_SKETCHER, &sk_elem) == PRO_TK_NO_ERROR && sk_elem) {
                    ProAppData ptr = NULL;
                    if (ProElementSpecialvalueGet(sk_elem, NULL, &ptr) == PRO_TK_NO_ERROR && ptr)
                        sec = (ProSection)ptr;
                }
                if (sec) {
                    pss_sec_spec_t rspec;
                    memset(&rspec, 0, sizeof(rspec));
                    rspec.kind = PSS_SEC_RECT;
                    rspec.n_pts = 4;
                    double h_m = length_mm / len_to_mm;
                    rspec.pts[0][0] = 0.0;            rspec.pts[0][1] = 0.0;
                    rspec.pts[1][0] = edge_len_model; rspec.pts[1][1] = 0.0;
                    rspec.pts[2][0] = edge_len_model; rspec.pts[2][1] = h_m;
                    rspec.pts[3][0] = 0.0;            rspec.pts[3][1] = h_m;
                    st = pss_populate_and_solve_section(sec, &rspec);
                    if (st == PRO_TK_NO_ERROR) {
                        memset(&errors, 0, sizeof(errors));
                        st = pss_redefine_feature_opts(&feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);
                    }
                } else {
                    st = PRO_TK_E_NOT_FOUND;
                }
                ProFeatureElemtreeFree(&feat, ext_tree);
            }
            if (st != PRO_TK_NO_ERROR)
                pss_delete_feature_silent(part, feat.id);
        }
    }

    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error_ex("smt_flange_create", st, 0,
                          "Failed to create sheetmetal bent flange wall.", &errors, -1, NULL, 0);
        return;
    }

    pss_receipt_t receipt;
    if (!pss_verify_receipt(part, &feat, len_to_mm, vol_before, 1, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)part, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    pss_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "wall_type", &first); jb_str(&out, used_wall_type);
    jb_key(&out, "edge_id", &first); jb_int(&out, edge_id);
    jb_key(&out, "angle_deg", &first); jb_double(&out, angle_deg);
    jb_key(&out, "length_mm", &first); jb_double(&out, length_mm);
    jb_key(&out, "bend_radius_mm", &first); jb_double(&out, bend_radius_mm);
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

/* --- Sheetmetal Flat Pattern & 1:1 Laser DXF Export --- */

typedef struct {
    ProSolid part;
    int bend_count;
    int best_planar_id;
    double best_planar_area;
    ProSurface best_planar_surf;
    double e1[3], e2[3], normal[3], origin[3];
    int has_frame;
    double u_min, u_max, v_min, v_max;
    int has_extents;
} pss_smt_scan_ctx_t;

static ProError pss_smt_inspect_surf_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !surf)
        return PRO_TK_NO_ERROR;
    pss_smt_scan_ctx_t *ctx = (pss_smt_scan_ctx_t *)app_data;

    ProSmtSurfType smt_type = PRO_SMT_SURF_NON_SMT;
    if (ProSmtSurfaceTypeGet(ctx->part, surf, &smt_type) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    if (smt_type != PRO_SMT_SURF_FACE)
        return PRO_TK_NO_ERROR;

    ProSrftype stype = PRO_SRF_NONE;
    if (ProSurfaceTypeGet(surf, &stype) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;

    double b_rad = 0.0, b_ang = 0.0;
    if (stype == PRO_SRF_CYL &&
        ProSmtBendsrfInfoGet(ctx->part, surf, &b_rad, NULL, &b_ang, NULL, NULL) == PRO_TK_NO_ERROR &&
        fabs(b_ang) > 0.1) {
        ctx->bend_count++;
    }

    if (stype == PRO_SRF_PLANE) {
        double area = 0.0;
        ProSurfaceAreaEval(surf, &area);
        int sid = -1;
        ProSurfaceIdGet(surf, &sid);
        if (sid >= 0 && area >= ctx->best_planar_area) {
            ProGeomitemdata *gdata = NULL;
            if (ProSurfaceDataGet(surf, &gdata) == PRO_TK_NO_ERROR && gdata) {
                ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
                if (sdata && sdata->type == PRO_SRF_PLANE) {
                    ctx->best_planar_area = area;
                    ctx->best_planar_id = sid;
                    ctx->best_planar_surf = surf;
                    memcpy(ctx->e1, sdata->srf_shape.plane.e1, 3 * sizeof(double));
                    memcpy(ctx->e2, sdata->srf_shape.plane.e2, 3 * sizeof(double));
                    memcpy(ctx->normal, sdata->srf_shape.plane.e3, 3 * sizeof(double));
                    memcpy(ctx->origin, sdata->srf_shape.plane.origin, 3 * sizeof(double));
                    if (sdata->orient == PRO_SURF_ORIENT_IN) {
                        ctx->normal[0] = -ctx->normal[0];
                        ctx->normal[1] = -ctx->normal[1];
                        ctx->normal[2] = -ctx->normal[2];
                        /* Keep right-handed frame: flip e1 when flipping normal */
                        ctx->e1[0] = -ctx->e1[0];
                        ctx->e1[1] = -ctx->e1[1];
                        ctx->e1[2] = -ctx->e1[2];
                    }
                    ctx->has_frame = 1;
                }
                ProGeomitemdataFree(&gdata);
            }
        }
    }
    return PRO_TK_NO_ERROR;
}

static ProError pss_smt_extents_surf_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !surf)
        return PRO_TK_NO_ERROR;
    pss_smt_scan_ctx_t *ctx = (pss_smt_scan_ctx_t *)app_data;
    if (!ctx->has_frame)
        return PRO_TK_NO_ERROR;

    ProSmtSurfType smt_type = PRO_SMT_SURF_NON_SMT;
    if (ProSmtSurfaceTypeGet(ctx->part, surf, &smt_type) != PRO_TK_NO_ERROR ||
        (smt_type != PRO_SMT_SURF_FACE && smt_type != PRO_SMT_SURF_SIDE))
        return PRO_TK_NO_ERROR;

    ProVector pmin1 = {0}, pmax1 = {0}, pmin2 = {0}, pmax2 = {0};
    if (ProSurfaceExtremesEval(surf, ctx->e1, pmin1, pmax1) == PRO_TK_NO_ERROR &&
        ProSurfaceExtremesEval(surf, ctx->e2, pmin2, pmax2) == PRO_TK_NO_ERROR) {
        double u0 = (pmin1[0] - ctx->origin[0]) * ctx->e1[0] + (pmin1[1] - ctx->origin[1]) * ctx->e1[1] + (pmin1[2] - ctx->origin[2]) * ctx->e1[2];
        double u1 = (pmax1[0] - ctx->origin[0]) * ctx->e1[0] + (pmax1[1] - ctx->origin[1]) * ctx->e1[1] + (pmax1[2] - ctx->origin[2]) * ctx->e1[2];
        double v0 = (pmin2[0] - ctx->origin[0]) * ctx->e2[0] + (pmin2[1] - ctx->origin[1]) * ctx->e2[1] + (pmin2[2] - ctx->origin[2]) * ctx->e2[2];
        double v1 = (pmax2[0] - ctx->origin[0]) * ctx->e2[0] + (pmax2[1] - ctx->origin[1]) * ctx->e2[1] + (pmax2[2] - ctx->origin[2]) * ctx->e2[2];
        if (u0 > u1) { double t = u0; u0 = u1; u1 = t; }
        if (v0 > v1) { double t = v0; v0 = v1; v1 = t; }
        if (!ctx->has_extents) {
            ctx->u_min = u0; ctx->u_max = u1;
            ctx->v_min = v0; ctx->v_max = v1;
            ctx->has_extents = 1;
        } else {
            if (u0 < ctx->u_min) ctx->u_min = u0;
            if (u1 > ctx->u_max) ctx->u_max = u1;
            if (v0 < ctx->v_min) ctx->v_min = v0;
            if (v1 > ctx->v_max) ctx->v_max = v1;
        }
    }
    return PRO_TK_NO_ERROR;
}

static void pss_visit_all_part_surfaces(ProSolid part, ProSurfaceVisitAction action, void *ctx)
{
    ProSolidBody *bodies = NULL;
    int visited = 0;
    if (ProSolidBodiesCollect(part, &bodies) == PRO_TK_NO_ERROR && bodies) {
        int nb = 0;
        if (ProArraySizeGet((ProArray)bodies, &nb) == PRO_TK_NO_ERROR) {
            for (int i = 0; i < nb; ++i) {
                ProSolidBodyState bst = PRO_BODY_STATE_NONE;
                if (ProSolidBodyStateGet(&bodies[i], &bst) == PRO_TK_NO_ERROR && bst == PRO_BODY_STATE_ACTIVE) {
                    ProSolidBodySurfaceVisit(&bodies[i], action, ctx);
                    visited = 1;
                }
            }
        }
        ProArrayFree((ProArray *)&bodies);
    }
    if (!visited) {
        ProSolidSurfaceVisit(part, action, NULL, ctx);
    }
}

typedef struct {
    int found_active_flat_pat;
    int flat_pat_feat_id;
} pss_flat_pat_find_t;

static ProError pss_find_flat_pat_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ProFeattype ftype = 0;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    if (ProFeatureTypeGet(feat, &ftype) == PRO_TK_NO_ERROR &&
        (ftype == PRO_FEAT_FLAT_PAT || ftype == PRO_FEAT_UNBEND) &&
        ProFeatureStatusGet(feat, &fst) == PRO_TK_NO_ERROR && fst == PRO_FEAT_ACTIVE) {
        pss_flat_pat_find_t *ctx = (pss_flat_pat_find_t *)app_data;
        ctx->found_active_flat_pat = 1;
        ctx->flat_pat_feat_id = feat->id;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    FILE *fp;
    const pss_smt_scan_ctx_t *scan;
    double len_to_mm;
    int entity_count;
} pss_dxf_ctx_t;

static void pss_proj_2d_mm(const pss_smt_scan_ctx_t *s, double len_to_mm, const double p3[3], double out2[2])
{
    double dx = p3[0] - s->origin[0];
    double dy = p3[1] - s->origin[1];
    double dz = p3[2] - s->origin[2];
    out2[0] = (dx * s->e1[0] + dy * s->e1[1] + dz * s->e1[2] - s->u_min) * len_to_mm;
    out2[1] = (dx * s->e2[0] + dy * s->e2[1] + dz * s->e2[2] - s->v_min) * len_to_mm;
}

static ProError pss_dxf_edge_visit(ProEdge edge, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !edge)
        return PRO_TK_NO_ERROR;
    pss_dxf_ctx_t *dctx = (pss_dxf_ctx_t *)app_data;
    ProGeomitemdata *gdata = NULL;
    if (ProEdgeDataGet(edge, &gdata) == PRO_TK_NO_ERROR && gdata) {
        ProCurvedata *cd = PRO_CURVE_DATA(gdata);
        if (cd && cd->line.type == PRO_ENT_LINE) {
            double p1[2], p2[2];
            pss_proj_2d_mm(dctx->scan, dctx->len_to_mm, cd->line.end1, p1);
            pss_proj_2d_mm(dctx->scan, dctx->len_to_mm, cd->line.end2, p2);
            if (hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-5) {
                fprintf(dctx->fp,
                        "0\nLINE\n8\nCUT_PROFILE\n10\n%.6f\n20\n%.6f\n30\n0.0\n11\n%.6f\n21\n%.6f\n31\n0.0\n",
                        p1[0], p1[1], p2[0], p2[1]);
                dctx->entity_count++;
            }
            ProGeomitemdataFree(&gdata);
            return PRO_TK_NO_ERROR;
        }
        ProGeomitemdataFree(&gdata);
    }

    /* Sample general curved/arc/circle/spline edge into precision 1:1 DXF segments */
    const int n_seg = 32;
    for (int i = 0; i < n_seg; ++i) {
        double t0 = (double)i / (double)n_seg;
        double t1 = (double)(i + 1) / (double)n_seg;
        ProVector xyz0 = {0}, xyz1 = {0}, d1 = {0}, d2 = {0}, dir = {0};
        if (ProEdgeXyzdataEval(edge, t0, xyz0, d1, d2, dir) == PRO_TK_NO_ERROR &&
            ProEdgeXyzdataEval(edge, t1, xyz1, d1, d2, dir) == PRO_TK_NO_ERROR) {
            double p1[2], p2[2];
            pss_proj_2d_mm(dctx->scan, dctx->len_to_mm, xyz0, p1);
            pss_proj_2d_mm(dctx->scan, dctx->len_to_mm, xyz1, p2);
            if (hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-5) {
                fprintf(dctx->fp,
                        "0\nLINE\n8\nCUT_PROFILE\n10\n%.6f\n20\n%.6f\n30\n0.0\n11\n%.6f\n21\n%.6f\n31\n0.0\n",
                        p1[0], p1[1], p2[0], p2[1]);
                dctx->entity_count++;
            }
        }
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProSurface surf;
    pss_dxf_ctx_t *dctx;
} pss_contour_wrap_t;

static ProError pss_dxf_contour_visit(ProContour contour, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    pss_contour_wrap_t *cw = (pss_contour_wrap_t *)app_data;
    ProContourEdgeVisit(cw->surf, contour, pss_dxf_edge_visit, NULL, cw->dctx);
    return PRO_TK_NO_ERROR;
}

static ProError pss_dxf_flat_surf_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !surf)
        return PRO_TK_NO_ERROR;
    pss_dxf_ctx_t *dctx = (pss_dxf_ctx_t *)app_data;
    ProSmtSurfType smt_type = PRO_SMT_SURF_NON_SMT;
    if (ProSmtSurfaceTypeGet(dctx->scan->part, surf, &smt_type) != PRO_TK_NO_ERROR ||
        smt_type != PRO_SMT_SURF_FACE)
        return PRO_TK_NO_ERROR;
    ProSrftype stype = PRO_SRF_NONE;
    if (ProSurfaceTypeGet(surf, &stype) != PRO_TK_NO_ERROR || stype != PRO_SRF_PLANE)
        return PRO_TK_NO_ERROR;

    pss_contour_wrap_t cw = {surf, dctx};
    ProSurfaceContourVisit(surf, pss_dxf_contour_visit, NULL, &cw);
    return PRO_TK_NO_ERROR;
}

static int pss_write_direct_flat_dxf(const wchar_t *wdest, const pss_smt_scan_ctx_t *scan, double len_to_mm)
{
    FILE *fp = _wfopen(wdest, L"wb");
    if (!fp)
        return 0;
    fprintf(fp, "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n");
    fprintf(fp, "0\nSECTION\n2\nENTITIES\n");

    pss_dxf_ctx_t dctx;
    memset(&dctx, 0, sizeof(dctx));
    dctx.fp = fp;
    dctx.scan = scan;
    dctx.len_to_mm = len_to_mm;
    pss_visit_all_part_surfaces(scan->part, pss_dxf_flat_surf_visit, &dctx);

    fprintf(fp, "0\nENDSEC\n0\nEOF\n");
    fclose(fp);
    return dctx.entity_count > 0;
}

static int pss_export_flat_via_pro2d(
    ProSolid part,
    const pss_smt_scan_ctx_t *scan,
    const wchar_t *wdest
)
{
    wchar_t tmpl_path[MAX_PATH] = {0};
    if (!pss_find_creo_template(L"a3_drawing.drw", tmpl_path, MAX_PATH))
        return 0;

    ProMdl tmpl_mdl = NULL;
    if (ProMdlFiletypeLoad(tmpl_path, PRO_MDLFILE_DRAWING, PRO_B_FALSE, &tmpl_mdl) != PRO_TK_NO_ERROR || !tmpl_mdl)
        return 0;

    wchar_t tmp_name[PRO_NAME_SIZE] = {0};
    swprintf_s(tmp_name, PRO_NAME_SIZE, L"SMT_FLAT_%u", (unsigned int)(GetTickCount() % 900000 + 100000));
    ProMdl drw_mdl = NULL;
    if (ProMdlnameCopy(tmpl_mdl, tmp_name, &drw_mdl) != PRO_TK_NO_ERROR || !drw_mdl)
        return 0;

    ProDrawing drawing = (ProDrawing)drw_mdl;
    int prev_win = -1, tmp_win = -1;
    ProWindowCurrentGet(&prev_win);
    if (ProObjectwindowMdlnameCreate(tmp_name, PRO_DRAWING, &tmp_win) == PRO_TK_NO_ERROR && tmp_win >= 0) {
        ProWindowActivate(tmp_win);
    }
    ProMdlDisplay(drw_mdl);
    ProDrawingSolidAdd(drawing, part);

    /* Strip any template notes, tables, draft entities, and preset views so DXF is 100% pure 1:1 laser profile */
    ProDtlnote *notes = NULL;
    if (ProDrawingDtlnotesCollect(drawing, NULL, 1, &notes) == PRO_TK_NO_ERROR && notes) {
        int n = 0; ProArraySizeGet(notes, &n);
        for (int i = 0; i < n; ++i) ProDtlnoteDelete(&notes[i], NULL);
        ProArrayFree((ProArray *)&notes);
    }
    ProDwgtable *tables = NULL;
    if (ProDrawingTablesCollect(drawing, &tables) == PRO_TK_NO_ERROR && tables) {
        int n = 0; ProArraySizeGet(tables, &n);
        for (int i = 0; i < n; ++i) ProDwgtableDelete(&tables[i], 1);
        ProArrayFree((ProArray *)&tables);
    }
    ProDtlentity *ents = NULL;
    if (ProDrawingDtlentitiesCollect(drawing, NULL, 1, &ents) == PRO_TK_NO_ERROR && ents) {
        int n = 0; ProArraySizeGet(ents, &n);
        for (int i = 0; i < n; ++i) ProDtlentityDelete(&ents[i], NULL);
        ProArrayFree((ProArray *)&ents);
    }
    ProView *views = NULL;
    if (ProDrawingViewsCollect(drawing, &views) == PRO_TK_NO_ERROR && views) {
        int n = 0; ProArraySizeGet(views, &n);
        for (int i = 0; i < n; ++i) ProDrawingViewDelete(drawing, views[i], PRO_B_TRUE);
        ProArrayFree((ProArray *)&views);
    }

    ProDrawingScaleSet(drawing, part, 1, 1.0);

    ProMatrix mat;
    memset(mat, 0, sizeof(mat));
    mat[0][0] = scan->e1[0];     mat[0][1] = scan->e1[1];     mat[0][2] = scan->e1[2];
    mat[1][0] = scan->e2[0];     mat[1][1] = scan->e2[1];     mat[1][2] = scan->e2[2];
    mat[2][0] = scan->normal[0]; mat[2][1] = scan->normal[1]; mat[2][2] = scan->normal[2];
    mat[3][3] = 1.0;

    ProPoint3d pos = {500.0, 350.0, 0.0};
    ProView flat_view = NULL;
    ProError vst = ProDrawingGeneralviewCreate(drawing, part, 1, PRO_B_FALSE, pos, 1.0, mat, &flat_view);
    int ok = 0;
    if (vst == PRO_TK_NO_ERROR && flat_view) {
        ProName opt_nh = L"tan_edge_display_for_new_views";
        ProLine val_nh = L"no_disp_tan";
        ProDrawingSetupOptionSet(drawing, opt_nh, val_nh);
        ProDrawingViewRegenerate(drawing, flat_view);

        Pro2dExportdata edata = NULL;
        ProError est = PRO_TK_GENERAL_ERROR;
        if (Pro2dExportdataAlloc(&edata) == PRO_TK_NO_ERROR && edata) {
            Pro2dExportdataSheetoptionSet(edata, PRO2DEXPORT_CURRENT_TO_MODEL_SPACE);
            est = Pro2dExport(PRO_DXF_FILE, (wchar_t *)wdest, drw_mdl, edata);
            Pro2dExportdataFree(edata);
        } else {
            est = Pro2dExport(PRO_DXF_FILE, (wchar_t *)wdest, drw_mdl, NULL);
        }
        if (est == PRO_TK_NO_ERROR && GetFileAttributesW(wdest) != INVALID_FILE_ATTRIBUTES)
            ok = 1;
    }

    if (prev_win >= 0 && prev_win != tmp_win)
        ProWindowActivate(prev_win);
    if (tmp_win >= 0)
        ProWindowDelete(tmp_win);
    ProMdlErase(drw_mdl);
    return ok;
}

static void op_smt_create_flat_pattern_and_dxf(const jval_t *req)
{
    ProSolid part = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = pss_resolve_solid(req, &part, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        pss_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *dest_utf8 = NULL;
    if (!jobj_get_string(req, "destination", &dest_utf8) || !*dest_utf8) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "destination DXF file path is required.");
        return;
    }
    ProPath wdest = {0};
    if (!pss_utf8_to_wide(dest_utf8, wdest, PRO_PATH_SIZE)) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid destination DXF path.");
        return;
    }

    double smt_t_model = 0.0;
    st = ProSmtPartThicknessValueGet(part, &smt_t_model);
    if (st != PRO_TK_NO_ERROR || smt_t_model <= 0.0) {
        pss_emit_error("not_sheetmetal", st == PRO_TK_NO_ERROR ? PRO_TK_BAD_CONTEXT : st, 0,
                       "Target part is not an active sheetmetal part with defined thickness.");
        return;
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm((ProMdl)part, &len_to_mm, NULL, 0);
    double thickness_mm = smt_t_model * len_to_mm;

    int restore_bent = 0;
    jobj_get_bool(req, "restore_bent_state", &restore_bent);

    /* Scan bent state first to count cylindrical sheetmetal bends and find fixed planar green face */
    pss_smt_scan_ctx_t pre_scan;
    memset(&pre_scan, 0, sizeof(pre_scan));
    pre_scan.part = part;
    pre_scan.best_planar_id = -1;
    pss_visit_all_part_surfaces(part, pss_smt_inspect_surf_visit, &pre_scan);

    int fixed_surf_id = pre_scan.best_planar_id;
    jobj_get_int(req, "fixed_surface_id", &fixed_surf_id);
    if (fixed_surf_id < 0) {
        pss_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "No planar sheetmetal face found to anchor flat pattern.");
        return;
    }

    pss_flat_pat_find_t fp_find = {0, -1};
    ProSolidFeatVisit(part, pss_find_flat_pat_visit, NULL, &fp_find);

    int created_flat_feat = 0;
    int flat_feat_id = fp_find.flat_pat_feat_id;
    if (!fp_find.found_active_flat_pat && pre_scan.bend_count > 0) {
        ProModelitem fixed_item;
        st = ProModelitemInit((ProMdl)part, fixed_surf_id, PRO_SURFACE, &fixed_item);
        if (st == PRO_TK_NO_ERROR) {
            ProElement tree = NULL, fixed_cmp = NULL;
            st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_FLAT_PAT);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(tree, PRO_E_SMT_UNBEND_SUB_TYPE, PRO_UNBEND_ALL);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_compound(tree, PRO_E_SMT_PRIMARY_FIXED_GEOM, &fixed_cmp);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_item_ref(fixed_cmp, PRO_E_SMT_FIXED_REF, &fixed_item);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_int(fixed_cmp, PRO_E_SMT_FIXED_REF_SIDE, PRO_SMT_FIXED_SIDE_UNDEF);
            if (st == PRO_TK_NO_ERROR) st = pss_elem_add_bool(tree, PRO_E_SMT_MERGE_SAME_SIDES, PRO_B_TRUE);

            ProFeature ffeat;
            memset(&ffeat, 0, sizeof(ffeat));
            ProErrorlist errors = {0};
            if (st == PRO_TK_NO_ERROR)
                st = pss_create_feature_opts(part, tree, PRO_FEAT_CR_NO_OPTS, &ffeat, &errors);
            if (tree) ProElementFree(&tree);

            if (st != PRO_TK_NO_ERROR) {
                pss_emit_error_ex("flat_pattern_create", st, 0,
                                  "Failed to create sheetmetal PRO_FEAT_FLAT_PAT feature.", &errors, -1, NULL, 0);
                return;
            }
            ProSolidRegenerate(part, PRO_REGEN_NO_RESOLVE_MODE);
            created_flat_feat = 1;
            flat_feat_id = ffeat.id;
        }
    }

    /* Re-scan flattened geometry to measure exact 2D blank length x width */
    pss_smt_scan_ctx_t flat_scan;
    memset(&flat_scan, 0, sizeof(flat_scan));
    flat_scan.part = part;
    flat_scan.best_planar_id = -1;
    pss_visit_all_part_surfaces(part, pss_smt_inspect_surf_visit, &flat_scan);
    pss_visit_all_part_surfaces(part, pss_smt_extents_surf_visit, &flat_scan);

    double span_u_mm = 0.0, span_v_mm = 0.0;
    if (flat_scan.has_extents) {
        span_u_mm = (flat_scan.u_max - flat_scan.u_min) * len_to_mm;
        span_v_mm = (flat_scan.v_max - flat_scan.v_min) * len_to_mm;
    } else {
        Pro3dPnt outline[2] = {{0}};
        if (ProSolidOutlineGet(part, outline) == PRO_TK_NO_ERROR) {
            double dx = fabs(outline[1][0] - outline[0][0]) * len_to_mm;
            double dy = fabs(outline[1][1] - outline[0][1]) * len_to_mm;
            double dz = fabs(outline[1][2] - outline[0][2]) * len_to_mm;
            /* Pick the two largest dimensions (third is thickness) */
            if (dx >= dz && dy >= dz) { span_u_mm = dx; span_v_mm = dy; }
            else if (dx >= dy && dz >= dy) { span_u_mm = dx; span_v_mm = dz; }
            else { span_u_mm = dy; span_v_mm = dz; }
        }
    }
    double flat_length_mm = (span_u_mm >= span_v_mm) ? span_u_mm : span_v_mm;
    double flat_width_mm  = (span_u_mm >= span_v_mm) ? span_v_mm : span_u_mm;

    const char *export_method = "pro2d_dxf";
    int exported = pss_export_flat_via_pro2d(part, &flat_scan, wdest);
    if (!exported) {
        export_method = "direct_contour_dxf";
        exported = pss_write_direct_flat_dxf(wdest, &flat_scan, len_to_mm);
    }

    if (restore_bent && created_flat_feat && flat_feat_id >= 0) {
        pss_delete_feature_silent(part, flat_feat_id);
        ProSolidRegenerate(part, PRO_REGEN_NO_RESOLVE_MODE);
        flat_feat_id = -1;
    }

    if (!exported) {
        pss_emit_error("export_2d", PRO_TK_GENERAL_ERROR, created_flat_feat && !restore_bent,
                       "Failed to export 1:1 flat pattern DXF.");
        return;
    }

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8((ProMdl)part, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    jb_key(&out, "model", &first); jb_str(&out, model_name);
    jb_key(&out, "destination", &first); jb_str(&out, dest_utf8);
    jb_key(&out, "export_method", &first); jb_str(&out, export_method);
    jb_key(&out, "thickness_mm", &first); jb_double(&out, thickness_mm);
    jb_key(&out, "flat_length_mm", &first); jb_double(&out, flat_length_mm);
    jb_key(&out, "flat_width_mm", &first); jb_double(&out, flat_width_mm);
    jb_key(&out, "bend_count", &first); jb_int(&out, pre_scan.bend_count);
    jb_key(&out, "flat_pattern_feature_id", &first); jb_int(&out, flat_feat_id);
    jb_key(&out, "restored_bent_state", &first); jb_bool(&out, restore_bent && created_flat_feat);
    jb_key(&out, "created", &first); jb_bool(&out, 1);
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          5. Native STEP Model Import (ProIntfimport.h)                    */
/* ========================================================================= */

static void op_import_step_model(const jval_t *req)
{
    const char *step_utf8 = NULL, *name_utf8 = NULL;
    if (!jobj_get_string(req, "step_path", &step_utf8) || !*step_utf8 ||
        !jobj_get_string(req, "name", &name_utf8) || !*name_utf8) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "import_step_model requires step_path and name.");
        return;
    }

    ProPath wpath = {0};
    if (!pss_utf8_to_wide(step_utf8, wpath, PRO_PATH_SIZE)) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid step_path.");
        return;
    }

    ProMdlName stem = {0};
    ProMdlType mtype = PRO_MDL_PART;
    if (!pss_parse_model_spec(name_utf8, stem, &mtype) || mtype != PRO_MDL_PART || wcslen(stem) > 31) {
        pss_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid target part name (1-31 chars).");
        return;
    }

    ProMdl created_mdl = NULL;
    ProError st = ProIntfimportModelWithOptionsMdlnameCreate(
        wpath,
        NULL,
        PRO_INTF_IMPORT_STEP,
        PRO_MDL_PART,
        PRO_IMPORTREP_MASTER,
        stem,
        NULL,
        NULL,
        &created_mdl
    );
    if (st != PRO_TK_NO_ERROR || !created_mdl) {
        pss_emit_error("step_import", st, 0, "ProIntfimportModelWithOptionsMdlnameCreate failed to import STEP file.");
        return;
    }

    int display = 1;
    jobj_get_bool(req, "display", &display);
    if (display) {
        int win_id = -1;
        if (ProObjectwindowMdlnameCreate(stem, PRO_PART, &win_id) == PRO_TK_NO_ERROR && win_id >= 0)
            ProWindowActivate(win_id);
        ProMdlDisplay(created_mdl);
    }

    double len_to_mm = 1.0;
    pss_get_len_to_mm(created_mdl, &len_to_mm, NULL, 0);
    double vol_mm3 = 0.0;
    int has_solid = 0;
    pss_read_volume_mm3((ProSolid)created_mdl, len_to_mm, &vol_mm3, &has_solid);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    pss_model_full_name_utf8(created_mdl, PRO_MDL_PART, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    jb_key(&out, "model", &first); jb_str(&out, model_name);
    jb_key(&out, "step_path", &first); jb_str(&out, step_utf8);
    jb_key(&out, "has_solid", &first); jb_bool(&out, has_solid);
    jb_key(&out, "volume_mm3", &first); jb_double(&out, vol_mm3);
    jb_key(&out, "created", &first); jb_bool(&out, 1);
    jb_char(&out, '}');
    pss_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                           Module Dispatcher                               */
/* ========================================================================= */

int run_plastics_smt_surf_op(const char *op, const jval_t *req)
{
    if (!op || !req)
        return 0;
    if (strcmp(op, "surface_check_shellability") == 0) {
        op_surface_check_shellability(req);
        return 1;
    }
    if (strcmp(op, "quilt_thicken_or_solidify") == 0) {
        op_quilt_thicken_or_solidify(req);
        return 1;
    }
    if (strcmp(op, "fmx_offset_surfaces") == 0) {
        op_fmx_offset_surfaces(req);
        return 1;
    }
    if (strcmp(op, "fmx_move_surfaces") == 0) {
        op_fmx_move_surfaces(req);
        return 1;
    }
    if (strcmp(op, "smt_part_create_and_flat_wall") == 0) {
        op_smt_part_create_and_flat_wall(req);
        return 1;
    }
    if (strcmp(op, "smt_flange_wall") == 0) {
        op_smt_flange_wall(req);
        return 1;
    }
    if (strcmp(op, "smt_create_flat_pattern_and_dxf") == 0) {
        op_smt_create_flat_pattern_and_dxf(req);
        return 1;
    }
    if (strcmp(op, "import_step_model") == 0) {
        op_import_step_model(req);
        return 1;
    }
    if (run_surfacing_p1_p2_op(op, req)) {
        return 1;
    }
    return 0;
}

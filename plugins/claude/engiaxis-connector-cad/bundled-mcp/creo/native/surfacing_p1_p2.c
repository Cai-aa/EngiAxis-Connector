#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <ProArray.h>
#include <ProCollect.h>
#include <ProContour.h>
#include <ProCrvcollection.h>
#include <ProCsys.h>
#include <ProCurve.h>
#include <ProDataShareFeat.h>
#include <ProDirection.h>
#include <ProDtmCrv.h>
#include <ProEdge.h>
#include <ProElemId.h>
#include <ProElement.h>
#include <ProElempath.h>
#include <ProExtrude.h>
#include <ProFeatForm.h>
#include <ProFeatType.h>
#include <ProFeature.h>
#include <ProFlexOffset.h>
#include <ProFlxmdlOpts.h>
#include <ProGeomitem.h>
#include <ProGeomitemdata.h>
#include <ProItemerr.h>
#include <ProMdl.h>
#include <ProMdlUnits.h>
#include <ProModelitem.h>
#include <ProMove.h>
#include <ProObjects.h>
#include <ProQuilt.h>
#include <ProReference.h>
#include <ProRound.h>
#include <ProSelection.h>
#include <ProSolid.h>
#include <ProSolidBody.h>
#include <ProSrfcollection.h>
#include <ProSrfcopyOpts.h>
#include <ProStdSection.h>
#include <ProSurface.h>
#include <ProSurfacedata.h>
#include <ProThicken.h>
#include <ProTrim.h>
#include <ProUtil.h>
#include <ProUvStat.h>
#include <ProWindows.h>

#include "geometry.h"
#include "json_mini.h"
#include "modeling.h"
#include "surfacing_p1_p2.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define SP_MAX_IDS          2048
#define SP_MAX_AUDIT_SURFS  4096
#define SP_MAX_AUDIT_EDGES  8192
#define SP_MAX_OPEN_IDS      256
#define SP_MAX_WORST_EDGES    16

/* ========================================================================= */
/*                    Local String, JSON & Error Helpers                     */
/* ========================================================================= */

static int sp_utf8_to_wide(const char *utf8, wchar_t *dst, size_t dst_cap)
{
    if (!utf8 || !dst || dst_cap == 0)
        return 0;
    if (utf8[0] == '\0') {
        dst[0] = L'\0';
        return 1;
    }
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, dst, (int)dst_cap) > 0;
}

static void sp_wide_to_utf8(const wchar_t *wide, char *dst, size_t dst_cap)
{
    if (!dst || dst_cap == 0)
        return;
    dst[0] = '\0';
    if (!wide || !*wide)
        return;
    WideCharToMultiByte(CP_UTF8, 0, wide, -1, dst, (int)dst_cap, NULL, NULL);
}

static const char *sp_feat_status_name(ProFeatStatus st)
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

static void sp_emit_json(jbuf_t *b)
{
    if (!b || b->oom || !b->data) {
        const char *err = "{\"ok\":false,\"stage\":\"memory\",\"toolkit_code\":-1,\"created\":false}";
        modeling_emit_json(err, strlen(err));
    } else {
        modeling_emit_json(b->data, b->len);
    }
}

static void sp_emit_error_ex(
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
    sp_emit_json(&b);
    jb_free(&b);
}

static void sp_emit_error(const char *stage, ProError code, int created, const char *message)
{
    sp_emit_error_ex(stage, code, created, message, NULL, -1, NULL, 0);
}

static void sp_append_int_array(jbuf_t *b, const int *vals, int count)
{
    jb_char(b, '[');
    for (int i = 0; i < count; ++i) {
        if (i > 0) jb_char(b, ',');
        jb_int(b, vals[i]);
    }
    jb_char(b, ']');
}

/* ========================================================================= */
/*                  Model, Units, Volume & Receipt Helpers                   */
/* ========================================================================= */

static int sp_parse_model_spec(const char *raw, ProMdlName stem_out, ProMdlType *type_out)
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
    if (!sp_utf8_to_wide(stem, stem_out, PRO_MDLNAME_SIZE))
        return 0;
    if (!valid_name(stem_out, PRO_MDLNAME_SIZE - 1))
        return 0;
    if (type_out) *type_out = mtype;
    return 1;
}

static ProError sp_resolve_solid(const jval_t *req, ProSolid *solid_out, ProMdlType *type_out, int part_only)
{
    ProMdl mdl = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    const jval_t *mval = jobj_get(req, "model");
    if (mval && mval->type != J_NULL) {
        const char *mstr = NULL;
        if (!jval_as_string(mval, &mstr))
            return PRO_TK_BAD_INPUTS;
        ProMdlName stem;
        if (!sp_parse_model_spec(mstr, stem, &mtype))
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

static void sp_model_full_name_utf8(ProMdl mdl, ProMdlType mtype, char *out, size_t cap)
{
    ProMdlName wname = {0};
    char stem[PRO_MDLNAME_SIZE * 4] = {0};
    if (ProMdlMdlnameGet(mdl, wname) == PRO_TK_NO_ERROR)
        sp_wide_to_utf8(wname, stem, sizeof(stem));
    const char *ext = (mtype == PRO_MDL_ASSEMBLY) ? ".asm" : ".prt";
    snprintf(out, cap, "%s%s", stem, ext);
}

static void sp_get_len_to_mm(ProMdl mdl, double *scale_out)
{
    *scale_out = 1.0;
    ProUnitsystem usys;
    ProUnititem len_unit;
    if (ProMdlPrincipalunitsystemGet(mdl, &usys) != PRO_TK_NO_ERROR)
        return;
    if (ProUnitsystemUnitGet(&usys, PRO_UNITTYPE_LENGTH, &len_unit) != PRO_TK_NO_ERROR)
        return;

    ProName wuname = {0};
    char uname[128] = {0};
    if (ProUnitNameGet(&len_unit, wuname) == PRO_TK_NO_ERROR)
        sp_wide_to_utf8(wuname, uname, sizeof(uname));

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

static int sp_get_item_name_utf8(ProModelitem *item, char *out, size_t cap)
{
    out[0] = '\0';
    ProName wname = {0};
    if (ProModelitemNameGet(item, wname) == PRO_TK_NO_ERROR && wname[0]) {
        sp_wide_to_utf8(wname, out, cap);
        return 1;
    }
    if (ProModelitemDefaultnameGet(item, wname) == PRO_TK_NO_ERROR && wname[0]) {
        sp_wide_to_utf8(wname, out, cap);
        return 1;
    }
    return 0;
}

static double sp_read_volume_mm3(ProSolid solid, double len_to_mm)
{
    if (modeling_get_skip_massprops()) {
        return 0.0;
    }
    ProMassProperty mp;
    memset(&mp, 0, sizeof(mp));
    double s3 = len_to_mm * len_to_mm * len_to_mm;
    if (ProSolidMassPropertyWithDensityGet(solid, NULL, PRO_MP_DENS_USE_IF_MISSING, 1.0, &mp) == PRO_TK_NO_ERROR &&
        isfinite(mp.volume) && mp.volume >= 0.0) {
        return mp.volume * s3;
    }
    return 0.0;
}

static int sp_parse_feature_name(const jval_t *req, wchar_t wname[PRO_NAME_SIZE], int *has_name)
{
    *has_name = 0;
    wname[0] = L'\0';
    const char *name_utf8 = NULL;
    if (!jobj_get_string(req, "name", &name_utf8) || !*name_utf8)
        return 1;
    if (!sp_utf8_to_wide(name_utf8, wname, PRO_NAME_SIZE) || !valid_name(wname, PRO_NAME_SIZE - 1))
        return 0;
    *has_name = 1;
    return 1;
}

static int sp_parse_id_list(const jval_t *req, const char *key, int *ids_out, int max_count, int *count_out)
{
    *count_out = 0;
    const jval_t *arr = jobj_get(req, key);
    if (!arr || arr->type != J_ARRAY || arr->u.array.count == 0 || (int)arr->u.array.count > max_count)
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

/* ========================================================================= */
/*                    Element Tree & Collection Helpers                      */
/* ========================================================================= */

static ProError sp_elem_add_int(ProElement parent, ProElemId id, int value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementIntegerSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError sp_elem_add_double(ProElement parent, ProElemId id, double value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementDoubleSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError sp_elem_add_wstr(ProElement parent, ProElemId id, const wchar_t *value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementWstringSet(elem, (wchar_t *)value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError sp_elem_add_compound(ProElement parent, ProElemId id, ProElement *out)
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

static ProError sp_elem_add_item_ref(ProElement parent, ProElemId id, const ProModelitem *item)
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

static ProError sp_elem_add_collection(ProElement parent, ProElemId id, ProCollection coll)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(elem, coll);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

/* Creo 13.4 verified surface collection construction (aligned with features_ext.c:1286-1287) */
static ProError sp_build_surf_collection_ids(ProSolid solid, const int *surf_ids, int count, ProCollection *coll_out)
{
    *coll_out = NULL;
    if (!surf_ids || count <= 0)
        return PRO_TK_BAD_INPUTS;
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

static ProError sp_build_curve_collection_items(const ProModelitem *items, int count, ProCollection *coll_out)
{
    *coll_out = NULL;
    if (!items || count <= 0)
        return PRO_TK_BAD_INPUTS;
    ProCollection coll = NULL;
    ProCrvcollinstr instr = NULL;
    ProError st = ProCrvcollectionAlloc(&coll);
    if (st == PRO_TK_NO_ERROR) st = ProCrvcollinstrAlloc(PRO_CURVCOLL_ADD_ONE_INSTR, &instr);
    for (int i = 0; st == PRO_TK_NO_ERROR && i < count; ++i) {
        ProSelection sel = NULL;
        ProReference ref = NULL;
        st = ProSelectionAlloc(NULL, (ProModelitem *)&items[i], &sel);
        if (st == PRO_TK_NO_ERROR) st = ProSelectionToReference(sel, &ref);
        if (st == PRO_TK_NO_ERROR) st = ProCrvcollinstrReferenceAdd(instr, ref);
        if (ref) ProReferenceFree(ref);
        if (sel) ProSelectionFree(&sel);
    }
    if (st == PRO_TK_NO_ERROR) st = ProCrvcollectionInstructionAdd(coll, instr);
    if (st != PRO_TK_NO_ERROR && instr) ProCrvcollinstrFree(instr);
    if (st != PRO_TK_NO_ERROR && coll) {
        ProCollectionFree(&coll);
        coll = NULL;
    }
    *coll_out = coll;
    return st;
}

static ProError sp_build_edge_collection(ProSolid solid, const int *edge_ids, int count, ProCollection *coll_out)
{
    if (!edge_ids || count <= 0 || count > SP_MAX_IDS)
        return PRO_TK_BAD_INPUTS;
    ProModelitem *items = (ProModelitem *)calloc((size_t)count, sizeof(ProModelitem));
    if (!items)
        return PRO_TK_OUT_OF_MEMORY;
    ProError st = PRO_TK_NO_ERROR;
    for (int i = 0; i < count && st == PRO_TK_NO_ERROR; ++i) {
        st = ProModelitemInit((ProMdl)solid, edge_ids[i], PRO_EDGE, &items[i]);
    }
    if (st == PRO_TK_NO_ERROR)
        st = sp_build_curve_collection_items(items, count, coll_out);
    free(items);
    return st;
}

static ProError sp_create_feature(
    ProSolid solid,
    ProElement tree,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    ProModelitem owner;
    ProSelection model_sel = NULL;
    ProFeatureCreateOptions *opts = NULL;
    ProFeatureCreateOptions opt = PRO_FEAT_CR_NO_OPTS;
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

typedef struct {
    int feature_id;
    char feature_status[64];
    char feature_name[PRO_NAME_SIZE * 4];
    unsigned int status_flags;
    double volume_before_mm3;
    double volume_after_mm3;
    double delta_volume_mm3;
} sp_receipt_t;

static int sp_verify_receipt(
    ProSolid solid,
    ProFeature *feat,
    double len_to_mm,
    double vol_before_mm3,
    sp_receipt_t *receipt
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
    const char *fstat_str = sp_feat_status_name(fstat);

    if (regen_st != PRO_TK_NO_ERROR) {
        sp_emit_error_ex("regenerate", regen_st, 1,
                         "ProSolidRegenerate failed after surfacing feature creation.",
                         NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    ProBoolean is_incomplete = PRO_B_FALSE;
    if (ProFeatureIsIncomplete(feat, &is_incomplete) == PRO_TK_NO_ERROR && is_incomplete == PRO_B_TRUE) {
        sp_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                         "Created surfacing feature remains incomplete after regeneration.",
                         NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    unsigned int bad_mask = PRO_FEAT_STAT_FAILED | PRO_FEAT_STAT_CHILD_OF_FAILED |
                            PRO_FEAT_STAT_CHILD_OF_EXT_FAILED | PRO_FEAT_STAT_UNREGENERATED |
                            PRO_FEAT_STAT_INACTIVE;
    if (fstat != PRO_FEAT_ACTIVE || (fflags & bad_mask) != 0) {
        sp_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                         "Surfacing feature is not ACTIVE or has regeneration failure flags.",
                         NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    double vol_after = sp_read_volume_mm3(solid, len_to_mm);
    receipt->status_flags = fflags;
    snprintf(receipt->feature_status, sizeof(receipt->feature_status), "%s", fstat_str);
    sp_get_item_name_utf8((ProModelitem *)feat, receipt->feature_name, sizeof(receipt->feature_name));
    receipt->volume_after_mm3 = vol_after;
    receipt->delta_volume_mm3 = vol_after - vol_before_mm3;
    if (!modeling_get_defer_repaint()) {
        ProWindowRepaint(PRO_VALUE_UNUSED);
    }
    return 1;
}

static void sp_append_receipt(jbuf_t *b, int *first, const char *model_name, const sp_receipt_t *r)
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
/*                Geometry Lookup & Visitor Utility Helpers                  */
/* ========================================================================= */

typedef struct {
    int count;
    int max_count;
    ProModelitem *items;
} sp_geom_list_t;

static ProError sp_collect_geom_visit(ProGeomitem *gitem, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !gitem)
        return PRO_TK_NO_ERROR;
    sp_geom_list_t *list = (sp_geom_list_t *)app_data;
    if (list->count < list->max_count) {
        list->items[list->count++] = *gitem;
    }
    return PRO_TK_NO_ERROR;
}

static int sp_collect_feature_geomitems(ProFeature *feat, ProType gtype, ProModelitem *items_out, int max_count)
{
    sp_geom_list_t list = {0, max_count, items_out};
    ProFeatureGeomitemVisit(feat, gtype, sp_collect_geom_visit, NULL, &list);
    return list.count;
}

typedef struct {
    int count;
    int max_count;
    int *ids;
} sp_id_list_ctx_t;

static ProError sp_quilt_surf_id_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !surf)
        return PRO_TK_NO_ERROR;
    sp_id_list_ctx_t *ctx = (sp_id_list_ctx_t *)app_data;
    int sid = -1;
    if (ProSurfaceIdGet(surf, &sid) == PRO_TK_NO_ERROR && sid >= 0 && ctx->count < ctx->max_count) {
        ctx->ids[ctx->count++] = sid;
    }
    return PRO_TK_NO_ERROR;
}

static int sp_collect_quilt_surface_ids(ProSolid solid, int quilt_id, int *ids_out, int max_count)
{
    ProQuilt quilt = NULL;
    if (ProQuiltInit(solid, quilt_id, &quilt) != PRO_TK_NO_ERROR || !quilt)
        return 0;
    sp_id_list_ctx_t ctx = {0, max_count, ids_out};
    ProQuiltSurfaceVisit(quilt, sp_quilt_surf_id_visit, NULL, &ctx);
    return ctx.count;
}

static int sp_resolve_feature_quilt_ids(ProSolid solid, ProFeature *feat, int *quilt_ids_out, int max_count)
{
    ProModelitem qitems[64];
    int cap = max_count < 64 ? max_count : 64;
    int nq = sp_collect_feature_geomitems(feat, PRO_QUILT, qitems, cap);
    int out_n = 0;
    for (int i = 0; i < nq && out_n < cap; ++i) {
        quilt_ids_out[out_n++] = qitems[i].id;
    }
    if (out_n > 0)
        return out_n;

    /* Fallback: inspect first created surface and ask for its owner quilt */
    ProModelitem sitems[8];
    int ns = sp_collect_feature_geomitems(feat, PRO_SURFACE, sitems, 8);
    for (int i = 0; i < ns && out_n < cap; ++i) {
        ProSurface surf = NULL;
        ProQuilt q = NULL;
        int qid = -1;
        if (ProSurfaceInit((ProMdl)solid, sitems[i].id, &surf) == PRO_TK_NO_ERROR && surf &&
            ProSurfaceQuiltGet(solid, surf, &q) == PRO_TK_NO_ERROR && q &&
            ProQuiltIdGet(q, &qid) == PRO_TK_NO_ERROR && qid >= 0) {
            int dup = 0;
            for (int k = 0; k < out_n; ++k) {
                if (quilt_ids_out[k] == qid) { dup = 1; break; }
            }
            if (!dup) quilt_ids_out[out_n++] = qid;
        }
    }
    return out_n;
}

typedef struct {
    const char *target_name;
    int found;
    ProModelitem item;
} sp_find_dtm_ctx_t;

static ProError sp_find_dtm_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    if (ProFeatureStatusGet(feat, &fst) != PRO_TK_NO_ERROR || fst != PRO_FEAT_ACTIVE)
        return PRO_TK_NO_ERROR;
    ProFeattype ftype = 0;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR || ftype != PRO_FEAT_DATUM)
        return PRO_TK_NO_ERROR;

    sp_find_dtm_ctx_t *ctx = (sp_find_dtm_ctx_t *)app_data;
    char fname[PRO_NAME_SIZE * 4] = {0};
    sp_get_item_name_utf8((ProModelitem *)feat, fname, sizeof(fname));
    ProModelitem sitem;
    if (sp_collect_feature_geomitems(feat, PRO_SURFACE, &sitem, 1) != 1)
        return PRO_TK_NO_ERROR;

    int matched = (_stricmp(fname, ctx->target_name) == 0);
    if (!matched) {
        char gname[PRO_NAME_SIZE * 4] = {0};
        sp_get_item_name_utf8(&sitem, gname, sizeof(gname));
        matched = (_stricmp(gname, ctx->target_name) == 0);
    }
    if (matched) {
        ctx->found = 1;
        ctx->item = sitem;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static int sp_find_datum_plane_by_name(ProSolid solid, const char *name, ProModelitem *out)
{
    if (!name || !*name)
        return 0;
    sp_find_dtm_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.target_name = name;
    ProSolidFeatVisit(solid, sp_find_dtm_visit, NULL, &ctx);
    if (ctx.found) {
        *out = ctx.item;
        return 1;
    }
    return 0;
}

typedef struct {
    ProSolid solid;
    double dir[3];
    int found;
    double best_abs_dot;
    int flip;
    ProModelitem best_item;
} sp_find_dir_pln_ctx_t;

static ProError sp_find_dir_pln_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    ProFeattype ftype = 0;
    if (ProFeatureStatusGet(feat, &fst) != PRO_TK_NO_ERROR || fst != PRO_FEAT_ACTIVE)
        return PRO_TK_NO_ERROR;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR || ftype != PRO_FEAT_DATUM)
        return PRO_TK_NO_ERROR;

    sp_find_dir_pln_ctx_t *ctx = (sp_find_dir_pln_ctx_t *)app_data;
    ProModelitem sitem;
    if (sp_collect_feature_geomitems(feat, PRO_SURFACE, &sitem, 1) != 1)
        return PRO_TK_NO_ERROR;

    ProSurface surf = NULL;
    if (ProSurfaceInit((ProMdl)ctx->solid, sitem.id, &surf) != PRO_TK_NO_ERROR || !surf)
        return PRO_TK_NO_ERROR;
    ProGeomitemdata *gdata = NULL;
    if (ProSurfaceDataGet(surf, &gdata) != PRO_TK_NO_ERROR || !gdata)
        return PRO_TK_NO_ERROR;
    ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
    if (sdata && sdata->type == PRO_SRF_PLANE) {
        double n[3] = {
            sdata->srf_shape.plane.e3[0],
            sdata->srf_shape.plane.e3[1],
            sdata->srf_shape.plane.e3[2]
        };
        double nl = sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
        if (nl > 1e-12) {
            n[0] /= nl; n[1] /= nl; n[2] /= nl;
            double d = n[0] * ctx->dir[0] + n[1] * ctx->dir[1] + n[2] * ctx->dir[2];
            double ad = fabs(d);
            if (!ctx->found || ad > ctx->best_abs_dot) {
                ctx->found = 1;
                ctx->best_abs_dot = ad;
                ctx->flip = (d < 0.0) ? 1 : 0;
                ctx->best_item = sitem;
            }
        }
    }
    ProGeomitemdataFree(&gdata);
    return PRO_TK_NO_ERROR;
}

static double sp_vec_dot(const double a[3], const double b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static double sp_vec_norm(const double a[3])
{
    return sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]);
}

static void sp_vec_cross(const double a[3], const double b[3], double out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

static int sp_vec_normalize(const double in[3], double out[3])
{
    double l = sp_vec_norm(in);
    if (!isfinite(l) || l < 1e-12)
        return 0;
    out[0] = in[0] / l;
    out[1] = in[1] / l;
    out[2] = in[2] / l;
    return 1;
}

/* ========================================================================= */
/*                     1. P1: op_quilt_trim (ProTrim.h)                      */
/* ========================================================================= */

static void op_quilt_trim(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = sp_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int target_quilt_id = -1;
    int target_surface_id = -1;
    jobj_get_int(req, "target_quilt_id", &target_quilt_id);
    jobj_get_int(req, "target_surface_id", &target_surface_id);
    if (target_quilt_id < 0 && target_surface_id < 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "quilt_trim requires target_quilt_id (or target_surface_id).");
        return;
    }

    ProModelitem target_item;
    if (target_quilt_id >= 0) {
        st = ProModelitemInit((ProMdl)solid, target_quilt_id, PRO_QUILT, &target_item);
    } else {
        st = ProModelitemInit((ProMdl)solid, target_surface_id, PRO_SURFACE, &target_item);
        if (st == PRO_TK_NO_ERROR) {
            ProSurface srf = NULL;
            ProQuilt q = NULL;
            int qid = -1;
            if (ProSurfaceInit((ProMdl)solid, target_surface_id, &srf) == PRO_TK_NO_ERROR && srf &&
                ProSurfaceQuiltGet(solid, srf, &q) == PRO_TK_NO_ERROR && q &&
                ProQuiltIdGet(q, &qid) == PRO_TK_NO_ERROR && qid >= 0) {
                target_quilt_id = qid;
            }
        }
    }
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("reference", st, 0, "Could not resolve target quilt/surface reference.");
        return;
    }

    int trimmer_quilt_id = -1;
    int trimmer_plane_id = -1;
    int trimmer_curve_id = -1;
    int trimmer_feature_id = -1;
    const char *datum_name = NULL;
    jobj_get_int(req, "trimmer_quilt_id", &trimmer_quilt_id);
    jobj_get_int(req, "trimmer_plane_id", &trimmer_plane_id);
    jobj_get_int(req, "trimmer_curve_id", &trimmer_curve_id);
    jobj_get_int(req, "trimmer_feature_id", &trimmer_feature_id);
    jobj_get_string(req, "datum_name", &datum_name);

    int use_curve = (trimmer_curve_id >= 0 || trimmer_feature_id >= 0);
    int use_quilt_or_plane = (trimmer_quilt_id >= 0 || trimmer_plane_id >= 0 || (datum_name && *datum_name));
    if (use_curve == use_quilt_or_plane) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                      "Specify exactly one trimming tool: trimmer_quilt_id, trimmer_plane_id/datum_name, or trimmer_curve_id/trimmer_feature_id.");
        return;
    }

    const char *keep_side = "side_one";
    jobj_get_string(req, "keep_side", &keep_side);
    int matl_side = PRO_TRIM_MATL_SIDE_ONE;
    int prim_side = PRO_TRIM_PRIM_QLT_SIDE_ONE;
    if (_stricmp(keep_side, "side_two") == 0) {
        matl_side = PRO_TRIM_MATL_SIDE_TWO;
        prim_side = PRO_TRIM_PRIM_QLT_SIDE_TWO;
    } else if (_stricmp(keep_side, "both") == 0) {
        matl_side = PRO_TRIM_MATL_BOTH_SIDES;
        prim_side = PRO_TRIM_PRIM_QLT_SIDE_ONE;
    } else if (_stricmp(keep_side, "side_one") != 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "keep_side must be 'side_one', 'side_two', or 'both'.");
        return;
    }

    int keep_trim_surf = 1;
    jobj_get_bool(req, "keep_trimming_surface", &keep_trim_surf);

    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (!sp_parse_feature_name(req, wname, &has_name)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
        return;
    }

    double len_to_mm = 1.0;
    sp_get_len_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = sp_read_volume_mm3(solid, len_to_mm);

    ProModelitem trimmer_item;
    ProCollection crv_coll = NULL;
    const char *trim_mode_str = "quilt";
    int trimmer_is_quilt_or_srf = 0;

    if (use_curve) {
        trim_mode_str = "curve";
        ProModelitem crv_items[256];
        int n_crvs = 0;
        if (trimmer_curve_id >= 0) {
            st = ProModelitemInit((ProMdl)solid, trimmer_curve_id, PRO_CURVE, &crv_items[0]);
            if (st != PRO_TK_NO_ERROR)
                st = ProModelitemInit((ProMdl)solid, trimmer_curve_id, PRO_COMP_CRV, &crv_items[0]);
            if (st == PRO_TK_NO_ERROR) n_crvs = 1;
        } else {
            ProFeature tfeat;
            st = ProFeatureInit(solid, trimmer_feature_id, &tfeat);
            if (st == PRO_TK_NO_ERROR) {
                n_crvs = sp_collect_feature_geomitems(&tfeat, PRO_CURVE, crv_items, 256);
                if (n_crvs == 0)
                    n_crvs = sp_collect_feature_geomitems(&tfeat, PRO_COMP_CRV, crv_items, 256);
                if (n_crvs == 0) st = PRO_TK_E_NOT_FOUND;
            }
        }
        if (st != PRO_TK_NO_ERROR || n_crvs <= 0) {
            sp_emit_error("reference", st == PRO_TK_NO_ERROR ? PRO_TK_E_NOT_FOUND : st, 0,
                          "Could not resolve trimming curve(s) from trimmer_curve_id/trimmer_feature_id.");
            return;
        }
        st = sp_build_curve_collection_items(crv_items, n_crvs, &crv_coll);
        if (st != PRO_TK_NO_ERROR || !crv_coll) {
            sp_emit_error("reference", st, 0, "Failed to build curve collection for quilt trim.");
            return;
        }
    } else if (trimmer_quilt_id >= 0) {
        trim_mode_str = "quilt";
        trimmer_is_quilt_or_srf = 1;
        st = ProModelitemInit((ProMdl)solid, trimmer_quilt_id, PRO_QUILT, &trimmer_item);
        if (st != PRO_TK_NO_ERROR) {
            sp_emit_error("reference", st, 0, "Could not resolve trimmer_quilt_id.");
            return;
        }
    } else if (trimmer_plane_id >= 0) {
        trim_mode_str = "plane";
        st = ProModelitemInit((ProMdl)solid, trimmer_plane_id, PRO_SURFACE, &trimmer_item);
        if (st != PRO_TK_NO_ERROR) {
            sp_emit_error("reference", st, 0, "Could not resolve trimmer_plane_id.");
            return;
        }
    } else {
        trim_mode_str = "plane";
        if (!sp_find_datum_plane_by_name(solid, datum_name, &trimmer_item)) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not find trimming datum plane by datum_name.");
            return;
        }
    }

    ProElement tree = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_CUT);
    if (use_curve) {
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SRF_TRIM_TYPE, PRO_SURF_TRIM_USE_CRV);
        if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_TRIM_TYPE, PRO_SURF_TRIM_USE_CRV);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(tree, PRO_E_TRIM_QUILT, &target_item);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_collection(tree, PRO_E_STD_CURVE_COLLECTION_APPL, crv_coll);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_MATERIAL_SIDE, matl_side);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_PRIMARY_QLTSIDE, prim_side);
    } else {
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_FORM, PRO_USE_SURFS);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SRF_TRIM_TYPE, PRO_SURF_TRIM_USE_QLT);
        if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_TRIM_TYPE, PRO_SURF_TRIM_USE_QLT);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(tree, PRO_E_TRIM_QUILT, &target_item);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(tree, PRO_E_STD_USEQLT_QLT, &trimmer_item);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_MATERIAL_SIDE, matl_side);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_PRIMARY_QLTSIDE, prim_side);
        if (st == PRO_TK_NO_ERROR && trimmer_is_quilt_or_srf) {
            st = sp_elem_add_int(tree, PRO_E_KEEP_TRIM_SURF_OPT,
                                 keep_trim_surf ? PRO_KEEP_TRIM_SURF_OPT_YES : PRO_KEEP_TRIM_SURF_OPT_NO);
        }
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, &feat, &errors);
    if (tree) ProElementFree(&tree);
    if (crv_coll) ProCollectionFree(&crv_coll);

    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error_ex("quilt_trim", st, 0, "Failed to create quilt trim feature (ProTrim.h).", &errors, -1, NULL, 0);
        return;
    }

    sp_receipt_t receipt;
    if (!sp_verify_receipt(solid, &feat, len_to_mm, vol_before, &receipt))
        return;

    int result_quilts[16];
    int n_res_quilts = sp_resolve_feature_quilt_ids(solid, &feat, result_quilts, 16);
    int out_quilt_id = (n_res_quilts > 0) ? result_quilts[0] : target_quilt_id;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    sp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    sp_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "trim_mode", &first); jb_str(&out, trim_mode_str);
    jb_key(&out, "keep_side", &first); jb_str(&out, keep_side);
    jb_key(&out, "target_quilt_id", &first); jb_int(&out, target_quilt_id);
    jb_key(&out, "quilt_id", &first); jb_int(&out, out_quilt_id);
    if (n_res_quilts > 0) {
        jb_key(&out, "quilt_ids", &first);
        sp_append_int_array(&out, result_quilts, n_res_quilts);
    }
    jb_char(&out, '}');
    sp_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          2. P1: op_surface_offset_copy (Independent Quilt Copy/Offset)    */
/* ========================================================================= */

static ProError sp_try_create_surface_copy_dtm(
    ProSolid solid,
    ProCollection surf_coll,
    int has_name,
    const wchar_t *wname,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    ProElement tree = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_FORM, PRO_COPY);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SRF_COPY_TYPE, PRO_SRFCOPY_AS_IS);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_collection(tree, PRO_E_STD_SURF_COLLECTION_APPL, surf_coll);
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    return st;
}

static ProError sp_try_create_surface_copy_dsf(
    ProSolid solid,
    ProCollection surf_coll,
    int has_name,
    const wchar_t *wname,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    /* Local Copy Geometry (ProDataShareFeat.h) -> independent quilt inside same part */
    ProModelitem mdl_item;
    ProError st = ProMdlToModelitem((ProMdl)solid, &mdl_item);
    if (st != PRO_TK_NO_ERROR)
        return st;
    ProElement tree = NULL, loc = NULL, pg_refs = NULL, refs_coll = NULL, srfs_cpy = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_GEOM_COPY);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_CG_FEAT_SUB_TYPE, PRO_CG_COPY_GEOM);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_CG_REFS_TYPE, PRO_CG_COLL_REFS);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(tree, PRO_E_CG_LOCATION, &loc);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(loc, PRO_E_DSF_EXT_LOCAL_TYPE, PRO_DSF_PLACE_LOCAL);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(loc, PRO_E_DSF_SEL_REF_MDL, &mdl_item);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(tree, PRO_E_CG_PG_OR_REFS, &pg_refs);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(pg_refs, PRO_E_CG_REFS_COLL, &refs_coll);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_collection(refs_coll, PRO_E_STD_SURF_COLLECTION_APPL, surf_coll);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(tree, PRO_E_CG_SRFS_COPY, &srfs_cpy);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(srfs_cpy, PRO_E_SRF_COPY_TYPE, PRO_SRFCOPY_AS_IS);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_DSF_DEPENDENCY, PRO_DSF_UPDATE_AUTOMATICALLY);
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    return st;
}

static void sp_delete_feature_silent(ProSolid solid, int feat_id)
{
    if (feat_id < 0) return;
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

static ProError sp_try_create_fmx_offset_on_surfs(
    ProSolid solid,
    ProCollection surf_coll,
    double abs_off_model,
    int dir_sign,
    int attach_geom,
    int has_name,
    const wchar_t *wname,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    ProElement tree = NULL, flx_opts = NULL;
    int dir_opt = (dir_sign < 0) ? PRO_FLXOGF_DIR_FLIP : PRO_FLXOGF_DIR_NORMAL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_FLX_OGF);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_collection(tree, PRO_E_STD_SURF_COLLECTION_APPL, surf_coll);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(tree, PRO_E_OGF_OFFSET_VAL, abs_off_model);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_OGF_DIR_OPT, dir_opt);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(tree, PRO_E_FLEX_OPTS_CMPND, &flx_opts);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(flx_opts, PRO_E_FLEX_TRF_SEL_ATT_GEOM, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) {
        st = sp_elem_add_int(flx_opts, PRO_E_FLEX_ATTACH_GEOM,
                             attach_geom ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
    }
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(flx_opts, PRO_E_FLEX_CR_RND_GEOM, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(flx_opts, PRO_E_FLEX_PROPAGATE_TANGENCY, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(flx_opts, PRO_E_FLEX_DFLT_CONDITIONS, PRO_FLEXMODEL_OPT_YES);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(flx_opts, PRO_E_FLEX_MAINTAIN_TOPO, PRO_FLEXMODEL_OPT_NO);
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    return st;
}

static ProError sp_try_create_surface_offset(
    ProSolid solid,
    ProCollection surf_coll,
    const ProModelitem *single_ref,
    double offset_model,
    int dir_sign,
    int offset_method,
    int use_legacy_srf_elem,
    int has_name,
    const wchar_t *wname,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    ProElement tree = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_OFFSET);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) {
        if (use_legacy_srf_elem && single_ref) {
            st = sp_elem_add_item_ref(tree, PRO_E_SRF_OFFS_SRF, single_ref);
        } else {
            st = sp_elem_add_collection(tree, PRO_E_STD_SURF_COLLECTION_APPL, surf_coll);
        }
    }
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(tree, PRO_E_SRF_OFFS_OFFSET, offset_model);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SRF_OFFS_DIRECTION, dir_sign);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SRF_OFFS_METHOD, offset_method);
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    return st;
}

static void op_surface_offset_copy(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = sp_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *mode_str = "copy";
    jobj_get_string(req, "mode", &mode_str);
    int is_offset = 0;
    if (_stricmp(mode_str, "offset") == 0) {
        is_offset = 1;
    } else if (_stricmp(mode_str, "copy") != 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "mode must be 'copy' or 'offset'.");
        return;
    }

    double offset_mm = 0.0;
    jobj_get_double(req, "offset_mm", &offset_mm);
    if (!isfinite(offset_mm)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "offset_mm must be finite.");
        return;
    }
    if (is_offset && fabs(offset_mm) < 1e-6) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "mode='offset' requires nonzero offset_mm.");
        return;
    }
    if (!is_offset && fabs(offset_mm) > 1e-6) {
        /* If caller passed mode='copy' with nonzero offset, keep copy semantics strict */
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "mode='copy' requires offset_mm == 0 (use mode='offset' for nonzero offset).");
        return;
    }

    int flip_dir = 0;
    jobj_get_bool(req, "flip_direction", &flip_dir);
    const char *method_str = "normal_to_surface";
    jobj_get_string(req, "offset_method", &method_str);
    int offset_method = (_stricmp(method_str, "auto_scale") == 0)
        ? PRO_OFFS_METH_AUTOSCALE : PRO_OFFS_METH_NORMTOSURF;

    int quilt_id = -1;
    jobj_get_int(req, "quilt_id", &quilt_id);
    int surf_ids[SP_MAX_IDS];
    int n_surfs = 0;
    int has_surf_ids = sp_parse_id_list(req, "surface_ids", surf_ids, SP_MAX_IDS, &n_surfs);

    if (quilt_id < 0 && !has_surf_ids) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "surface_offset_copy requires quilt_id or surface_ids.");
        return;
    }
    if (quilt_id >= 0 && !has_surf_ids) {
        n_surfs = sp_collect_quilt_surface_ids(solid, quilt_id, surf_ids, SP_MAX_IDS);
        if (n_surfs <= 0) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not collect surfaces from quilt_id.");
            return;
        }
    }

    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (!sp_parse_feature_name(req, wname, &has_name)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
        return;
    }

    double len_to_mm = 1.0;
    sp_get_len_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = sp_read_volume_mm3(solid, len_to_mm);

    ProCollection surf_coll = NULL;
    st = sp_build_surf_collection_ids(solid, surf_ids, n_surfs, &surf_coll);
    if (st != PRO_TK_NO_ERROR || !surf_coll) {
        sp_emit_error("reference", st, 0, "Could not build surface collection for surface_offset_copy.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    const char *method_used = is_offset ? "pro_feat_offset" : "pro_feat_datum_surf_copy";

    int copy_quilt_id_override = -1;
    if (!is_offset) {
        st = sp_try_create_surface_copy_dtm(solid, surf_coll, has_name, wname, &feat, &errors);
        if (st != PRO_TK_NO_ERROR) {
            memset(&errors, 0, sizeof(errors));
            method_used = "pro_feat_geom_copy_local";
            st = sp_try_create_surface_copy_dsf(solid, surf_coll, has_name, wname, &feat, &errors);
        }
    } else {
        int dir_sign = ((offset_mm < 0.0) ^ (flip_dir != 0)) ? -1 : 1;
        double abs_off_model = fabs(offset_mm) / len_to_mm;

        /* Primary Creo 13.4 path: Copy source surfaces to a brand-new independent quilt
         * (PRO_FEAT_GEOM_COPY local), then offset the copied quilt via Flexible Modeling
         * Offset Geometry (PRO_FEAT_FLX_OGF, ProFlexOffset.h). Original quilt stays untouched. */
        ProFeature copy_feat;
        memset(&copy_feat, 0, sizeof(copy_feat));
        st = sp_try_create_surface_copy_dsf(solid, surf_coll, 0, NULL, &copy_feat, &errors);
        if (st == PRO_TK_NO_ERROR) {
            int copy_quilts[16];
            int n_cq = sp_resolve_feature_quilt_ids(solid, &copy_feat, copy_quilts, 16);
            int copy_sids[SP_MAX_IDS];
            int n_cs = (n_cq > 0) ? sp_collect_quilt_surface_ids(solid, copy_quilts[0], copy_sids, SP_MAX_IDS) : 0;
            ProCollection copy_coll = NULL;
            if (n_cs > 0 && sp_build_surf_collection_ids(solid, copy_sids, n_cs, &copy_coll) == PRO_TK_NO_ERROR) {
                memset(&errors, 0, sizeof(errors));
                method_used = "pro_feat_geom_copy_plus_flx_ogf";
                st = sp_try_create_fmx_offset_on_surfs(
                    solid, copy_coll, abs_off_model, dir_sign, 1,
                    has_name, wname, &feat, &errors
                );
                if (st == PRO_TK_NO_ERROR) {
                    copy_quilt_id_override = copy_quilts[0];
                } else {
                    sp_delete_feature_silent(solid, copy_feat.id);
                }
                ProCollectionFree(&copy_coll);
            } else {
                sp_delete_feature_silent(solid, copy_feat.id);
                st = PRO_TK_E_NOT_FOUND;
            }
        }
        /* Fallback 2: direct detached PRO_FEAT_FLX_OGF on original surfaces */
        if (st != PRO_TK_NO_ERROR) {
            memset(&errors, 0, sizeof(errors));
            method_used = "pro_feat_flx_ogf_detached";
            st = sp_try_create_fmx_offset_on_surfs(
                solid, surf_coll, abs_off_model, dir_sign, 0,
                has_name, wname, &feat, &errors
            );
        }
        /* Fallback 3: legacy PRO_FEAT_OFFSET */
        if (st != PRO_TK_NO_ERROR) {
            memset(&errors, 0, sizeof(errors));
            method_used = "pro_feat_offset";
            st = sp_try_create_surface_offset(solid, surf_coll, NULL, abs_off_model, dir_sign,
                                              offset_method, 0, has_name, wname, &feat, &errors);
        }
    }

    if (surf_coll) ProCollectionFree(&surf_coll);

    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error_ex("surface_offset_copy", st, 0,
                         "Failed to create independent copied/offset datum surface quilt.", &errors, -1, NULL, 0);
        return;
    }

    sp_receipt_t receipt;
    if (!sp_verify_receipt(solid, &feat, len_to_mm, vol_before, &receipt))
        return;

    int new_quilts[16];
    int n_new_quilts = sp_resolve_feature_quilt_ids(solid, &feat, new_quilts, 16);
    int new_quilt_id = (n_new_quilts > 0) ? new_quilts[0] : copy_quilt_id_override;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    sp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    sp_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "mode", &first); jb_str(&out, is_offset ? "offset" : "copy");
    jb_key(&out, "offset_mm", &first); jb_double(&out, offset_mm);
    jb_key(&out, "source_surface_count", &first); jb_int(&out, n_surfs);
    jb_key(&out, "quilt_id", &first); jb_int(&out, new_quilt_id);
    jb_key(&out, "creation_method", &first); jb_str(&out, method_used);
    jb_char(&out, '}');
    sp_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*              3. P1: op_surface_extend (PRO_FEAT_EXTEND)                   */
/* ========================================================================= */

typedef struct {
    ProSolid solid;
    int quilt_id;
    int ids[SP_MAX_IDS];
    int count;
    int collect_open_only;
} sp_qlt_edges_ctx_t;

static int sp_id_in_array(const int *arr, int n, int val)
{
    for (int i = 0; i < n; ++i) {
        if (arr[i] == val) return 1;
    }
    return 0;
}

static ProError sp_qlt_edge_visit(ProEdge edge, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !edge)
        return PRO_TK_NO_ERROR;
    sp_qlt_edges_ctx_t *ctx = (sp_qlt_edges_ctx_t *)app_data;
    int eid = -1;
    if (ProEdgeIdGet(edge, &eid) != PRO_TK_NO_ERROR || eid < 0)
        return PRO_TK_NO_ERROR;
    if (sp_id_in_array(ctx->ids, ctx->count, eid))
        return PRO_TK_NO_ERROR;

    ProEdge ne1 = NULL, ne2 = NULL;
    ProSurface f1 = NULL, f2 = NULL;
    if (ProEdgeNeighborsGet(edge, &ne1, &ne2, &f1, &f2) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;

    int is_open = (f1 == NULL || f2 == NULL || f1 == f2);
    if (ctx->collect_open_only && !is_open)
        return PRO_TK_NO_ERROR;
    if (!ctx->collect_open_only && is_open)
        return PRO_TK_NO_ERROR;

    if (ctx->count < SP_MAX_IDS) {
        ctx->ids[ctx->count++] = eid;
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProSurface surf;
    sp_qlt_edges_ctx_t *ectx;
} sp_surf_cntr_wrap_t;

static ProError sp_qlt_cntr_visit(ProContour cntr, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !cntr)
        return PRO_TK_NO_ERROR;
    sp_surf_cntr_wrap_t *w = (sp_surf_cntr_wrap_t *)app_data;
    ProContourEdgeVisit(w->surf, cntr, sp_qlt_edge_visit, NULL, w->ectx);
    return PRO_TK_NO_ERROR;
}

static ProError sp_qlt_surf_edges_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !surf)
        return PRO_TK_NO_ERROR;
    sp_qlt_edges_ctx_t *ectx = (sp_qlt_edges_ctx_t *)app_data;
    sp_surf_cntr_wrap_t w = {surf, ectx};
    ProSurfaceContourVisit(surf, sp_qlt_cntr_visit, NULL, &w);
    return PRO_TK_NO_ERROR;
}

static int sp_infer_quilt_from_edge(ProSolid solid, int edge_id)
{
    ProEdge edge = NULL;
    if (ProEdgeInit(solid, edge_id, &edge) != PRO_TK_NO_ERROR || !edge)
        return -1;
    ProEdge ne1 = NULL, ne2 = NULL;
    ProSurface f1 = NULL, f2 = NULL;
    if (ProEdgeNeighborsGet(edge, &ne1, &ne2, &f1, &f2) != PRO_TK_NO_ERROR)
        return -1;
    ProSurface cand = f1 ? f1 : f2;
    if (!cand) return -1;
    ProQuilt q = NULL;
    int qid = -1;
    if (ProSurfaceQuiltGet(solid, cand, &q) == PRO_TK_NO_ERROR && q &&
        ProQuiltIdGet(q, &qid) == PRO_TK_NO_ERROR) {
        return qid;
    }
    return -1;
}

static void op_surface_extend(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = sp_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int quilt_id = -1;
    jobj_get_int(req, "quilt_id", &quilt_id);
    int edge_ids[SP_MAX_IDS];
    int n_edges = 0;
    int has_edges = sp_parse_id_list(req, "edge_ids", edge_ids, SP_MAX_IDS, &n_edges);

    if (!has_edges && quilt_id < 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "surface_extend requires edge_ids or quilt_id.");
        return;
    }
    if (!has_edges) {
        ProQuilt q = NULL;
        if (ProQuiltInit(solid, quilt_id, &q) != PRO_TK_NO_ERROR || !q) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve quilt_id.");
            return;
        }
        sp_qlt_edges_ctx_t ectx;
        memset(&ectx, 0, sizeof(ectx));
        ectx.solid = solid;
        ectx.quilt_id = quilt_id;
        ectx.collect_open_only = 1;
        ProQuiltSurfaceVisit(q, sp_qlt_surf_edges_visit, NULL, &ectx);
        if (ectx.count <= 0) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0,
                          "Quilt has no open boundary edges to extend (quilt appears closed).");
            return;
        }
        n_edges = ectx.count;
        memcpy(edge_ids, ectx.ids, (size_t)n_edges * sizeof(int));
    } else if (quilt_id < 0) {
        quilt_id = sp_infer_quilt_from_edge(solid, edge_ids[0]);
    }

    double distance_mm = 0.0;
    int has_dist = jobj_get_double(req, "distance_mm", &distance_mm);
    int to_plane_id = -1;
    const char *to_datum_name = NULL;
    jobj_get_int(req, "to_plane_id", &to_plane_id);
    jobj_get_string(req, "to_datum_name", &to_datum_name);
    int has_ref_plane = (to_plane_id >= 0 || (to_datum_name && *to_datum_name));

    if (!has_ref_plane && (!has_dist || !isfinite(distance_mm) || distance_mm <= 1e-6)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                      "surface_extend requires positive distance_mm or to_plane_id/to_datum_name.");
        return;
    }

    const char *ext_mode = "same";
    jobj_get_string(req, "extend_mode", &ext_mode);
    /* Calibrated directly from Creo 13.4 ProElemtreeWrite XML for PRO_FEAT_EXTEND:
     * PRO_E_SURF_EXTEND_TYPE: 2 = Same surface (default), 1 = Tangent, 3 = Approx */
    int ext_type_val = 2;
    if (_stricmp(ext_mode, "tangent") == 0) {
        ext_type_val = 1;
    } else if (_stricmp(ext_mode, "approx") == 0) {
        ext_type_val = 3;
    } else if (_stricmp(ext_mode, "same") != 0 && _stricmp(ext_mode, "natural") != 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "extend_mode must be 'same', 'natural', 'tangent', or 'approx'.");
        return;
    }

    int flip_dir = 0;
    jobj_get_bool(req, "flip_direction", &flip_dir);

    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (!sp_parse_feature_name(req, wname, &has_name)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
        return;
    }

    ProModelitem ref_plane_item;
    if (has_ref_plane) {
        if (to_plane_id >= 0) {
            st = ProModelitemInit((ProMdl)solid, to_plane_id, PRO_SURFACE, &ref_plane_item);
            if (st != PRO_TK_NO_ERROR) {
                sp_emit_error("reference", st, 0, "Could not resolve to_plane_id.");
                return;
            }
        } else if (!sp_find_datum_plane_by_name(solid, to_datum_name, &ref_plane_item)) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not find to_datum_name datum plane.");
            return;
        }
    }

    double len_to_mm = 1.0;
    sp_get_len_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = sp_read_volume_mm3(solid, len_to_mm);

    ProCollection edge_coll = NULL;
    st = sp_build_edge_collection(solid, edge_ids, n_edges, &edge_coll);
    if (st != PRO_TK_NO_ERROR || !edge_coll) {
        sp_emit_error("reference", st, 0, "Could not build edge collection for surface_extend.");
        return;
    }

    /* Creo 13.4 calibrated element tree for PRO_FEAT_EXTEND:
     * Uses PRO_E_STD_CURVE_COLLECTION_APPL (not obsolete PRO_E_SURF_EXTEND_CHAIN_OF_EDGES). */
    ProElement tree = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_EXTEND);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_collection(tree, PRO_E_STD_CURVE_COLLECTION_APPL, edge_coll);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_EXTEND_TYPE, ext_type_val);
    if (has_ref_plane) {
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_EXTEND_DIST_STATE, 2);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_EXTEND_WAY_OF_MEASURING, 1);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(tree, PRO_E_SURF_EXTEND_REFER_PLANE, &ref_plane_item);
    } else {
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_EXTEND_DIST_STATE, 1);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_EXTEND_WAY_OF_MEASURING, 1);
        if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(tree, PRO_E_SURF_EXTEND_SINGLE_DIST_VALUE, distance_mm / len_to_mm);
    }
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_SURF_EXTEND_FLIP, flip_dir ? -1 : 1);

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, &feat, &errors);
    if (tree) ProElementFree(&tree);
    if (edge_coll) ProCollectionFree(&edge_coll);

    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error_ex("surface_extend", st, 0, "Failed to create surface extend feature (PRO_FEAT_EXTEND).", &errors, -1, NULL, 0);
        return;
    }

    sp_receipt_t receipt;
    if (!sp_verify_receipt(solid, &feat, len_to_mm, vol_before, &receipt))
        return;

    int res_quilts[16];
    int n_res = sp_resolve_feature_quilt_ids(solid, &feat, res_quilts, 16);
    int out_quilt_id = (n_res > 0) ? res_quilts[0] : quilt_id;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    sp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    sp_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "quilt_id", &first); jb_int(&out, out_quilt_id);
    jb_key(&out, "extend_mode", &first); jb_str(&out, ext_mode);
    jb_key(&out, "edge_count", &first); jb_int(&out, n_edges);
    if (!has_ref_plane) {
        jb_key(&out, "distance_mm", &first); jb_double(&out, distance_mm);
    }
    jb_char(&out, '}');
    sp_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*              4. P1: op_surface_round (ProRound.h on Quilt)                */
/* ========================================================================= */

static int sp_eval_edge_dihedral_deg(ProSolid solid, ProEdge edge, ProSurface f1, ProSurface f2, double *angle_deg_out)
{
    ProVector exyz = {0}, ed1 = {0}, ed2 = {0}, edir = {0};
    if (ProEdgeXyzdataEval(edge, 0.5, exyz, ed1, ed2, edir) != PRO_TK_NO_ERROR)
        return 0;
    ProUvParam uv1 = {0, 0}, uv2 = {0, 0};
    if (ProSurfaceParamEval(solid, f1, exyz, uv1) != PRO_TK_NO_ERROR ||
        ProSurfaceParamEval(solid, f2, exyz, uv2) != PRO_TK_NO_ERROR)
        return 0;
    ProVector p1 = {0}, p2 = {0}, n1 = {0}, n2 = {0};
    ProVector d1_1[2], d2_1[3], d1_2[2], d2_2[3];
    if (ProSurfaceXyzdataEval(f1, uv1, p1, d1_1, d2_1, n1) != PRO_TK_NO_ERROR ||
        ProSurfaceXyzdataEval(f2, uv2, p2, d1_2, d2_2, n2) != PRO_TK_NO_ERROR)
        return 0;
    double un1[3], un2[3];
    if (!sp_vec_normalize(n1, un1) || !sp_vec_normalize(n2, un2))
        return 0;
    double c = sp_vec_dot(un1, un2);
    if (c > 1.0) c = 1.0;
    if (c < -1.0) c = -1.0;
    *angle_deg_out = acos(c) * (180.0 / M_PI);
    return 1;
}

static void op_surface_round(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = sp_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    double radius_mm = 0.0;
    if (!jobj_get_double(req, "radius_mm", &radius_mm) || !isfinite(radius_mm) || radius_mm <= 1e-6) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "surface_round requires radius_mm > 0.");
        return;
    }

    int quilt_id = -1;
    jobj_get_int(req, "quilt_id", &quilt_id);
    int edge_ids[SP_MAX_IDS];
    int n_edges = 0;
    int has_edges = sp_parse_id_list(req, "edge_ids", edge_ids, SP_MAX_IDS, &n_edges);
    if (!has_edges && quilt_id < 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "surface_round requires edge_ids or quilt_id.");
        return;
    }

    double tangent_thresh_deg = 1.0;
    jobj_get_double(req, "tangent_threshold_deg", &tangent_thresh_deg);
    if (!isfinite(tangent_thresh_deg) || tangent_thresh_deg < 0.0)
        tangent_thresh_deg = 1.0;

    if (!has_edges) {
        ProQuilt q = NULL;
        if (ProQuiltInit(solid, quilt_id, &q) != PRO_TK_NO_ERROR || !q) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve quilt_id.");
            return;
        }
        sp_qlt_edges_ctx_t ectx;
        memset(&ectx, 0, sizeof(ectx));
        ectx.solid = solid;
        ectx.quilt_id = quilt_id;
        ectx.collect_open_only = 0; /* internal shared edges */
        ProQuiltSurfaceVisit(q, sp_qlt_surf_edges_visit, NULL, &ectx);
        for (int i = 0; i < ectx.count; ++i) {
            ProEdge edge = NULL;
            ProEdge ne1 = NULL, ne2 = NULL;
            ProSurface f1 = NULL, f2 = NULL;
            if (ProEdgeInit(solid, ectx.ids[i], &edge) == PRO_TK_NO_ERROR && edge &&
                ProEdgeNeighborsGet(edge, &ne1, &ne2, &f1, &f2) == PRO_TK_NO_ERROR &&
                f1 && f2 && f1 != f2) {
                double ang = 0.0;
                if (!sp_eval_edge_dihedral_deg(solid, edge, f1, f2, &ang) || ang > tangent_thresh_deg) {
                    edge_ids[n_edges++] = ectx.ids[i];
                }
            }
        }
        if (n_edges <= 0) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0,
                          "No non-tangent internal shared edges found on quilt_id for surface rounding.");
            return;
        }
    } else if (quilt_id < 0) {
        quilt_id = sp_infer_quilt_from_edge(solid, edge_ids[0]);
    }

    int attach = 1;
    int curv_cont = 0;
    jobj_get_bool(req, "attach_to_quilt", &attach);
    jobj_get_bool(req, "curvature_continuous", &curv_cont);

    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (!sp_parse_feature_name(req, wname, &has_name)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
        return;
    }

    double len_to_mm = 1.0;
    sp_get_len_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = sp_read_volume_mm3(solid, len_to_mm);

    ProCollection coll = NULL;
    st = sp_build_edge_collection(solid, edge_ids, n_edges, &coll);
    if (st != PRO_TK_NO_ERROR || !coll) {
        sp_emit_error("reference", st, 0, "Could not build edge collection for surface_round.");
        return;
    }

    ProElement tree = NULL, sets = NULL, set = NULL, conic = NULL, refs = NULL,
               spine = NULL, radii = NULL, rad = NULL, leg1 = NULL, trans = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_ROUND);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(tree, PRO_E_RNDCH_SETS, &sets);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(sets, PRO_E_RNDCH_SET, &set);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(set, PRO_E_RNDCH_SHAPE_OPTIONS, PRO_ROUND_TYPE_CONSTANT);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(set, PRO_E_RNDCH_COMPOUND_CONIC, &conic);
    if (st == PRO_TK_NO_ERROR) {
        st = sp_elem_add_int(conic, PRO_E_RNDCH_CONIC_TYPE,
                             curv_cont ? PRO_ROUND_CURV_CONTINUOUS : PRO_ROUND_CONIC_DISABLE);
    }
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(set, PRO_E_RNDCH_REFERENCES, &refs);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(refs, PRO_E_RNDCH_REFERENCE_TYPE, PRO_ROUND_REF_EDGE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_collection(refs, PRO_E_STD_CURVE_COLLECTION_APPL, coll);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(set, PRO_E_RNDCH_COMPOUND_SPINE, &spine);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(spine, PRO_E_RNDCH_BALL_SPINE, PRO_ROUND_ROLLING_BALL);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(set, PRO_E_RNDCH_AUTO_CONTINUE, PRO_ROUND_AUTO_CONT_DISABLE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(set, PRO_E_RNDCH_RADII, &radii);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(radii, PRO_E_RNDCH_RADIUS, &rad);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(rad, PRO_E_RNDCH_LEG1, &leg1);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(leg1, PRO_E_RNDCH_LEG_TYPE, PRO_ROUND_RADIUS_TYPE_VALUE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(leg1, PRO_E_RNDCH_LEG_VALUE, radius_mm / len_to_mm);
    if (st == PRO_TK_NO_ERROR) {
        st = sp_elem_add_int(tree, PRO_E_RNDCH_ATTACH_TYPE, attach ? PRO_ROUND_ATTACHED : PRO_ROUND_UNATTACHED);
    }
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(tree, PRO_E_RNDCH_TRANSITIONS, &trans);

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, tree, &feat, &errors);
    if (tree) ProElementFree(&tree);
    if (coll) ProCollectionFree(&coll);

    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error_ex("surface_round", st, 0, "Failed to create surface/quilt round feature (ProRound.h).", &errors, -1, NULL, 0);
        return;
    }

    sp_receipt_t receipt;
    if (!sp_verify_receipt(solid, &feat, len_to_mm, vol_before, &receipt))
        return;

    int res_quilts[16];
    int n_res = sp_resolve_feature_quilt_ids(solid, &feat, res_quilts, 16);
    int out_quilt_id = (n_res > 0) ? res_quilts[0] : quilt_id;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    sp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    sp_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "quilt_id", &first); jb_int(&out, out_quilt_id);
    jb_key(&out, "radius_mm", &first); jb_double(&out, radius_mm);
    jb_key(&out, "edge_count", &first); jb_int(&out, n_edges);
    jb_key(&out, "edge_ids", &first); sp_append_int_array(&out, edge_ids, n_edges < 64 ? n_edges : 64);
    jb_char(&out, '}');
    sp_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          5. P1: op_curve_project (ProDtmCrv.h PRO_CURVE_TYPE_PROJECTED)   */
/* ========================================================================= */

/* Helper: Find default CSYS in solid for equation curves */
typedef struct {
    int found;
    ProModelitem csys_item;
} sp_csys_find_t;

static ProError sp_find_first_csys_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    ProFeattype ftype = 0;
    if (ProFeatureStatusGet(feat, &fst) != PRO_TK_NO_ERROR || fst != PRO_FEAT_ACTIVE)
        return PRO_TK_NO_ERROR;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR || ftype != PRO_FEAT_CSYS)
        return PRO_TK_NO_ERROR;
    ProModelitem ci;
    if (sp_collect_feature_geomitems(feat, PRO_CSYS, &ci, 1) == 1) {
        sp_csys_find_t *ctx = (sp_csys_find_t *)app_data;
        ctx->found = 1;
        ctx->csys_item = ci;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static int sp_solve_3x3(const double A[3][3], const double b[3], double x[3])
{
    double M[3][4];
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < 3; ++j) M[i][j] = A[i][j];
        M[i][3] = b[i];
    }
    for (int col = 0; col < 3; ++col) {
        int piv = col;
        double best = fabs(M[col][col]);
        for (int r = col + 1; r < 3; ++r) {
            if (fabs(M[r][col]) > best) { best = fabs(M[r][col]); piv = r; }
        }
        if (best < 1e-12) return 0;
        if (piv != col) {
            for (int c = col; c < 4; ++c) {
                double tmp = M[col][c]; M[col][c] = M[piv][c]; M[piv][c] = tmp;
            }
        }
        for (int r = col + 1; r < 3; ++r) {
            double f = M[r][col] / M[col][col];
            for (int c = col; c < 4; ++c) M[r][c] -= f * M[col][c];
        }
    }
    for (int r = 2; r >= 0; --r) {
        double s = M[r][3];
        for (int c = r + 1; c < 3; ++c) s -= M[r][c] * x[c];
        x[r] = s / M[r][r];
        if (!isfinite(x[r])) return 0;
    }
    return 1;
}

static int sp_project_point_onto_surfaces(
    ProSolid solid,
    const int *surf_ids,
    int n_surfs,
    const double p0[3],
    int norm_to_surf,
    const double dir_unit[3],
    double out_xyz[3]
)
{
    int found = 0;
    double best_score = 1e300;
    for (int i = 0; i < n_surfs; ++i) {
        ProSurface surf = NULL;
        if (ProSurfaceInit((ProMdl)solid, surf_ids[i], &surf) != PRO_TK_NO_ERROR || !surf)
            continue;
        ProUvParam uv = {0.0, 0.0};
        Pro3dPnt pt_in = {p0[0], p0[1], p0[2]};
        if (ProSurfaceParamEval(solid, surf, pt_in, uv) != PRO_TK_NO_ERROR)
            continue;

        ProVector sxyz = {0}, d1[2], d2[3], nrm = {0};
        if (ProSurfaceXyzdataEval(surf, uv, sxyz, d1, d2, nrm) != PRO_TK_NO_ERROR)
            continue;

        if (!norm_to_surf && dir_unit) {
            /* Newton ray-surface intersection: S(u,v) - lambda * d = p0 */
            ProUvParam uv_dom[2];
            int has_dom = (ProSurfaceUvpntVerify(solid, surf, uv, NULL) == PRO_TK_NO_ERROR) ? 0 : 0;
            (void)has_dom;
            ProGeomitemdata *gd = NULL;
            double umin = -1e30, umax = 1e30, vmin = -1e30, vmax = 1e30;
            if (ProSurfaceDataGet(surf, &gd) == PRO_TK_NO_ERROR && gd) {
                ProSurfacedata *sd = PRO_SURF_DATA(gd);
                if (sd) {
                    umin = sd->uv_min[0]; umax = sd->uv_max[0];
                    vmin = sd->uv_min[1]; vmax = sd->uv_max[1];
                }
                ProGeomitemdataFree(&gd);
            }
            double cur_uv[2] = {uv[0], uv[1]};
            for (int iter = 0; iter < 8; ++iter) {
                ProVector cur_p = {0}, cur_d1[2], cur_d2[3], cur_n = {0};
                if (ProSurfaceXyzdataEval(surf, cur_uv, cur_p, cur_d1, cur_d2, cur_n) != PRO_TK_NO_ERROR)
                    break;
                /* Project residual perpendicular to ray */
                double diff[3] = {p0[0] - cur_p[0], p0[1] - cur_p[1], p0[2] - cur_p[2]};
                double lam = sp_vec_dot(diff, dir_unit);
                double res[3] = {
                    p0[0] - lam * dir_unit[0] - cur_p[0],
                    p0[1] - lam * dir_unit[1] - cur_p[1],
                    p0[2] - lam * dir_unit[2] - cur_p[2]
                };
                if (sp_vec_norm(res) < 1e-8) {
                    memcpy(sxyz, cur_p, sizeof(sxyz));
                    break;
                }
                double A[3][3] = {
                    {cur_d1[0][0], cur_d1[1][0], -dir_unit[0]},
                    {cur_d1[0][1], cur_d1[1][1], -dir_unit[1]},
                    {cur_d1[0][2], cur_d1[1][2], -dir_unit[2]}
                };
                double rhs[3] = {p0[0] - cur_p[0], p0[1] - cur_p[1], p0[2] - cur_p[2]};
                double sol[3] = {0};
                if (!sp_solve_3x3(A, rhs, sol))
                    break;
                cur_uv[0] += sol[0];
                cur_uv[1] += sol[1];
                if (cur_uv[0] < umin) cur_uv[0] = umin;
                if (cur_uv[0] > umax) cur_uv[0] = umax;
                if (cur_uv[1] < vmin) cur_uv[1] = vmin;
                if (cur_uv[1] > vmax) cur_uv[1] = vmax;
                if (ProSurfaceXyzdataEval(surf, cur_uv, sxyz, d1, d2, nrm) != PRO_TK_NO_ERROR)
                    break;
            }
            /* Perpendicular distance from ray to solved surface point */
            double v[3] = {sxyz[0] - p0[0], sxyz[1] - p0[1], sxyz[2] - p0[2]};
            double proj = sp_vec_dot(v, dir_unit);
            double perp[3] = {v[0] - proj * dir_unit[0], v[1] - proj * dir_unit[1], v[2] - proj * dir_unit[2]};
            double score = sp_vec_norm(perp) + 1e-6 * fabs(proj);
            if (!found || score < best_score) {
                found = 1;
                best_score = score;
                out_xyz[0] = sxyz[0]; out_xyz[1] = sxyz[1]; out_xyz[2] = sxyz[2];
            }
        } else {
            double v[3] = {sxyz[0] - p0[0], sxyz[1] - p0[1], sxyz[2] - p0[2]};
            double dist = sp_vec_norm(v);
            if (!found || dist < best_score) {
                found = 1;
                best_score = dist;
                out_xyz[0] = sxyz[0]; out_xyz[1] = sxyz[1]; out_xyz[2] = sxyz[2];
            }
        }
    }
    return found;
}

static ProError sp_create_curve_equation_spline(
    ProSolid solid,
    const double pts_model[][3],
    int n_pts,
    int has_name,
    const wchar_t *wname,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    if (n_pts < 2 || n_pts > 128) return PRO_TK_BAD_INPUTS;
    sp_csys_find_t cctx = {0};
    ProSolidFeatVisit(solid, sp_find_first_csys_visit, NULL, &cctx);
    if (!cctx.found) return PRO_TK_E_NOT_FOUND;

    /* Transform model-space points into local CSYS frame */
    double co[3] = {0, 0, 0}, cx[3] = {1, 0, 0}, cy[3] = {0, 1, 0}, cz[3] = {0, 0, 1};
    {
        ProCsys ch = NULL;
        ProGeomitemdata *gd = NULL;
        if (ProCsysInit((ProMdl)solid, cctx.csys_item.id, &ch) == PRO_TK_NO_ERROR &&
            ProCsysDataGet(ch, &gd) == PRO_TK_NO_ERROR && gd) {
            ProCsysdata *cd = PRO_CSYS_DATA(gd);
            if (cd) {
                memcpy(co, cd->origin, sizeof(co));
                memcpy(cx, cd->x_vector, sizeof(cx));
                memcpy(cy, cd->y_vector, sizeof(cy));
                memcpy(cz, cd->z_vector, sizeof(cz));
            }
            ProGeomitemdataFree(&gd);
        }
    }

    double lp[129][3];
    int m_pts = 0;
    for (int i = 0; i < n_pts; ++i) {
        double dx = pts_model[i][0] - co[0];
        double dy = pts_model[i][1] - co[1];
        double dz = pts_model[i][2] - co[2];
        double x = dx * cx[0] + dy * cx[1] + dz * cx[2];
        double y = dx * cy[0] + dy * cy[1] + dz * cy[2];
        double z = dx * cz[0] + dy * cz[1] + dz * cz[2];
        if (m_pts > 0) {
            double d = sqrt((x - lp[m_pts - 1][0]) * (x - lp[m_pts - 1][0]) +
                            (y - lp[m_pts - 1][1]) * (y - lp[m_pts - 1][1]) +
                            (z - lp[m_pts - 1][2]) * (z - lp[m_pts - 1][2]));
            if (d < 1e-6) continue;
        }
        lp[m_pts][0] = x; lp[m_pts][1] = y; lp[m_pts][2] = z;
        ++m_pts;
    }
    if (m_pts < 2) return PRO_TK_BAD_INPUTS;

    int m = m_pts - 1;
    double s[129], h[128];
    s[0] = 0.0;
    for (int k = 0; k < m; ++k) {
        double d = sqrt((lp[k + 1][0] - lp[k][0]) * (lp[k + 1][0] - lp[k][0]) +
                        (lp[k + 1][1] - lp[k][1]) * (lp[k + 1][1] - lp[k][1]) +
                        (lp[k + 1][2] - lp[k][2]) * (lp[k + 1][2] - lp[k][2]));
        if (d < 1e-7) return PRO_TK_BAD_INPUTS;
        s[k + 1] = s[k] + d;
    }
    double total = s[m];
    for (int k = 0; k <= m; ++k) s[k] /= total;
    for (int k = 0; k < m; ++k) h[k] = s[k + 1] - s[k];

    jbuf_t eq;
    jb_init(&eq);
    char line[256];
    const char *axes[3] = {"x", "y", "z"};
    if (m == 1) {
        for (int ax = 0; ax < 3; ++ax) {
            snprintf(line, sizeof(line), "%s = %.8f + t * (%.8f)%s",
                     axes[ax], lp[0][ax], lp[1][ax] - lp[0][ax], ax < 2 ? "\n" : "");
            jb_raw(&eq, line);
        }
    } else {
        double a0[3], b0[3], c0[3], d_coeff[3][128];
        for (int ax = 0; ax < 3; ++ax) {
            double M[129];
            memset(M, 0, sizeof(M));
            int n_int = m - 1;
            double diag[128], upper[128], rhs[128];
            for (int i = 0; i < n_int; ++i) {
                int k = i + 1;
                diag[i] = 2.0 * (h[k - 1] + h[k]);
                upper[i] = h[k];
                rhs[i] = 6.0 * ((lp[k + 1][ax] - lp[k][ax]) / h[k] - (lp[k][ax] - lp[k - 1][ax]) / h[k - 1]);
            }
            for (int i = 1; i < n_int; ++i) {
                double f = h[i] / diag[i - 1];
                diag[i] -= f * upper[i - 1];
                rhs[i] -= f * rhs[i - 1];
            }
            M[n_int] = rhs[n_int - 1] / diag[n_int - 1];
            for (int i = n_int - 2; i >= 0; --i) {
                M[i + 1] = (rhs[i] - upper[i] * M[i + 2]) / diag[i];
            }
            a0[ax] = lp[0][ax];
            b0[ax] = (lp[1][ax] - lp[0][ax]) / h[0] - h[0] * (2.0 * M[0] + M[1]) / 6.0;
            c0[ax] = 0.5 * M[0];
            for (int k = 0; k < m; ++k) d_coeff[ax][k] = (M[k + 1] - M[k]) / (6.0 * h[k]);
        }
        for (int ax = 0; ax < 3; ++ax) {
            snprintf(line, sizeof(line), "%s = %.8f + (%.8f)*t + (%.8f)*t*t + (%.8f)*t*t*t",
                     axes[ax], a0[ax], b0[ax], c0[ax], d_coeff[ax][0]);
            jb_raw(&eq, line);
            for (int k = 1; k < m; ++k) {
                double dd = d_coeff[ax][k] - d_coeff[ax][k - 1];
                if (fabs(dd) > 1e-12) {
                    snprintf(line, sizeof(line),
                             " + (%.8f) * ((0.5 * ((t - %.8f) + sqrt((t - %.8f) * (t - %.8f) + 0.00000001))) ^ 3)",
                             dd, s[k], s[k], s[k]);
                    jb_raw(&eq, line);
                }
            }
            if (ax < 2) jb_char(&eq, '\n');
        }
    }

    size_t wcap = eq.len + 16;
    wchar_t *eq_w = (wchar_t *)calloc(wcap, sizeof(wchar_t));
    if (!eq_w || !sp_utf8_to_wide(eq.data, eq_w, wcap)) {
        free(eq_w);
        jb_free(&eq);
        return PRO_TK_OUT_OF_MEMORY;
    }
    jb_free(&eq);

    ProElement tree = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_CURVE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_CURVE_TYPE, PRO_CURVE_TYPE_FROM_EQUATION);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(tree, PRO_E_CRV_FR_EQ_REF_CSYS, &cctx.csys_item);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(tree, PRO_E_CRV_FR_EQ_CSYS_TYPE, PRO_CRV_FR_EQ_CSYS_TYPE_CARTESIAN);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(tree, PRO_E_CRV_FR_EQ_PARAM_MIN, 0.0);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(tree, PRO_E_CRV_FR_EQ_PARAM_MAX, 1.0);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_wstr(tree, PRO_E_CRV_ENTER_EQUATION, eq_w);
    if (st == PRO_TK_NO_ERROR) st = sp_create_feature(solid, tree, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    free(eq_w);
    return st;
}

static ProError sp_try_project_sketch_via_intsrf(
    ProSolid solid,
    const ProFeature *sketch_feat,
    int target_quilt_id,
    const int *target_surf_ids,
    int n_target_surfs,
    double span_model,
    int has_name,
    const wchar_t *wname,
    ProFeature *int_feat_out,
    ProErrorlist *errors_out
)
{
    /* Step 1: Extrude a symmetric auxiliary datum surface using PRO_E_SEC_USE_SKETCH */
    ProElement ext_tree = NULL, sec_elem = NULL, depth_elem = NULL, dfrom = NULL, dto = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &ext_tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(ext_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(ext_tree, PRO_E_EXT_SURF_CUT_SOLID_TYPE, PRO_EXT_FEAT_TYPE_SURFACE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(ext_tree, PRO_E_REMOVE_MATERIAL, PRO_EXT_MATERIAL_ADD);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(ext_tree, PRO_E_FEATURE_FORM, PRO_EXTRUDE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(ext_tree, PRO_E_FEAT_FORM_IS_THIN, PRO_EXT_FEAT_FORM_NO_THIN);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(ext_tree, PRO_E_STD_SECTION, &sec_elem);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(sec_elem, PRO_E_SEC_USE_SKETCH, (const ProModelitem *)sketch_feat);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(ext_tree, PRO_E_STD_EXT_DEPTH, &depth_elem);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(depth_elem, PRO_E_EXT_DEPTH_FROM, &dfrom);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(dfrom, PRO_E_EXT_DEPTH_FROM_TYPE, PRO_EXT_DEPTH_FROM_BLIND);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(dfrom, PRO_E_EXT_DEPTH_FROM_VALUE, span_model);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(depth_elem, PRO_E_EXT_DEPTH_TO, &dto);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(dto, PRO_E_EXT_DEPTH_TO_TYPE, PRO_EXT_DEPTH_TO_BLIND);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_double(dto, PRO_E_EXT_DEPTH_TO_VALUE, span_model);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(ext_tree, PRO_E_STD_DIRECTION, PRO_EXT_CR_IN_SIDE_ONE);

    ProFeature aux_feat;
    memset(&aux_feat, 0, sizeof(aux_feat));
    ProErrorlist aux_errs = {0};
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, ext_tree, &aux_feat, &aux_errs);
    if (ext_tree) ProElementFree(&ext_tree);
    if (st != PRO_TK_NO_ERROR)
        return st;

    int aux_qids[8];
    int n_aq = sp_resolve_feature_quilt_ids(solid, &aux_feat, aux_qids, 8);
    if (n_aq <= 0) {
        sp_delete_feature_silent(solid, aux_feat.id);
        return PRO_TK_E_NOT_FOUND;
    }

    ProModelitem aux_qitem, tgt_item;
    st = ProModelitemInit((ProMdl)solid, aux_qids[0], PRO_QUILT, &aux_qitem);
    int tgt_whole = (target_quilt_id >= 0);
    if (st == PRO_TK_NO_ERROR) {
        if (tgt_whole)
            st = ProModelitemInit((ProMdl)solid, target_quilt_id, PRO_QUILT, &tgt_item);
        else
            st = ProModelitemInit((ProMdl)solid, target_surf_ids[0], PRO_SURFACE, &tgt_item);
    }

    /* Step 2: Intersect Surfaces Curve (ProDtmCrv.h PRO_CURVE_TYPE_INTSRF) */
    ProElement int_tree = NULL, r1 = NULL, r2 = NULL;
    if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_FEATURE_TREE, &int_tree);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(int_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_CURVE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(int_tree, PRO_E_CURVE_TYPE, PRO_CURVE_TYPE_INTSRF);
    if (st == PRO_TK_NO_ERROR && has_name) st = sp_elem_add_wstr(int_tree, PRO_E_STD_FEATURE_NAME, wname);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(int_tree, PRO_E_CRV_IP_REF_TYPE, PRO_CURVE_TYPE_INTSRF);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(int_tree, PRO_E_CRV_IP_COMP_REF1, &r1);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(r1, PRO_E_CRV_IP_REF1, &aux_qitem);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_int(r1, PRO_E_CRV_IP_REF_SEL1_TYPE, PRO_CURVE_TYPE_WHOLE);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_compound(int_tree, PRO_E_CRV_IP_COMP_REF2, &r2);
    if (st == PRO_TK_NO_ERROR) st = sp_elem_add_item_ref(r2, PRO_E_CRV_IP_REF2, &tgt_item);
    if (st == PRO_TK_NO_ERROR) {
        st = sp_elem_add_int(r2, PRO_E_CRV_IP_REF_SEL2_TYPE,
                             tgt_whole ? PRO_CURVE_TYPE_WHOLE : PRO_CURVE_TYPE_MULTIPLE_SEL);
    }

    memset(int_feat_out, 0, sizeof(*int_feat_out));
    if (st == PRO_TK_NO_ERROR)
        st = sp_create_feature(solid, int_tree, int_feat_out, errors_out);
    if (int_tree) ProElementFree(&int_tree);

    if (st != PRO_TK_NO_ERROR) {
        sp_delete_feature_silent(solid, aux_feat.id);
        return st;
    }

    /* Verify active & produced at least 1 curve; otherwise rollback both */
    ProModelitem crv_chk[4];
    if (ProSolidRegenerate(solid, PRO_REGEN_NO_RESOLVE_MODE) != PRO_TK_NO_ERROR ||
        sp_collect_feature_geomitems(int_feat_out, PRO_CURVE, crv_chk, 4) <= 0) {
        sp_delete_feature_silent(solid, int_feat_out->id);
        sp_delete_feature_silent(solid, aux_feat.id);
        return PRO_TK_GENERAL_ERROR;
    }
    return PRO_TK_NO_ERROR;
}

static void op_curve_project(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = sp_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    /* Resolve source curves from sketch_feature_id, curve_id, or curve_ids[] */
    ProModelitem crv_items[256];
    int n_crvs = 0;
    int sketch_feat_id = -1;
    int single_crv_id = -1;
    ProFeature sketch_feat;
    memset(&sketch_feat, 0, sizeof(sketch_feat));
    jobj_get_int(req, "sketch_feature_id", &sketch_feat_id);
    jobj_get_int(req, "curve_id", &single_crv_id);
    int crv_id_list[256];
    int n_crv_ids = 0;
    int has_crv_list = sp_parse_id_list(req, "curve_ids", crv_id_list, 256, &n_crv_ids);

    if (sketch_feat_id >= 0) {
        st = ProFeatureInit(solid, sketch_feat_id, &sketch_feat);
        if (st == PRO_TK_NO_ERROR) {
            n_crvs = sp_collect_feature_geomitems(&sketch_feat, PRO_CURVE, crv_items, 256);
            if (n_crvs == 0)
                n_crvs = sp_collect_feature_geomitems(&sketch_feat, PRO_COMP_CRV, crv_items, 256);
        }
    } else if (single_crv_id >= 0) {
        st = ProModelitemInit((ProMdl)solid, single_crv_id, PRO_CURVE, &crv_items[0]);
        if (st != PRO_TK_NO_ERROR)
            st = ProModelitemInit((ProMdl)solid, single_crv_id, PRO_COMP_CRV, &crv_items[0]);
        if (st == PRO_TK_NO_ERROR) n_crvs = 1;
    } else if (has_crv_list) {
        st = PRO_TK_NO_ERROR;
        for (int i = 0; i < n_crv_ids && st == PRO_TK_NO_ERROR; ++i) {
            st = ProModelitemInit((ProMdl)solid, crv_id_list[i], PRO_CURVE, &crv_items[i]);
            if (st != PRO_TK_NO_ERROR)
                st = ProModelitemInit((ProMdl)solid, crv_id_list[i], PRO_COMP_CRV, &crv_items[i]);
        }
        if (st == PRO_TK_NO_ERROR) n_crvs = n_crv_ids;
    } else {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                      "curve_project requires sketch_feature_id, curve_id, or curve_ids.");
        return;
    }
    if (st != PRO_TK_NO_ERROR || n_crvs <= 0) {
        sp_emit_error("reference", st == PRO_TK_NO_ERROR ? PRO_TK_E_NOT_FOUND : st, 0,
                      "Could not resolve source curve(s) to project.");
        return;
    }

    /* Resolve target surfaces from quilt_id or surface_ids[] */
    int quilt_id = -1;
    jobj_get_int(req, "quilt_id", &quilt_id);
    int surf_ids[SP_MAX_IDS];
    int n_surfs = 0;
    int has_surfs = sp_parse_id_list(req, "surface_ids", surf_ids, SP_MAX_IDS, &n_surfs);
    if (quilt_id < 0 && !has_surfs) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "curve_project requires target quilt_id or surface_ids.");
        return;
    }
    if (quilt_id >= 0 && !has_surfs) {
        n_surfs = sp_collect_quilt_surface_ids(solid, quilt_id, surf_ids, SP_MAX_IDS);
        if (n_surfs <= 0) {
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not collect surfaces from target quilt_id.");
            return;
        }
    }

    /* Resolve projection direction mode & unit direction vector */
    const char *dir_mode = "along_direction";
    jobj_get_string(req, "direction_mode", &dir_mode);
    int norm_to_surf = 0;
    if (_stricmp(dir_mode, "normal_to_surface") == 0) {
        norm_to_surf = 1;
    } else if (_stricmp(dir_mode, "along_direction") != 0) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "direction_mode must be 'along_direction' or 'normal_to_surface'.");
        return;
    }

    ProModelitem dir_item;
    int has_dir_vec = 0;
    double dir_unit[3] = {0.0, 0.0, 1.0};
    int dir_flip = 0;
    jobj_get_bool(req, "flip_direction", &dir_flip);

    if (!norm_to_surf) {
        int dir_plane_id = -1;
        const char *dir_datum_name = NULL;
        jobj_get_int(req, "direction_plane_id", &dir_plane_id);
        jobj_get_string(req, "direction_datum_name", &dir_datum_name);
        const jval_t *dvec_val = jobj_get(req, "direction_vector");

        if (dir_plane_id >= 0 || (dir_datum_name && *dir_datum_name)) {
            if (dir_plane_id >= 0) {
                st = ProModelitemInit((ProMdl)solid, dir_plane_id, PRO_SURFACE, &dir_item);
                if (st != PRO_TK_NO_ERROR) {
                    sp_emit_error("reference", st, 0, "Could not resolve direction_plane_id.");
                    return;
                }
            } else if (!sp_find_datum_plane_by_name(solid, dir_datum_name, &dir_item)) {
                sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not find direction_datum_name.");
                return;
            }
            ProSurface dsrf = NULL;
            ProGeomitemdata *gd = NULL;
            if (ProSurfaceInit((ProMdl)solid, dir_item.id, &dsrf) == PRO_TK_NO_ERROR && dsrf &&
                ProSurfaceDataGet(dsrf, &gd) == PRO_TK_NO_ERROR && gd) {
                ProSurfacedata *sd = PRO_SURF_DATA(gd);
                if (sd && sd->type == PRO_SRF_PLANE) {
                    sp_vec_normalize(sd->srf_shape.plane.e3, dir_unit);
                    has_dir_vec = 1;
                }
                ProGeomitemdataFree(&gd);
            }
        } else if (dvec_val && dvec_val->type == J_ARRAY && dvec_val->u.array.count == 3) {
            double raw_v[3] = {0};
            if (!jval_as_double(dvec_val->u.array.items[0], &raw_v[0]) ||
                !jval_as_double(dvec_val->u.array.items[1], &raw_v[1]) ||
                !jval_as_double(dvec_val->u.array.items[2], &raw_v[2]) ||
                !sp_vec_normalize(raw_v, dir_unit)) {
                sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "direction_vector must be a nonzero [dx, dy, dz] vector.");
                return;
            }
            has_dir_vec = 1;
        } else {
            norm_to_surf = 1;
            dir_mode = "normal_to_surface";
        }
        if (has_dir_vec && dir_flip) {
            dir_unit[0] = -dir_unit[0]; dir_unit[1] = -dir_unit[1]; dir_unit[2] = -dir_unit[2];
        }
    }

    wchar_t wname[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (!sp_parse_feature_name(req, wname, &has_name)) {
        sp_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid feature name.");
        return;
    }

    double len_to_mm = 1.0;
    sp_get_len_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = sp_read_volume_mm3(solid, len_to_mm);

    /* Estimate bounding span across target surfaces for auxiliary extrude depth */
    double bmin[3] = {1e30, 1e30, 1e30}, bmax[3] = {-1e30, -1e30, -1e30};
    int has_bb = 0;
    for (int i = 0; i < n_surfs; ++i) {
        ProSurface srf = NULL;
        ProGeomitemdata *gd = NULL;
        if (ProSurfaceInit((ProMdl)solid, surf_ids[i], &srf) == PRO_TK_NO_ERROR && srf &&
            ProSurfaceDataGet(srf, &gd) == PRO_TK_NO_ERROR && gd) {
            ProSurfacedata *sd = PRO_SURF_DATA(gd);
            if (sd) {
                for (int k = 0; k < 3; ++k) {
                    if (sd->xyz_min[k] < bmin[k]) bmin[k] = sd->xyz_min[k];
                    if (sd->xyz_max[k] > bmax[k]) bmax[k] = sd->xyz_max[k];
                }
                has_bb = 1;
            }
            ProGeomitemdataFree(&gd);
        }
    }
    double span_model = 500.0 / len_to_mm;
    if (has_bb) {
        double d0 = bmax[0] - bmin[0], d1 = bmax[1] - bmin[1], d2 = bmax[2] - bmin[2];
        double diag = sqrt(d0 * d0 + d1 * d1 + d2 * d2);
        if (diag > 1e-3) span_model = fmax(2.0 * diag, 200.0 / len_to_mm);
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    st = PRO_TK_GENERAL_ERROR;

    /* Method 1: Exact associative Creo surface-surface intersection (PRO_CURVE_TYPE_INTSRF)
     * for 2D sketches projected onto quilts/surfaces (exact on-surface curve for ProTrim!). */
    if (sketch_feat_id >= 0 && !norm_to_surf) {
        st = sp_try_project_sketch_via_intsrf(
            solid, &sketch_feat, quilt_id, surf_ids, n_surfs, span_model,
            has_name, wname, &feat, &errors
        );
    }

    /* Method 2: Universal exact surface projection (ProSurfaceParamEval + Newton ray-surface)
     * -> native Creo C2 cubic spline datum curve (PRO_CURVE_TYPE_FROM_EQUATION). */
    if (st != PRO_TK_NO_ERROR) {
        double proj_pts[128][3];
        int n_proj = 0;
        const int samples_per_crv = (n_crvs == 1) ? 25 : (n_crvs <= 4 ? 13 : 7);
        for (int ci = 0; ci < n_crvs && n_proj < 120; ++ci) {
            ProCurve crv = NULL;
            if (ProCurveInit(solid, crv_items[ci].id, &crv) != PRO_TK_NO_ERROR || !crv)
                continue;
            for (int si = 0; si < samples_per_crv && n_proj < 126; ++si) {
                double t = (double)si / (double)(samples_per_crv - 1);
                ProVector pxyz = {0}, d1 = {0}, d2 = {0};
                if (ProCurveXyzdataEval(crv, t, pxyz, d1, d2) != PRO_TK_NO_ERROR)
                    continue;
                double out_p[3];
                if (sp_project_point_onto_surfaces(
                        solid, surf_ids, n_surfs, pxyz,
                        norm_to_surf, has_dir_vec ? dir_unit : NULL, out_p)) {
                    proj_pts[n_proj][0] = out_p[0];
                    proj_pts[n_proj][1] = out_p[1];
                    proj_pts[n_proj][2] = out_p[2];
                    ++n_proj;
                }
            }
        }
        if (n_proj >= 2) {
            memset(&errors, 0, sizeof(errors));
            st = sp_create_curve_equation_spline(solid, proj_pts, n_proj, has_name, wname, &feat, &errors);
        } else {
            st = PRO_TK_E_NOT_FOUND;
        }
    }

    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error_ex("curve_project", st, 0,
                         "Failed to create projected datum curve onto target quilt/surfaces.", &errors, -1, NULL, 0);
        return;
    }

    sp_receipt_t receipt;
    if (!sp_verify_receipt(solid, &feat, len_to_mm, vol_before, &receipt))
        return;

    ProModelitem out_crv_items[256];
    int n_out_crvs = sp_collect_feature_geomitems(&feat, PRO_CURVE, out_crv_items, 256);
    int out_crv_ids[256];
    for (int i = 0; i < n_out_crvs; ++i)
        out_crv_ids[i] = out_crv_items[i].id;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    sp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    sp_append_receipt(&out, &first, model_name, &receipt);
    jb_key(&out, "direction_mode", &first); jb_str(&out, dir_mode);
    jb_key(&out, "source_curve_count", &first); jb_int(&out, n_crvs);
    jb_key(&out, "target_surface_count", &first); jb_int(&out, n_surfs);
    jb_key(&out, "curve_ids", &first); sp_append_int_array(&out, out_crv_ids, n_out_crvs);
    jb_key(&out, "curve_count", &first); jb_int(&out, n_out_crvs);
    jb_char(&out, '}');
    sp_emit_json(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*       6. P2: op_surface_quality_audit (G0 / G1 / G2 & Curvature Audit)    */
/* ========================================================================= */

typedef struct {
    int edge_id;
    int surf1_id;
    int surf2_id;
    double length_mm;
    double max_g0_gap_mm;
    double max_g1_angle_deg;
    double max_g2_jump;
    int g1_pass;
    int g2_pass;
} sp_edge_audit_t;

typedef struct {
    ProSolid solid;
    double len_to_mm;
    int surf_ids[SP_MAX_AUDIT_SURFS];
    ProSurface surfs[SP_MAX_AUDIT_SURFS];
    int surf_count;

    int seen_edge_ids[SP_MAX_AUDIT_EDGES];
    ProEdge seen_edges[SP_MAX_AUDIT_EDGES];
    int seen_edge_count;

    int quilt_count;
} sp_audit_collect_t;

static int sp_audit_find_surf(const sp_audit_collect_t *c, int sid)
{
    for (int i = 0; i < c->surf_count; ++i) {
        if (c->surf_ids[i] == sid)
            return i;
    }
    return -1;
}

static void sp_audit_add_surface(sp_audit_collect_t *c, ProSurface surf)
{
    if (!surf || c->surf_count >= SP_MAX_AUDIT_SURFS)
        return;
    ProBoolean is_dtm = PRO_B_FALSE;
    if (ProSurfaceIsDatumPlane(c->solid, surf, &is_dtm) == PRO_TK_NO_ERROR && is_dtm == PRO_B_TRUE)
        return;
    int sid = -1;
    if (ProSurfaceIdGet(surf, &sid) != PRO_TK_NO_ERROR || sid < 0)
        return;
    if (sp_audit_find_surf(c, sid) >= 0)
        return;
    c->surf_ids[c->surf_count] = sid;
    c->surfs[c->surf_count] = surf;
    c->surf_count++;
}

static ProError sp_audit_surf_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status == PRO_TK_NO_ERROR && surf)
        sp_audit_add_surface((sp_audit_collect_t *)app_data, surf);
    return PRO_TK_NO_ERROR;
}

static ProError sp_audit_quilt_visit(ProQuilt quilt, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !quilt)
        return PRO_TK_NO_ERROR;
    ProBoolean is_internal = PRO_B_FALSE;
    ProBoolean is_backup = PRO_B_FALSE;
    if (ProQuiltIsInternal(quilt, &is_internal) == PRO_TK_NO_ERROR && is_internal == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    if (ProQuiltIsBackupgeometry(quilt, &is_backup) == PRO_TK_NO_ERROR && is_backup == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    sp_audit_collect_t *c = (sp_audit_collect_t *)app_data;
    c->quilt_count++;
    ProQuiltSurfaceVisit(quilt, sp_audit_surf_visit, NULL, c);
    return PRO_TK_NO_ERROR;
}

static ProError sp_audit_edge_visit(ProEdge edge, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !edge)
        return PRO_TK_NO_ERROR;
    sp_audit_collect_t *c = (sp_audit_collect_t *)app_data;
    int eid = -1;
    if (ProEdgeIdGet(edge, &eid) != PRO_TK_NO_ERROR || eid < 0)
        return PRO_TK_NO_ERROR;
    for (int i = 0; i < c->seen_edge_count; ++i) {
        if (c->seen_edge_ids[i] == eid)
            return PRO_TK_NO_ERROR;
    }
    if (c->seen_edge_count < SP_MAX_AUDIT_EDGES) {
        c->seen_edge_ids[c->seen_edge_count] = eid;
        c->seen_edges[c->seen_edge_count] = edge;
        c->seen_edge_count++;
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProSurface surf;
    sp_audit_collect_t *c;
} sp_audit_cntr_wrap_t;

static ProError sp_audit_cntr_visit(ProContour cntr, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR || !cntr)
        return PRO_TK_NO_ERROR;
    sp_audit_cntr_wrap_t *w = (sp_audit_cntr_wrap_t *)app_data;
    ProContourEdgeVisit(w->surf, cntr, sp_audit_edge_visit, NULL, w->c);
    return PRO_TK_NO_ERROR;
}

static int sp_eval_normal_curvature_mm_inv(
    ProSurface surf,
    ProUvParam uv,
    const double dir_unit[3],
    double len_to_mm,
    double *kn_out
)
{
    *kn_out = 0.0;
    ProSrftype stype = PRO_SRF_NONE;
    if (ProSurfaceTypeGet(surf, &stype) == PRO_TK_NO_ERROR && stype == PRO_SRF_PLANE) {
        *kn_out = 0.0;
        return 1;
    }
    double kmax = 0.0, kmin = 0.0;
    ProVector pdirs[2];
    memset(pdirs, 0, sizeof(pdirs));
    if (ProSurfacePrincipalCrvtEval(surf, uv, &kmax, &kmin, pdirs) != PRO_TK_NO_ERROR)
        return 0;
    if (!isfinite(kmax) || !isfinite(kmin))
        return 0;
    double e1[3], e2[3];
    if (!sp_vec_normalize(pdirs[0], e1) || !sp_vec_normalize(pdirs[1], e2)) {
        *kn_out = 0.5 * (kmax + kmin) / len_to_mm;
        return 1;
    }
    double c1 = sp_vec_dot(dir_unit, e1);
    double c2 = sp_vec_dot(dir_unit, e2);
    double sum2 = c1 * c1 + c2 * c2;
    if (sum2 > 1e-12) {
        *kn_out = ((kmax * c1 * c1 + kmin * c2 * c2) / sum2) / len_to_mm;
    } else {
        *kn_out = 0.5 * (kmax + kmin) / len_to_mm;
    }
    return isfinite(*kn_out);
}

static double sp_worst_edge_score(const sp_edge_audit_t *e)
{
    /* Prioritize G1 angle failures, then G2 curvature jumps, then G0 gaps */
    return e->max_g1_angle_deg * 100.0 + e->max_g2_jump * 50.0 + e->max_g0_gap_mm * 1000.0;
}

static void sp_insert_worst_edge(sp_edge_audit_t worst[SP_MAX_WORST_EDGES], int *count, const sp_edge_audit_t *cand)
{
    double cscore = sp_worst_edge_score(cand);
    int pos = *count;
    if (pos == SP_MAX_WORST_EDGES && cscore <= sp_worst_edge_score(&worst[pos - 1]))
        return;
    if (pos < SP_MAX_WORST_EDGES) {
        (*count)++;
    } else {
        pos = SP_MAX_WORST_EDGES - 1;
    }
    while (pos > 0 && cscore > sp_worst_edge_score(&worst[pos - 1])) {
        worst[pos] = worst[pos - 1];
        pos--;
    }
    worst[pos] = *cand;
}

static void op_surface_quality_audit(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = sp_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        sp_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int edge_samples = 9;
    jobj_get_int(req, "edge_samples", &edge_samples);
    if (edge_samples < 3) edge_samples = 3;
    if (edge_samples > 31) edge_samples = 31;

    int uv_samples = 7;
    jobj_get_int(req, "uv_samples", &uv_samples);
    if (uv_samples < 3) uv_samples = 3;
    if (uv_samples > 25) uv_samples = 25;

    double g0_tol_mm = 0.01;
    double g1_tol_deg = 0.5;
    double g2_tol = 0.05;
    jobj_get_double(req, "g0_tolerance_mm", &g0_tol_mm);
    jobj_get_double(req, "g1_tolerance_deg", &g1_tol_deg);
    jobj_get_double(req, "g2_tolerance", &g2_tol);
    if (!isfinite(g0_tol_mm) || g0_tol_mm <= 0.0) g0_tol_mm = 0.01;
    if (!isfinite(g1_tol_deg) || g1_tol_deg <= 0.0) g1_tol_deg = 0.5;
    if (!isfinite(g2_tol) || g2_tol <= 0.0) g2_tol = 0.05;

    double len_to_mm = 1.0;
    sp_get_len_to_mm((ProMdl)solid, &len_to_mm);

    sp_audit_collect_t *col = (sp_audit_collect_t *)calloc(1, sizeof(sp_audit_collect_t));
    if (!col) {
        sp_emit_error("memory", PRO_TK_OUT_OF_MEMORY, 0, "Out of memory allocating surface quality audit workspace.");
        return;
    }
    col->solid = solid;
    col->len_to_mm = len_to_mm;

    int quilt_id = -1;
    jobj_get_int(req, "quilt_id", &quilt_id);
    int req_surf_ids[SP_MAX_IDS];
    int n_req_surfs = 0;
    int has_req_surfs = sp_parse_id_list(req, "surface_ids", req_surf_ids, SP_MAX_IDS, &n_req_surfs);

    const char *scope_str = "all_quilts";
    if (quilt_id >= 0) {
        scope_str = "quilt";
        ProQuilt q = NULL;
        if (ProQuiltInit(solid, quilt_id, &q) != PRO_TK_NO_ERROR || !q) {
            free(col);
            sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve quilt_id.");
            return;
        }
        col->quilt_count = 1;
        ProQuiltSurfaceVisit(q, sp_audit_surf_visit, NULL, col);
    } else if (has_req_surfs) {
        scope_str = "surface_ids";
        for (int i = 0; i < n_req_surfs; ++i) {
            ProSurface srf = NULL;
            if (ProSurfaceInit((ProMdl)solid, req_surf_ids[i], &srf) == PRO_TK_NO_ERROR && srf)
                sp_audit_add_surface(col, srf);
        }
    } else {
        ProSolidQuiltVisit(solid, sp_audit_quilt_visit, NULL, col);
        if (col->surf_count == 0) {
            scope_str = "solid_surfaces";
            ProSolidBody *bodies = NULL;
            int visited = 0;
            if (ProSolidBodiesCollect(solid, &bodies) == PRO_TK_NO_ERROR && bodies) {
                int nb = 0;
                if (ProArraySizeGet((ProArray)bodies, &nb) == PRO_TK_NO_ERROR) {
                    for (int i = 0; i < nb; ++i) {
                        ProSolidBodyState bst = PRO_BODY_STATE_NONE;
                        if (ProSolidBodyStateGet(&bodies[i], &bst) == PRO_TK_NO_ERROR && bst == PRO_BODY_STATE_ACTIVE) {
                            ProSolidBodySurfaceVisit(&bodies[i], sp_audit_surf_visit, col);
                            visited = 1;
                        }
                    }
                }
                ProArrayFree((ProArray *)&bodies);
            }
            if (!visited) {
                ProSolidSurfaceVisit(solid, sp_audit_surf_visit, NULL, col);
            }
        }
    }

    if (col->surf_count == 0) {
        free(col);
        sp_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "No user quilts or surfaces found to audit.");
        return;
    }

    /* Collect all unique edges belonging to audited surfaces */
    for (int i = 0; i < col->surf_count; ++i) {
        sp_audit_cntr_wrap_t w = {col->surfs[i], col};
        ProSurfaceContourVisit(col->surfs[i], sp_audit_cntr_visit, NULL, &w);
    }

    int open_edge_count = 0;
    int open_edge_ids[SP_MAX_OPEN_IDS];
    int open_ids_stored = 0;
    int shared_edge_count = 0;
    int shared_edge_samples_eval = 0;
    int g1_fail_edge_count = 0;
    int g2_fail_edge_count = 0;

    double max_g0_gap_mm = 0.0;
    double max_g1_angle_deg = 0.0;
    double max_g2_jump = 0.0;

    sp_edge_audit_t worst[SP_MAX_WORST_EDGES];
    int worst_count = 0;

    for (int ei = 0; ei < col->seen_edge_count; ++ei) {
        ProEdge edge = col->seen_edges[ei];
        int eid = col->seen_edge_ids[ei];
        ProEdge ne1 = NULL, ne2 = NULL;
        ProSurface f1 = NULL, f2 = NULL;
        if (ProEdgeNeighborsGet(edge, &ne1, &ne2, &f1, &f2) != PRO_TK_NO_ERROR)
            continue;

        int s1_id = -1, s2_id = -1;
        if (f1) ProSurfaceIdGet(f1, &s1_id);
        if (f2) ProSurfaceIdGet(f2, &s2_id);
        int in1 = (s1_id >= 0 && sp_audit_find_surf(col, s1_id) >= 0);
        int in2 = (s2_id >= 0 && sp_audit_find_surf(col, s2_id) >= 0);

        if (!f1 || !f2 || f1 == f2 || !in1 || !in2) {
            open_edge_count++;
            if (open_ids_stored < SP_MAX_OPEN_IDS)
                open_edge_ids[open_ids_stored++] = eid;
            continue;
        }

        shared_edge_count++;
        double elen_model = 0.0;
        ProEdgeLengthEval(edge, &elen_model);
        double elen_mm = isfinite(elen_model) ? (elen_model * len_to_mm) : 0.0;

        double edge_g0 = 0.0;
        double edge_g1 = 0.0;
        double edge_g2 = 0.0;

        for (int k = 0; k < edge_samples; ++k) {
            double t = 0.05 + 0.90 * ((double)k / (double)(edge_samples - 1));
            ProVector exyz = {0}, ed1 = {0}, ed2 = {0}, edir = {0};
            if (ProEdgeXyzdataEval(edge, t, exyz, ed1, ed2, edir) != PRO_TK_NO_ERROR)
                continue;

            ProUvParam uv1 = {0, 0}, uv2 = {0, 0};
            ProUvParam uv_pair[2], uvd1[2], uvd2[2];
            int have_uvs = 0;
            if (ProEdgeUvdataEval(edge, t, uv_pair, uvd1, uvd2) == PRO_TK_NO_ERROR) {
                ProVector tp1 = {0}, tp2 = {0}, tn1 = {0}, tn2 = {0};
                ProVector td1[2], td2[3];
                if (ProSurfaceXyzdataEval(f1, uv_pair[0], tp1, td1, td2, tn1) == PRO_TK_NO_ERROR &&
                    ProSurfaceXyzdataEval(f2, uv_pair[1], tp2, td1, td2, tn2) == PRO_TK_NO_ERROR) {
                    double d00 = sqrt((tp1[0] - exyz[0]) * (tp1[0] - exyz[0]) +
                                      (tp1[1] - exyz[1]) * (tp1[1] - exyz[1]) +
                                      (tp1[2] - exyz[2]) * (tp1[2] - exyz[2]));
                    double d11 = sqrt((tp2[0] - exyz[0]) * (tp2[0] - exyz[0]) +
                                      (tp2[1] - exyz[1]) * (tp2[1] - exyz[1]) +
                                      (tp2[2] - exyz[2]) * (tp2[2] - exyz[2]));
                    if (d00 * len_to_mm < 1.0 && d11 * len_to_mm < 1.0) {
                        uv1[0] = uv_pair[0][0]; uv1[1] = uv_pair[0][1];
                        uv2[0] = uv_pair[1][0]; uv2[1] = uv_pair[1][1];
                        have_uvs = 1;
                    }
                }
            }
            if (!have_uvs) {
                if (ProSurfaceParamEval(solid, f1, exyz, uv1) != PRO_TK_NO_ERROR ||
                    ProSurfaceParamEval(solid, f2, exyz, uv2) != PRO_TK_NO_ERROR)
                    continue;
            }

            ProVector p1 = {0}, p2 = {0}, n1 = {0}, n2 = {0};
            ProVector d1_1[2], d2_1[3], d1_2[2], d2_2[3];
            if (ProSurfaceXyzdataEval(f1, uv1, p1, d1_1, d2_1, n1) != PRO_TK_NO_ERROR ||
                ProSurfaceXyzdataEval(f2, uv2, p2, d1_2, d2_2, n2) != PRO_TK_NO_ERROR)
                continue;

            shared_edge_samples_eval++;

            /* G0 gap */
            double diff[3] = {p1[0] - p2[0], p1[1] - p2[1], p1[2] - p2[2]};
            double gap_mm = sp_vec_norm(diff) * len_to_mm;
            if (isfinite(gap_mm) && gap_mm > edge_g0)
                edge_g0 = gap_mm;

            /* G1 tangent angle between outward normals */
            double un1[3], un2[3];
            if (sp_vec_normalize(n1, un1) && sp_vec_normalize(n2, un2)) {
                double c = sp_vec_dot(un1, un2);
                if (c > 1.0) c = 1.0;
                if (c < -1.0) c = -1.0;
                double ang_deg = acos(c) * (180.0 / M_PI);
                if (isfinite(ang_deg) && ang_deg > edge_g1)
                    edge_g1 = ang_deg;

                /* G2 normal curvature jump perpendicular to edge tangent */
                double etan[3];
                if (sp_vec_normalize(edir, etan) || sp_vec_normalize(ed1, etan)) {
                    double perp1_raw[3], perp2_raw[3], perp1[3], perp2[3];
                    sp_vec_cross(un1, etan, perp1_raw);
                    sp_vec_cross(un2, etan, perp2_raw);
                    if (sp_vec_normalize(perp1_raw, perp1) && sp_vec_normalize(perp2_raw, perp2)) {
                        double kn1 = 0.0, kn2 = 0.0;
                        if (sp_eval_normal_curvature_mm_inv(f1, uv1, perp1, len_to_mm, &kn1) &&
                            sp_eval_normal_curvature_mm_inv(f2, uv2, perp2, len_to_mm, &kn2)) {
                            double jump = fabs(kn1 - kn2);
                            if (isfinite(jump) && jump > edge_g2)
                                edge_g2 = jump;
                        }
                    }
                }
            }
        }

        if (edge_g0 > max_g0_gap_mm) max_g0_gap_mm = edge_g0;
        if (edge_g1 > max_g1_angle_deg) max_g1_angle_deg = edge_g1;
        if (edge_g2 > max_g2_jump) max_g2_jump = edge_g2;

        sp_edge_audit_t ea;
        ea.edge_id = eid;
        ea.surf1_id = s1_id;
        ea.surf2_id = s2_id;
        ea.length_mm = elen_mm;
        ea.max_g0_gap_mm = edge_g0;
        ea.max_g1_angle_deg = edge_g1;
        ea.max_g2_jump = edge_g2;
        ea.g1_pass = (edge_g1 <= g1_tol_deg + 1e-9);
        ea.g2_pass = (edge_g2 <= g2_tol + 1e-9);
        if (!ea.g1_pass) g1_fail_edge_count++;
        if (!ea.g2_pass) g2_fail_edge_count++;
        sp_insert_worst_edge(worst, &worst_count, &ea);
    }

    /* UV grid curvature summary: Gaussian K, Mean H, and min curvature radius */
    int uv_points_eval = 0;
    int has_curv_sample = 0;
    double min_K = 0.0, max_K = 0.0;
    double min_H = 0.0, max_H = 0.0;
    double min_radius_mm = 1e12;
    int crit_surf_id = -1;
    double crit_pt_mm[3] = {0.0, 0.0, 0.0};

    for (int si = 0; si < col->surf_count; ++si) {
        ProSurface surf = col->surfs[si];
        int sid = col->surf_ids[si];

        ProGeomitemdata *gdata = NULL;
        if (ProSurfaceDataGet(surf, &gdata) != PRO_TK_NO_ERROR || !gdata)
            continue;
        ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
        ProSrftype stype = PRO_SRF_NONE;
        ProUvParam uv_min = {0.0, 0.0}, uv_max = {1.0, 1.0};
        ProSurfaceOrient orient = PRO_SURF_ORIENT_NONE;
        int ok_sdata = (sdata && ProSurfacedataGet(sdata, &stype, uv_min, uv_max, &orient, NULL, NULL) == PRO_TK_NO_ERROR);
        ProGeomitemdataFree(&gdata);
        if (!ok_sdata)
            continue;

        if (stype == PRO_SRF_PLANE) {
            uv_points_eval++;
            if (!has_curv_sample) {
                min_K = max_K = 0.0;
                min_H = max_H = 0.0;
                has_curv_sample = 1;
            } else {
                if (0.0 < min_K) min_K = 0.0;
                if (0.0 > max_K) max_K = 0.0;
                if (0.0 < min_H) min_H = 0.0;
                if (0.0 > max_H) max_H = 0.0;
            }
            continue;
        }

        double du = uv_max[0] - uv_min[0];
        double dv = uv_max[1] - uv_min[1];
        if (!isfinite(du) || !isfinite(dv) || fabs(du) < 1e-12 || fabs(dv) < 1e-12)
            continue;

        for (int iu = 0; iu < uv_samples; ++iu) {
            double fu = 0.05 + 0.90 * ((double)iu / (double)(uv_samples - 1));
            double u = uv_min[0] + fu * du;
            for (int iv = 0; iv < uv_samples; ++iv) {
                double fv = 0.05 + 0.90 * ((double)iv / (double)(uv_samples - 1));
                double v = uv_min[1] + fv * dv;
                ProUvParam uv = {u, v};

                ProUvStatus uv_stat = PRO_UV_INSIDE;
                if (ProSurfaceUvpntVerify(solid, surf, uv, &uv_stat) == PRO_TK_NO_ERROR &&
                    uv_stat == PRO_UV_OUTSIDE) {
                    continue;
                }

                double kmax = 0.0, kmin = 0.0;
                ProVector pdirs[2];
                if (ProSurfacePrincipalCrvtEval(surf, uv, &kmax, &kmin, pdirs) != PRO_TK_NO_ERROR)
                    continue;
                if (!isfinite(kmax) || !isfinite(kmin))
                    continue;

                double k1 = kmax / len_to_mm;
                double k2 = kmin / len_to_mm;
                double K = k1 * k2;
                double H = 0.5 * (k1 + k2);
                uv_points_eval++;

                if (!has_curv_sample) {
                    min_K = max_K = K;
                    min_H = max_H = H;
                    has_curv_sample = 1;
                } else {
                    if (K < min_K) min_K = K;
                    if (K > max_K) max_K = K;
                    if (H < min_H) min_H = H;
                    if (H > max_H) max_H = H;
                }

                double ak = fmax(fabs(k1), fabs(k2));
                if (ak > 1e-8) {
                    double r_mm = 1.0 / ak;
                    if (r_mm < min_radius_mm) {
                        min_radius_mm = r_mm;
                        crit_surf_id = sid;
                        ProVector xyz = {0}, nrm = {0}, d1[2], d2[3];
                        if (ProSurfaceXyzdataEval(surf, uv, xyz, d1, d2, nrm) == PRO_TK_NO_ERROR) {
                            crit_pt_mm[0] = xyz[0] * len_to_mm;
                            crit_pt_mm[1] = xyz[1] * len_to_mm;
                            crit_pt_mm[2] = xyz[2] * len_to_mm;
                        }
                    }
                }
            }
        }
    }

    int is_watertight = (col->surf_count > 0 && open_edge_count == 0);
    int g0_pass = (max_g0_gap_mm <= g0_tol_mm + 1e-9);
    int g1_pass = (max_g1_angle_deg <= g1_tol_deg + 1e-9);
    int g2_pass = (max_g2_jump <= g2_tol + 1e-9);
    int solidify_ready = (is_watertight && g0_pass);
    int has_finite_radius = (min_radius_mm < 1e11);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    sp_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    jb_key(&out, "model", &first); jb_str(&out, model_name);
    jb_key(&out, "scope", &first); jb_str(&out, scope_str);
    if (quilt_id >= 0) {
        jb_key(&out, "quilt_id", &first); jb_int(&out, quilt_id);
    }
    jb_key(&out, "quilt_count", &first); jb_int(&out, col->quilt_count);
    jb_key(&out, "surface_count", &first); jb_int(&out, col->surf_count);
    jb_key(&out, "shared_edge_count", &first); jb_int(&out, shared_edge_count);
    jb_key(&out, "edge_samples_per_edge", &first); jb_int(&out, edge_samples);
    jb_key(&out, "edge_samples_evaluated", &first); jb_int(&out, shared_edge_samples_eval);

    jb_key(&out, "open_edge_count", &first); jb_int(&out, open_edge_count);
    jb_key(&out, "open_edge_ids", &first); sp_append_int_array(&out, open_edge_ids, open_ids_stored);
    jb_key(&out, "is_watertight_closed", &first); jb_bool(&out, is_watertight);

    jb_key(&out, "g0_tolerance_mm", &first); jb_double(&out, g0_tol_mm);
    jb_key(&out, "max_g0_gap_mm", &first); jb_double(&out, max_g0_gap_mm);
    jb_key(&out, "g0_pass", &first); jb_bool(&out, g0_pass);

    jb_key(&out, "g1_tolerance_deg", &first); jb_double(&out, g1_tol_deg);
    jb_key(&out, "max_g1_angle_deg", &first); jb_double(&out, max_g1_angle_deg);
    jb_key(&out, "g1_pass", &first); jb_bool(&out, g1_pass);
    jb_key(&out, "g1_fail_edge_count", &first); jb_int(&out, g1_fail_edge_count);

    jb_key(&out, "g2_tolerance", &first); jb_double(&out, g2_tol);
    jb_key(&out, "max_g2_curvature_jump", &first); jb_double(&out, max_g2_jump);
    jb_key(&out, "g2_pass", &first); jb_bool(&out, g2_pass);
    jb_key(&out, "g2_fail_edge_count", &first); jb_int(&out, g2_fail_edge_count);

    jb_key(&out, "worst_edges", &first);
    jb_char(&out, '[');
    for (int i = 0; i < worst_count; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_char(&out, '{');
        int ef = 1;
        jb_key(&out, "edge_id", &ef); jb_int(&out, worst[i].edge_id);
        jb_key(&out, "surface_1_id", &ef); jb_int(&out, worst[i].surf1_id);
        jb_key(&out, "surface_2_id", &ef); jb_int(&out, worst[i].surf2_id);
        jb_key(&out, "length_mm", &ef); jb_double(&out, worst[i].length_mm);
        jb_key(&out, "max_g0_gap_mm", &ef); jb_double(&out, worst[i].max_g0_gap_mm);
        jb_key(&out, "max_g1_angle_deg", &ef); jb_double(&out, worst[i].max_g1_angle_deg);
        jb_key(&out, "max_g2_curvature_jump", &ef); jb_double(&out, worst[i].max_g2_jump);
        jb_key(&out, "g1_pass", &ef); jb_bool(&out, worst[i].g1_pass);
        jb_key(&out, "g2_pass", &ef); jb_bool(&out, worst[i].g2_pass);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    jb_key(&out, "uv_samples_evaluated", &first); jb_int(&out, uv_points_eval);
    jb_key(&out, "min_gaussian_curvature", &first); jb_double(&out, min_K);
    jb_key(&out, "max_gaussian_curvature", &first); jb_double(&out, max_K);
    jb_key(&out, "min_mean_curvature", &first); jb_double(&out, min_H);
    jb_key(&out, "max_mean_curvature", &first); jb_double(&out, max_H);
    if (has_finite_radius) {
        jb_key(&out, "min_curvature_radius_mm", &first); jb_double(&out, min_radius_mm);
        jb_key(&out, "critical_surface_id", &first); jb_int(&out, crit_surf_id);
        jb_key(&out, "critical_point_mm", &first); jb_vec3(&out, crit_pt_mm);
        jb_key(&out, "thicken_recommended_max_mm", &first); jb_double(&out, 0.90 * min_radius_mm);
    } else {
        jb_key(&out, "min_curvature_radius_mm", &first); jb_raw(&out, "null");
        jb_key(&out, "thicken_recommended_max_mm", &first); jb_raw(&out, "null");
    }
    jb_key(&out, "solidify_ready", &first); jb_bool(&out, solidify_ready);
    jb_char(&out, '}');
    sp_emit_json(&out);
    jb_free(&out);

    free(col);
}

/* ========================================================================= */
/*                           Module Dispatcher                               */
/* ========================================================================= */

int run_surfacing_p1_p2_op(const char *op, const jval_t *req)
{
    if (!op || !req)
        return 0;
    if (strcmp(op, "quilt_trim") == 0) {
        op_quilt_trim(req);
        return 1;
    }
    if (strcmp(op, "surface_offset_copy") == 0) {
        op_surface_offset_copy(req);
        return 1;
    }
    if (strcmp(op, "surface_extend") == 0) {
        op_surface_extend(req);
        return 1;
    }
    if (strcmp(op, "surface_round") == 0) {
        op_surface_round(req);
        return 1;
    }
    if (strcmp(op, "curve_project") == 0) {
        op_curve_project(req);
        return 1;
    }
    if (strcmp(op, "surface_quality_audit") == 0) {
        op_surface_quality_audit(req);
        return 1;
    }
    return 0;
}

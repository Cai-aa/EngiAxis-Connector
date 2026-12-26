#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <Pro2dEntdef.h>
#include <ProArray.h>
#include <ProAxis.h>
#include <ProBodyOpts.h>
#include <ProCollect.h>
#include <ProCrvcollection.h>
#include <ProCsys.h>
#include <ProCsysdata.h>
#include <ProCurve.h>
#include <ProCurvedata.h>
#include <ProDirection.h>
#include <ProDraft.h>
#include <ProDtmAxis.h>
#include <ProDtmCrv.h>
#include <ProDtmCsys.h>
#include <ProDtmPln.h>
#include <ProDtmPnt.h>
#include <ProEdge.h>
#include <ProElemId.h>
#include <ProElement.h>
#include <ProElempath.h>
#include <ProExtrude.h>
#include <ProFeatForm.h>
#include <ProFeatType.h>
#include <ProFeature.h>
#include <ProFlatSrf.h>
#include <ProFlexMirror.h>
#include <ProFlxmdlOpts.h>
#include <ProGeomitem.h>
#include <ProGeomitemdata.h>
#include <ProHole.h>
#include <ProItemerr.h>
#include <ProMdl.h>
#include <ProMdlUnits.h>
#include <ProMerge.h>
#include <ProMirror.h>
#include <ProModelitem.h>
#include <ProPoint.h>
#include <ProQuilt.h>
#include <ProReference.h>
#include <ProRib.h>
#include <ProSecdim.h>
#include <ProSecerror.h>
#include <ProSection.h>
#include <ProSelection.h>
#include <ProDatumdata.h>
#include <ProImportfeat.h>
#include <ProIntfData.h>
#include <ProShell.h>
#include <ProSolid.h>
#include <ProSolidBody.h>
#include <ProSolidify.h>
#include <ProSrfcollection.h>
#include <ProStdSection.h>
#include <ProSurface.h>
#include <ProSurfacedata.h>
#include <ProSweep.h>
#include <ProWindows.h>
#include <Probbl.h>

#include "features_ext.h"
#include "geometry.h"
#include "json_mini.h"
#include "modeling.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define EXT_MAX_POLY_POINTS      1024
#define EXT_MAX_ARC_SEGMENTS      512
#define EXT_MAX_INNER_LOOPS       128
#define EXT_MAX_SURFACES          512
#define EXT_MAX_FEATURES          256
#define EXT_MAX_BLEND_SECTIONS     32
#define EXT_MAX_3D_POINTS          64
#define EXT_MAX_THRU_3D_POINTS   2048
#define EXT_MAX_BBL_CURVES         64

/* ========================================================================= */
/*                    UTF-8 / Wide / JSON Response Helpers                   */
/* ========================================================================= */

static int ext_utf8_to_wide(const char *utf8, wchar_t *dst, size_t dst_cap)
{
    if (!utf8 || !dst || dst_cap == 0)
        return 0;
    if (utf8[0] == '\0') {
        dst[0] = L'\0';
        return 1;
    }
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, dst, (int)dst_cap) > 0;
}

static void ext_wide_to_utf8(const wchar_t *wide, char *dst, size_t dst_cap)
{
    if (!dst || dst_cap == 0)
        return;
    dst[0] = '\0';
    if (!wide || !*wide)
        return;
    WideCharToMultiByte(CP_UTF8, 0, wide, -1, dst, (int)dst_cap, NULL, NULL);
}

static int ext_valid_feature_name(const char *utf8, wchar_t *wout, size_t wcap)
{
    if (!utf8 || !*utf8)
        return 0;
    if (!ext_utf8_to_wide(utf8, wout, wcap))
        return 0;
    return valid_name(wout, PRO_NAME_SIZE - 1);
}

static const char *ext_feat_status_name(ProFeatStatus st)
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

static void ext_emit_json_line(jbuf_t *b)
{
    if (!b || b->oom || !b->data) {
        const char *err = "{\"ok\":false,\"stage\":\"memory\",\"toolkit_code\":-1,\"created\":false}";
        modeling_emit_json(err, strlen(err));
    } else {
        modeling_emit_json(b->data, b->len);
    }
}

static void ext_emit_error_ex(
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
    ext_emit_json_line(&b);
    jb_free(&b);
}

static void ext_emit_error(const char *stage, ProError code, int created, const char *message)
{
    ext_emit_error_ex(stage, code, created, message, NULL, -1, NULL, 0);
}

/* ========================================================================= */
/*                  Model, Units, Volume, and Receipt Helpers                */
/* ========================================================================= */

static int ext_parse_model_spec(const char *raw, ProMdlName stem_out, ProMdlType *type_out)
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
        if (_stricmp(dot, ".prt") == 0) mtype = PRO_MDL_PART;
        else if (_stricmp(dot, ".asm") == 0) mtype = PRO_MDL_ASSEMBLY;
        else return 0;
        size_t slen = (size_t)(dot - raw);
        if (slen == 0 || slen >= PRO_MDLNAME_SIZE)
            return 0;
        memcpy(stem, raw, slen);
        stem[slen] = '\0';
    } else {
        memcpy(stem, raw, len + 1);
    }
    if (!ext_utf8_to_wide(stem, stem_out, PRO_MDLNAME_SIZE))
        return 0;
    if (!valid_name(stem_out, PRO_MDLNAME_SIZE - 1))
        return 0;
    *type_out = mtype;
    return 1;
}

static ProError ext_resolve_solid(const jval_t *req, ProSolid *solid_out, ProMdlType *type_out, int part_only)
{
    ProMdl mdl = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    const jval_t *mval = jobj_get(req, "model");
    if (mval && mval->type != J_NULL) {
        const char *mstr = NULL;
        if (!jval_as_string(mval, &mstr))
            return PRO_TK_BAD_INPUTS;
        ProMdlName stem;
        if (!ext_parse_model_spec(mstr, stem, &mtype))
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

static void ext_model_full_name_utf8(ProMdl mdl, ProMdlType mtype, char *out, size_t cap)
{
    ProMdlName wname;
    char stem[PRO_MDLNAME_SIZE * 4] = {0};
    if (ProMdlMdlnameGet(mdl, wname) == PRO_TK_NO_ERROR)
        ext_wide_to_utf8(wname, stem, sizeof(stem));
    const char *ext = (mtype == PRO_MDL_ASSEMBLY) ? ".asm" : ".prt";
    snprintf(out, cap, "%s%s", stem, ext);
}

static double ext_fallback_unit_to_mm(const char *uname)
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

static void ext_get_length_unit_to_mm(ProMdl mdl, double *scale_out)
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
    if (ProUnitNameGet(&len_unit, wuname) == PRO_TK_NO_ERROR) {
        ext_wide_to_utf8(wuname, uname, sizeof(uname));
    } else {
        ProPath expr = {0};
        if (ProUnitExpressionGet(&len_unit, expr) == PRO_TK_NO_ERROR)
            ext_wide_to_utf8(expr, uname, sizeof(uname));
    }

    ProUnititem mm_unit;
    ProName wmm = L"mm";
    ProUnitConversion conv = {1.0, 0.0};
    if (ProUnitInit(mdl, wmm, &mm_unit) == PRO_TK_NO_ERROR &&
        ProUnitConversionCalculate(&len_unit, &mm_unit, &conv) == PRO_TK_NO_ERROR &&
        isfinite(conv.scale) && conv.scale > 0.0) {
        *scale_out = conv.scale;
    } else {
        *scale_out = ext_fallback_unit_to_mm(uname);
    }
}

static int ext_get_item_name_utf8(ProModelitem *item, char *out, size_t cap)
{
    out[0] = '\0';
    ProName wname = {0};
    if (ProModelitemNameGet(item, wname) == PRO_TK_NO_ERROR && wname[0]) {
        ext_wide_to_utf8(wname, out, cap);
        return 1;
    }
    if (ProModelitemDefaultnameGet(item, wname) == PRO_TK_NO_ERROR && wname[0]) {
        ext_wide_to_utf8(wname, out, cap);
        return 1;
    }
    return 0;
}

typedef struct {
    ProSolid solid;
    int found;
    ProName name;
} ext_first_csys_ctx_t;

static ProError ext_find_first_csys_visit(ProCsys csys, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ext_first_csys_ctx_t *ctx = (ext_first_csys_ctx_t *)app_data;
    ProGeomitem gitem;
    if (ProCsysToGeomitem(ctx->solid, csys, &gitem) == PRO_TK_NO_ERROR) {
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
    }
    return PRO_TK_NO_ERROR;
}

static int ext_solid_has_active_geometry(ProSolid solid)
{
    ProSolidBody *bodies = NULL;
    int active = 0;
    if (ProSolidBodiesCollect(solid, &bodies) == PRO_TK_NO_ERROR && bodies) {
        int count = 0;
        if (ProArraySizeGet((ProArray)bodies, &count) == PRO_TK_NO_ERROR) {
            for (int i = 0; i < count; ++i) {
                ProSolidBodyState st = PRO_BODY_STATE_NONE;
                if (ProSolidBodyStateGet(&bodies[i], &st) == PRO_TK_NO_ERROR && st == PRO_BODY_STATE_ACTIVE)
                    ++active;
            }
        }
        ProArrayFree((ProArray *)&bodies);
    }
    return active > 0;
}

static ProError ext_read_solid_volume_mm3(ProSolid solid, double len_to_mm, double *vol_mm3, int *has_solid)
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
        ext_first_csys_ctx_t cctx;
        memset(&cctx, 0, sizeof(cctx));
        cctx.solid = solid;
        ProSolidCsysVisit(solid, ext_find_first_csys_visit, NULL, &cctx);
        if (cctx.found) {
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
        if (any_ok) {
            if (vol_mm3) *vol_mm3 = sum_vol * s3;
            if (has_solid) *has_solid = (sum_vol > 0.0) ? 1 : 0;
            return PRO_TK_NO_ERROR;
        }
        if (!any_active) {
            if (vol_mm3) *vol_mm3 = 0.0;
            if (has_solid) *has_solid = 0;
            return PRO_TK_NO_ERROR;
        }
    }

    if (!ext_solid_has_active_geometry(solid)) {
        if (vol_mm3) *vol_mm3 = 0.0;
        if (has_solid) *has_solid = 0;
        return PRO_TK_NO_ERROR;
    }
    return st == PRO_TK_NO_ERROR ? PRO_TK_GENERAL_ERROR : st;
}

typedef struct {
    int feature_id;
    char feature_status[64];
    char feature_name[PRO_NAME_SIZE * 4];
    unsigned int status_flags;
    double volume_before_mm3;
    double volume_after_mm3;
    double delta_volume_mm3;
} ext_write_receipt_t;

static int ext_verify_write_receipt(
    ProSolid solid,
    ProFeature *feat,
    double len_to_mm,
    double vol_before_mm3,
    int require_solid,
    ext_write_receipt_t *receipt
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
    const char *fstat_str = ext_feat_status_name(fstat);

    if (regen_st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("regenerate", regen_st, 1,
                          "ProSolidRegenerate failed after feature creation.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    ProBoolean is_incomplete = PRO_B_FALSE;
    if (ProFeatureIsIncomplete(feat, &is_incomplete) == PRO_TK_NO_ERROR && is_incomplete == PRO_B_TRUE) {
        ext_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                          "Created feature remains incomplete after regeneration.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    unsigned int bad_mask = PRO_FEAT_STAT_FAILED | PRO_FEAT_STAT_CHILD_OF_FAILED |
                            PRO_FEAT_STAT_CHILD_OF_EXT_FAILED | PRO_FEAT_STAT_UNREGENERATED |
                            PRO_FEAT_STAT_INACTIVE;
    if (fstat != PRO_FEAT_ACTIVE || (fflags & bad_mask) != 0) {
        ext_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                          "Feature is not ACTIVE or has regeneration failure flags.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    int *failed_ids = NULL;
    int *co_failed_ids = NULL;
    ProError fail_st = ProSolidFailedfeaturesList(solid, &failed_ids, &co_failed_ids, NULL);
    int n_failed = 0;
    if (fail_st == PRO_TK_NO_ERROR && failed_ids)
        ProArraySizeGet((ProArray)failed_ids, &n_failed);
    if (failed_ids) ProArrayFree((ProArray *)&failed_ids);
    if (co_failed_ids) ProArrayFree((ProArray *)&co_failed_ids);
    if (n_failed > 0) {
        ext_emit_error_ex("feature_failed", PRO_TK_GENERAL_ERROR, 1,
                          "Model contains failed features after regeneration.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    double vol_after = 0.0;
    int has_solid = 0;
    ProError vst = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_after, &has_solid);
    if (vst != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("readback", vst, 1,
                          "Could not read solid volume after regeneration.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }
    if (require_solid && !has_solid) {
        ext_emit_error_ex("readback", PRO_TK_GENERAL_ERROR, 1,
                          "Solid volume is zero after creating a solid feature.",
                          NULL, feat->id, fstat_str, fflags);
        return 0;
    }

    receipt->status_flags = fflags;
    snprintf(receipt->feature_status, sizeof(receipt->feature_status), "%s", fstat_str);
    ext_get_item_name_utf8((ProModelitem *)feat, receipt->feature_name, sizeof(receipt->feature_name));
    receipt->volume_after_mm3 = vol_after;
    receipt->delta_volume_mm3 = vol_after - vol_before_mm3;

    if (!modeling_get_defer_repaint())
        ProWindowRepaint(PRO_VALUE_UNUSED);
    return 1;
}

static void ext_append_receipt_fields(jbuf_t *b, int *first, const char *model_name, const ext_write_receipt_t *r)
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
/*                       Element Tree Builder Helpers                        */
/* ========================================================================= */

static ProError ext_elem_add_int(ProElement parent, ProElemId id, int value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementIntegerSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError ext_elem_add_double(ProElement parent, ProElemId id, double value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementDoubleSet(elem, value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError ext_elem_add_wstr(ProElement parent, ProElemId id, const wchar_t *value)
{
    ProElement elem = NULL;
    ProError st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementWstringSet(elem, (wchar_t *)value);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    return st;
}

static ProError ext_elem_add_compound(ProElement parent, ProElemId id, ProElement *out)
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

static ProError ext_elem_add_item_ref(ProElement parent, ProElemId id, const ProModelitem *item)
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

static ProError ext_elem_add_item_refs(ProElement parent, ProElemId id, const ProModelitem *items, int count)
{
    if (!items || count <= 0)
        return PRO_TK_BAD_INPUTS;
    if (count == 1)
        return ext_elem_add_item_ref(parent, id, &items[0]);

    ProReference *refs = NULL;
    ProElement elem = NULL;
    ProError st = ProArrayAlloc(0, sizeof(ProReference), count, (ProArray *)&refs);
    for (int i = 0; st == PRO_TK_NO_ERROR && i < count; ++i) {
        ProSelection sel = NULL;
        ProReference ref = NULL;
        st = ProSelectionAlloc(NULL, (ProModelitem *)&items[i], &sel);
        if (st == PRO_TK_NO_ERROR) st = ProSelectionToReference(sel, &ref);
        if (st == PRO_TK_NO_ERROR) st = ProArrayObjectAdd((ProArray *)&refs, PRO_VALUE_UNUSED, 1, &ref);
        if (st != PRO_TK_NO_ERROR && ref) ProReferenceFree(ref);
        if (sel) ProSelectionFree(&sel);
    }
    if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(id, &elem);
    if (st == PRO_TK_NO_ERROR) st = ProElementReferencesSet(elem, refs);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(parent, NULL, elem);
    if (st != PRO_TK_NO_ERROR && elem) ProElementFree(&elem);
    if (refs) {
        int n = 0;
        if (ProArraySizeGet((ProArray)refs, &n) == PRO_TK_NO_ERROR) {
            for (int i = 0; i < n; ++i) {
                if (refs[i]) ProReferenceFree(refs[i]);
            }
        }
        ProArrayFree((ProArray *)&refs);
    }
    return st;
}

static ProError ext_elem_set_or_add_int(ProElement parent, ProElemId id, int value)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    ProError st = ProElempathAlloc(&path);
    if (st != PRO_TK_NO_ERROR) return st;
    st = ProElempathDataSet(path, &item, 1);
    ProElement existing = NULL;
    if (st == PRO_TK_NO_ERROR && ProElemtreeElementGet(parent, path, &existing) == PRO_TK_NO_ERROR && existing) {
        st = ProElementIntegerSet(existing, value);
        ProElempathFree(&path);
        return st;
    }
    ProElempathFree(&path);
    return ext_elem_add_int(parent, id, value);
}

static ProError ext_elem_set_or_add_double(ProElement parent, ProElemId id, double value)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    ProError st = ProElempathAlloc(&path);
    if (st != PRO_TK_NO_ERROR) return st;
    st = ProElempathDataSet(path, &item, 1);
    ProElement existing = NULL;
    if (st == PRO_TK_NO_ERROR && ProElemtreeElementGet(parent, path, &existing) == PRO_TK_NO_ERROR && existing) {
        st = ProElementDoubleSet(existing, value);
        ProElempathFree(&path);
        return st;
    }
    ProElempathFree(&path);
    return ext_elem_add_double(parent, id, value);
}

static ProError ext_elem_get_or_add_compound(ProElement parent, ProElemId id, ProElement *out)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    ProError st = ProElempathAlloc(&path);
    if (st != PRO_TK_NO_ERROR) return st;
    st = ProElempathDataSet(path, &item, 1);
    ProElement existing = NULL;
    if (st == PRO_TK_NO_ERROR && ProElemtreeElementGet(parent, path, &existing) == PRO_TK_NO_ERROR && existing) {
        ProElempathFree(&path);
        *out = existing;
        return PRO_TK_NO_ERROR;
    }
    ProElempathFree(&path);
    return ext_elem_add_compound(parent, id, out);
}

static void ext_elem_remove_if_present(ProElement parent, ProElemId id)
{
    ProElempath path = NULL;
    ProElempathItem item;
    item.type = PRO_ELEM_PATH_ITEM_TYPE_ID;
    item.path_item.elem_id = (int)id;
    if (ProElempathAlloc(&path) != PRO_TK_NO_ERROR) return;
    ProElempathDataSet(path, &item, 1);
    ProElement removed = NULL;
    if (ProElemtreeElementRemove(parent, path, &removed) == PRO_TK_NO_ERROR && removed)
        ProElementFree(&removed);
    ProElempathFree(&path);
}

static ProError ext_elem_get_by_path2(ProElement root, ProElemId id1, ProElemId id2, ProElement *out)
{
    ProElempath path = NULL;
    ProElempathItem items[2];
    items[0].type = PRO_ELEM_PATH_ITEM_TYPE_ID; items[0].path_item.elem_id = (int)id1;
    items[1].type = PRO_ELEM_PATH_ITEM_TYPE_ID; items[1].path_item.elem_id = (int)id2;
    ProError st = ProElempathAlloc(&path);
    if (st == PRO_TK_NO_ERROR) st = ProElempathDataSet(path, items, 2);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementGet(root, path, out);
    if (path) ProElempathFree(&path);
    return st;
}

static ProError ext_elem_get_by_path3(ProElement root, ProElemId id1, ProElemId id2, ProElemId id3, ProElement *out)
{
    ProElempath path = NULL;
    ProElempathItem items[3];
    items[0].type = PRO_ELEM_PATH_ITEM_TYPE_ID; items[0].path_item.elem_id = (int)id1;
    items[1].type = PRO_ELEM_PATH_ITEM_TYPE_ID; items[1].path_item.elem_id = (int)id2;
    items[2].type = PRO_ELEM_PATH_ITEM_TYPE_ID; items[2].path_item.elem_id = (int)id3;
    ProError st = ProElempathAlloc(&path);
    if (st == PRO_TK_NO_ERROR) st = ProElempathDataSet(path, items, 3);
    if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementGet(root, path, out);
    if (path) ProElempathFree(&path);
    return st;
}

static ProError ext_create_feature(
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

static ProError ext_redefine_feature(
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

static void ext_delete_feature_silent(ProSolid solid, int feat_id)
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

static ProError ext_add_selected_body(ProSolid solid, ProElement tree, int has_body_id, int body_id)
{
    ProElement body_elem = NULL;
    ProError st = ext_elem_get_or_add_compound(tree, PRO_E_BODY, &body_elem);
    if (st != PRO_TK_NO_ERROR) return st;
    ext_elem_remove_if_present(body_elem, PRO_E_BODY_SELECT);

    ProModelitem bitem;
    if (has_body_id) {
        st = ProModelitemInit((ProMdl)solid, body_id, PRO_BODY, &bitem);
    } else {
        ProSolidBody def_body;
        st = ProSolidDefaultBodyGet(solid, &def_body);
        if (st == PRO_TK_NO_ERROR)
            st = ProModelitemInit((ProMdl)solid, def_body.id, PRO_BODY, &bitem);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
    return st;
}

static ProError ext_configure_solid_body(ProSolid solid, ProElement tree, int is_cut, int has_body_id, int body_id, int new_body)
{
    ProElement body_elem = NULL;
    ProError st = ext_elem_get_or_add_compound(tree, PRO_E_BODY, &body_elem);
    if (st != PRO_TK_NO_ERROR) return st;
    ext_elem_remove_if_present(body_elem, PRO_E_BODY_SELECT);

    if (is_cut) {
        if (has_body_id) {
            ProModelitem bitem;
            st = ProModelitemInit((ProMdl)solid, body_id, PRO_BODY, &bitem);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
        } else {
            st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_ALL);
        }
    } else if (new_body) {
        st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_NEW);
    } else if (has_body_id) {
        ProModelitem bitem;
        st = ProModelitemInit((ProMdl)solid, body_id, PRO_BODY, &bitem);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
    } else {
        ProSolidBody def_body;
        if (ProSolidDefaultBodyGet(solid, &def_body) == PRO_TK_NO_ERROR) {
            ProModelitem bitem;
            st = ProModelitemInit((ProMdl)solid, def_body.id, PRO_BODY, &bitem);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
        } else {
            st = ext_elem_set_or_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_NEW);
        }
    }
    return st;
}

/* ========================================================================= */
/*                    Geometry & Reference Resolution                        */
/* ========================================================================= */

typedef struct {
    int found;
    ProModelitem item;
} ext_first_geom_ctx_t;

static ProError ext_capture_first_geom(ProGeomitem *gitem, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ext_first_geom_ctx_t *ctx = (ext_first_geom_ctx_t *)app_data;
    ctx->item = *gitem;
    ctx->found = 1;
    return PRO_TK_USER_ABORT;
}

static int ext_get_feature_first_geom(ProFeature *feat, ProType gtype, ProModelitem *out)
{
    ext_first_geom_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ProFeatureGeomitemVisit(feat, gtype, ext_capture_first_geom, NULL, &ctx);
    if (ctx.found) {
        *out = ctx.item;
        return 1;
    }
    return 0;
}

typedef struct {
    ProModelitem *items;
    int count;
    int cap;
} ext_geom_list_t;

static ProError ext_collect_active_geom_visit(ProGeomitem *gitem, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ext_geom_list_t *list = (ext_geom_list_t *)app_data;
    ProBoolean inactive = PRO_B_FALSE;
    if (ProGeomitemIsInactive(gitem, &inactive) == PRO_TK_NO_ERROR && inactive == PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    for (int i = 0; i < list->count; ++i) {
        if (list->items[i].id == gitem->id && list->items[i].type == gitem->type)
            return PRO_TK_NO_ERROR;
    }
    if (list->count >= list->cap) {
        int ncap = list->cap ? list->cap * 2 : 32;
        ProModelitem *nitems = (ProModelitem *)realloc(list->items, (size_t)ncap * sizeof(ProModelitem));
        if (!nitems) return PRO_TK_OUT_OF_MEMORY;
        list->items = nitems;
        list->cap = ncap;
    }
    list->items[list->count++] = *gitem;
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProSolid solid;
    const char *target_name;
    int target_feat_type;
    ProType geom_type;
    int found;
    ProModelitem item;
} ext_find_named_ctx_t;

static ProError ext_find_named_feat_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ext_find_named_ctx_t *ctx = (ext_find_named_ctx_t *)app_data;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    if (ProFeatureStatusGet(feat, &fst) != PRO_TK_NO_ERROR || fst != PRO_FEAT_ACTIVE)
        return PRO_TK_NO_ERROR;
    ProFeattype ftype = 0;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    if (ctx->target_feat_type >= 0 && ftype != ctx->target_feat_type)
        return PRO_TK_NO_ERROR;

    char fname[PRO_NAME_SIZE * 4] = {0};
    ext_get_item_name_utf8((ProModelitem *)feat, fname, sizeof(fname));
    int matched = (_stricmp(fname, ctx->target_name) == 0);

    ProModelitem gitem;
    int has_geom = ext_get_feature_first_geom(feat, ctx->geom_type, &gitem);
    if (!matched && has_geom) {
        char gname[PRO_NAME_SIZE * 4] = {0};
        ext_get_item_name_utf8(&gitem, gname, sizeof(gname));
        if (_stricmp(gname, ctx->target_name) == 0) matched = 1;
    }
    if (matched && has_geom) {
        ctx->found = 1;
        ctx->item = gitem;
        return PRO_TK_USER_ABORT;
    }
    return PRO_TK_NO_ERROR;
}

static int ext_find_datum_plane_by_name(ProSolid solid, const char *name, ProModelitem *surf_out)
{
    ext_find_named_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.solid = solid;
    ctx.target_name = name;
    ctx.target_feat_type = PRO_FEAT_DATUM;
    ctx.geom_type = PRO_SURFACE;
    ProSolidFeatVisit(solid, ext_find_named_feat_visit, NULL, &ctx);
    if (ctx.found) {
        *surf_out = ctx.item;
        return 1;
    }
    return 0;
}

static int ext_verify_surface_is_planar(ProSolid solid, const ProModelitem *item)
{
    ProSurface surf = NULL;
    if (ProSurfaceInit((ProMdl)solid, item->id, &surf) != PRO_TK_NO_ERROR) return 0;
    ProSrftype stype = PRO_SRF_NONE;
    if (ProSurfaceTypeGet(surf, &stype) != PRO_TK_NO_ERROR) return 0;
    return stype == PRO_SRF_PLANE;
}

static int ext_get_plane_frame(
    ProSolid solid,
    const ProModelitem *surf_item,
    double origin[3],
    double e1[3],
    double e2[3],
    double normal[3]
)
{
    ProSurface surf = NULL;
    if (ProSurfaceInit((ProMdl)solid, surf_item->id, &surf) != PRO_TK_NO_ERROR) return 0;
    ProGeomitemdata *gdata = NULL;
    if (ProSurfaceDataGet(surf, &gdata) != PRO_TK_NO_ERROR || !gdata) return 0;
    ProSurfacedata *sdata = PRO_SURF_DATA(gdata);
    int ok = 0;
    if (sdata && sdata->type == PRO_SRF_PLANE) {
        memcpy(origin, sdata->srf_shape.plane.origin, 3 * sizeof(double));
        memcpy(e1, sdata->srf_shape.plane.e1, 3 * sizeof(double));
        memcpy(e2, sdata->srf_shape.plane.e2, 3 * sizeof(double));
        memcpy(normal, sdata->srf_shape.plane.e3, 3 * sizeof(double));
        if (sdata->orient == PRO_SURF_ORIENT_IN) {
            normal[0] = -normal[0]; normal[1] = -normal[1]; normal[2] = -normal[2];
        }
        ok = 1;
    }
    ProGeomitemdataFree(&gdata);
    return ok;
}

static ProError ext_resolve_planar_ref(ProSolid solid, const jval_t *ref, ProModelitem *out)
{
    if (!ref) return PRO_TK_BAD_INPUTS;
    if (ref->type == J_STRING)
        return ext_find_datum_plane_by_name(solid, ref->u.string, out) ? PRO_TK_NO_ERROR : PRO_TK_E_NOT_FOUND;
    if (ref->type != J_OBJECT) return PRO_TK_BAD_INPUTS;
    const char *dname = NULL;
    int sid = -1, fid = -1;
    if (jobj_get_string(ref, "datum_name", &dname))
        return ext_find_datum_plane_by_name(solid, dname, out) ? PRO_TK_NO_ERROR : PRO_TK_E_NOT_FOUND;
    if (jobj_get_int(ref, "surface_id", &sid) && sid >= 0) {
        ProError st = ProModelitemInit((ProMdl)solid, sid, PRO_SURFACE, out);
        if (st != PRO_TK_NO_ERROR) return st;
        return ext_verify_surface_is_planar(solid, out) ? PRO_TK_NO_ERROR : PRO_TK_INVALID_TYPE;
    }
    if (jobj_get_int(ref, "feature_id", &fid) && fid >= 0) {
        ProFeature feat;
        ProError st = ProFeatureInit(solid, fid, &feat);
        if (st != PRO_TK_NO_ERROR) return st;
        if (!ext_get_feature_first_geom(&feat, PRO_SURFACE, out)) return PRO_TK_E_NOT_FOUND;
        return ext_verify_surface_is_planar(solid, out) ? PRO_TK_NO_ERROR : PRO_TK_INVALID_TYPE;
    }
    return PRO_TK_BAD_INPUTS;
}

static ProError ext_resolve_orient_ref(ProSolid solid, const jval_t *ref, ProModelitem *out)
{
    if (!ref) return PRO_TK_BAD_INPUTS;
    if (ref->type == J_OBJECT) {
        int eid = -1;
        if (jobj_get_int(ref, "edge_id", &eid) && eid >= 0)
            return ProModelitemInit((ProMdl)solid, eid, PRO_EDGE, out);
    }
    return ext_resolve_planar_ref(solid, ref, out);
}

static ProError ext_resolve_axis_ref(ProSolid solid, const jval_t *ref, ProModelitem *out)
{
    if (!ref) return PRO_TK_BAD_INPUTS;
    if (ref->type == J_STRING) {
        ProName wname;
        if (ext_utf8_to_wide(ref->u.string, wname, PRO_NAME_SIZE) &&
            ProModelitemByNameInit((ProMdl)solid, PRO_AXIS, wname, out) == PRO_TK_NO_ERROR) {
            return PRO_TK_NO_ERROR;
        }
        ext_find_named_ctx_t ctx;
        memset(&ctx, 0, sizeof(ctx));
        ctx.solid = solid;
        ctx.target_name = ref->u.string;
        ctx.target_feat_type = PRO_FEAT_DATUM_AXIS;
        ctx.geom_type = PRO_AXIS;
        ProSolidFeatVisit(solid, ext_find_named_feat_visit, NULL, &ctx);
        if (ctx.found) {
            *out = ctx.item;
            return PRO_TK_NO_ERROR;
        }
        return PRO_TK_E_NOT_FOUND;
    }
    if (ref->type != J_OBJECT) return PRO_TK_BAD_INPUTS;
    int aid = -1, fid = -1;
    const char *aname = NULL;
    if (jobj_get_int(ref, "axis_id", &aid) && aid >= 0)
        return ProModelitemInit((ProMdl)solid, aid, PRO_AXIS, out);
    if (jobj_get_string(ref, "axis_name", &aname) || jobj_get_string(ref, "datum_name", &aname)) {
        jval_t tmp;
        tmp.type = J_STRING;
        tmp.u.string = (char *)aname;
        return ext_resolve_axis_ref(solid, &tmp, out);
    }
    if (jobj_get_int(ref, "feature_id", &fid) && fid >= 0) {
        ProFeature feat;
        ProError st = ProFeatureInit(solid, fid, &feat);
        if (st != PRO_TK_NO_ERROR) return st;
        return ext_get_feature_first_geom(&feat, PRO_AXIS, out) ? PRO_TK_NO_ERROR : PRO_TK_E_NOT_FOUND;
    }
    return PRO_TK_BAD_INPUTS;
}

static ProError ext_resolve_direction_ref(ProSolid solid, const jval_t *ref, ProModelitem *out)
{
    if (!ref) return PRO_TK_BAD_INPUTS;
    if (ref->type == J_STRING) {
        if (ext_find_datum_plane_by_name(solid, ref->u.string, out)) return PRO_TK_NO_ERROR;
        return ext_resolve_axis_ref(solid, ref, out);
    }
    if (ref->type != J_OBJECT) return PRO_TK_BAD_INPUTS;
    int id = -1;
    const char *tmp_str = NULL;
    if (jobj_get_int(ref, "axis_id", &id) || jobj_get_string(ref, "axis_name", &tmp_str))
        return ext_resolve_axis_ref(solid, ref, out);
    if (jobj_get_int(ref, "edge_id", &id) && id >= 0)
        return ProModelitemInit((ProMdl)solid, id, PRO_EDGE, out);
    if (jobj_get_int(ref, "surface_id", &id) && id >= 0)
        return ProModelitemInit((ProMdl)solid, id, PRO_SURFACE, out);
    if (jobj_get_string(ref, "datum_name", &tmp_str)) {
        ProError st = ext_resolve_planar_ref(solid, ref, out);
        if (st == PRO_TK_NO_ERROR) return st;
        return ext_resolve_axis_ref(solid, ref, out);
    }
    if (jobj_get_int(ref, "feature_id", &id) && id >= 0) {
        ProFeature feat;
        ProError st = ProFeatureInit(solid, id, &feat);
        if (st != PRO_TK_NO_ERROR) return st;
        ProFeattype ftype = 0;
        if (ProFeatureTypeGet(&feat, &ftype) == PRO_TK_NO_ERROR) {
            if (ftype == PRO_FEAT_DATUM && ext_get_feature_first_geom(&feat, PRO_SURFACE, out))
                return PRO_TK_NO_ERROR;
            if (ftype == PRO_FEAT_DATUM_AXIS && ext_get_feature_first_geom(&feat, PRO_AXIS, out))
                return PRO_TK_NO_ERROR;
        }
        return PRO_TK_E_NOT_FOUND;
    }
    return PRO_TK_BAD_INPUTS;
}

typedef struct {
    ProSolid solid;
    const char *target_name;
    int found;
    ProModelitem item;
} ext_find_csys_ctx_t;

static ProError ext_find_csys_visit(ProCsys csys, ProError status, ProAppData app_data)
{
    (void)status;
    ext_find_csys_ctx_t *ctx = (ext_find_csys_ctx_t *)app_data;
    int cid = -1;
    if (ProCsysIdGet(csys, &cid) != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ProModelitem item;
    if (ProModelitemInit((ProMdl)ctx->solid, cid, PRO_CSYS, &item) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    if (!ctx->target_name || !*ctx->target_name) {
        ctx->item = item;
        ctx->found = 1;
        return PRO_TK_USER_ABORT;
    }
    char cname[PRO_NAME_SIZE * 4] = {0};
    ext_get_item_name_utf8(&item, cname, sizeof(cname));
    if (_stricmp(cname, ctx->target_name) == 0) {
        ctx->item = item;
        ctx->found = 1;
        return PRO_TK_USER_ABORT;
    }
    ProGeomitem gitem;
    if (ProCsysToGeomitem(ctx->solid, csys, &gitem) == PRO_TK_NO_ERROR) {
        ProFeature owner;
        if (ProGeomitemFeatureGet(&gitem, &owner) == PRO_TK_NO_ERROR) {
            char fname[PRO_NAME_SIZE * 4] = {0};
            ext_get_item_name_utf8((ProModelitem *)&owner, fname, sizeof(fname));
            if (_stricmp(fname, ctx->target_name) == 0) {
                ctx->item = item;
                ctx->found = 1;
                return PRO_TK_USER_ABORT;
            }
        }
    }
    return PRO_TK_NO_ERROR;
}

static ProError ext_resolve_csys(ProSolid solid, const jval_t *req, const char *id_key, const char *name_key, ProModelitem *out)
{
    int cid = -1;
    if (jobj_get_int(req, id_key, &cid) && cid >= 0) {
        return ProModelitemInit((ProMdl)solid, cid, PRO_CSYS, out);
    }
    const char *cname = NULL;
    jobj_get_string(req, name_key, &cname);
    ext_find_csys_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.solid = solid;
    ctx.target_name = cname;
    ProSolidCsysVisit(solid, ext_find_csys_visit, NULL, &ctx);
    if (!ctx.found) return PRO_TK_E_NOT_FOUND;
    *out = ctx.item;
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProSolid solid;
    double sk_normal[3];
    int has_normal2;
    double sk_normal2[3];
    int exclude_surf_id;
    int exclude_surf_id2;
    int found;
    double best_score;
    ProModelitem best_item;
} ext_auto_orient_ctx_t;

static ProError ext_auto_orient_datum_visit(ProFeature *feat, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR) return PRO_TK_NO_ERROR;
    ext_auto_orient_ctx_t *ctx = (ext_auto_orient_ctx_t *)app_data;
    ProFeatStatus fst = PRO_FEAT_INVALID;
    ProFeattype ftype = 0;
    if (ProFeatureStatusGet(feat, &fst) != PRO_TK_NO_ERROR || fst != PRO_FEAT_ACTIVE)
        return PRO_TK_NO_ERROR;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR || ftype != PRO_FEAT_DATUM)
        return PRO_TK_NO_ERROR;

    ProModelitem gitem;
    if (!ext_get_feature_first_geom(feat, PRO_SURFACE, &gitem)) return PRO_TK_NO_ERROR;
    if (gitem.id == ctx->exclude_surf_id || gitem.id == ctx->exclude_surf_id2) return PRO_TK_NO_ERROR;

    double o[3], e1[3], e2[3], n[3];
    if (!ext_get_plane_frame(ctx->solid, &gitem, o, e1, e2, n)) return PRO_TK_NO_ERROR;
    double dot = fabs(n[0] * ctx->sk_normal[0] + n[1] * ctx->sk_normal[1] + n[2] * ctx->sk_normal[2]);
    if (dot > 0.05) return PRO_TK_NO_ERROR;
    if (ctx->has_normal2) {
        double dot2 = fabs(n[0] * ctx->sk_normal2[0] + n[1] * ctx->sk_normal2[1] + n[2] * ctx->sk_normal2[2]);
        if (dot2 > 0.05) return PRO_TK_NO_ERROR;
    }
    double score = 3.0 * fabs(n[0]) + 2.0 * fabs(n[1]) + 1.0 * fabs(n[2]) - dot;
    if (!ctx->found || score > ctx->best_score) {
        ctx->found = 1;
        ctx->best_score = score;
        ctx->best_item = gitem;
    }
    return PRO_TK_NO_ERROR;
}

static int ext_find_second_perp_plane(ProSolid solid, const ProModelitem *sketch_plane, const ProModelitem *orient_ref, ProModelitem *second_out)
{
    double o1[3], e1_1[3], e2_1[3], skn[3];
    double o2[3], e1_2[3], e2_2[3], on[3];
    if (!ext_get_plane_frame(solid, sketch_plane, o1, e1_1, e2_1, skn)) return 0;
    if (orient_ref->type != PRO_SURFACE || !ext_get_plane_frame(solid, orient_ref, o2, e1_2, e2_2, on)) return 0;

    ext_auto_orient_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.solid = solid;
    memcpy(ctx.sk_normal, skn, sizeof(skn));
    ctx.has_normal2 = 1;
    memcpy(ctx.sk_normal2, on, sizeof(on));
    ctx.exclude_surf_id = sketch_plane->id;
    ctx.exclude_surf_id2 = orient_ref->id;
    ProSolidFeatVisit(solid, ext_auto_orient_datum_visit, NULL, &ctx);
    if (ctx.found) {
        *second_out = ctx.best_item;
        return 1;
    }
    return 0;
}

static int ext_auto_select_orient_plane(
    ProSolid solid,
    const ProModelitem *sketch_plane,
    ProModelitem *orient_out,
    ProModelitem *second_perp_out,
    int *has_second_out
)
{
    double o[3], e1[3], e2[3], skn[3];
    if (!ext_get_plane_frame(solid, sketch_plane, o, e1, e2, skn)) return 0;
    ext_auto_orient_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.solid = solid;
    memcpy(ctx.sk_normal, skn, sizeof(skn));
    ctx.exclude_surf_id = sketch_plane->id;
    ctx.exclude_surf_id2 = -1;
    ProSolidFeatVisit(solid, ext_auto_orient_datum_visit, NULL, &ctx);
    if (!ctx.found) return 0;
    *orient_out = ctx.best_item;
    if (second_perp_out && has_second_out)
        *has_second_out = ext_find_second_perp_plane(solid, sketch_plane, orient_out, second_perp_out);
    return 1;
}

static ProError ext_build_surface_collection(ProSolid solid, const int *surf_ids, int count, ProCollection *coll_out)
{
    *coll_out = NULL;
    if (!surf_ids || count <= 0) return PRO_TK_BAD_INPUTS;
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

static ProError ext_build_curve_collection_items(const ProModelitem *items, int count, ProCollection *coll_out)
{
    *coll_out = NULL;
    if (!items || count <= 0) return PRO_TK_BAD_INPUTS;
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
    if (instr) ProCrvcollinstrFree(instr);
    if (st != PRO_TK_NO_ERROR && coll) {
        ProCollectionFree(&coll);
        coll = NULL;
    }
    *coll_out = coll;
    return st;
}

static ProError ext_build_feature_curve_collection(ProFeature *feat, ProCollection *coll_out)
{
    ext_geom_list_t curves;
    memset(&curves, 0, sizeof(curves));
    ProFeatureGeomitemVisit(feat, PRO_CURVE, ext_collect_active_geom_visit, NULL, &curves);
    if (curves.count == 0) {
        free(curves.items);
        return PRO_TK_E_NOT_FOUND;
    }
    ProError st = ext_build_curve_collection_items(curves.items, curves.count, coll_out);
    free(curves.items);
    return st;
}

/* ========================================================================= */
/*                       Upgraded 2D Sketch Builder                          */
/* ========================================================================= */

static int ext_parse_point2(const jval_t *val, double out[2])
{
    if (!val || val->type != J_ARRAY || val->u.array.count != 2) return 0;
    return jval_as_double(val->u.array.items[0], &out[0]) &&
           jval_as_double(val->u.array.items[1], &out[1]) &&
           isfinite(out[0]) && isfinite(out[1]);
}

static int ext_parse_point3(const jval_t *val, double out[3])
{
    if (!val || val->type != J_ARRAY || val->u.array.count != 3) return 0;
    return jval_as_double(val->u.array.items[0], &out[0]) &&
           jval_as_double(val->u.array.items[1], &out[1]) &&
           jval_as_double(val->u.array.items[2], &out[2]) &&
           isfinite(out[0]) && isfinite(out[1]) && isfinite(out[2]);
}

static void ext_bbox_expand(double bbox[4], int *has_bbox, double x, double y)
{
    if (!*has_bbox) {
        bbox[0] = bbox[2] = x;
        bbox[1] = bbox[3] = y;
        *has_bbox = 1;
    } else {
        if (x < bbox[0]) bbox[0] = x;
        if (y < bbox[1]) bbox[1] = y;
        if (x > bbox[2]) bbox[2] = x;
        if (y > bbox[3]) bbox[3] = y;
    }
}

typedef enum {
    EXT_SEG_LINE = 1,
    EXT_SEG_ARC = 2
} ext_seg_type_t;

typedef struct {
    ext_seg_type_t type;
    double p1[2];
    double p2[2];
    double center[2];
    double radius;
    double start_angle;
    double end_angle;
    double fillet_radius; /* Optional fillet at corner after this line segment */
} ext_arcpoly_seg_t;

static double ext_normalize_ccw_end(double a_start, double a_end)
{
    while (a_end <= a_start + 1e-9)
        a_end += 2.0 * M_PI;
    while (a_end > a_start + 2.0 * M_PI + 1e-9)
        a_end -= 2.0 * M_PI;
    return a_end;
}

/* Parse & validate arc_polyline into resolved line/arc segments (in model units),
 * expanding any 2D corner fillet radii into tangent PRO_2D_ARC segments. */
static int ext_build_arc_polyline(
    const jval_t *sec,
    double inv,
    int require_closed,
    ext_arcpoly_seg_t *out_segs,
    int max_out,
    int *out_count,
    double bbox[4],
    int *has_bbox,
    const char **err_msg
)
{
    int closed = 1;
    jobj_get_bool(sec, "closed", &closed);
    if (require_closed && !closed) {
        *err_msg = "Solid section requires a closed arc_polyline loop.";
        return 0;
    }

    double start_mm[2];
    if (!ext_parse_point2(jobj_get(sec, "start_mm"), start_mm)) {
        *err_msg = "arc_polyline requires a valid start_mm [x, y] coordinate.";
        return 0;
    }
    const jval_t *segs_val = jobj_get(sec, "segments");
    if (!segs_val || segs_val->type != J_ARRAY || segs_val->u.array.count == 0 ||
        segs_val->u.array.count > EXT_MAX_ARC_SEGMENTS / 2) {
        *err_msg = "arc_polyline requires a non-empty segments array.";
        return 0;
    }

    double default_fillet_mm = 0.0;
    if (jobj_get_double(sec, "default_fillet_radius_mm", &default_fillet_mm) ||
        jobj_get_double(sec, "default_fillet_mm", &default_fillet_mm)) {
        if (!isfinite(default_fillet_mm) || default_fillet_mm < 0.0) {
            *err_msg = "default_fillet_radius_mm must be non-negative.";
            return 0;
        }
    }

    ext_arcpoly_seg_t raw[EXT_MAX_ARC_SEGMENTS];
    int n_raw = 0;

    double start_u[2] = {start_mm[0] * inv, start_mm[1] * inv};
    double cur[2] = {start_u[0], start_u[1]};
    double tan_dir[2] = {1.0, 0.0};
    int has_tan = 0;
    ext_bbox_expand(bbox, has_bbox, cur[0], cur[1]);

    for (size_t i = 0; i < segs_val->u.array.count; ++i) {
        const jval_t *sv = segs_val->u.array.items[i];
        if (!sv || sv->type != J_OBJECT) {
            *err_msg = "Each arc_polyline segment must be an object.";
            return 0;
        }
        const char *stype = NULL;
        if (!jobj_get_string(sv, "type", &stype)) {
            *err_msg = "Each arc_polyline segment requires 'type' (line, arc_3pt, arc_center, arc_tangent).";
            return 0;
        }
        double end_mm[2];
        if (!ext_parse_point2(jobj_get(sv, "end_mm"), end_mm)) {
            *err_msg = "Each arc_polyline segment requires valid end_mm [x, y].";
            return 0;
        }
        double end_u[2] = {end_mm[0] * inv, end_mm[1] * inv};
        if (hypot(end_u[0] - cur[0], end_u[1] - cur[1]) < 1e-6) {
            *err_msg = "arc_polyline segment start and end points must be distinct.";
            return 0;
        }

        double fr_mm = default_fillet_mm;
        if (jobj_get_double(sv, "fillet_radius_mm", &fr_mm)) {
            if (!isfinite(fr_mm) || fr_mm < 0.0) {
                *err_msg = "Segment fillet_radius_mm must be non-negative.";
                return 0;
            }
        }

        ext_arcpoly_seg_t seg;
        memset(&seg, 0, sizeof(seg));
        seg.p1[0] = cur[0]; seg.p1[1] = cur[1];
        seg.p2[0] = end_u[0]; seg.p2[1] = end_u[1];

        if (strcmp(stype, "line") == 0) {
            seg.type = EXT_SEG_LINE;
            seg.fillet_radius = fr_mm * inv;
            double dx = end_u[0] - cur[0], dy = end_u[1] - cur[1];
            double L = hypot(dx, dy);
            tan_dir[0] = dx / L; tan_dir[1] = dy / L;
            has_tan = 1;
            ext_bbox_expand(bbox, has_bbox, end_u[0], end_u[1]);
        } else if (strcmp(stype, "arc_3pt") == 0) {
            double mid_mm[2];
            if (!ext_parse_point2(jobj_get(sv, "mid_mm"), mid_mm)) {
                *err_msg = "arc_3pt segment requires valid mid_mm [x, y].";
                return 0;
            }
            double x1 = cur[0], y1 = cur[1];
            double x2 = mid_mm[0] * inv, y2 = mid_mm[1] * inv;
            double x3 = end_u[0], y3 = end_u[1];
            double D = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2));
            if (fabs(D) < 1e-10) {
                *err_msg = "arc_3pt points are collinear and cannot define a circular arc.";
                return 0;
            }
            double r1sq = x1 * x1 + y1 * y1;
            double r2sq = x2 * x2 + y2 * y2;
            double r3sq = x3 * x3 + y3 * y3;
            double cx = (r1sq * (y2 - y3) + r2sq * (y3 - y1) + r3sq * (y1 - y2)) / D;
            double cy = (r1sq * (x3 - x2) + r2sq * (x1 - x3) + r3sq * (x2 - x1)) / D;
            double rad = hypot(x1 - cx, y1 - cy);
            if (!isfinite(rad) || rad < 1e-6) {
                *err_msg = "arc_3pt computed degenerate arc radius.";
                return 0;
            }
            double cross = (x2 - x1) * (y3 - y1) - (y2 - y1) * (x3 - x1);
            double a1 = atan2(y1 - cy, x1 - cx);
            double a3 = atan2(y3 - cy, x3 - cx);
            seg.type = EXT_SEG_ARC;
            seg.center[0] = cx; seg.center[1] = cy;
            seg.radius = rad;
            if (cross > 0.0) {
                seg.start_angle = a1;
                seg.end_angle = ext_normalize_ccw_end(a1, a3);
                tan_dir[0] = -sin(a3); tan_dir[1] = cos(a3);
            } else {
                seg.start_angle = a3;
                seg.end_angle = ext_normalize_ccw_end(a3, a1);
                tan_dir[0] = sin(a3); tan_dir[1] = -cos(a3);
            }
            has_tan = 1;
            ext_bbox_expand(bbox, has_bbox, x2, y2);
            ext_bbox_expand(bbox, has_bbox, x3, y3);
        } else if (strcmp(stype, "arc_center") == 0) {
            double cen_mm[2];
            if (!ext_parse_point2(jobj_get(sv, "center_mm"), cen_mm)) {
                *err_msg = "arc_center segment requires valid center_mm [x, y].";
                return 0;
            }
            int cw = 0;
            jobj_get_bool(sv, "clockwise", &cw);
            double cx = cen_mm[0] * inv, cy = cen_mm[1] * inv;
            double r1 = hypot(cur[0] - cx, cur[1] - cy);
            double r2 = hypot(end_u[0] - cx, end_u[1] - cy);
            if (r1 < 1e-6 || fabs(r1 - r2) > 1e-2 * fmax(1.0, r1)) {
                *err_msg = "arc_center start and end points must lie at equal radius from center_mm.";
                return 0;
            }
            double rad = 0.5 * (r1 + r2);
            double a1 = atan2(cur[1] - cy, cur[0] - cx);
            double a2 = atan2(end_u[1] - cy, end_u[0] - cx);
            seg.type = EXT_SEG_ARC;
            seg.center[0] = cx; seg.center[1] = cy;
            seg.radius = rad;
            if (!cw) {
                seg.start_angle = a1;
                seg.end_angle = ext_normalize_ccw_end(a1, a2);
                tan_dir[0] = -sin(a2); tan_dir[1] = cos(a2);
            } else {
                seg.start_angle = a2;
                seg.end_angle = ext_normalize_ccw_end(a2, a1);
                tan_dir[0] = sin(a2); tan_dir[1] = -cos(a2);
            }
            has_tan = 1;
            ext_bbox_expand(bbox, has_bbox, cx - rad, cy - rad);
            ext_bbox_expand(bbox, has_bbox, cx + rad, cy + rad);
        } else if (strcmp(stype, "arc_tangent") == 0) {
            double tdeg = 0.0;
            if (jobj_get_double(sv, "tangent_deg", &tdeg)) {
                double trad = tdeg * M_PI / 180.0;
                tan_dir[0] = cos(trad); tan_dir[1] = sin(trad);
                has_tan = 1;
            }
            if (!has_tan) {
                *err_msg = "arc_tangent as first segment requires tangent_deg.";
                return 0;
            }
            double dx = end_u[0] - cur[0], dy = end_u[1] - cur[1];
            double nx = -tan_dir[1], ny = tan_dir[0];
            double nd = nx * dx + ny * dy;
            if (fabs(nd) < 1e-9) {
                *err_msg = "arc_tangent end_mm is collinear with incoming tangent direction.";
                return 0;
            }
            double s = (dx * dx + dy * dy) / (2.0 * nd);
            double cx = cur[0] + s * nx;
            double cy = cur[1] + s * ny;
            double rad = fabs(s);
            double a1 = atan2(cur[1] - cy, cur[0] - cx);
            double a2 = atan2(end_u[1] - cy, end_u[0] - cx);
            seg.type = EXT_SEG_ARC;
            seg.center[0] = cx; seg.center[1] = cy;
            seg.radius = rad;
            if (s > 0.0) {
                seg.start_angle = a1;
                seg.end_angle = ext_normalize_ccw_end(a1, a2);
                tan_dir[0] = -sin(a2); tan_dir[1] = cos(a2);
            } else {
                seg.start_angle = a2;
                seg.end_angle = ext_normalize_ccw_end(a2, a1);
                tan_dir[0] = sin(a2); tan_dir[1] = -cos(a2);
            }
            has_tan = 1;
            ext_bbox_expand(bbox, has_bbox, cx - rad, cy - rad);
            ext_bbox_expand(bbox, has_bbox, cx + rad, cy + rad);
        } else {
            *err_msg = "Unsupported arc_polyline segment type. Use line, arc_3pt, arc_center, or arc_tangent.";
            return 0;
        }

        raw[n_raw++] = seg;
        cur[0] = end_u[0]; cur[1] = end_u[1];
    }

    if (closed && hypot(cur[0] - start_u[0], cur[1] - start_u[1]) > 1e-6) {
        if (n_raw >= EXT_MAX_ARC_SEGMENTS) {
            *err_msg = "Too many segments in arc_polyline.";
            return 0;
        }
        ext_arcpoly_seg_t close_seg;
        memset(&close_seg, 0, sizeof(close_seg));
        close_seg.type = EXT_SEG_LINE;
        close_seg.p1[0] = cur[0]; close_seg.p1[1] = cur[1];
        close_seg.p2[0] = start_u[0]; close_seg.p2[1] = start_u[1];
        close_seg.fillet_radius = default_fillet_mm * inv;
        raw[n_raw++] = close_seg;
    }

    if (closed && n_raw < 2) {
        *err_msg = "A closed arc_polyline requires at least 2 segments.";
        return 0;
    }

    /* Compute 2D corner fillets at consecutive line-line junctions */
    double trim_end[EXT_MAX_ARC_SEGMENTS];
    double trim_start[EXT_MAX_ARC_SEGMENTS];
    ext_arcpoly_seg_t corner_arcs[EXT_MAX_ARC_SEGMENTS];
    int has_corner_arc[EXT_MAX_ARC_SEGMENTS];
    memset(trim_end, 0, sizeof(trim_end));
    memset(trim_start, 0, sizeof(trim_start));
    memset(corner_arcs, 0, sizeof(corner_arcs));
    memset(has_corner_arc, 0, sizeof(has_corner_arc));

    int n_corners = closed ? n_raw : (n_raw - 1);
    for (int i = 0; i < n_corners; ++i) {
        int j = (i + 1) % n_raw;
        if (raw[i].type != EXT_SEG_LINE || raw[j].type != EXT_SEG_LINE) continue;
        double r = raw[i].fillet_radius;
        if (r <= 1e-7) continue;

        double dx1 = raw[i].p2[0] - raw[i].p1[0], dy1 = raw[i].p2[1] - raw[i].p1[1];
        double dx2 = raw[j].p2[0] - raw[j].p1[0], dy2 = raw[j].p2[1] - raw[j].p1[1];
        double l1 = hypot(dx1, dy1), l2 = hypot(dx2, dy2);
        if (l1 < 1e-6 || l2 < 1e-6) continue;
        double u1x = dx1 / l1, u1y = dy1 / l1;
        double u2x = dx2 / l2, u2y = dy2 / l2;
        double cross = u1x * u2y - u1y * u2x;
        double dot = u1x * u2x + u1y * u2y;
        if (fabs(cross) < 1e-6) continue;
        if (dot > 1.0) dot = 1.0;
        if (dot < -1.0) dot = -1.0;
        double phi = acos(dot);
        double trim = r * tan(0.5 * phi);
        if (!isfinite(trim) || trim <= 1e-7) continue;
        if (trim >= 0.495 * l1 || trim >= 0.495 * l2) {
            *err_msg = "2D corner fillet_radius_mm is too large for adjacent line segment lengths.";
            return 0;
        }
        trim_end[i] = trim;
        trim_start[j] = trim;

        double bx = raw[i].p2[0], by = raw[i].p2[1];
        double t1x = bx - trim * u1x, t1y = by - trim * u1y;
        double t2x = bx + trim * u2x, t2y = by + trim * u2y;
        double n1x = (cross > 0.0) ? -u1y : u1y;
        double n1y = (cross > 0.0) ? u1x : -u1x;
        double cx = t1x + r * n1x, cy = t1y + r * n1y;
        double a1 = atan2(t1y - cy, t1x - cx);
        double a2 = atan2(t2y - cy, t2x - cx);

        corner_arcs[i].type = EXT_SEG_ARC;
        corner_arcs[i].center[0] = cx; corner_arcs[i].center[1] = cy;
        corner_arcs[i].radius = r;
        if (cross > 0.0) {
            corner_arcs[i].start_angle = a1;
            corner_arcs[i].end_angle = ext_normalize_ccw_end(a1, a2);
        } else {
            corner_arcs[i].start_angle = a2;
            corner_arcs[i].end_angle = ext_normalize_ccw_end(a2, a1);
        }
        has_corner_arc[i] = 1;
    }

    int count = 0;
    for (int i = 0; i < n_raw; ++i) {
        ext_arcpoly_seg_t s = raw[i];
        if (s.type == EXT_SEG_LINE) {
            double dx = s.p2[0] - s.p1[0], dy = s.p2[1] - s.p1[1];
            double L = hypot(dx, dy);
            if (trim_start[i] + trim_end[i] >= L - 1e-6) {
                *err_msg = "Combined 2D corner fillets exceed line segment length.";
                return 0;
            }
            if (trim_start[i] > 0.0 || trim_end[i] > 0.0) {
                double ux = dx / L, uy = dy / L;
                s.p1[0] += trim_start[i] * ux; s.p1[1] += trim_start[i] * uy;
                s.p2[0] -= trim_end[i] * ux;   s.p2[1] -= trim_end[i] * uy;
            }
        }
        if (count >= max_out) {
            *err_msg = "Expanded arc_polyline exceeds maximum entity limit.";
            return 0;
        }
        out_segs[count++] = s;
        if (has_corner_arc[i]) {
            if (count >= max_out) {
                *err_msg = "Expanded arc_polyline exceeds maximum entity limit.";
                return 0;
            }
            out_segs[count++] = corner_arcs[i];
        }
    }

    *out_count = count;
    return 1;
}

/* Parse slot parameters into centers Pa, Pb (in model units), radius r, and axis angle theta */
static int ext_parse_slot(
    const jval_t *sec,
    double inv,
    double pa[2],
    double pb[2],
    double *rad_out,
    double *theta_out,
    const char **err_msg
)
{
    double width_mm = 0.0, radius_mm = 0.0;
    int has_w = jobj_get_double(sec, "width_mm", &width_mm);
    int has_r = jobj_get_double(sec, "radius_mm", &radius_mm);
    if (has_w == has_r) {
        *err_msg = "Slot requires exactly one of width_mm or radius_mm.";
        return 0;
    }
    double r_mm = has_w ? (0.5 * width_mm) : radius_mm;
    if (!isfinite(r_mm) || r_mm <= 1e-6) {
        *err_msg = "Slot width_mm/radius_mm must be positive.";
        return 0;
    }

    const jval_t *ca = jobj_get(sec, "center_a_mm");
    const jval_t *cb = jobj_get(sec, "center_b_mm");
    double length_mm = 0.0;
    int has_len = jobj_get_double(sec, "length_mm", &length_mm);

    if ((ca || cb) && has_len) {
        *err_msg = "Specify either center_a_mm/center_b_mm or center_mm/length_mm for a slot, not both.";
        return 0;
    }
    if (ca || cb) {
        double a_mm[2], b_mm[2];
        if (!ext_parse_point2(ca, a_mm) || !ext_parse_point2(cb, b_mm)) {
            *err_msg = "Slot endpoint mode requires valid center_a_mm and center_b_mm [x, y].";
            return 0;
        }
        double dist = hypot(b_mm[0] - a_mm[0], b_mm[1] - a_mm[1]);
        if (dist < 1e-5) {
            *err_msg = "Slot center_a_mm and center_b_mm must be distinct.";
            return 0;
        }
        pa[0] = a_mm[0] * inv; pa[1] = a_mm[1] * inv;
        pb[0] = b_mm[0] * inv; pb[1] = b_mm[1] * inv;
        *rad_out = r_mm * inv;
        *theta_out = atan2(pb[1] - pa[1], pb[0] - pa[0]);
        return 1;
    }

    if (!has_len || !isfinite(length_mm) || length_mm <= 1e-6) {
        *err_msg = "Slot requires center_a_mm/center_b_mm or positive length_mm.";
        return 0;
    }
    double center_mm[2] = {0.0, 0.0};
    const jval_t *cval = jobj_get(sec, "center_mm");
    if (cval && !ext_parse_point2(cval, center_mm)) {
        *err_msg = "Invalid slot center_mm [x, y].";
        return 0;
    }
    const char *lmode = "overall";
    jobj_get_string(sec, "length_mode", &lmode);
    double c2c_mm = 0.0;
    if (strcmp(lmode, "overall") == 0) {
        c2c_mm = length_mm - 2.0 * r_mm;
        if (c2c_mm <= 1e-5) {
            *err_msg = "Slot overall length_mm must be strictly greater than width_mm (2 * radius_mm).";
            return 0;
        }
    } else if (strcmp(lmode, "center_to_center") == 0) {
        c2c_mm = length_mm;
    } else {
        *err_msg = "Slot length_mode must be 'overall' or 'center_to_center'.";
        return 0;
    }
    double angle_deg = 0.0;
    jobj_get_double(sec, "angle_deg", &angle_deg);
    double theta = angle_deg * M_PI / 180.0;
    double half_c = 0.5 * c2c_mm * inv;
    double cx = center_mm[0] * inv, cy = center_mm[1] * inv;
    pa[0] = cx - half_c * cos(theta); pa[1] = cy - half_c * sin(theta);
    pb[0] = cx + half_c * cos(theta); pb[1] = cy + half_c * sin(theta);
    *rad_out = r_mm * inv;
    *theta_out = theta;
    return 1;
}

static int ext_validate_single_loop(
    const jval_t *sec,
    double len_to_mm,
    int require_closed,
    double bbox[4],
    int *has_bbox,
    const char **err_msg
)
{
    if (!sec || sec->type != J_OBJECT) {
        *err_msg = "Section loop must be a JSON object.";
        return 0;
    }
    const char *kind = NULL;
    if (!jobj_get_string(sec, "kind", &kind)) {
        *err_msg = "Section loop is missing 'kind'.";
        return 0;
    }
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    if (strcmp(kind, "rectangle") == 0) {
        const jval_t *ca = jobj_get(sec, "corner_a_mm");
        const jval_t *cb = jobj_get(sec, "corner_b_mm");
        double x1, y1, x2, y2;
        if (ca || cb) {
            double a[2], b[2];
            if (!ext_parse_point2(ca, a) || !ext_parse_point2(cb, b)) {
                *err_msg = "Rectangle corner mode requires valid corner_a_mm and corner_b_mm.";
                return 0;
            }
            x1 = a[0] * inv; y1 = a[1] * inv; x2 = b[0] * inv; y2 = b[1] * inv;
        } else {
            double w = 0.0, h = 0.0;
            if (!jobj_get_double(sec, "width_mm", &w) || !jobj_get_double(sec, "height_mm", &h) ||
                w <= 1e-6 || h <= 1e-6) {
                *err_msg = "Rectangle requires corner_a_mm/corner_b_mm or positive width_mm/height_mm.";
                return 0;
            }
            double c[2] = {0.0, 0.0};
            const jval_t *cv = jobj_get(sec, "center_mm");
            if (cv && !ext_parse_point2(cv, c)) {
                *err_msg = "Invalid rectangle center_mm.";
                return 0;
            }
            x1 = (c[0] - 0.5 * w) * inv; y1 = (c[1] - 0.5 * h) * inv;
            x2 = (c[0] + 0.5 * w) * inv; y2 = (c[1] + 0.5 * h) * inv;
        }
        if (fabs(x2 - x1) < 1e-6 || fabs(y2 - y1) < 1e-6) {
            *err_msg = "Rectangle must have nonzero width and height.";
            return 0;
        }
        ext_bbox_expand(bbox, has_bbox, x1, y1);
        ext_bbox_expand(bbox, has_bbox, x2, y2);
        return 1;
    }

    if (strcmp(kind, "circle") == 0) {
        double c[2] = {0.0, 0.0};
        const jval_t *cv = jobj_get(sec, "center_mm");
        if (cv && !ext_parse_point2(cv, c)) {
            *err_msg = "Invalid circle center_mm.";
            return 0;
        }
        double r = 0.0, d = 0.0;
        int hr = jobj_get_double(sec, "radius_mm", &r);
        int hd = jobj_get_double(sec, "diameter_mm", &d);
        if (hr == hd) {
            *err_msg = "Circle requires exactly one of radius_mm or diameter_mm.";
            return 0;
        }
        double rad = (hr ? r : 0.5 * d) * inv;
        if (!isfinite(rad) || rad <= 1e-6) {
            *err_msg = "Circle radius/diameter must be positive.";
            return 0;
        }
        ext_bbox_expand(bbox, has_bbox, c[0] * inv - rad, c[1] * inv - rad);
        ext_bbox_expand(bbox, has_bbox, c[0] * inv + rad, c[1] * inv + rad);
        return 1;
    }

    if (strcmp(kind, "polygon") == 0 || strcmp(kind, "polyline") == 0) {
        int is_poly = (strcmp(kind, "polygon") == 0);
        int closed = 1;
        if (!is_poly) jobj_get_bool(sec, "closed", &closed);
        if (require_closed && !closed) {
            *err_msg = "Solid section requires a closed polyline loop.";
            return 0;
        }
        const jval_t *pts = jobj_get(sec, "points_mm");
        int min_pts = closed ? 3 : 2;
        if (!pts || pts->type != J_ARRAY || (int)pts->u.array.count < min_pts || pts->u.array.count > EXT_MAX_POLY_POINTS) {
            *err_msg = closed ? "Closed polygon/polyline requires at least 3 points." : "Open polyline requires at least 2 points.";
            return 0;
        }
        double coords[EXT_MAX_POLY_POINTS][2];
        int n = (int)pts->u.array.count;
        for (int i = 0; i < n; ++i) {
            if (!ext_parse_point2(pts->u.array.items[i], coords[i])) {
                *err_msg = "Invalid 2D coordinate in points_mm.";
                return 0;
            }
            coords[i][0] *= inv; coords[i][1] *= inv;
            ext_bbox_expand(bbox, has_bbox, coords[i][0], coords[i][1]);
        }
        if (closed && hypot(coords[n - 1][0] - coords[0][0], coords[n - 1][1] - coords[0][1]) < 1e-6)
            --n;
        if (n < min_pts) {
            *err_msg = "Too few distinct vertices in polygon/polyline.";
            return 0;
        }
        int segs = closed ? n : (n - 1);
        for (int i = 0; i < segs; ++i) {
            int j = (i + 1) % n;
            if (hypot(coords[j][0] - coords[i][0], coords[j][1] - coords[i][1]) < 1e-6) {
                *err_msg = "Consecutive polygon/polyline vertices must be distinct.";
                return 0;
            }
        }
        return 1;
    }

    if (strcmp(kind, "slot") == 0) {
        double pa[2], pb[2], rad = 0.0, theta = 0.0;
        if (!ext_parse_slot(sec, inv, pa, pb, &rad, &theta, err_msg))
            return 0;
        ext_bbox_expand(bbox, has_bbox, pa[0] - rad, pa[1] - rad);
        ext_bbox_expand(bbox, has_bbox, pa[0] + rad, pa[1] + rad);
        ext_bbox_expand(bbox, has_bbox, pb[0] - rad, pb[1] - rad);
        ext_bbox_expand(bbox, has_bbox, pb[0] + rad, pb[1] + rad);
        return 1;
    }

    if (strcmp(kind, "ellipse") == 0) {
        double c[2] = {0.0, 0.0};
        const jval_t *cv = jobj_get(sec, "center_mm");
        if (cv && !ext_parse_point2(cv, c)) {
            *err_msg = "Invalid ellipse center_mm.";
            return 0;
        }
        double rx = 0.0, ry = 0.0;
        int has_rx = jobj_get_double(sec, "x_radius_mm", &rx) || jobj_get_double(sec, "major_radius_mm", &rx);
        int has_ry = jobj_get_double(sec, "y_radius_mm", &ry) || jobj_get_double(sec, "minor_radius_mm", &ry);
        if (!has_rx || !has_ry || !isfinite(rx) || !isfinite(ry) || rx <= 1e-6 || ry <= 1e-6) {
            *err_msg = "Ellipse requires positive x_radius_mm (or major_radius_mm) and y_radius_mm (or minor_radius_mm).";
            return 0;
        }
        double rmax = fmax(rx, ry) * inv;
        ext_bbox_expand(bbox, has_bbox, c[0] * inv - rmax, c[1] * inv - rmax);
        ext_bbox_expand(bbox, has_bbox, c[0] * inv + rmax, c[1] * inv + rmax);
        return 1;
    }

    if (strcmp(kind, "spline") == 0) {
        int closed = 1;
        jobj_get_bool(sec, "closed", &closed);
        if (require_closed && !closed) {
            *err_msg = "Solid section requires a closed spline loop.";
            return 0;
        }
        const jval_t *pts = jobj_get(sec, "points_mm");
        int min_pts = closed ? 3 : 2;
        if (!pts || pts->type != J_ARRAY || (int)pts->u.array.count < min_pts || pts->u.array.count > EXT_MAX_POLY_POINTS) {
            *err_msg = closed ? "Closed spline requires at least 3 points_mm." : "Open spline requires at least 2 points_mm.";
            return 0;
        }
        double prev[2] = {0.0, 0.0};
        int n = (int)pts->u.array.count;
        double first_pt[2] = {0.0, 0.0};
        for (int i = 0; i < n; ++i) {
            double p[2];
            if (!ext_parse_point2(pts->u.array.items[i], p)) {
                *err_msg = "Invalid 2D coordinate in spline points_mm.";
                return 0;
            }
            p[0] *= inv; p[1] *= inv;
            if (i == 0) { first_pt[0] = p[0]; first_pt[1] = p[1]; }
            else if (i < n - 1 || !closed) {
                if (hypot(p[0] - prev[0], p[1] - prev[1]) < 1e-6) {
                    *err_msg = "Consecutive spline points must be distinct.";
                    return 0;
                }
            }
            prev[0] = p[0]; prev[1] = p[1];
            ext_bbox_expand(bbox, has_bbox, p[0], p[1]);
        }
        if (closed && hypot(prev[0] - first_pt[0], prev[1] - first_pt[1]) < 1e-6 && n - 1 < 3) {
            *err_msg = "Closed spline requires at least 3 distinct points.";
            return 0;
        }
        return 1;
    }

    if (strcmp(kind, "arc_polyline") == 0) {
        ext_arcpoly_seg_t segs[EXT_MAX_ARC_SEGMENTS];
        int n_segs = 0;
        return ext_build_arc_polyline(sec, inv, require_closed, segs, EXT_MAX_ARC_SEGMENTS, &n_segs, bbox, has_bbox, err_msg);
    }

    *err_msg = "Unsupported section.kind. Use rectangle, circle, polygon, polyline, slot, ellipse, spline, arc_polyline, or multi_loop.";
    return 0;
}

int ext_is_extended_section(const jval_t *sec)
{
    if (!sec || sec->type != J_OBJECT) return 0;
    if (jobj_get(sec, "outer_loop") != NULL) return 1;
    const char *kind = NULL;
    if (!jobj_get_string(sec, "kind", &kind)) return 0;
    return strcmp(kind, "slot") == 0 ||
           strcmp(kind, "ellipse") == 0 ||
           strcmp(kind, "spline") == 0 ||
           strcmp(kind, "arc_polyline") == 0 ||
           strcmp(kind, "multi_loop") == 0;
}

static int ext_validate_section_internal(const jval_t *sec, double len_to_mm, int require_closed, double bbox[4], int *has_bbox, const char **err_msg)
{
    *has_bbox = 0;
    if (!sec || sec->type != J_OBJECT) {
        *err_msg = "Missing section object.";
        return 0;
    }
    const char *kind = NULL;
    jobj_get_string(sec, "kind", &kind);
    if ((kind && strcmp(kind, "multi_loop") == 0) || jobj_get(sec, "outer_loop") != NULL) {
        const jval_t *outer = jobj_get(sec, "outer_loop");
        const jval_t *inners = jobj_get(sec, "inner_loops");
        if (!outer || outer->type != J_OBJECT) {
            *err_msg = "multi_loop section requires an outer_loop object.";
            return 0;
        }
        if (jobj_get(outer, "outer_loop") != NULL) {
            *err_msg = "Nested multi_loop inside outer_loop is not allowed.";
            return 0;
        }
        if (!ext_validate_single_loop(outer, len_to_mm, 1, bbox, has_bbox, err_msg))
            return 0;
        if (!inners || inners->type != J_ARRAY || inners->u.array.count == 0 || inners->u.array.count > EXT_MAX_INNER_LOOPS) {
            *err_msg = "multi_loop section requires a non-empty inner_loops array.";
            return 0;
        }
        for (size_t i = 0; i < inners->u.array.count; ++i) {
            const jval_t *il = inners->u.array.items[i];
            if (!il || il->type != J_OBJECT || jobj_get(il, "outer_loop") != NULL) {
                *err_msg = "Each inner_loops item must be a single closed loop section.";
                return 0;
            }
            if (!ext_validate_single_loop(il, len_to_mm, 1, bbox, has_bbox, err_msg))
                return 0;
        }
        return 1;
    }
    return ext_validate_single_loop(sec, len_to_mm, require_closed, bbox, has_bbox, err_msg);
}

int ext_validate_section_json(const jval_t *sec, double len_to_mm, int require_closed, const char **err_msg)
{
    double bbox[4] = {0};
    int has_bbox = 0;
    return ext_validate_section_internal(sec, len_to_mm, require_closed, bbox, &has_bbox, err_msg);
}

void ext_pick_noncoincident_csys_pt(const jval_t *sec_json, double len_to_mm, double out_pt[2])
{
    double bbox[4] = {0.0, 0.0, 0.0, 0.0};
    int has_bbox = 0;
    const char *dummy_err = NULL;
    ext_validate_section_internal(sec_json, len_to_mm, 0, bbox, &has_bbox, &dummy_err);
    out_pt[0] = (has_bbox ? bbox[0] : 0.0) - 17.3;
    out_pt[1] = (has_bbox ? bbox[1] : 0.0) - 23.7;
}

static ProError ext_add_single_loop_entities(ProSection sec, const jval_t *loop, double len_to_mm, int require_closed)
{
    const char *kind = NULL;
    if (!loop || !jobj_get_string(loop, "kind", &kind))
        return PRO_TK_BAD_INPUTS;
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    if (strcmp(kind, "rectangle") == 0) {
        double x1, y1, x2, y2;
        const jval_t *ca = jobj_get(loop, "corner_a_mm");
        const jval_t *cb = jobj_get(loop, "corner_b_mm");
        if (ca && cb) {
            double a[2], b[2];
            ext_parse_point2(ca, a); ext_parse_point2(cb, b);
            x1 = a[0] * inv; y1 = a[1] * inv; x2 = b[0] * inv; y2 = b[1] * inv;
        } else {
            double w = 0.0, h = 0.0, c[2] = {0.0, 0.0};
            jobj_get_double(loop, "width_mm", &w);
            jobj_get_double(loop, "height_mm", &h);
            const jval_t *cv = jobj_get(loop, "center_mm");
            if (cv) ext_parse_point2(cv, c);
            x1 = (c[0] - 0.5 * w) * inv; y1 = (c[1] - 0.5 * h) * inv;
            x2 = (c[0] + 0.5 * w) * inv; y2 = (c[1] + 0.5 * h) * inv;
        }
        double minx = x1 < x2 ? x1 : x2, maxx = x1 < x2 ? x2 : x1;
        double miny = y1 < y2 ? y1 : y2, maxy = y1 < y2 ? y2 : y1;
        double pts[4][2] = {{minx, miny}, {maxx, miny}, {maxx, maxy}, {minx, maxy}};
        for (int i = 0; i < 4; ++i) {
            int j = (i + 1) % 4;
            Pro2dLinedef line;
            memset(&line, 0, sizeof(line));
            line.type = PRO_2D_LINE;
            line.end1[0] = pts[i][0]; line.end1[1] = pts[i][1];
            line.end2[0] = pts[j][0]; line.end2[1] = pts[j][1];
            int eid = -1;
            ProError st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&line, &eid);
            if (st != PRO_TK_NO_ERROR) return st;
        }
        return PRO_TK_NO_ERROR;
    }

    if (strcmp(kind, "circle") == 0) {
        double c[2] = {0.0, 0.0}, r = 0.0, d = 0.0;
        const jval_t *cv = jobj_get(loop, "center_mm");
        if (cv) ext_parse_point2(cv, c);
        if (!jobj_get_double(loop, "radius_mm", &r)) {
            jobj_get_double(loop, "diameter_mm", &d);
            r = 0.5 * d;
        }
        Pro2dCircledef circ;
        memset(&circ, 0, sizeof(circ));
        circ.type = PRO_2D_CIRCLE;
        circ.center[0] = c[0] * inv;
        circ.center[1] = c[1] * inv;
        circ.radius = r * inv;
        int eid = -1;
        return ProSectionEntityAdd(sec, (Pro2dEntdef *)&circ, &eid);
    }

    if (strcmp(kind, "polygon") == 0 || strcmp(kind, "polyline") == 0) {
        int is_poly = (strcmp(kind, "polygon") == 0);
        int closed = 1;
        if (!is_poly) jobj_get_bool(loop, "closed", &closed);
        const jval_t *pts = jobj_get(loop, "points_mm");
        int n = (int)pts->u.array.count;
        double coords[EXT_MAX_POLY_POINTS][2];
        for (int i = 0; i < n; ++i) {
            ext_parse_point2(pts->u.array.items[i], coords[i]);
            coords[i][0] *= inv; coords[i][1] *= inv;
        }
        if (closed && hypot(coords[n - 1][0] - coords[0][0], coords[n - 1][1] - coords[0][1]) < 1e-6)
            --n;
        if (closed) {
            double area2 = 0.0;
            for (int i = 0; i < n; ++i) {
                int j = (i + 1) % n;
                area2 += coords[i][0] * coords[j][1] - coords[j][0] * coords[i][1];
            }
            if (area2 < 0.0) {
                for (int i = 0; i < n / 2; ++i) {
                    double tx = coords[i][0], ty = coords[i][1];
                    coords[i][0] = coords[n - 1 - i][0]; coords[i][1] = coords[n - 1 - i][1];
                    coords[n - 1 - i][0] = tx; coords[n - 1 - i][1] = ty;
                }
            }
        }
        int segs = closed ? n : (n - 1);
        for (int i = 0; i < segs; ++i) {
            int j = (i + 1) % n;
            Pro2dLinedef line;
            memset(&line, 0, sizeof(line));
            line.type = PRO_2D_LINE;
            line.end1[0] = coords[i][0]; line.end1[1] = coords[i][1];
            line.end2[0] = coords[j][0]; line.end2[1] = coords[j][1];
            int eid = -1;
            ProError st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&line, &eid);
            if (st != PRO_TK_NO_ERROR) return st;
        }
        return PRO_TK_NO_ERROR;
    }

    if (strcmp(kind, "slot") == 0) {
        double pa[2], pb[2], r = 0.0, theta = 0.0;
        const char *err = NULL;
        if (!ext_parse_slot(loop, inv, pa, pb, &r, &theta, &err))
            return PRO_TK_BAD_INPUTS;
        double nx = -sin(theta), ny = cos(theta);
        Pro2dLinedef l1, l2;
        Pro2dArcdef a1, a2;
        memset(&l1, 0, sizeof(l1)); memset(&l2, 0, sizeof(l2));
        memset(&a1, 0, sizeof(a1)); memset(&a2, 0, sizeof(a2));

        l1.type = PRO_2D_LINE;
        l1.end1[0] = pa[0] - r * nx; l1.end1[1] = pa[1] - r * ny;
        l1.end2[0] = pb[0] - r * nx; l1.end2[1] = pb[1] - r * ny;

        a1.type = PRO_2D_ARC;
        a1.center[0] = pb[0]; a1.center[1] = pb[1];
        a1.radius = r;
        a1.start_angle = theta - 0.5 * M_PI;
        a1.end_angle = theta + 0.5 * M_PI;

        l2.type = PRO_2D_LINE;
        l2.end1[0] = pb[0] + r * nx; l2.end1[1] = pb[1] + r * ny;
        l2.end2[0] = pa[0] + r * nx; l2.end2[1] = pa[1] + r * ny;

        a2.type = PRO_2D_ARC;
        a2.center[0] = pa[0]; a2.center[1] = pa[1];
        a2.radius = r;
        a2.start_angle = theta + 0.5 * M_PI;
        a2.end_angle = theta + 1.5 * M_PI;

        int eid = -1;
        ProError st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&l1, &eid);
        if (st == PRO_TK_NO_ERROR) st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&a1, &eid);
        if (st == PRO_TK_NO_ERROR) st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&l2, &eid);
        if (st == PRO_TK_NO_ERROR) st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&a2, &eid);
        return st;
    }

    if (strcmp(kind, "ellipse") == 0) {
        double c[2] = {0.0, 0.0}, rx = 0.0, ry = 0.0, ang_deg = 0.0;
        const jval_t *cv = jobj_get(loop, "center_mm");
        if (cv) ext_parse_point2(cv, c);
        if (!jobj_get_double(loop, "x_radius_mm", &rx)) jobj_get_double(loop, "major_radius_mm", &rx);
        if (!jobj_get_double(loop, "y_radius_mm", &ry)) jobj_get_double(loop, "minor_radius_mm", &ry);
        jobj_get_double(loop, "angle_deg", &ang_deg);

        double cx = c[0] * inv, cy = c[1] * inv;
        double rx_u = rx * inv, ry_u = ry * inv;
        double norm_ang = fmod(ang_deg, 180.0);
        if (fabs(norm_ang) < 1e-6 || fabs(fabs(norm_ang) - 180.0) < 1e-6) {
            Pro2dEllipsedef ell;
            memset(&ell, 0, sizeof(ell));
            ell.type = PRO_2D_ELLIPSE;
            ell.origin[0] = cx;
            ell.origin[1] = cy;
            ell.x_radius = rx_u;
            ell.y_radius = ry_u;
            int eid = -1;
            return ProSectionEntityAdd(sec, (Pro2dEntdef *)&ell, &eid);
        }
        /* Rotated ellipse: exact smooth periodic PRO_2D_SPLINE through 36 sampled points */
        const int NSAMP = 36;
        Pro2dPnt pts[37];
        double rad = ang_deg * M_PI / 180.0;
        double ca = cos(rad), sa = sin(rad);
        for (int i = 0; i <= NSAMP; ++i) {
            double t = (2.0 * M_PI * (double)i) / (double)NSAMP;
            double lx = rx_u * cos(t), ly = ry_u * sin(t);
            pts[i][0] = cx + lx * ca - ly * sa;
            pts[i][1] = cy + lx * sa + ly * ca;
        }
        Pro2dSplinedef sp;
        memset(&sp, 0, sizeof(sp));
        sp.type = PRO_2D_SPLINE;
        sp.tangency_type = PRO_2D_SPLINE_TAN_PERIODIC;
        sp.n_points = (unsigned int)(NSAMP + 1);
        sp.point_arr = pts;
        int eid = -1;
        return ProSectionEntityAdd(sec, (Pro2dEntdef *)&sp, &eid);
    }

    if (strcmp(kind, "spline") == 0) {
        int closed = 1;
        jobj_get_bool(loop, "closed", &closed);
        const jval_t *pts_val = jobj_get(loop, "points_mm");
        int n = (int)pts_val->u.array.count;
        Pro2dPnt coords[EXT_MAX_POLY_POINTS + 1];
        for (int i = 0; i < n; ++i) {
            double p[2];
            ext_parse_point2(pts_val->u.array.items[i], p);
            coords[i][0] = p[0] * inv;
            coords[i][1] = p[1] * inv;
        }
        Pro2dSplinedef sp;
        memset(&sp, 0, sizeof(sp));
        sp.type = PRO_2D_SPLINE;
        if (closed) {
            if (hypot(coords[n - 1][0] - coords[0][0], coords[n - 1][1] - coords[0][1]) >= 1e-6) {
                coords[n][0] = coords[0][0];
                coords[n][1] = coords[0][1];
                ++n;
            }
            sp.tangency_type = PRO_2D_SPLINE_TAN_PERIODIC;
        } else {
            double st_deg = 0.0, en_deg = 0.0;
            int has_st = jobj_get_double(loop, "start_tangent_deg", &st_deg);
            int has_en = jobj_get_double(loop, "end_tangent_deg", &en_deg);
            if (has_st && has_en) sp.tangency_type = PRO_2D_SPLINE_TAN_BOTH;
            else if (has_st) sp.tangency_type = PRO_2D_SPLINE_TAN_START;
            else if (has_en) sp.tangency_type = PRO_2D_SPLINE_TAN_END;
            else sp.tangency_type = PRO_2D_SPLINE_TAN_NONE;
            sp.start_tang_angle = st_deg * M_PI / 180.0;
            sp.end_tang_angle = en_deg * M_PI / 180.0;
        }
        sp.n_points = (unsigned int)n;
        sp.point_arr = coords;
        int eid = -1;
        return ProSectionEntityAdd(sec, (Pro2dEntdef *)&sp, &eid);
    }

    if (strcmp(kind, "arc_polyline") == 0) {
        ext_arcpoly_seg_t segs[EXT_MAX_ARC_SEGMENTS];
        int n_segs = 0;
        double bbox[4] = {0};
        int has_bbox = 0;
        const char *err = NULL;
        if (!ext_build_arc_polyline(loop, inv, require_closed, segs, EXT_MAX_ARC_SEGMENTS, &n_segs, bbox, &has_bbox, &err))
            return PRO_TK_BAD_INPUTS;
        for (int i = 0; i < n_segs; ++i) {
            int eid = -1;
            ProError st;
            if (segs[i].type == EXT_SEG_LINE) {
                Pro2dLinedef line;
                memset(&line, 0, sizeof(line));
                line.type = PRO_2D_LINE;
                line.end1[0] = segs[i].p1[0]; line.end1[1] = segs[i].p1[1];
                line.end2[0] = segs[i].p2[0]; line.end2[1] = segs[i].p2[1];
                st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&line, &eid);
            } else {
                Pro2dArcdef arc;
                memset(&arc, 0, sizeof(arc));
                arc.type = PRO_2D_ARC;
                arc.center[0] = segs[i].center[0];
                arc.center[1] = segs[i].center[1];
                arc.radius = segs[i].radius;
                arc.start_angle = segs[i].start_angle;
                arc.end_angle = segs[i].end_angle;
                st = ProSectionEntityAdd(sec, (Pro2dEntdef *)&arc, &eid);
            }
            if (st != PRO_TK_NO_ERROR) return st;
        }
        return PRO_TK_NO_ERROR;
    }

    return PRO_TK_BAD_INPUTS;
}

ProError ext_add_section_json(ProSection sec, const jval_t *sec_json, double len_to_mm, int require_closed)
{
    if (!sec || !sec_json || sec_json->type != J_OBJECT)
        return PRO_TK_BAD_INPUTS;
    const char *kind = NULL;
    jobj_get_string(sec_json, "kind", &kind);
    if ((kind && strcmp(kind, "multi_loop") == 0) || jobj_get(sec_json, "outer_loop") != NULL) {
        const jval_t *outer = jobj_get(sec_json, "outer_loop");
        const jval_t *inners = jobj_get(sec_json, "inner_loops");
        ProError st = ext_add_single_loop_entities(sec, outer, len_to_mm, 1);
        if (st != PRO_TK_NO_ERROR) return st;
        if (inners && inners->type == J_ARRAY) {
            for (size_t i = 0; i < inners->u.array.count; ++i) {
                st = ext_add_single_loop_entities(sec, inners->u.array.items[i], len_to_mm, 1);
                if (st != PRO_TK_NO_ERROR) return st;
            }
        }
        return PRO_TK_NO_ERROR;
    }
    return ext_add_single_loop_entities(sec, sec_json, len_to_mm, require_closed);
}

static void ext_format_sec_errors(ProWSecerror *sec_err, const char *step, ProError st, char *buf, size_t cap)
{
    int count = 0;
    if (sec_err && *sec_err) ProSecerrorCount(sec_err, &count);
    if (count > 0) {
        ProMsg wmsg = {0};
        char msg_utf8[512] = {0};
        if (ProSecerrorMsgGet(*sec_err, 0, wmsg) == PRO_TK_NO_ERROR)
            ext_wide_to_utf8(wmsg, msg_utf8, sizeof(msg_utf8));
        snprintf(buf, cap, "Section %s failed (code=%d, sec_errors=%d): %s", step, (int)st, count, msg_utf8);
    } else {
        snprintf(buf, cap, "Section %s failed (code=%d).", step, (int)st);
    }
}

static ProError ext_solve_and_validate_section(
    ProSection sec,
    int is_standalone_probe,
    int require_closed,
    const double csys_pt[2],
    ProSectionShape *shape_out,
    char *diag_buf,
    size_t diag_cap
)
{
    if (diag_buf && diag_cap > 0) diag_buf[0] = '\0';
    ProWSecerror sec_err = NULL;
    ProError st = ProSecerrorAlloc(&sec_err);
    if (st != PRO_TK_NO_ERROR) return st;

    ProBoolean im_mode = PRO_B_FALSE;
    if (ProSectionIntentManagerModeGet(sec, &im_mode) == PRO_TK_NO_ERROR && im_mode == PRO_B_TRUE)
        ProSectionIntentManagerModeSet(sec, PRO_B_FALSE);

    double cx = csys_pt ? csys_pt[0] : 0.0;
    double cy = csys_pt ? csys_pt[1] : 0.0;

    st = ProSectionSolve(sec, &sec_err);
    if (st == PRO_TK_NO_ERROR) {
        ProSecerrorFree(&sec_err);
        ProSecerrorAlloc(&sec_err);
        st = ProSectionAutodim(sec, &sec_err);
    }
    if (st != PRO_TK_NO_ERROR) {
        Pro2dCoordSysdef csys;
        memset(&csys, 0, sizeof(csys));
        csys.type = PRO_2D_COORD_SYS;
        csys.pnt[0] = cx; csys.pnt[1] = cy;
        int cid = -1;
        ProSectionEntityAdd(sec, (Pro2dEntdef *)&csys, &cid);
        ProSecerrorFree(&sec_err);
        ProSecerrorAlloc(&sec_err);
        st = ProSectionSolveRigid(sec, &sec_err);
        if (st != PRO_TK_NO_ERROR && !is_standalone_probe) {
            if (cid >= 0) ProSectionEntityDelete(sec, cid);
            if (ProSectionIntentManagerModeSet(sec, PRO_B_TRUE) == PRO_TK_NO_ERROR &&
                ProSectionIntentManagerModeSet(sec, PRO_B_FALSE) == PRO_TK_NO_ERROR) {
                st = PRO_TK_NO_ERROR;
            }
        }
        if (st != PRO_TK_NO_ERROR) {
            ext_format_sec_errors(&sec_err, "ProSectionSolveRigid", st, diag_buf, diag_cap);
            ProSecerrorFree(&sec_err);
            return st;
        }
    }

    ProSecerrorFree(&sec_err);
    ProSecerrorAlloc(&sec_err);
    st = ProSectionRegenerate(sec, &sec_err);
    if (st != PRO_TK_NO_ERROR) {
        ext_format_sec_errors(&sec_err, "ProSectionRegenerate", st, diag_buf, diag_cap);
        ProSecerrorFree(&sec_err);
        return st;
    }

    ProSectionShape shape = PRO_SECSHAPE_EMPTY;
    st = ProSectionShapeGet(sec, &shape);
    if (shape_out) *shape_out = shape;
    if (st != PRO_TK_NO_ERROR) {
        snprintf(diag_buf, diag_cap, "ProSectionShapeGet failed (code=%d).", (int)st);
    } else if (require_closed) {
        if (shape != PRO_SECSHAPE_1_CLOSED_LOOP && shape != PRO_SECSHAPE_MULTI_CLOSED_LOOPS) {
            snprintf(diag_buf, diag_cap, "Section is not a valid closed loop (ProSectionShape=%d).", (int)shape);
            st = PRO_TK_NOT_VALID;
        }
    } else {
        if (shape == PRO_SECSHAPE_EMPTY || shape == PRO_SECSHAPE_POINTS || shape == PRO_SECSHAPE_INTERSECTING) {
            snprintf(diag_buf, diag_cap, "Section has empty or self-intersecting geometry (ProSectionShape=%d).", (int)shape);
            st = PRO_TK_NOT_VALID;
        }
    }
    ProSecerrorFree(&sec_err);
    return st;
}

static ProError ext_prevalidate_section_2d(
    const jval_t *sec_json,
    double len_to_mm,
    int require_closed,
    ProSectionShape *shape_out,
    char *diag,
    size_t diag_cap
)
{
    ProSection probe = NULL;
    ProError st = ProSection2DAlloc(&probe);
    if (st != PRO_TK_NO_ERROR) {
        snprintf(diag, diag_cap, "ProSection2DAlloc failed (code=%d).", (int)st);
        return st;
    }
    st = ext_add_section_json(probe, sec_json, len_to_mm, require_closed);
    if (st != PRO_TK_NO_ERROR) {
        snprintf(diag, diag_cap, "ProSectionEntityAdd failed (code=%d).", (int)st);
    } else {
        double csys_pt[2];
        ext_pick_noncoincident_csys_pt(sec_json, len_to_mm, csys_pt);
        st = ext_solve_and_validate_section(probe, 1, require_closed, csys_pt, shape_out, diag, diag_cap);
    }
    ProSectionFree(&probe);
    return st;
}

/* Populate a feature's extracted PRO_E_STD_SECTION with projected references + upgraded 2D entities */
static ProError ext_populate_feature_section(
    ProElement parent_holding_std_sec,
    const jval_t *sec_json,
    double len_to_mm,
    int require_closed,
    const ProModelitem *orient_ref,
    int has_second_perp,
    const ProModelitem *second_perp,
    ProSection *allocated_sec_out,
    ProMatrix loc_mat_out,
    int *has_loc_out,
    char *diag,
    size_t diag_cap
)
{
    *allocated_sec_out = NULL;
    if (has_loc_out) *has_loc_out = 0;

    ProElement sketcher_elem = NULL;
    ProSection section = NULL;
    ProError st = ext_elem_get_by_path2(parent_holding_std_sec, PRO_E_STD_SECTION, PRO_E_SKETCHER, &sketcher_elem);
    if (st == PRO_TK_NO_ERROR && sketcher_elem) {
        ProAppData ptr = NULL;
        if (ProElementSpecialvalueGet(sketcher_elem, NULL, &ptr) == PRO_TK_NO_ERROR && ptr)
            section = (ProSection)ptr;
    }
    if (!section) {
        st = ProSection2DAlloc(&section);
        if (st != PRO_TK_NO_ERROR) return st;
        *allocated_sec_out = section;
        if (!sketcher_elem) {
            ProElement std_sec = NULL;
            st = ext_elem_get_or_add_compound(parent_holding_std_sec, PRO_E_STD_SECTION, &std_sec);
            if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_SKETCHER, &sketcher_elem);
            if (st == PRO_TK_NO_ERROR) st = ProElementSpecialvalueSet(sketcher_elem, (ProAppData)section);
            if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(std_sec, NULL, sketcher_elem);
            if (st != PRO_TK_NO_ERROR) return st;
        } else {
            st = ProElementSpecialvalueSet(sketcher_elem, (ProAppData)section);
            if (st != PRO_TK_NO_ERROR) return st;
        }
    }

    ProIntlist existing_ids = NULL;
    int n_existing = 0;
    ProSectionEntityIdsGet(section, &existing_ids, &n_existing);
    if (existing_ids) ProArrayFree((ProArray *)&existing_ids);
    if (n_existing < 2 && orient_ref) {
        ProSelection ref_sel = NULL;
        if (ProSelectionAlloc(NULL, (ProModelitem *)orient_ref, &ref_sel) == PRO_TK_NO_ERROR) {
            int pid = -1;
            ProSectionEntityFromProjection(section, ref_sel, &pid);
            ProSelectionFree(&ref_sel);
        }
        if (has_second_perp && second_perp && ProSelectionAlloc(NULL, (ProModelitem *)second_perp, &ref_sel) == PRO_TK_NO_ERROR) {
            int pid = -1;
            ProSectionEntityFromProjection(section, ref_sel, &pid);
            ProSelectionFree(&ref_sel);
        }
    }

    int use_im_circle = 0;
    double circ_cx = 0.0, circ_cy = 0.0, circ_r = 0.0;
    if (sec_json && sec_json->type == J_OBJECT) {
        const char *skind = NULL;
        if (jobj_get_string(sec_json, "kind", &skind) && strcmp(skind, "circle") == 0) {
            double c_mm[2] = {0.0, 0.0}, r_mm = 0.0, d_mm = 0.0;
            const jval_t *cv = jobj_get(sec_json, "center_mm");
            if (cv) ext_parse_point2(cv, c_mm);
            if (!jobj_get_double(sec_json, "radius_mm", &r_mm)) {
                jobj_get_double(sec_json, "diameter_mm", &d_mm);
                r_mm = 0.5 * d_mm;
            }
            double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;
            circ_cx = c_mm[0] * inv;
            circ_cy = c_mm[1] * inv;
            circ_r = r_mm * inv;
            if (fabs(circ_cx) < 1e-4 || fabs(circ_cy) < 1e-4) {
                use_im_circle = 1;
            }
        }
    }

    if (use_im_circle) {
        ProSectionIntentManagerModeSet(section, PRO_B_TRUE);
    }
    st = ext_add_section_json(section, sec_json, len_to_mm, require_closed);
    if (st == PRO_TK_NO_ERROR && use_im_circle) {
        st = ProSectionIntentManagerModeSet(section, PRO_B_FALSE);
        if (st == PRO_TK_NO_ERROR) {
            ProIntlist dim_ids = NULL;
            int n_dims = 0;
            if (ProSecdimIdsGet(section, &dim_ids, &n_dims) == PRO_TK_NO_ERROR && dim_ids) {
                for (int di = 0; di < n_dims; ++di) {
                    ProSecdimType dtype = PRO_TK_DIM_TYPE_UNKNOWN;
                    if (ProSecdimTypeGet(section, dim_ids[di], &dtype) == PRO_TK_NO_ERROR) {
                        if (dtype == PRO_TK_DIM_DIA) {
                            ProSecdimValueSet(section, dim_ids[di], 2.0 * circ_r);
                        } else if (dtype == PRO_TK_DIM_RAD) {
                            ProSecdimValueSet(section, dim_ids[di], circ_r);
                        } else if (dtype == PRO_TK_DIM_LINE_POINT) {
                            double cur_val = 0.0;
                            if (ProSecdimValueGet(section, dim_ids[di], &cur_val) == PRO_TK_NO_ERROR) {
                                if (fabs(circ_cx) >= 1e-4 && fabs(fabs(cur_val) - fabs(circ_cx)) < 0.5)
                                    ProSecdimValueSet(section, dim_ids[di], fabs(circ_cx));
                                else if (fabs(circ_cy) >= 1e-4 && fabs(fabs(cur_val) - fabs(circ_cy)) < 0.5)
                                    ProSecdimValueSet(section, dim_ids[di], fabs(circ_cy));
                            }
                        }
                    }
                }
                ProArrayFree((ProArray *)&dim_ids);
            }
            ProWSecerror im_err = NULL;
            if (ProSecerrorAlloc(&im_err) == PRO_TK_NO_ERROR) {
                st = ProSectionRegenerate(section, &im_err);
                if (st != PRO_TK_NO_ERROR)
                    ext_format_sec_errors(&im_err, "ProSectionRegenerate(IM)", st, diag, diag_cap);
                ProSecerrorFree(&im_err);
            }
        }
    } else if (st == PRO_TK_NO_ERROR) {
        const double origin_csys[2] = {0.0, 0.0};
        ProSectionShape solved = PRO_SECSHAPE_EMPTY;
        st = ext_solve_and_validate_section(section, 0, require_closed, origin_csys, &solved, diag, diag_cap);
    }
    if (st == PRO_TK_NO_ERROR && has_loc_out && loc_mat_out) {
        if (ProSectionLocationGet(section, loc_mat_out) == PRO_TK_NO_ERROR)
            *has_loc_out = 1;
    }
    return st;
}

/* Helper: Create a native Sketched Datum Curve feature (ProDtmCrv.h) on a planar surface */
static ProError ext_create_sketched_curve_internal(
    ProSolid solid,
    const ProModelitem *sketch_plane,
    const ProModelitem *orient_ref,
    int has_second_perp,
    const ProModelitem *second_perp,
    ProSecViewDirType view_dir,
    ProSecOrientDirType orient_dir,
    const jval_t *sec_json,
    double len_to_mm,
    int require_closed,
    const wchar_t *feat_name_w,
    ProFeature *feat_out,
    ProErrorlist *errors_out,
    char *diag,
    size_t diag_cap
)
{
    ProElement init_tree = NULL, sec_elem = NULL, setup_plane = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_CURVE);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_CURVE_TYPE, PRO_CURVE_TYPE_SKETCHED);
    if (st == PRO_TK_NO_ERROR && feat_name_w && feat_name_w[0])
        st = ext_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(init_tree, PRO_E_STD_SECTION, &sec_elem);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(sec_elem, PRO_E_STD_SEC_SETUP_PLANE, &setup_plane);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE, sketch_plane);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_VIEW_DIR, (int)view_dir);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_DIR, (int)orient_dir);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_REF, orient_ref);

    memset(feat_out, 0, sizeof(*feat_out));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, feat_out, errors_out);
    if (init_tree) ProElementFree(&init_tree);
    if (st != PRO_TK_NO_ERROR) return st;

    ProElement ext_tree = NULL;
    st = ProFeatureElemtreeExtract(feat_out, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
    if (st != PRO_TK_NO_ERROR || !ext_tree) {
        ext_delete_feature_silent(solid, feat_out->id);
        return st == PRO_TK_NO_ERROR ? PRO_TK_GENERAL_ERROR : st;
    }

    ProSection alloc_sec = NULL;
    st = ext_populate_feature_section(
        ext_tree, sec_json, len_to_mm, require_closed,
        orient_ref, has_second_perp, second_perp,
        &alloc_sec, NULL, NULL, diag, diag_cap
    );
    if (st == PRO_TK_NO_ERROR)
        st = ext_redefine_feature(feat_out, ext_tree, PRO_FEAT_CR_NO_OPTS, errors_out);

    if (alloc_sec) ProSectionFree(&alloc_sec);
    ProFeatureElemtreeFree(feat_out, ext_tree);
    if (st != PRO_TK_NO_ERROR)
        ext_delete_feature_silent(solid, feat_out->id);
    return st;
}

/* Helper: Create a native 3D Datum Curve through 3D points using C2 natural cubic spline
 * in truncated power basis: S(t) = a0 + b0*t + c0*t^2 + d0*t^3 + sum (d_k - d_{k-1}) * max(0, t - s_k)^3 */
static ProError ext_create_curve_3d_points_internal(
    ProSolid solid,
    const ProModelitem *csys_item,
    const double pts_mm[][3],
    int n_pts,
    int closed,
    int linear_interp,
    double len_to_mm,
    const wchar_t *feat_name_w,
    ProFeature *feat_out,
    ProErrorlist *errors_out
)
{
    if (n_pts < 2 || n_pts > EXT_MAX_3D_POINTS)
        return PRO_TK_BAD_INPUTS;

    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    /* Read CSYS frame to convert part coordinates (mm) into local CSYS coordinates (model units) */
    double csys_orig[3] = {0.0, 0.0, 0.0};
    double csys_x[3] = {1.0, 0.0, 0.0};
    double csys_y[3] = {0.0, 1.0, 0.0};
    double csys_z[3] = {0.0, 0.0, 1.0};
    {
        ProCsys ch = NULL;
        ProGeomitemdata *gd = NULL;
        if (ProCsysInit((ProMdl)solid, csys_item->id, &ch) == PRO_TK_NO_ERROR &&
            ProCsysDataGet(ch, &gd) == PRO_TK_NO_ERROR && gd) {
            ProCsysdata *cd = PRO_CSYS_DATA(gd);
            if (cd) {
                memcpy(csys_orig, cd->origin, sizeof(csys_orig));
                memcpy(csys_x, cd->x_vector, sizeof(csys_x));
                memcpy(csys_y, cd->y_vector, sizeof(csys_y));
                memcpy(csys_z, cd->z_vector, sizeof(csys_z));
            }
            ProGeomitemdataFree(&gd);
        }
    }

    double lp[EXT_MAX_3D_POINTS + 1][3];
    int m_pts = n_pts;
    for (int i = 0; i < n_pts; ++i) {
        double dx = pts_mm[i][0] * inv - csys_orig[0];
        double dy = pts_mm[i][1] * inv - csys_orig[1];
        double dz = pts_mm[i][2] * inv - csys_orig[2];
        lp[i][0] = dx * csys_x[0] + dy * csys_x[1] + dz * csys_x[2];
        lp[i][1] = dx * csys_y[0] + dy * csys_y[1] + dz * csys_y[2];
        lp[i][2] = dx * csys_z[0] + dy * csys_z[1] + dz * csys_z[2];
    }
    if (closed) {
        double cd = sqrt(
            (lp[m_pts - 1][0] - lp[0][0]) * (lp[m_pts - 1][0] - lp[0][0]) +
            (lp[m_pts - 1][1] - lp[0][1]) * (lp[m_pts - 1][1] - lp[0][1]) +
            (lp[m_pts - 1][2] - lp[0][2]) * (lp[m_pts - 1][2] - lp[0][2])
        );
        if (cd > 1e-6) {
            lp[m_pts][0] = lp[0][0];
            lp[m_pts][1] = lp[0][1];
            lp[m_pts][2] = lp[0][2];
            ++m_pts;
        }
    }

    int m = m_pts - 1; /* number of intervals */
    double s[EXT_MAX_3D_POINTS + 1];
    double h[EXT_MAX_3D_POINTS];
    s[0] = 0.0;
    for (int k = 0; k < m; ++k) {
        double d = sqrt(
            (lp[k + 1][0] - lp[k][0]) * (lp[k + 1][0] - lp[k][0]) +
            (lp[k + 1][1] - lp[k][1]) * (lp[k + 1][1] - lp[k][1]) +
            (lp[k + 1][2] - lp[k][2]) * (lp[k + 1][2] - lp[k][2])
        );
        if (d < 1e-7) return PRO_TK_BAD_INPUTS;
        s[k + 1] = s[k] + d;
    }
    double total_len = s[m];
    for (int k = 0; k <= m; ++k) s[k] /= total_len;
    for (int k = 0; k < m; ++k) h[k] = s[k + 1] - s[k];

    /* Build equation string dynamically */
    jbuf_t eq;
    jb_init(&eq);
    char line[256];

    if (m == 1) {
        snprintf(line, sizeof(line), "x = %.8f + t * (%.8f)\n", lp[0][0], lp[1][0] - lp[0][0]);
        jb_raw(&eq, line);
        snprintf(line, sizeof(line), "y = %.8f + t * (%.8f)\n", lp[0][1], lp[1][1] - lp[0][1]);
        jb_raw(&eq, line);
        snprintf(line, sizeof(line), "z = %.8f + t * (%.8f)", lp[0][2], lp[1][2] - lp[0][2]);
        jb_raw(&eq, line);
    } else if (linear_interp) {
        const char *axes[3] = {"x", "y", "z"};
        for (int ax = 0; ax < 3; ++ax) {
            double v0 = (lp[1][ax] - lp[0][ax]) / h[0];
            snprintf(line, sizeof(line), "%s = %.8f + (%.8f) * t", axes[ax], lp[0][ax], v0);
            jb_raw(&eq, line);
            for (int k = 1; k < m; ++k) {
                double vk = (lp[k + 1][ax] - lp[k][ax]) / h[k];
                double vprev = (lp[k][ax] - lp[k - 1][ax]) / h[k - 1];
                double dv = vk - vprev;
                if (fabs(dv) > 1e-12) {
                    snprintf(
                        line,
                        sizeof(line),
                        " + (%.8f) * (0.5 * ((t - %.8f) + sqrt((t - %.8f) * (t - %.8f) + 0.000001)))",
                        dv, s[k], s[k], s[k]
                    );
                    jb_raw(&eq, line);
                }
            }
            if (ax < 2) jb_char(&eq, '\n');
        }
    } else {
        /* Natural C2 cubic spline solved via Thomas tridiagonal algorithm per axis */
        double a0[3], b0[3], c0[3], d_coeff[3][EXT_MAX_3D_POINTS];
        for (int ax = 0; ax < 3; ++ax) {
            double M[EXT_MAX_3D_POINTS + 1];
            memset(M, 0, sizeof(M));
            int n_int = m - 1;
            double diag[EXT_MAX_3D_POINTS], upper[EXT_MAX_3D_POINTS], rhs[EXT_MAX_3D_POINTS];
            for (int i = 0; i < n_int; ++i) {
                int k = i + 1;
                diag[i] = 2.0 * (h[k - 1] + h[k]);
                upper[i] = h[k];
                rhs[i] = 6.0 * ((lp[k + 1][ax] - lp[k][ax]) / h[k] - (lp[k][ax] - lp[k - 1][ax]) / h[k - 1]);
            }
            /* Forward elimination */
            for (int i = 1; i < n_int; ++i) {
                double factor = h[i] / diag[i - 1];
                diag[i] -= factor * upper[i - 1];
                rhs[i] -= factor * rhs[i - 1];
            }
            /* Back substitution */
            M[n_int] = rhs[n_int - 1] / diag[n_int - 1];
            for (int i = n_int - 2; i >= 0; --i) {
                M[i + 1] = (rhs[i] - upper[i] * M[i + 2]) / diag[i];
            }
            a0[ax] = lp[0][ax];
            b0[ax] = (lp[1][ax] - lp[0][ax]) / h[0] - h[0] * (2.0 * M[0] + M[1]) / 6.0;
            c0[ax] = 0.5 * M[0];
            for (int k = 0; k < m; ++k) {
                d_coeff[ax][k] = (M[k + 1] - M[k]) / (6.0 * h[k]);
            }
        }

        const char *axes[3] = {"x", "y", "z"};
        for (int ax = 0; ax < 3; ++ax) {
            snprintf(line, sizeof(line), "%s = %.8f + (%.8f)*t + (%.8f)*t*t + (%.8f)*t*t*t",
                     axes[ax], a0[ax], b0[ax], c0[ax], d_coeff[ax][0]);
            jb_raw(&eq, line);
            for (int k = 1; k < m; ++k) {
                double dd = d_coeff[ax][k] - d_coeff[ax][k - 1];
                if (fabs(dd) > 1e-12) {
                    snprintf(
                        line,
                        sizeof(line),
                        " + (%.8f) * ((0.5 * ((t - %.8f) + sqrt((t - %.8f) * (t - %.8f) + 0.00000001))) ^ 3)",
                        dd, s[k], s[k], s[k]
                    );
                    jb_raw(&eq, line);
                }
            }
            if (ax < 2) jb_char(&eq, '\n');
        }
    }

    if (eq.oom || !eq.data) {
        jb_free(&eq);
        return PRO_TK_OUT_OF_MEMORY;
    }

    size_t wcap = eq.len + 16;
    wchar_t *eq_w = (wchar_t *)calloc(wcap, sizeof(wchar_t));
    if (!eq_w) {
        jb_free(&eq);
        return PRO_TK_OUT_OF_MEMORY;
    }
    if (!ext_utf8_to_wide(eq.data, eq_w, wcap)) {
        free(eq_w);
        jb_free(&eq);
        return PRO_TK_BAD_INPUTS;
    }
    jb_free(&eq);

    ProElement crv_tree = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &crv_tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(crv_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_CURVE);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(crv_tree, PRO_E_CURVE_TYPE, PRO_CURVE_TYPE_FROM_EQUATION);
    if (st == PRO_TK_NO_ERROR && feat_name_w && feat_name_w[0])
        st = ext_elem_add_wstr(crv_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(crv_tree, PRO_E_CRV_FR_EQ_REF_CSYS, csys_item);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(crv_tree, PRO_E_CRV_FR_EQ_CSYS_TYPE, PRO_CRV_FR_EQ_CSYS_TYPE_CARTESIAN);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(crv_tree, PRO_E_CRV_FR_EQ_PARAM_MIN, 0.0);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(crv_tree, PRO_E_CRV_FR_EQ_PARAM_MAX, 1.0);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_wstr(crv_tree, PRO_E_CRV_ENTER_EQUATION, eq_w);

    memset(feat_out, 0, sizeof(*feat_out));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, crv_tree, PRO_FEAT_CR_NO_OPTS, feat_out, errors_out);

    if (crv_tree) ProElementFree(&crv_tree);
    free(eq_w);
    return st;
}

/* ========================================================================= */
/*                  OP: sketch_feature (Standalone 2D Sketch)                */
/* ========================================================================= */

static void op_sketch_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *view_dir_str = "side_one";
    jobj_get_string(req, "view_dir", &view_dir_str);
    ProSecViewDirType view_dir = (strcmp(view_dir_str, "side_two") == 0)
        ? PRO_SEC_VIEW_DIR_SIDE_TWO : PRO_SEC_VIEW_DIR_SIDE_ONE;

    const char *orient_dir_str = "right";
    jobj_get_string(req, "orient_dir", &orient_dir_str);
    ProSecOrientDirType orient_dir = PRO_SEC_ORIENT_DIR_RIGHT;
    if (strcmp(orient_dir_str, "left") == 0) orient_dir = PRO_SEC_ORIENT_DIR_LEFT;
    else if (strcmp(orient_dir_str, "up") == 0) orient_dir = PRO_SEC_ORIENT_DIR_UP;
    else if (strcmp(orient_dir_str, "down") == 0) orient_dir = PRO_SEC_ORIENT_DIR_DOWN;

    int require_closed = 0;
    jobj_get_bool(req, "require_closed", &require_closed);

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid sketch feature name.");
            return;
        }
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);

    const jval_t *sec_json = jobj_get(req, "section");
    const char *sec_err = "Invalid section.";
    if (!ext_validate_section_json(sec_json, len_to_mm, require_closed, &sec_err)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, sec_err);
        return;
    }

    ProModelitem sketch_plane;
    st = ext_resolve_planar_ref(solid, jobj_get(req, "sketch_plane"), &sketch_plane);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve sketch_plane reference.");
        return;
    }

    ProModelitem orient_ref, second_perp;
    int has_second_perp = 0;
    const jval_t *orient_val = jobj_get(req, "orient_ref");
    if (orient_val && orient_val->type != J_NULL) {
        st = ext_resolve_orient_ref(solid, orient_val, &orient_ref);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "Could not resolve orient_ref reference.");
            return;
        }
        has_second_perp = ext_find_second_perp_plane(solid, &sketch_plane, &orient_ref, &second_perp);
    } else if (!ext_auto_select_orient_plane(solid, &sketch_plane, &orient_ref, &second_perp, &has_second_perp)) {
        ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0,
                       "Could not auto-select a perpendicular orient_ref datum plane.");
        return;
    }

    ProSectionShape pre_shape = PRO_SECSHAPE_EMPTY;
    char sec_diag[768] = {0};
    st = ext_prevalidate_section_2d(sec_json, len_to_mm, require_closed, &pre_shape, sec_diag, sizeof(sec_diag));
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("section", st, 0, sec_diag[0] ? sec_diag : "2D section failed validation.");
        return;
    }

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before sketch_feature.");
        return;
    }

    ProFeature feat;
    ProErrorlist errors = {0};
    st = ext_create_sketched_curve_internal(
        solid, &sketch_plane, &orient_ref, has_second_perp, &second_perp,
        view_dir, orient_dir, sec_json, len_to_mm, require_closed,
        feat_name_w[0] ? feat_name_w : NULL, &feat, &errors, sec_diag, sizeof(sec_diag)
    );
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("sketch_create", st, 0,
                          sec_diag[0] ? sec_diag : "Failed to create sketched datum curve.",
                          &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    ext_geom_list_t curves;
    memset(&curves, 0, sizeof(curves));
    ProFeatureGeomitemVisit(&feat, PRO_CURVE, ext_collect_active_geom_visit, NULL, &curves);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "curve_count", &first); jb_int(&out, curves.count);
    jb_key(&out, "curve_ids", &first);
    jb_char(&out, '[');
    for (int i = 0; i < curves.count; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_int(&out, curves.items[i].id);
    }
    jb_char(&out, ']');
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
    free(curves.items);
}

/* ========================================================================= */
/*                       OP: datum_axis_create                               */
/* ========================================================================= */

static void op_datum_axis_create(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *method = NULL;
    if (!jobj_get_string(req, "method", &method)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "datum_axis_create requires method.");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid datum axis name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before datum_axis_create.");
        return;
    }

    ProElement tree = NULL, constrs = NULL, c1 = NULL, c2 = NULL, dim_constrs = NULL, dc1 = NULL, dc2 = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_AXIS);
    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DTMAXIS_CONSTRAINTS, &constrs);

    if (st == PRO_TK_NO_ERROR && strcmp(method, "two_planes") == 0) {
        ProModelitem p1, p2;
        if (ext_resolve_planar_ref(solid, jobj_get(req, "plane1"), &p1) != PRO_TK_NO_ERROR ||
            ext_resolve_planar_ref(solid, jobj_get(req, "plane2"), &p2) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve plane1 or plane2 for two_planes datum axis.");
            return;
        }
        st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c1, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_THRU);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c1, PRO_E_DTMAXIS_CONSTR_REF, &p1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c2);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c2, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_THRU);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c2, PRO_E_DTMAXIS_CONSTR_REF, &p2);
    } else if (st == PRO_TK_NO_ERROR && (strcmp(method, "through_cylinder") == 0 || strcmp(method, "through_edge") == 0)) {
        ProModelitem ref;
        int sid = -1, eid = -1;
        if (strcmp(method, "through_cylinder") == 0) {
            if (!jobj_get_int(req, "surface_id", &sid) || sid < 0 ||
                ProModelitemInit((ProMdl)solid, sid, PRO_SURFACE, &ref) != PRO_TK_NO_ERROR) {
                ProElementFree(&tree);
                ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "through_cylinder requires a valid cylindrical surface_id.");
                return;
            }
        } else {
            if (!jobj_get_int(req, "edge_id", &eid) || eid < 0 ||
                ProModelitemInit((ProMdl)solid, eid, PRO_EDGE, &ref) != PRO_TK_NO_ERROR) {
                ProElementFree(&tree);
                ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "through_edge requires a valid straight edge_id.");
                return;
            }
        }
        st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c1, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_THRU);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c1, PRO_E_DTMAXIS_CONSTR_REF, &ref);
    } else if (st == PRO_TK_NO_ERROR && strcmp(method, "two_points") == 0) {
        int pt1_id = -1, pt2_id = -1;
        ProModelitem pt1, pt2;
        if (!jobj_get_int(req, "point1_id", &pt1_id) || !jobj_get_int(req, "point2_id", &pt2_id) ||
            pt1_id < 0 || pt2_id < 0 || pt1_id == pt2_id ||
            ProModelitemInit((ProMdl)solid, pt1_id, PRO_POINT, &pt1) != PRO_TK_NO_ERROR ||
            ProModelitemInit((ProMdl)solid, pt2_id, PRO_POINT, &pt2) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "two_points requires two distinct valid datum point IDs (point1_id, point2_id).");
            return;
        }
        st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c1, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_THRU);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c1, PRO_E_DTMAXIS_CONSTR_REF, &pt1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c2);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c2, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_THRU);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c2, PRO_E_DTMAXIS_CONSTR_REF, &pt2);
    } else if (st == PRO_TK_NO_ERROR && strcmp(method, "point_normal_surface") == 0) {
        int pt_id = -1;
        ProModelitem pt, srf;
        if (!jobj_get_int(req, "point_id", &pt_id) || pt_id < 0 ||
            ProModelitemInit((ProMdl)solid, pt_id, PRO_POINT, &pt) != PRO_TK_NO_ERROR ||
            ext_resolve_planar_ref(solid, jobj_get(req, "plane"), &srf) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "point_normal_surface requires valid point_id and planar reference plane.");
            return;
        }
        st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c1, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_THRU);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c1, PRO_E_DTMAXIS_CONSTR_REF, &pt);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c2);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c2, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_NORMAL);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c2, PRO_E_DTMAXIS_CONSTR_REF, &srf);
    } else if (st == PRO_TK_NO_ERROR &&
               (strcmp(method, "normal_plane") == 0 || strcmp(method, "normal_to_plane") == 0)) {
        ProModelitem pln, r1, r2;
        double d1 = 0.0, d2 = 0.0;
        if (ext_resolve_planar_ref(solid, jobj_get(req, "plane"), &pln) != PRO_TK_NO_ERROR ||
            ext_resolve_direction_ref(solid, jobj_get(req, "dim_ref1"), &r1) != PRO_TK_NO_ERROR ||
            ext_resolve_direction_ref(solid, jobj_get(req, "dim_ref2"), &r2) != PRO_TK_NO_ERROR ||
            !jobj_get_double(req, "dist1_mm", &d1) || !jobj_get_double(req, "dist2_mm", &d2)) {
            ProElementFree(&tree);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "normal_plane requires plane, dim_ref1, dist1_mm, dim_ref2, dist2_mm.");
            return;
        }
        st = ext_elem_add_compound(constrs, PRO_E_DTMAXIS_CONSTRAINT, &c1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(c1, PRO_E_DTMAXIS_CONSTR_TYPE, PRO_DTMAXIS_CONSTR_TYPE_NORMAL);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(c1, PRO_E_DTMAXIS_CONSTR_REF, &pln);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DTMAXIS_DIM_CONSTRAINTS, &dim_constrs);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(dim_constrs, PRO_E_DTMAXIS_DIM_CONSTRAINT, &dc1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(dc1, PRO_E_DTMAXIS_DIM_CONSTR_REF, &r1);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(dc1, PRO_E_DTMAXIS_DIM_CONSTR_VAL, d1 * inv);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(dim_constrs, PRO_E_DTMAXIS_DIM_CONSTRAINT, &dc2);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(dc2, PRO_E_DTMAXIS_DIM_CONSTR_REF, &r2);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(dc2, PRO_E_DTMAXIS_DIM_CONSTR_VAL, d2 * inv);
    } else if (st == PRO_TK_NO_ERROR) {
        ProElementFree(&tree);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "Unsupported datum_axis_create method. Use two_planes, through_cylinder, through_edge, normal_plane, two_points, or point_normal_surface.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("datum_axis_create", st, 0, "Failed to create datum axis feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    ProModelitem axis_item;
    int axis_id = -1;
    double orig_mm[3] = {0.0, 0.0, 0.0};
    double dir[3] = {0.0, 0.0, 1.0};
    int has_geom = 0;
    if (ext_get_feature_first_geom(&feat, PRO_AXIS, &axis_item)) {
        axis_id = axis_item.id;
        ProAxis ah = NULL;
        ProGeomitemdata *gd = NULL;
        if (ProAxisInit((ProMdl)solid, axis_id, &ah) == PRO_TK_NO_ERROR &&
            ProAxisDataGet(ah, &gd) == PRO_TK_NO_ERROR && gd) {
            ProCurvedata *cd = PRO_CURVE_DATA(gd);
            if (cd && cd->line.type == PRO_ENT_LINE) {
                orig_mm[0] = cd->line.end1[0] * len_to_mm;
                orig_mm[1] = cd->line.end1[1] * len_to_mm;
                orig_mm[2] = cd->line.end1[2] * len_to_mm;
                double dx = cd->line.end2[0] - cd->line.end1[0];
                double dy = cd->line.end2[1] - cd->line.end1[1];
                double dz = cd->line.end2[2] - cd->line.end1[2];
                double nrm = sqrt(dx * dx + dy * dy + dz * dz);
                if (nrm > 1e-12) {
                    dir[0] = dx / nrm; dir[1] = dy / nrm; dir[2] = dz / nrm;
                    has_geom = 1;
                }
            }
            ProGeomitemdataFree(&gd);
        }
    }

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "method", &first); jb_str(&out, method);
    jb_key(&out, "axis_id", &first); jb_int(&out, axis_id);
    if (has_geom) {
        jb_key(&out, "origin_mm", &first); jb_vec3(&out, orig_mm);
        jb_key(&out, "direction", &first); jb_vec3(&out, dir);
    }
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                       OP: datum_point_create                              */
/* ========================================================================= */

static void op_datum_point_create(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *method = "offset_csys";
    jobj_get_string(req, "method", &method);

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid datum point feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before datum_point_create.");
        return;
    }

    ProElement tree = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_POINT);

    if (st == PRO_TK_NO_ERROR && strcmp(method, "offset_csys") == 0) {
        const char *csys_type_str = "cartesian";
        if (!jobj_get_string(req, "coord_type", &csys_type_str))
            jobj_get_string(req, "csys_type", &csys_type_str);
        ProDtmpntOffCsysType ctype = PRO_DTMPNT_OFFCSYS_CARTESIAN;
        if (strcmp(csys_type_str, "cylindrical") == 0) ctype = PRO_DTMPNT_OFFCSYS_CYLINDRICAL;
        else if (strcmp(csys_type_str, "spherical") == 0) ctype = PRO_DTMPNT_OFFCSYS_SPHERICAL;
        else if (strcmp(csys_type_str, "cartesian") != 0) {
            ProElementFree(&tree);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "coord_type / csys_type must be cartesian, cylindrical, or spherical.");
            return;
        }

        ProModelitem csys_item;
        if (ext_resolve_csys(solid, req, "csys_id", "csys_name", &csys_item) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve reference CSYS for offset_csys datum point.");
            return;
        }

        double pts[EXT_MAX_3D_POINTS][3];
        int n_pts = 0;
        const jval_t *single_pt = jobj_get(req, "point_mm");
        const jval_t *multi_pts = jobj_get(req, "points_mm");
        if (single_pt && single_pt->type != J_NULL) {
            if (!ext_parse_point3(single_pt, pts[0])) {
                ProElementFree(&tree);
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "point_mm must be a 3-element numeric array [x, y, z].");
                return;
            }
            n_pts = 1;
        } else if (multi_pts && multi_pts->type == J_ARRAY && multi_pts->u.array.count > 0 &&
                   multi_pts->u.array.count <= EXT_MAX_3D_POINTS) {
            for (size_t i = 0; i < multi_pts->u.array.count; ++i) {
                if (!ext_parse_point3(multi_pts->u.array.items[i], pts[i])) {
                    ProElementFree(&tree);
                    ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Every entry in points_mm must be [x, y, z].");
                    return;
                }
            }
            n_pts = (int)multi_pts->u.array.count;
        } else {
            ProElementFree(&tree);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "offset_csys datum point requires point_mm or points_mm.");
            return;
        }

        st = ext_elem_add_int(tree, PRO_E_DPOINT_TYPE, PRO_DPOINT_TYPE_OFFSET_CSYS);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_DPOINT_OFST_CSYS_TYPE, (int)ctype);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(tree, PRO_E_DPOINT_OFST_CSYS_REF, &csys_item);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_DPOINT_OFST_CSYS_WITH_DIMS, PRO_B_TRUE);

        ProElement pnts_arr = NULL;
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DPOINT_OFST_CSYS_PNTS_ARRAY, &pnts_arr);
        for (int i = 0; st == PRO_TK_NO_ERROR && i < n_pts; ++i) {
            ProElement pnt_cmp = NULL;
            st = ext_elem_add_compound(pnts_arr, PRO_E_DPOINT_OFST_CSYS_PNT, &pnt_cmp);
            wchar_t pname[PRO_NAME_SIZE] = {0};
            if (has_name && n_pts == 1) wcscpy_s(pname, PRO_NAME_SIZE, feat_name_w);
            else swprintf(pname, PRO_NAME_SIZE, L"PNT_%d", i);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_wstr(pnt_cmp, PRO_E_DPOINT_OFST_CSYS_PNT_NAME, pname);

            double v1 = pts[i][0] * inv;
            double v2 = (ctype == PRO_DTMPNT_OFFCSYS_CARTESIAN) ? (pts[i][1] * inv) : pts[i][1];
            double v3 = (ctype == PRO_DTMPNT_OFFCSYS_SPHERICAL) ? pts[i][2] : (pts[i][2] * inv);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(pnt_cmp, PRO_E_DPOINT_OFST_CSYS_DIR1_VAL, v1);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(pnt_cmp, PRO_E_DPOINT_OFST_CSYS_DIR2_VAL, v2);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(pnt_cmp, PRO_E_DPOINT_OFST_CSYS_DIR3_VAL, v3);
        }
    } else if (st == PRO_TK_NO_ERROR && strcmp(method, "three_planes") == 0) {
        ProModelitem p1, p2, p3;
        if (ext_resolve_planar_ref(solid, jobj_get(req, "plane1"), &p1) != PRO_TK_NO_ERROR ||
            ext_resolve_planar_ref(solid, jobj_get(req, "plane2"), &p2) != PRO_TK_NO_ERROR ||
            ext_resolve_planar_ref(solid, jobj_get(req, "plane3"), &p3) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "three_planes requires valid plane1, plane2, and plane3 references.");
            return;
        }
        st = ext_elem_add_int(tree, PRO_E_DPOINT_TYPE, PRO_DPOINT_TYPE_GENERAL);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        ProElement arr = NULL, pt = NULL, pla = NULL;
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DPOINT_POINTS_ARRAY, &arr);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(arr, PRO_E_DPOINT_POINT, &pt);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(pt, PRO_E_DPOINT_POINT_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(pt, PRO_E_DPOINT_PLA_CONSTRAINTS, &pla);
        const ProModelitem *planes[3] = {&p1, &p2, &p3};
        for (int i = 0; st == PRO_TK_NO_ERROR && i < 3; ++i) {
            ProElement pc = NULL;
            st = ext_elem_add_compound(pla, PRO_E_DPOINT_PLA_CONSTRAINT, &pc);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(pc, PRO_E_DPOINT_PLA_CONSTR_REF, planes[i]);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(pc, PRO_E_DPOINT_PLA_CONSTR_TYPE, PRO_DTMPNT_CONSTR_TYPE_ON);
        }
    } else if (st == PRO_TK_NO_ERROR && strcmp(method, "on_curve") == 0) {
        ProModelitem crv;
        int cid = -1, eid = -1;
        if (jobj_get_int(req, "curve_id", &cid) && cid >= 0) {
            st = ProModelitemInit((ProMdl)solid, cid, PRO_CURVE, &crv);
        } else if (jobj_get_int(req, "edge_id", &eid) && eid >= 0) {
            st = ProModelitemInit((ProMdl)solid, eid, PRO_EDGE, &crv);
        } else {
            st = PRO_TK_BAD_INPUTS;
        }
        if (st != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", st, 0, "on_curve requires valid curve_id or edge_id.");
            return;
        }
        double ratio = 0.5, length_mm = 0.0;
        int use_len = jobj_get_double(req, "length_mm", &length_mm);
        int use_rat = jobj_get_double(req, "ratio", &ratio);
        if (!use_len && !use_rat) use_rat = 1;
        if (use_rat && (ratio < 0.0 || ratio > 1.0)) {
            ProElementFree(&tree);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "on_curve ratio must be in [0, 1].");
            return;
        }

        st = ext_elem_add_int(tree, PRO_E_DPOINT_TYPE, PRO_DPOINT_TYPE_GENERAL);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        ProElement arr = NULL, pt = NULL, pla = NULL, pc = NULL, dims = NULL, dc = NULL;
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DPOINT_POINTS_ARRAY, &arr);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(arr, PRO_E_DPOINT_POINT, &pt);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(pt, PRO_E_DPOINT_POINT_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(pt, PRO_E_DPOINT_PLA_CONSTRAINTS, &pla);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(pla, PRO_E_DPOINT_PLA_CONSTRAINT, &pc);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(pc, PRO_E_DPOINT_PLA_CONSTR_REF, &crv);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(pc, PRO_E_DPOINT_PLA_CONSTR_TYPE, PRO_DTMPNT_CONSTR_TYPE_ON);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(pt, PRO_E_DPOINT_DIM_CONSTRAINTS, &dims);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(dims, PRO_E_DPOINT_DIM_CONSTRAINT, &dc);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(dc, PRO_E_DPOINT_DIM_CONSTR_REF, &crv);
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_add_int(dc, PRO_E_DPOINT_DIM_CONSTR_TYPE,
                                  use_len ? PRO_DTMPNT_CONSTR_TYPE_LENGTH : PRO_DTMPNT_CONSTR_TYPE_RATIO);
        }
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_add_double(dc, PRO_E_DPOINT_DIM_CONSTR_VAL, use_len ? (length_mm * inv) : ratio);
        }
    } else if (st == PRO_TK_NO_ERROR) {
        ProElementFree(&tree);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Unsupported datum_point_create method. Use offset_csys, three_planes, or on_curve.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("datum_point_create", st, 0, "Failed to create datum point feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    ext_geom_list_t pitems;
    memset(&pitems, 0, sizeof(pitems));
    ProFeatureGeomitemVisit(&feat, PRO_POINT, ext_collect_active_geom_visit, NULL, &pitems);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "method", &first); jb_str(&out, method);
    if (pitems.count > 0) {
        jb_key(&out, "point_id", &first); jb_int(&out, pitems.items[0].id);
    }
    jb_key(&out, "point_ids", &first);
    jb_char(&out, '[');
    for (int i = 0; i < pitems.count; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_int(&out, pitems.items[i].id);
    }
    jb_char(&out, ']');
    jb_key(&out, "points_mm", &first);
    jb_char(&out, '[');
    for (int i = 0; i < pitems.count; ++i) {
        if (i > 0) jb_char(&out, ',');
        ProPoint ph = NULL;
        ProVector xyz = {0.0, 0.0, 0.0};
        if (ProPointInit(solid, pitems.items[i].id, &ph) == PRO_TK_NO_ERROR)
            ProPointCoordGet(ph, xyz);
        double mm[3] = {xyz[0] * len_to_mm, xyz[1] * len_to_mm, xyz[2] * len_to_mm};
        jb_vec3(&out, mm);
    }
    jb_char(&out, ']');
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
    free(pitems.items);
}

/* ========================================================================= */
/*                       OP: datum_csys_create                               */
/* ========================================================================= */

static void op_datum_csys_create(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *method = "offset_csys";
    jobj_get_string(req, "method", &method);

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid datum CSYS name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before datum_csys_create.");
        return;
    }

    ProElement tree = NULL, orig_constrs = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_CSYS);
    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_CSYS_ORIGIN_CONSTRS, &orig_constrs);

    if (st == PRO_TK_NO_ERROR && strcmp(method, "offset_csys") == 0) {
        ProModelitem ref_csys;
        if (ext_resolve_csys(solid, req, "ref_csys_id", "ref_csys_name", &ref_csys) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve reference CSYS for datum_csys_create.");
            return;
        }
        double origin_mm[3] = {0.0, 0.0, 0.0};
        double rot_deg[3] = {0.0, 0.0, 0.0};
        const jval_t *ov = jobj_get(req, "offset_mm");
        if (!ov || ov->type == J_NULL) ov = jobj_get(req, "origin_mm");
        if (ov && ov->type != J_NULL && !ext_parse_point3(ov, origin_mm)) {
            ProElementFree(&tree);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "offset_mm / origin_mm must be [tx, ty, tz].");
            return;
        }
        const jval_t *rv = jobj_get(req, "rotation_deg");
        if (rv && rv->type != J_NULL && !ext_parse_point3(rv, rot_deg)) {
            ProElementFree(&tree);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "rotation_deg must be [rx, ry, rz].");
            return;
        }

        ProElement oc = NULL, moves = NULL;
        st = ext_elem_add_compound(orig_constrs, PRO_E_CSYS_ORIGIN_CONSTR, &oc);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(oc, PRO_E_CSYS_ORIGIN_CONSTR_REF, &ref_csys);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_CSYS_OFFSET_TYPE, PRO_CSYS_OFFSET_CARTESIAN);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_CSYS_ORIENTMOVES, &moves);

        const ProCsysOrientMoveMoveOpt move_types[6] = {
            PRO_CSYS_ORIENTMOVE_MOVE_OPT_TRAN_X,
            PRO_CSYS_ORIENTMOVE_MOVE_OPT_TRAN_Y,
            PRO_CSYS_ORIENTMOVE_MOVE_OPT_TRAN_Z,
            PRO_CSYS_ORIENTMOVE_MOVE_OPT_ROT_X,
            PRO_CSYS_ORIENTMOVE_MOVE_OPT_ROT_Y,
            PRO_CSYS_ORIENTMOVE_MOVE_OPT_ROT_Z
        };
        const double move_vals[6] = {
            origin_mm[0] * inv, origin_mm[1] * inv, origin_mm[2] * inv,
            rot_deg[0], rot_deg[1], rot_deg[2]
        };
        for (int i = 0; st == PRO_TK_NO_ERROR && i < 6; ++i) {
            ProElement mv = NULL;
            st = ext_elem_add_compound(moves, PRO_E_CSYS_ORIENTMOVE, &mv);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(mv, PRO_E_CSYS_ORIENTMOVE_MOVE_TYPE, (int)move_types[i]);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(mv, PRO_E_CSYS_ORIENTMOVE_MOVE_VAL, move_vals[i]);
        }
        if (st == PRO_TK_NO_ERROR)
            st = ext_elem_add_int(tree, PRO_E_CSYS_ORIENT_BY_METHOD, PRO_CSYS_ORIENT_BY_SEL_CSYS_AXES);
    } else if (st == PRO_TK_NO_ERROR && strcmp(method, "three_planes") == 0) {
        ProModelitem p1, p2, p3;
        const jval_t *parr = jobj_get(req, "planes");
        const jval_t *j1 = (parr && parr->type == J_ARRAY && parr->u.array.count == 3) ? parr->u.array.items[0] : jobj_get(req, "plane1");
        const jval_t *j2 = (parr && parr->type == J_ARRAY && parr->u.array.count == 3) ? parr->u.array.items[1] : jobj_get(req, "plane2");
        const jval_t *j3 = (parr && parr->type == J_ARRAY && parr->u.array.count == 3) ? parr->u.array.items[2] : jobj_get(req, "plane3");
        if (ext_resolve_planar_ref(solid, j1, &p1) != PRO_TK_NO_ERROR ||
            ext_resolve_planar_ref(solid, j2, &p2) != PRO_TK_NO_ERROR ||
            ext_resolve_planar_ref(solid, j3, &p3) != PRO_TK_NO_ERROR) {
            ProElementFree(&tree);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "three_planes CSYS requires 3 valid planar references (planes or plane1/plane2/plane3).");
            return;
        }
        const ProModelitem *planes[3] = {&p1, &p2, &p3};
        for (int i = 0; st == PRO_TK_NO_ERROR && i < 3; ++i) {
            ProElement oc = NULL;
            st = ext_elem_add_compound(orig_constrs, PRO_E_CSYS_ORIGIN_CONSTR, &oc);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(oc, PRO_E_CSYS_ORIGIN_CONSTR_REF, planes[i]);
        }
    } else if (st == PRO_TK_NO_ERROR) {
        ProElementFree(&tree);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Unsupported datum_csys_create method. Use offset_csys or three_planes.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("datum_csys_create", st, 0, "Failed to create datum CSYS feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    ProModelitem citem;
    int csys_id = -1;
    double orig_mm[3] = {0}, xv[3] = {1, 0, 0}, yv[3] = {0, 1, 0}, zv[3] = {0, 0, 1};
    int has_geom = 0;
    if (ext_get_feature_first_geom(&feat, PRO_CSYS, &citem)) {
        csys_id = citem.id;
        ProCsys ch = NULL;
        ProGeomitemdata *gd = NULL;
        if (ProCsysInit((ProMdl)solid, csys_id, &ch) == PRO_TK_NO_ERROR &&
            ProCsysDataGet(ch, &gd) == PRO_TK_NO_ERROR && gd) {
            ProCsysdata *cd = PRO_CSYS_DATA(gd);
            if (cd) {
                orig_mm[0] = cd->origin[0] * len_to_mm;
                orig_mm[1] = cd->origin[1] * len_to_mm;
                orig_mm[2] = cd->origin[2] * len_to_mm;
                memcpy(xv, cd->x_vector, sizeof(xv));
                memcpy(yv, cd->y_vector, sizeof(yv));
                memcpy(zv, cd->z_vector, sizeof(zv));
                has_geom = 1;
            }
            ProGeomitemdataFree(&gd);
        }
    }

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "method", &first); jb_str(&out, method);
    jb_key(&out, "csys_id", &first); jb_int(&out, csys_id);
    if (has_geom) {
        jb_key(&out, "origin_mm", &first); jb_vec3(&out, orig_mm);
        jb_key(&out, "x_axis", &first); jb_vec3(&out, xv);
        jb_key(&out, "y_axis", &first); jb_vec3(&out, yv);
        jb_key(&out, "z_axis", &first); jb_vec3(&out, zv);
    }
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                     OP: datum_curve_3d_points                             */
/* ========================================================================= */

typedef struct {
    int *ids;
    int count;
    int max_count;
    double area_sum;
} ext_quilt_surf_collect_t;

static ProError ext_quilt_surf_collect_visit(ProSurface surf, ProError status, ProAppData app_data)
{
    if (status != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    ext_quilt_surf_collect_t *ctx = (ext_quilt_surf_collect_t *)app_data;
    int sid = -1;
    if (ProSurfaceIdGet(surf, &sid) == PRO_TK_NO_ERROR && sid >= 0) {
        int dup = 0;
        for (int i = 0; i < ctx->count; ++i) {
            if (ctx->ids[i] == sid) { dup = 1; break; }
        }
        if (!dup && ctx->count < ctx->max_count)
            ctx->ids[ctx->count++] = sid;
        double a = 0.0;
        if (ProSurfaceAreaEval(surf, &a) == PRO_TK_NO_ERROR && isfinite(a) && a > 0.0)
            ctx->area_sum += a;
    }
    return PRO_TK_NO_ERROR;
}

static int ext_collect_quilt_surfaces(
    ProSolid solid,
    int quilt_id,
    ProFeature *fallback_feat,
    int *surf_ids_out,
    int max_surfs,
    int *count_out,
    double *area_model_out
)
{
    *count_out = 0;
    if (area_model_out) *area_model_out = 0.0;
    ext_quilt_surf_collect_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.ids = surf_ids_out;
    ctx.max_count = max_surfs;

    if (quilt_id >= 0) {
        ProQuilt q = NULL;
        if (ProQuiltInit(solid, quilt_id, &q) == PRO_TK_NO_ERROR && q) {
            ProQuiltSurfaceVisit(q, ext_quilt_surf_collect_visit, NULL, &ctx);
        }
    }
    if (ctx.count == 0 && fallback_feat) {
        ext_geom_list_t glist;
        memset(&glist, 0, sizeof(glist));
        ProFeatureGeomitemVisit(fallback_feat, PRO_SURFACE, ext_collect_active_geom_visit, NULL, &glist);
        for (int i = 0; i < glist.count && ctx.count < max_surfs; ++i) {
            surf_ids_out[ctx.count++] = glist.items[i].id;
            ProSurface s = NULL;
            double a = 0.0;
            if (ProSurfaceInit((ProMdl)solid, glist.items[i].id, &s) == PRO_TK_NO_ERROR &&
                ProSurfaceAreaEval(s, &a) == PRO_TK_NO_ERROR && isfinite(a) && a > 0.0) {
                ctx.area_sum += a;
            }
        }
        free(glist.items);
    }
    *count_out = ctx.count;
    if (area_model_out) *area_model_out = ctx.area_sum;
    return ctx.count;
}

static void ext_append_int_array(jbuf_t *b, int *first, const char *key, const int *vals, int count)
{
    jb_key(b, key, first);
    jb_char(b, '[');
    for (int i = 0; i < count; ++i) {
        if (i > 0) jb_char(b, ',');
        jb_int(b, vals[i]);
    }
    jb_char(b, ']');
}

/* Solve a strictly diagonally dominant tridiagonal system: a[i]*x[i-1] + b[i]*x[i] + c[i]*x[i+1] = d[i] */
static int ext_solve_tridiag(
    int n,
    const double *a,
    const double *b,
    const double *c,
    const double *d,
    double *x
)
{
    if (n <= 0) return 0;
    double *cp = (double *)malloc((size_t)n * sizeof(double));
    double *dp = (double *)malloc((size_t)n * sizeof(double));
    if (!cp || !dp) {
        free(cp);
        free(dp);
        return 0;
    }
    if (fabs(b[0]) < 1e-15) {
        free(cp);
        free(dp);
        return 0;
    }
    cp[0] = (n > 1) ? (c[0] / b[0]) : 0.0;
    dp[0] = d[0] / b[0];
    for (int i = 1; i < n; ++i) {
        double denom = b[i] - a[i] * cp[i - 1];
        if (fabs(denom) < 1e-15) {
            free(cp);
            free(dp);
            return 0;
        }
        cp[i] = (i < n - 1) ? (c[i] / denom) : 0.0;
        dp[i] = (d[i] - a[i] * dp[i - 1]) / denom;
    }
    x[n - 1] = dp[n - 1];
    for (int i = n - 2; i >= 0; --i) {
        x[i] = dp[i] - cp[i] * x[i + 1];
    }
    free(cp);
    free(dp);
    return 1;
}

/* Solve a strictly diagonally dominant cyclic (periodic) tridiagonal system via Sherman-Morrison */
static int ext_solve_cyclic_tridiag(
    int n,
    const double *a,
    const double *b,
    const double *c,
    const double *d,
    double *x
)
{
    if (n < 3) return 0;
    double alpha = c[n - 1]; /* top-right / wrap entry at row n-1 col 0 */
    double beta  = a[0];     /* bottom-left / wrap entry at row 0 col n-1 */
    double gamma = -b[0];
    if (fabs(gamma) < 1e-15) gamma = 1.0;

    double *bb = (double *)malloc((size_t)n * sizeof(double));
    double *u  = (double *)calloc((size_t)n, sizeof(double));
    double *y  = (double *)malloc((size_t)n * sizeof(double));
    double *z  = (double *)malloc((size_t)n * sizeof(double));
    if (!bb || !u || !y || !z) {
        free(bb); free(u); free(y); free(z);
        return 0;
    }
    memcpy(bb, b, (size_t)n * sizeof(double));
    bb[0] -= gamma;
    bb[n - 1] -= (alpha * beta) / gamma;
    u[0] = gamma;
    u[n - 1] = alpha;

    int ok = ext_solve_tridiag(n, a, bb, c, d, y) && ext_solve_tridiag(n, a, bb, c, u, z);
    if (ok) {
        double v_dot_y = y[0] + (beta / gamma) * y[n - 1];
        double v_dot_z = z[0] + (beta / gamma) * z[n - 1];
        double denom = 1.0 + v_dot_z;
        if (fabs(denom) < 1e-15) {
            ok = 0;
        } else {
            double fact = v_dot_y / denom;
            for (int i = 0; i < n; ++i)
                x[i] = y[i] - fact * z[i];
        }
    }
    free(bb); free(u); free(y); free(z);
    return ok;
}

/* Native Pro/TOOLKIT 3D spline / polyline datum curve through arbitrary 3D points via ProIntfData
 * (PRO_INTF_NEUTRAL + ProSplinedataInit / ProBsplinedataInit + ProDatumCurvedataInit + ProImportfeatCreate).
 * Eliminates the 64-point equation string limit, provides exact C2 periodic closure when closed=true,
 * and supports exact clamped start_tangent / end_tangent vectors in CSYS coordinates. */
static ProError ext_create_curve_3d_thru_points_native(
    ProSolid solid,
    const ProModelitem *csys_item,
    const double (*pts_mm)[3],
    int n_pts,
    int closed,
    int linear_interp,
    int has_start_tan,
    const double start_tan_in[3],
    int has_end_tan,
    const double end_tan_in[3],
    double len_to_mm,
    const wchar_t *feat_name_w,
    ProFeature *feat_out
)
{
    if (n_pts < 2 || n_pts > EXT_MAX_THRU_3D_POINTS)
        return PRO_TK_BAD_INPUTS;
    if (closed && n_pts < 3)
        return PRO_TK_BAD_INPUTS;

    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    /* Read CSYS handle and frame to convert part coordinates (mm) into local CSYS coordinates (model units) */
    ProCsys csys_handle = NULL;
    double csys_orig[3] = {0.0, 0.0, 0.0};
    double csys_x[3] = {1.0, 0.0, 0.0};
    double csys_y[3] = {0.0, 1.0, 0.0};
    double csys_z[3] = {0.0, 0.0, 1.0};
    if (csys_item && ProCsysInit((ProMdl)solid, csys_item->id, &csys_handle) == PRO_TK_NO_ERROR && csys_handle) {
        ProGeomitemdata *gd = NULL;
        if (ProCsysDataGet(csys_handle, &gd) == PRO_TK_NO_ERROR && gd) {
            ProCsysdata *cd = PRO_CSYS_DATA(gd);
            if (cd) {
                memcpy(csys_orig, cd->origin, sizeof(csys_orig));
                memcpy(csys_x, cd->x_vector, sizeof(csys_x));
                memcpy(csys_y, cd->y_vector, sizeof(csys_y));
                memcpy(csys_z, cd->z_vector, sizeof(csys_z));
            }
            ProGeomitemdataFree(&gd);
        }
    }

    int alloc_n = n_pts + 2;
    double (*lp)[3] = (double (*)[3])calloc((size_t)alloc_n, sizeof(double[3]));
    double *t_arr = (double *)calloc((size_t)alloc_n, sizeof(double));
    double *h_arr = (double *)calloc((size_t)alloc_n, sizeof(double));
    double (*tan_arr)[3] = (double (*)[3])calloc((size_t)alloc_n, sizeof(double[3]));
    if (!lp || !t_arr || !h_arr || !tan_arr) {
        free(lp); free(t_arr); free(h_arr); free(tan_arr);
        return PRO_TK_OUT_OF_MEMORY;
    }

    for (int i = 0; i < n_pts; ++i) {
        double dx = pts_mm[i][0] * inv - csys_orig[0];
        double dy = pts_mm[i][1] * inv - csys_orig[1];
        double dz = pts_mm[i][2] * inv - csys_orig[2];
        lp[i][0] = dx * csys_x[0] + dy * csys_x[1] + dz * csys_x[2];
        lp[i][1] = dx * csys_y[0] + dy * csys_y[1] + dz * csys_y[2];
        lp[i][2] = dx * csys_z[0] + dy * csys_z[1] + dz * csys_z[2];
    }

    int uniq_n = n_pts;
    if (closed) {
        double cd = sqrt(
            (lp[uniq_n - 1][0] - lp[0][0]) * (lp[uniq_n - 1][0] - lp[0][0]) +
            (lp[uniq_n - 1][1] - lp[0][1]) * (lp[uniq_n - 1][1] - lp[0][1]) +
            (lp[uniq_n - 1][2] - lp[0][2]) * (lp[uniq_n - 1][2] - lp[0][2])
        );
        if (cd < 1e-6)
            --uniq_n;
        if (uniq_n < 3) {
            free(lp); free(t_arr); free(h_arr); free(tan_arr);
            return PRO_TK_BAD_INPUTS;
        }
        lp[uniq_n][0] = lp[0][0];
        lp[uniq_n][1] = lp[0][1];
        lp[uniq_n][2] = lp[0][2];
    }

    int m_pts = closed ? (uniq_n + 1) : uniq_n;
    int m = m_pts - 1;
    t_arr[0] = 0.0;
    for (int i = 0; i < m; ++i) {
        double dx = lp[i + 1][0] - lp[i][0];
        double dy = lp[i + 1][1] - lp[i][1];
        double dz = lp[i + 1][2] - lp[i][2];
        double d = sqrt(dx * dx + dy * dy + dz * dz);
        if (d < 1e-7) {
            free(lp); free(t_arr); free(h_arr); free(tan_arr);
            return PRO_TK_BAD_INPUTS;
        }
        h_arr[i] = d;
        t_arr[i + 1] = t_arr[i] + d;
    }

    ProCurvedata *crv_data = NULL;
    ProError st = ProCurvedataAlloc(&crv_data);

    if (st == PRO_TK_NO_ERROR && linear_interp) {
        /* Exact degree-1 B-spline polyline with standard end-knot multiplicity (degree + 1 = 2) */
        int num_knots = m_pts + 2;
        double *knots = NULL;
        ProPoint3d *cpts = NULL;
        st = ProArrayAlloc(num_knots, sizeof(double), 1, (ProArray *)&knots);
        if (st == PRO_TK_NO_ERROR)
            st = ProArrayAlloc(m_pts, sizeof(ProPoint3d), 1, (ProArray *)&cpts);
        if (st == PRO_TK_NO_ERROR) {
            double total = t_arr[m];
            knots[0] = 0.0;
            for (int i = 0; i < m_pts; ++i) {
                knots[i + 1] = t_arr[i] / total;
                cpts[i][0] = lp[i][0];
                cpts[i][1] = lp[i][1];
                cpts[i][2] = lp[i][2];
            }
            knots[m_pts + 1] = 1.0;
            st = ProBsplinedataInit(1, knots, NULL, cpts, num_knots, m_pts, crv_data);
        }
        if (st != PRO_TK_NO_ERROR) {
            if (knots) ProArrayFree((ProArray *)&knots);
            if (cpts) ProArrayFree((ProArray *)&cpts);
        }
    } else if (st == PRO_TK_NO_ERROR) {
        /* Exact C2 cubic Hermite spline (periodic when closed=true; clamped/natural when open) */
        double s_tan_local[3] = {0}, e_tan_local[3] = {0};
        if (has_start_tan) {
            double nrm = sqrt(start_tan_in[0] * start_tan_in[0] +
                              start_tan_in[1] * start_tan_in[1] +
                              start_tan_in[2] * start_tan_in[2]);
            if (nrm < 1e-12) {
                st = PRO_TK_BAD_INPUTS;
            } else {
                double ux = start_tan_in[0] / nrm, uy = start_tan_in[1] / nrm, uz = start_tan_in[2] / nrm;
                s_tan_local[0] = ux * csys_x[0] + uy * csys_x[1] + uz * csys_x[2];
                s_tan_local[1] = ux * csys_y[0] + uy * csys_y[1] + uz * csys_y[2];
                s_tan_local[2] = ux * csys_z[0] + uy * csys_z[1] + uz * csys_z[2];
            }
        }
        if (st == PRO_TK_NO_ERROR && has_end_tan) {
            double nrm = sqrt(end_tan_in[0] * end_tan_in[0] +
                              end_tan_in[1] * end_tan_in[1] +
                              end_tan_in[2] * end_tan_in[2]);
            if (nrm < 1e-12) {
                st = PRO_TK_BAD_INPUTS;
            } else {
                double ux = end_tan_in[0] / nrm, uy = end_tan_in[1] / nrm, uz = end_tan_in[2] / nrm;
                e_tan_local[0] = ux * csys_x[0] + uy * csys_x[1] + uz * csys_x[2];
                e_tan_local[1] = ux * csys_y[0] + uy * csys_y[1] + uz * csys_y[2];
                e_tan_local[2] = ux * csys_z[0] + uy * csys_z[1] + uz * csys_z[2];
            }
        }

        if (st == PRO_TK_NO_ERROR && closed) {
            double *a = (double *)calloc((size_t)uniq_n, sizeof(double));
            double *b = (double *)calloc((size_t)uniq_n, sizeof(double));
            double *c = (double *)calloc((size_t)uniq_n, sizeof(double));
            double *rhs = (double *)calloc((size_t)uniq_n, sizeof(double));
            double *sol = (double *)calloc((size_t)uniq_n, sizeof(double));
            if (!a || !b || !c || !rhs || !sol) {
                st = PRO_TK_OUT_OF_MEMORY;
            } else {
                for (int i = 0; i < uniq_n; ++i) {
                    int prev = (i - 1 + uniq_n) % uniq_n;
                    double hp = h_arr[prev];
                    double hn = h_arr[i];
                    a[i] = 1.0 / hp;
                    b[i] = 2.0 * (1.0 / hp + 1.0 / hn);
                    c[i] = 1.0 / hn;
                }
                for (int ax = 0; ax < 3 && st == PRO_TK_NO_ERROR; ++ax) {
                    for (int i = 0; i < uniq_n; ++i) {
                        int prev = (i - 1 + uniq_n) % uniq_n;
                        int next = (i + 1) % uniq_n;
                        double hp = h_arr[prev];
                        double hn = h_arr[i];
                        rhs[i] = 3.0 * ((lp[i][ax] - lp[prev][ax]) / (hp * hp) +
                                        (lp[next][ax] - lp[i][ax]) / (hn * hn));
                    }
                    if (!ext_solve_cyclic_tridiag(uniq_n, a, b, c, rhs, sol)) {
                        st = PRO_TK_GENERAL_ERROR;
                    } else {
                        for (int i = 0; i < uniq_n; ++i)
                            tan_arr[i][ax] = sol[i];
                        tan_arr[uniq_n][ax] = sol[0];
                    }
                }
            }
            free(a); free(b); free(c); free(rhs); free(sol);
        } else if (st == PRO_TK_NO_ERROR) {
            if (m_pts == 2 && !has_start_tan && !has_end_tan) {
                for (int ax = 0; ax < 3; ++ax) {
                    double v = (lp[1][ax] - lp[0][ax]) / h_arr[0];
                    tan_arr[0][ax] = v;
                    tan_arr[1][ax] = v;
                }
            } else {
                double *a = (double *)calloc((size_t)m_pts, sizeof(double));
                double *b = (double *)calloc((size_t)m_pts, sizeof(double));
                double *c = (double *)calloc((size_t)m_pts, sizeof(double));
                double *rhs = (double *)calloc((size_t)m_pts, sizeof(double));
                double *sol = (double *)calloc((size_t)m_pts, sizeof(double));
                if (!a || !b || !c || !rhs || !sol) {
                    st = PRO_TK_OUT_OF_MEMORY;
                } else {
                    if (has_start_tan) {
                        a[0] = 0.0; b[0] = 1.0; c[0] = 0.0;
                    } else {
                        a[0] = 0.0; b[0] = 2.0; c[0] = 1.0;
                    }
                    for (int i = 1; i < m_pts - 1; ++i) {
                        double hp = h_arr[i - 1];
                        double hn = h_arr[i];
                        a[i] = 1.0 / hp;
                        b[i] = 2.0 * (1.0 / hp + 1.0 / hn);
                        c[i] = 1.0 / hn;
                    }
                    if (has_end_tan) {
                        a[m_pts - 1] = 0.0; b[m_pts - 1] = 1.0; c[m_pts - 1] = 0.0;
                    } else {
                        a[m_pts - 1] = 1.0; b[m_pts - 1] = 2.0; c[m_pts - 1] = 0.0;
                    }
                    for (int ax = 0; ax < 3 && st == PRO_TK_NO_ERROR; ++ax) {
                        rhs[0] = has_start_tan
                            ? s_tan_local[ax]
                            : 3.0 * (lp[1][ax] - lp[0][ax]) / h_arr[0];
                        for (int i = 1; i < m_pts - 1; ++i) {
                            double hp = h_arr[i - 1];
                            double hn = h_arr[i];
                            rhs[i] = 3.0 * ((lp[i][ax] - lp[i - 1][ax]) / (hp * hp) +
                                            (lp[i + 1][ax] - lp[i][ax]) / (hn * hn));
                        }
                        rhs[m_pts - 1] = has_end_tan
                            ? e_tan_local[ax]
                            : 3.0 * (lp[m_pts - 1][ax] - lp[m_pts - 2][ax]) / h_arr[m_pts - 2];
                        if (!ext_solve_tridiag(m_pts, a, b, c, rhs, sol)) {
                            st = PRO_TK_GENERAL_ERROR;
                        } else {
                            for (int i = 0; i < m_pts; ++i)
                                tan_arr[i][ax] = sol[i];
                        }
                    }
                }
                free(a); free(b); free(c); free(rhs); free(sol);
            }
        }

        if (st == PRO_TK_NO_ERROR) {
            double *par_pro = NULL;
            ProPoint3d *pnt_pro = NULL;
            ProPoint3d *tan_pro = NULL;
            st = ProArrayAlloc(m_pts, sizeof(double), 1, (ProArray *)&par_pro);
            if (st == PRO_TK_NO_ERROR)
                st = ProArrayAlloc(m_pts, sizeof(ProPoint3d), 1, (ProArray *)&pnt_pro);
            if (st == PRO_TK_NO_ERROR)
                st = ProArrayAlloc(m_pts, sizeof(ProPoint3d), 1, (ProArray *)&tan_pro);
            if (st == PRO_TK_NO_ERROR) {
                for (int i = 0; i < m_pts; ++i) {
                    par_pro[i] = t_arr[i];
                    pnt_pro[i][0] = lp[i][0];
                    pnt_pro[i][1] = lp[i][1];
                    pnt_pro[i][2] = lp[i][2];
                    tan_pro[i][0] = tan_arr[i][0];
                    tan_pro[i][1] = tan_arr[i][1];
                    tan_pro[i][2] = tan_arr[i][2];
                }
                st = ProSplinedataInit(par_pro, pnt_pro, tan_pro, m_pts, crv_data);
            }
            if (st != PRO_TK_NO_ERROR) {
                if (par_pro) ProArrayFree((ProArray *)&par_pro);
                if (pnt_pro) ProArrayFree((ProArray *)&pnt_pro);
                if (tan_pro) ProArrayFree((ProArray *)&tan_pro);
            }
        }
    }

    ProIntfData *intf_data = NULL;
    ProDatumdata *datum_data = NULL;
    if (st == PRO_TK_NO_ERROR) st = ProIntfDataAlloc(&intf_data);
    if (st == PRO_TK_NO_ERROR) st = ProDatumdataAlloc(&datum_data);
    if (st == PRO_TK_NO_ERROR) {
        ProDatumobject dobj;
        memset(&dobj, 0, sizeof(dobj));
        st = ProDatumCurvedataInit(crv_data, &dobj);
        if (st == PRO_TK_BSPL_MULTI_INNER_KNOTS)
            st = PRO_TK_NO_ERROR;
        if (st == PRO_TK_NO_ERROR) {
            ProName dname = L"CRV_THRU_PTS";
            if (feat_name_w && feat_name_w[0])
                wcsncpy_s(dname, PRO_NAME_SIZE, feat_name_w, _TRUNCATE);
            st = ProDatumdataInit(1, PRO_CURVE, dname, &dobj, datum_data);
        }
        if (st == PRO_TK_NO_ERROR)
            st = ProIntfDataDatumAppend(intf_data, datum_data);
    }

    if (st == PRO_TK_NO_ERROR) {
        ProIntfDataSource src;
        memset(&src, 0, sizeof(src));
        st = ProIntfDataSourceInit(PRO_INTF_NEUTRAL, (void *)intf_data, &src);
        if (st == PRO_TK_NO_ERROR) {
            ProImportfeatAttr attr;
            memset(&attr, 0, sizeof(attr));
            attr.body_use_opt = PRO_IMPORT_BODY_USE_DEFAULT;
            memset(feat_out, 0, sizeof(*feat_out));
            st = ProImportfeatCreate(solid, &src, csys_handle, &attr, feat_out);
            if (st == PRO_TK_NO_ERROR && feat_name_w && feat_name_w[0]) {
                ProModelitemNameSet((ProModelitem *)feat_out, (wchar_t *)feat_name_w);
            }
            ProIntfDataSourceClean(&src);
        }
    }

    if (intf_data)
        ProIntfDataFree(intf_data);
    else if (datum_data)
        ProDatumdataFree(datum_data);
    else if (crv_data)
        ProCurvedataFree(crv_data);

    free(lp);
    free(t_arr);
    free(h_arr);
    free(tan_arr);
    return st;
}

static void op_datum_curve_3d_points(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *method_str = "thru_points";
    jobj_get_string(req, "method", &method_str);
    int use_equation = 0;
    if (strcmp(method_str, "equation") == 0) use_equation = 1;
    else if (strcmp(method_str, "thru_points") != 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "method must be 'thru_points' or 'equation'.");
        return;
    }

    int max_pts = use_equation ? EXT_MAX_3D_POINTS : EXT_MAX_THRU_3D_POINTS;
    const jval_t *pts_val = jobj_get(req, "points_mm");
    if (!pts_val || pts_val->type != J_ARRAY || pts_val->u.array.count < 2 || (int)pts_val->u.array.count > max_pts) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       use_equation
                           ? "datum_curve_3d_points (method='equation') requires points_mm with 2..64 3D points."
                           : "datum_curve_3d_points (method='thru_points') requires points_mm with 2..2048 3D points.");
        return;
    }
    int n_pts = (int)pts_val->u.array.count;
    double (*pts_mm)[3] = (double (*)[3])calloc((size_t)n_pts, sizeof(double[3]));
    if (!pts_mm) {
        ext_emit_error("memory", PRO_TK_OUT_OF_MEMORY, 0, "Out of memory allocating 3D curve points.");
        return;
    }
    for (int i = 0; i < n_pts; ++i) {
        if (!ext_parse_point3(pts_val->u.array.items[i], pts_mm[i])) {
            free(pts_mm);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Every entry in points_mm must be [x, y, z].");
            return;
        }
        if (i > 0) {
            double d = sqrt(
                (pts_mm[i][0] - pts_mm[i - 1][0]) * (pts_mm[i][0] - pts_mm[i - 1][0]) +
                (pts_mm[i][1] - pts_mm[i - 1][1]) * (pts_mm[i][1] - pts_mm[i - 1][1]) +
                (pts_mm[i][2] - pts_mm[i - 1][2]) * (pts_mm[i][2] - pts_mm[i - 1][2])
            );
            if (d < 1e-6) {
                free(pts_mm);
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Consecutive 3D points must be distinct.");
                return;
            }
        }
    }

    int closed = 0;
    jobj_get_bool(req, "closed", &closed);
    if (closed && n_pts < 3) {
        free(pts_mm);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Closed 3D curve requires at least 3 distinct points.");
        return;
    }

    const char *interp_str = "spline";
    jobj_get_string(req, "interpolation", &interp_str);
    int linear_interp = 0;
    if (strcmp(interp_str, "polyline") == 0) linear_interp = 1;
    else if (strcmp(interp_str, "spline") != 0) {
        free(pts_mm);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "interpolation must be 'spline' or 'polyline'.");
        return;
    }

    int has_start_tan = 0, has_end_tan = 0;
    double start_tan[3] = {0}, end_tan[3] = {0};
    const jval_t *st_val = jobj_get(req, "start_tangent");
    if (st_val && st_val->type != J_NULL) {
        if (!ext_parse_point3(st_val, start_tan) ||
            sqrt(start_tan[0] * start_tan[0] + start_tan[1] * start_tan[1] + start_tan[2] * start_tan[2]) < 1e-9) {
            free(pts_mm);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "start_tangent must be a nonzero 3D vector [tx, ty, tz].");
            return;
        }
        has_start_tan = 1;
    }
    const jval_t *et_val = jobj_get(req, "end_tangent");
    if (et_val && et_val->type != J_NULL) {
        if (!ext_parse_point3(et_val, end_tan) ||
            sqrt(end_tan[0] * end_tan[0] + end_tan[1] * end_tan[1] + end_tan[2] * end_tan[2]) < 1e-9) {
            free(pts_mm);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "end_tangent must be a nonzero 3D vector [tx, ty, tz].");
            return;
        }
        has_end_tan = 1;
    }
    if ((has_start_tan || has_end_tan) && closed) {
        free(pts_mm);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "start_tangent / end_tangent cannot be used when closed=true.");
        return;
    }
    if ((has_start_tan || has_end_tan) && (use_equation || linear_interp)) {
        free(pts_mm);
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "start_tangent / end_tangent require method='thru_points' and interpolation='spline'.");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            free(pts_mm);
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid datum curve name.");
            return;
        }
    }

    ProModelitem csys_item;
    if (ext_resolve_csys(solid, req, "csys_id", "csys_name", &csys_item) != PRO_TK_NO_ERROR) {
        free(pts_mm);
        ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Part has no reference CSYS for 3D datum curve.");
        return;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        free(pts_mm);
        ext_emit_error("preflight", st, 0, "Could not read solid volume before datum_curve_3d_points.");
        return;
    }

    ProFeature feat;
    ProErrorlist errors = {0};
    if (use_equation) {
        st = ext_create_curve_3d_points_internal(
            solid, &csys_item, pts_mm, n_pts, closed, linear_interp,
            len_to_mm, feat_name_w[0] ? feat_name_w : NULL, &feat, &errors
        );
    } else {
        st = ext_create_curve_3d_thru_points_native(
            solid, &csys_item, pts_mm, n_pts, closed, linear_interp,
            has_start_tan, start_tan, has_end_tan, end_tan,
            len_to_mm, feat_name_w[0] ? feat_name_w : NULL, &feat
        );
    }
    free(pts_mm);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("datum_curve_3d_points", st, 0, "Failed to create 3D datum curve through points.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    ProModelitem curve_item;
    int curve_id = -1;
    if (ext_get_feature_first_geom(&feat, PRO_CURVE, &curve_item))
        curve_id = curve_item.id;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "curve_id", &first); jb_int(&out, curve_id);
    jb_key(&out, "method", &first); jb_str(&out, method_str);
    jb_key(&out, "point_count", &first); jb_int(&out, n_pts);
    jb_key(&out, "closed", &first); jb_bool(&out, closed);
    jb_key(&out, "interpolation", &first); jb_str(&out, interp_str);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                          OP: shell_feature                                */
/* ========================================================================= */

static int ext_parse_id_array(const jval_t *arr, int *out_ids, int max_count, int *out_count)
{
    if (!arr || arr->type != J_ARRAY || (int)arr->u.array.count > max_count) return 0;
    int n = (int)arr->u.array.count;
    for (int i = 0; i < n; ++i) {
        int id = -1;
        if (!jval_as_int(arr->u.array.items[i], &id) || id < 0) return 0;
        for (int j = 0; j < i; ++j) {
            if (out_ids[j] == id) return 0;
        }
        out_ids[i] = id;
    }
    *out_count = n;
    return 1;
}

static void op_shell_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    double thickness_mm = 0.0;
    if (!jobj_get_double(req, "thickness_mm", &thickness_mm) || !isfinite(thickness_mm) || thickness_mm <= 1e-6) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "shell_feature requires positive thickness_mm.");
        return;
    }

    int flip = 0;
    jobj_get_bool(req, "flip", &flip);
    const char *dir_str = NULL;
    if (jobj_get_string(req, "direction", &dir_str)) {
        if (strcmp(dir_str, "outside") == 0) flip = 1;
        else if (strcmp(dir_str, "inside") == 0) flip = 0;
        else {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "shell_feature direction must be 'inside' or 'outside'.");
            return;
        }
    }

    int remove_ids[EXT_MAX_SURFACES];
    int remove_count = 0;
    const jval_t *rem_val = jobj_get(req, "remove_surface_ids");
    if (rem_val && rem_val->type != J_NULL) {
        if (!ext_parse_id_array(rem_val, remove_ids, EXT_MAX_SURFACES, &remove_count)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "remove_surface_ids must be an array of unique non-negative surface IDs.");
            return;
        }
    }

    int excl_ids[EXT_MAX_SURFACES];
    int excl_count = 0;
    const jval_t *excl_val = jobj_get(req, "exclude_surface_ids");
    if (excl_val && excl_val->type != J_NULL) {
        if (!ext_parse_id_array(excl_val, excl_ids, EXT_MAX_SURFACES, &excl_count)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "exclude_surface_ids must be an array of unique non-negative surface IDs.");
            return;
        }
    }

    int ov_ids[EXT_MAX_SURFACES];
    double ov_thicks[EXT_MAX_SURFACES];
    int ov_count = 0;
    const jval_t *ov_val = jobj_get(req, "thickness_overrides");
    if (ov_val && ov_val->type != J_NULL) {
        if (ov_val->type != J_ARRAY || ov_val->u.array.count > EXT_MAX_SURFACES) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "thickness_overrides must be an array of {surface_id, thickness_mm}.");
            return;
        }
        for (size_t i = 0; i < ov_val->u.array.count; ++i) {
            const jval_t *item = ov_val->u.array.items[i];
            int sid = -1;
            double th = 0.0;
            if (!item || item->type != J_OBJECT ||
                !jobj_get_int(item, "surface_id", &sid) || sid < 0 ||
                !jobj_get_double(item, "thickness_mm", &th) || !isfinite(th) || th <= 1e-6) {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Each thickness_overrides item requires valid surface_id and thickness_mm > 0.");
                return;
            }
            for (int r = 0; r < remove_count; ++r) {
                if (remove_ids[r] == sid) {
                    ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "A surface in thickness_overrides cannot also be in remove_surface_ids.");
                    return;
                }
            }
            for (int j = 0; j < ov_count; ++j) {
                if (ov_ids[j] == sid) {
                    ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Duplicate surface_id in thickness_overrides.");
                    return;
                }
            }
            ov_ids[ov_count] = sid;
            ov_thicks[ov_count] = th;
            ++ov_count;
        }
    }

    int body_id = -1;
    int has_body_id = jobj_get_int(req, "body_id", &body_id) && body_id >= 0;

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid shell feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before shell_feature.");
        return;
    }

    ProModelitem rem_items[EXT_MAX_SURFACES];
    for (int i = 0; i < remove_count; ++i) {
        if (ProModelitemInit((ProMdl)solid, remove_ids[i], PRO_SURFACE, &rem_items[i]) != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve one or more remove_surface_ids.");
            return;
        }
    }
    ProModelitem ov_items[EXT_MAX_SURFACES];
    for (int i = 0; i < ov_count; ++i) {
        if (ProModelitemInit((ProMdl)solid, ov_ids[i], PRO_SURFACE, &ov_items[i]) != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve one or more thickness_overrides surface_ids.");
            return;
        }
    }

    ProCollection excl_coll = NULL;
    if (excl_count > 0) {
        st = ext_build_surface_collection(solid, excl_ids, excl_count, &excl_coll);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "Could not resolve one or more exclude_surface_ids.");
            return;
        }
    }

    ProElement tree = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_SHELL);
    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_add_selected_body(solid, tree, has_body_id, body_id);
    if (st == PRO_TK_NO_ERROR && remove_count > 0)
        st = ext_elem_add_item_refs(tree, PRO_E_SHELL_SRF, rem_items, remove_count);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(tree, PRO_E_SHELL_THICK, thickness_mm * inv);
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(tree, PRO_E_SHELL_FLIP, flip ? PRO_SHELL_OUTSIDE : PRO_SHELL_INSIDE);
    }
    if (st == PRO_TK_NO_ERROR && excl_coll) {
        ProElement excl_elem = NULL;
        st = ProElementAlloc(PRO_E_STD_SURF_COLLECTION_APPL, &excl_elem);
        if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(excl_elem, excl_coll);
        if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(tree, NULL, excl_elem);
        if (st != PRO_TK_NO_ERROR && excl_elem) ProElementFree(&excl_elem);
    }
    if (st == PRO_TK_NO_ERROR && ov_count > 0) {
        ProElement locl_list = NULL;
        st = ext_elem_add_compound(tree, PRO_E_ST_SHELL_LOCL_LIST, &locl_list);
        for (int i = 0; st == PRO_TK_NO_ERROR && i < ov_count; ++i) {
            ProElement cmpd = NULL;
            st = ext_elem_add_compound(locl_list, PRO_E_ST_SHELL_LOCL_CMPD, &cmpd);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(cmpd, PRO_E_ST_SHELL_SPEC_SRF, &ov_items[i]);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(cmpd, PRO_E_ST_SHELL_SPEC_THCK, ov_thicks[i] * inv);
        }
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);
    if (excl_coll) ProCollectionFree(&excl_coll);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("shell_create", st, 0, "Failed to create shell feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 1, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "thickness_mm", &first); jb_double(&out, thickness_mm);
    jb_key(&out, "direction", &first); jb_str(&out, flip ? "outside" : "inside");
    jb_key(&out, "removed_surface_count", &first); jb_int(&out, remove_count);
    jb_key(&out, "override_count", &first); jb_int(&out, ov_count);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                          OP: draft_feature                                */
/* ========================================================================= */

static void op_draft_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int surf_ids[EXT_MAX_SURFACES];
    int surf_count = 0;
    if (!ext_parse_id_array(jobj_get(req, "surface_ids"), surf_ids, EXT_MAX_SURFACES, &surf_count) || surf_count == 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "draft_feature requires a non-empty list of unique surface_ids.");
        return;
    }

    double angle_deg = 0.0;
    if (!jobj_get_double(req, "angle_deg", &angle_deg) || !isfinite(angle_deg) ||
        fabs(angle_deg) < 1e-4 || angle_deg < -30.0 || angle_deg > 30.0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "draft_feature requires nonzero angle_deg within [-30, 30].");
        return;
    }

    int split_at_neutral = 0;
    jobj_get_bool(req, "split_at_neutral", &split_at_neutral);
    double angle_side2_deg = 0.0;
    int has_side2 = jobj_get_double(req, "angle_side2_deg", &angle_side2_deg);
    if (has_side2) {
        if (!isfinite(angle_side2_deg) || angle_side2_deg < -30.0 || angle_side2_deg > 30.0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "angle_side2_deg must be within [-30, 30].");
            return;
        }
        split_at_neutral = 1;
    }

    int flip_pull = 0;
    jobj_get_bool(req, "flip_pull", &flip_pull);
    int include_tangent = 0;
    jobj_get_bool(req, "include_tangent", &include_tangent);

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid draft feature name.");
            return;
        }
        has_name = 1;
    }

    ProModelitem neutral_plane;
    st = ext_resolve_planar_ref(solid, jobj_get(req, "neutral_plane"), &neutral_plane);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve neutral_plane reference for draft_feature.");
        return;
    }

    ProModelitem pull_ref = neutral_plane;
    const jval_t *pull_val = jobj_get(req, "pull_direction");
    if (pull_val && pull_val->type != J_NULL) {
        st = ext_resolve_direction_ref(solid, pull_val, &pull_ref);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "Could not resolve pull_direction reference for draft_feature.");
            return;
        }
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before draft_feature.");
        return;
    }

    ProCollection surf_coll = NULL;
    st = ext_build_surface_collection(solid, surf_ids, surf_count, &surf_coll);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve one or more surface_ids for draft_feature.");
        return;
    }

    ProElement tree = NULL, srf_elem = NULL, dir_comp = NULL, side1 = NULL, angles1 = NULL, side2 = NULL, angles2 = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DRAFT);
    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_DRAFT_TWEAK_OR_INTERSEC, PRO_DRAFT_UI_TWEAK);
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(tree, PRO_E_DRAFT_SPLIT,
                              split_at_neutral ? PRO_DRAFT_UI_SPLIT_NEUT : PRO_DRAFT_UI_SPLIT_NONE);
    }
    if (st == PRO_TK_NO_ERROR) {
        st = ProElementAlloc(PRO_E_STD_SURF_COLLECTION_APPL, &srf_elem);
        if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(srf_elem, surf_coll);
        if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(tree, NULL, srf_elem);
        if (st != PRO_TK_NO_ERROR && srf_elem) ProElementFree(&srf_elem);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DIRECTION_COMPOUND, &dir_comp);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(dir_comp, PRO_E_DIRECTION_REFERENCE, &pull_ref);
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(dir_comp, PRO_E_DIRECTION_FLIP,
                              flip_pull ? PRO_DIRECTION_FLIP_AGAINST : PRO_DIRECTION_FLIP_ALONG);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_DRAFT_CONSTANT_OR_VARIABLE, PRO_DRAFT_UI_CONSTANT);
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(tree, PRO_E_DRAFT_INCLUDE_TANGENT,
                              include_tangent ? PRO_DRAFT_UI_INC_TANG : PRO_DRAFT_UI_NOT_INC_TANG);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DRAFT_SIDE_1, &side1);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(side1, PRO_E_DRAFT_NEUTRAL_OBJECT_TYPE_1, PRO_DRAFT_UI_PLANE);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(side1, PRO_E_DRAFT_NEUTRAL_PLANE_1, &neutral_plane);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(side1, PRO_E_DRAFT_DEPENDENT_1, PRO_DRAFT_UI_INDEPENDENT);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(side1, PRO_E_DRAFT_ANGLE_1, angle_deg);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(side1, PRO_E_DRAFT_ANGLES, &angles1);

    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_compound(tree, PRO_E_DRAFT_SIDE_2, &side2);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(side2, PRO_E_DRAFT_NEUTRAL_OBJECT_TYPE_2, PRO_DRAFT_UI_NO_NEUT);
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_add_int(side2, PRO_E_DRAFT_DEPENDENT_2,
                                  (split_at_neutral && !has_side2) ? PRO_DRAFT_UI_DEPENDENT : PRO_DRAFT_UI_INDEPENDENT);
        }
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_add_double(side2, PRO_E_DRAFT_ANGLE_2, (split_at_neutral && has_side2) ? angle_side2_deg : 0.0);
        }
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(side2, PRO_E_DRAFT_ANGLES, &angles2);
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);
    if (surf_coll) ProCollectionFree(&surf_coll);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("draft_create", st, 0, "Failed to create draft feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 1, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "angle_deg", &first); jb_double(&out, angle_deg);
    jb_key(&out, "surface_count", &first); jb_int(&out, surf_count);
    jb_key(&out, "split_at_neutral", &first); jb_bool(&out, split_at_neutral);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                           OP: rib_feature                                 */
/* ========================================================================= */

static void op_rib_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *rib_type = "profile";
    jobj_get_string(req, "rib_type", &rib_type);
    int is_traj = 0;
    if (strcmp(rib_type, "trajectory") == 0) is_traj = 1;
    else if (strcmp(rib_type, "profile") != 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "rib_type must be 'profile' or 'trajectory'.");
        return;
    }

    double thickness_mm = 0.0;
    if (!jobj_get_double(req, "thickness_mm", &thickness_mm) || !isfinite(thickness_mm) || thickness_mm <= 1e-6) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "rib_feature requires positive thickness_mm.");
        return;
    }

    const char *side_str = "symmetric";
    if (!jobj_get_string(req, "side", &side_str))
        jobj_get_string(req, "side_option", &side_str);
    ProRibSideOption rib_side = PRO_RIB_SYMMETRIC;
    ProExtMatlSide thin_side = PRO_EXT_MATERIAL_BOTH_SIDES;
    if (strcmp(side_str, "side_one") == 0) {
        rib_side = PRO_RIB_SIDE_ONE;
        thin_side = PRO_EXT_MATERIAL_SIDE_ONE;
    } else if (strcmp(side_str, "side_two") == 0) {
        rib_side = PRO_RIB_SIDE_TWO;
        thin_side = PRO_EXT_MATERIAL_SIDE_TWO;
    } else if (strcmp(side_str, "symmetric") != 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "side_option must be 'symmetric', 'side_one', or 'side_two'.");
        return;
    }

    int flip_mat = 0;
    jobj_get_bool(req, "flip", &flip_mat);
    jobj_get_bool(req, "flip_material_side", &flip_mat);

    double depth_mm = 0.0;
    int has_depth = jobj_get_double(req, "depth_mm", &depth_mm);
    if (has_depth && (!isfinite(depth_mm) || depth_mm <= 1e-6)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "depth_mm must be positive when supplied.");
        return;
    }
    double draft_deg = 0.0;
    int has_draft = jobj_get_double(req, "draft_angle_deg", &draft_deg);
    if (has_draft && (!isfinite(draft_deg) || draft_deg < -30.0 || draft_deg > 30.0)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "draft_angle_deg must be within [-30, 30].");
        return;
    }

    int body_id = -1;
    int has_body_id = jobj_get_int(req, "body_id", &body_id) && body_id >= 0;

    const char *view_dir_str = "side_one";
    jobj_get_string(req, "view_dir", &view_dir_str);
    ProSecViewDirType view_dir = (strcmp(view_dir_str, "side_two") == 0)
        ? PRO_SEC_VIEW_DIR_SIDE_TWO : PRO_SEC_VIEW_DIR_SIDE_ONE;

    const char *orient_dir_str = "right";
    jobj_get_string(req, "orient_dir", &orient_dir_str);
    ProSecOrientDirType orient_dir = PRO_SEC_ORIENT_DIR_RIGHT;
    if (strcmp(orient_dir_str, "left") == 0) orient_dir = PRO_SEC_ORIENT_DIR_LEFT;
    else if (strcmp(orient_dir_str, "up") == 0) orient_dir = PRO_SEC_ORIENT_DIR_UP;
    else if (strcmp(orient_dir_str, "down") == 0) orient_dir = PRO_SEC_ORIENT_DIR_DOWN;

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid rib feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    const jval_t *sec_json = jobj_get(req, "section");
    const char *sec_err = "Invalid rib section.";
    if (!ext_validate_section_json(sec_json, len_to_mm, 0 /* open loops allowed for ribs */, &sec_err)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, sec_err);
        return;
    }

    ProModelitem sketch_plane;
    st = ext_resolve_planar_ref(solid, jobj_get(req, "sketch_plane"), &sketch_plane);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve sketch_plane for rib_feature.");
        return;
    }

    ProModelitem orient_ref, second_perp;
    int has_second_perp = 0;
    const jval_t *orient_val = jobj_get(req, "orient_ref");
    if (orient_val && orient_val->type != J_NULL) {
        st = ext_resolve_orient_ref(solid, orient_val, &orient_ref);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "Could not resolve orient_ref for rib_feature.");
            return;
        }
        has_second_perp = ext_find_second_perp_plane(solid, &sketch_plane, &orient_ref, &second_perp);
    } else if (!ext_auto_select_orient_plane(solid, &sketch_plane, &orient_ref, &second_perp, &has_second_perp)) {
        ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not auto-select orient_ref for rib_feature.");
        return;
    }

    ProSectionShape pre_shape = PRO_SECSHAPE_EMPTY;
    char sec_diag[768] = {0};
    st = ext_prevalidate_section_2d(sec_json, len_to_mm, 0, &pre_shape, sec_diag, sizeof(sec_diag));
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("section", st, 0, sec_diag[0] ? sec_diag : "Rib 2D section failed validation.");
        return;
    }

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before rib_feature.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};

    if (!is_traj) {
        /* Profile Rib via ProRib.h (PRO_FEAT_RIB) */
        ProElement init_tree = NULL, rib_sec_comp = NULL, sec_elem = NULL, setup_plane = NULL;
        st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_RIB);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_FORM, PRO_EXTRUDE);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_add_selected_body(solid, init_tree, has_body_id, body_id);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(init_tree, PRO_E_RIB_SECTION_COMP, &rib_sec_comp);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(rib_sec_comp, PRO_E_STD_SECTION, &sec_elem);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(sec_elem, PRO_E_STD_SEC_SETUP_PLANE, &setup_plane);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE, &sketch_plane);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_VIEW_DIR, (int)view_dir);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_DIR, (int)orient_dir);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_REF, &orient_ref);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(init_tree, PRO_E_RIB_THICKNESS, thickness_mm * inv);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_RIB_SIDE_OPTS, (int)rib_side);

        if (st == PRO_TK_NO_ERROR)
            st = ext_create_feature(solid, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, &feat, &errors);
        if (init_tree) ProElementFree(&init_tree);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error_ex("rib_init", st, 0, "Failed to initialize profile rib feature.", &errors, -1, NULL, 0);
            return;
        }

        ProElement ext_tree = NULL;
        st = ProFeatureElemtreeExtract(&feat, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
        if (st != PRO_TK_NO_ERROR || !ext_tree) {
            ext_delete_feature_silent(solid, feat.id);
            ext_emit_error("rib_extract", st, 0, "Failed to extract element tree for incomplete rib.");
            return;
        }

        ProElement rcomp = NULL;
        ProSection alloc_sec = NULL;
        st = ext_elem_get_or_add_compound(ext_tree, PRO_E_RIB_SECTION_COMP, &rcomp);
        if (st == PRO_TK_NO_ERROR) {
            st = ext_populate_feature_section(
                rcomp, sec_json, len_to_mm, 0,
                &orient_ref, has_second_perp, &second_perp,
                &alloc_sec, NULL, NULL, sec_diag, sizeof(sec_diag)
            );
        }
        /* Per ProRib.h Note-6: PRO_E_STD_MATRLSIDE must be set AFTER PRO_E_STD_SECTION is defined */
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_set_or_add_int(rcomp, PRO_E_STD_MATRLSIDE,
                                         flip_mat ? PRO_RIB_SEC_SIDE_TWO : PRO_RIB_SEC_SIDE_ONE);
        }
        if (st == PRO_TK_NO_ERROR)
            st = ext_elem_set_or_add_double(ext_tree, PRO_E_RIB_THICKNESS, thickness_mm * inv);
        if (st == PRO_TK_NO_ERROR)
            st = ext_elem_set_or_add_int(ext_tree, PRO_E_RIB_SIDE_OPTS, (int)rib_side);

        memset(&errors, 0, sizeof(errors));
        if (st == PRO_TK_NO_ERROR)
            st = ext_redefine_feature(&feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);

        if (alloc_sec) ProSectionFree(&alloc_sec);
        ProFeatureElemtreeFree(&feat, ext_tree);
        if (st != PRO_TK_NO_ERROR) {
            ext_delete_feature_silent(solid, feat.id);
            ext_emit_error_ex("rib_create", st, 0,
                              sec_diag[0] ? sec_diag : "Failed to complete profile rib feature.",
                              &errors, -1, NULL, 0);
            return;
        }
    } else {
        /* Trajectory Rib via thin-wall protrusion extrusion (ProExtrude.h) to next surface or blind depth */
        ProElement init_tree = NULL, sec_elem = NULL, setup_plane = NULL;
        st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_PROTRUSION);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_EXT_SURF_CUT_SOLID_TYPE, PRO_EXT_FEAT_TYPE_SOLID);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_REMOVE_MATERIAL, PRO_EXT_MATERIAL_ADD);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_FORM, PRO_EXTRUDE);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEAT_FORM_IS_THIN, PRO_EXT_FEAT_FORM_THIN);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(init_tree, PRO_E_STD_SECTION, &sec_elem);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(sec_elem, PRO_E_STD_SEC_SETUP_PLANE, &setup_plane);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE, &sketch_plane);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_VIEW_DIR, (int)view_dir);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_DIR, (int)orient_dir);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_REF, &orient_ref);

        if (st == PRO_TK_NO_ERROR)
            st = ext_create_feature(solid, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, &feat, &errors);
        if (init_tree) ProElementFree(&init_tree);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error_ex("rib_init", st, 0, "Failed to initialize trajectory rib feature.", &errors, -1, NULL, 0);
            return;
        }

        ProElement ext_tree = NULL;
        st = ProFeatureElemtreeExtract(&feat, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
        if (st != PRO_TK_NO_ERROR || !ext_tree) {
            ext_delete_feature_silent(solid, feat.id);
            ext_emit_error("rib_extract", st, 0, "Failed to extract element tree for trajectory rib.");
            return;
        }

        ProSection alloc_sec = NULL;
        st = ext_populate_feature_section(
            ext_tree, sec_json, len_to_mm, 0,
            &orient_ref, has_second_perp, &second_perp,
            &alloc_sec, NULL, NULL, sec_diag, sizeof(sec_diag)
        );
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_set_or_add_int(ext_tree, PRO_E_STD_DIRECTION,
                                         flip_mat ? PRO_EXT_CR_IN_SIDE_TWO : PRO_EXT_CR_IN_SIDE_ONE);
        }
        if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(ext_tree, PRO_E_STD_MATRLSIDE, (int)thin_side);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_double(ext_tree, PRO_E_THICKNESS, thickness_mm * inv);
        if (st == PRO_TK_NO_ERROR) {
            ProElement ext_depth = NULL, df = NULL, dt = NULL;
            st = ext_elem_get_or_add_compound(ext_tree, PRO_E_STD_EXT_DEPTH, &ext_depth);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_get_or_add_compound(ext_depth, PRO_E_EXT_DEPTH_FROM, &df);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_get_or_add_compound(ext_depth, PRO_E_EXT_DEPTH_TO, &dt);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(df, PRO_E_EXT_DEPTH_FROM_TYPE, PRO_EXT_DEPTH_FROM_NONE);
            if (st == PRO_TK_NO_ERROR) {
                if (has_depth) {
                    st = ext_elem_set_or_add_int(dt, PRO_E_EXT_DEPTH_TO_TYPE, PRO_EXT_DEPTH_TO_BLIND);
                    if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_double(dt, PRO_E_EXT_DEPTH_TO_VALUE, depth_mm * inv);
                } else {
                    st = ext_elem_set_or_add_int(dt, PRO_E_EXT_DEPTH_TO_TYPE, PRO_EXT_DEPTH_TO_NEXT);
                }
            }
        }
        if (st == PRO_TK_NO_ERROR && has_draft && fabs(draft_deg) >= 1e-4) {
            ProElement drft_comp = NULL;
            st = ext_elem_get_or_add_compound(ext_tree, PRO_E_EXT_COMP_DRFT_ANG, &drft_comp);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_int(drft_comp, PRO_E_EXT_DRFT_ANG, PRO_EXT_DRFT_ANG_DRAFT);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_set_or_add_double(drft_comp, PRO_E_EXT_DRFT_ANG_VAL, draft_deg);
        }
        if (st == PRO_TK_NO_ERROR)
            st = ext_add_selected_body(solid, ext_tree, has_body_id, body_id);

        memset(&errors, 0, sizeof(errors));
        if (st == PRO_TK_NO_ERROR)
            st = ext_redefine_feature(&feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);

        if (alloc_sec) ProSectionFree(&alloc_sec);
        ProFeatureElemtreeFree(&feat, ext_tree);
        if (st != PRO_TK_NO_ERROR) {
            ext_delete_feature_silent(solid, feat.id);
            ext_emit_error_ex("rib_create", st, 0,
                              sec_diag[0] ? sec_diag : "Failed to complete trajectory rib feature.",
                              &errors, -1, NULL, 0);
            return;
        }
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 1, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "rib_type", &first); jb_str(&out, rib_type);
    jb_key(&out, "thickness_mm", &first); jb_double(&out, thickness_mm);
    jb_key(&out, "side_option", &first); jb_str(&out, side_str);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                          OP: mirror_feature                               */
/* ========================================================================= */

static void op_mirror_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    ProModelitem mirror_plane;
    st = ext_resolve_planar_ref(solid, jobj_get(req, "mirror_plane"), &mirror_plane);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve mirror_plane reference.");
        return;
    }

    int mirror_part = 0;
    const char *mirror_type_str = NULL;
    if (jobj_get_string(req, "mirror_type", &mirror_type_str)) {
        if (strcmp(mirror_type_str, "part") == 0) {
            mirror_part = 1;
        } else if (strcmp(mirror_type_str, "features") != 0 && strcmp(mirror_type_str, "geometry") != 0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "mirror_type must be 'part', 'features', or 'geometry'.");
            return;
        }
    } else {
        jobj_get_bool(req, "mirror_part", &mirror_part);
    }

    int keep_original = 1;
    jobj_get_bool(req, "keep_original", &keep_original);
    int hide_orig = 0;
    if (jobj_get_bool(req, "hide_original", &hide_orig))
        keep_original = !hide_orig;
    int attach_geom = 1;
    jobj_get_bool(req, "attach_geometry", &attach_geom);

    int feat_ids[EXT_MAX_FEATURES];
    int feat_count = 0;
    const jval_t *fids_val = jobj_get(req, "feature_ids");
    if (fids_val && fids_val->type != J_NULL) {
        if (!ext_parse_id_array(fids_val, feat_ids, EXT_MAX_FEATURES, &feat_count) || feat_count == 0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "feature_ids must be a non-empty array of unique feature IDs.");
            return;
        }
    }

    int surf_ids[EXT_MAX_SURFACES], curve_ids[EXT_MAX_SURFACES], quilt_ids[EXT_MAX_SURFACES];
    int surf_count = 0, curve_count = 0, quilt_count = 0;
    const jval_t *sids_val = jobj_get(req, "surface_ids");
    if (sids_val && sids_val->type != J_NULL) {
        if (!ext_parse_id_array(sids_val, surf_ids, EXT_MAX_SURFACES, &surf_count) || surf_count == 0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "surface_ids must be a non-empty array of unique surface IDs.");
            return;
        }
    }
    const jval_t *cids_val = jobj_get(req, "curve_ids");
    if (cids_val && cids_val->type != J_NULL) {
        if (!ext_parse_id_array(cids_val, curve_ids, EXT_MAX_SURFACES, &curve_count) || curve_count == 0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "curve_ids must be a non-empty array of unique curve IDs.");
            return;
        }
    }
    const jval_t *qids_val = jobj_get(req, "quilt_ids");
    if (qids_val && qids_val->type != J_NULL) {
        if (!ext_parse_id_array(qids_val, quilt_ids, EXT_MAX_SURFACES, &quilt_count) || quilt_count == 0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "quilt_ids must be a non-empty array of unique quilt IDs.");
            return;
        }
    }

    int geom_count = surf_count + curve_count + quilt_count;
    int spec_modes = (mirror_part ? 1 : 0) + (feat_count > 0 ? 1 : 0) + (geom_count > 0 ? 1 : 0);
    if (spec_modes != 1) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "mirror_feature requires exactly one of mirror_part=true/mirror_type='part', feature_ids, or geometry IDs (surface_ids/curve_ids/quilt_ids).");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid mirror feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before mirror_feature.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    const char *mirror_mode_out = "part";
    int mirrored_item_count = 0;

    if (mirror_part) {
        /* Whole-part solid mirror via ProMirror.h (PRO_FEAT_GEN_MERGE + PRO_SURF_TRANS_TYPE_PART_MIRROR) */
        mirror_mode_out = "part";
        mirrored_item_count = 1;
        ProModelitem part_item;
        st = ProMdlToModelitem((ProMdl)solid, &part_item);

        ProElement tree = NULL;
        if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_GEN_MERGE);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_SRF_TRANS_TYPE, PRO_SURF_TRANS_TYPE_PART_MIRROR);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(tree, PRO_E_MIRROR_REF_ITEMS, &part_item);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(tree, PRO_E_MIRROR_REF_PLANE, &mirror_plane);
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_add_int(tree, PRO_E_COPY_NO_COPY,
                                  keep_original ? PRO_MIRROR_KEEP_ORIGINAL : PRO_MIRROR_HIDE_ORIGINAL);
        }
        if (st == PRO_TK_NO_ERROR)
            st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
        if (tree) ProElementFree(&tree);
    } else {
        /* Collect surfaces (for Flexible Mirror) or datum/curve/quilt items (for ProMirror.h geometry mirror) */
        ext_geom_list_t surfs, geom_refs;
        memset(&surfs, 0, sizeof(surfs));
        memset(&geom_refs, 0, sizeof(geom_refs));

        if (geom_count > 0) {
            mirror_mode_out = "geometry";
            for (int i = 0; i < surf_count; ++i) {
                ProModelitem sitem;
                if (ProModelitemInit((ProMdl)solid, surf_ids[i], PRO_SURFACE, &sitem) != PRO_TK_NO_ERROR) {
                    free(surfs.items); free(geom_refs.items);
                    ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve one or more surface_ids for mirror_feature.");
                    return;
                }
                ext_collect_active_geom_visit(&sitem, PRO_TK_NO_ERROR, &surfs);
            }
            for (int i = 0; i < curve_count; ++i) {
                ProModelitem citem;
                if (ProModelitemInit((ProMdl)solid, curve_ids[i], PRO_CURVE, &citem) != PRO_TK_NO_ERROR) {
                    free(surfs.items); free(geom_refs.items);
                    ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve one or more curve_ids for mirror_feature.");
                    return;
                }
                ext_collect_active_geom_visit(&citem, PRO_TK_NO_ERROR, &geom_refs);
            }
            for (int i = 0; i < quilt_count; ++i) {
                ProModelitem qitem;
                if (ProModelitemInit((ProMdl)solid, quilt_ids[i], PRO_QUILT, &qitem) != PRO_TK_NO_ERROR) {
                    free(surfs.items); free(geom_refs.items);
                    ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not resolve one or more quilt_ids for mirror_feature.");
                    return;
                }
                ext_collect_active_geom_visit(&qitem, PRO_TK_NO_ERROR, &geom_refs);
            }
        } else {
            mirror_mode_out = "features";
            for (int i = 0; i < feat_count; ++i) {
                ProFeature f;
                if (ProFeatureInit(solid, feat_ids[i], &f) != PRO_TK_NO_ERROR) {
                    free(surfs.items); free(geom_refs.items);
                    ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "One or more feature_ids were not found in target part.");
                    return;
                }
                ProFeattype ftype = 0;
                ProFeatureTypeGet(&f, &ftype);
                if (ftype == PRO_FEAT_DATUM || ftype == PRO_FEAT_DATUM_AXIS ||
                    ftype == PRO_FEAT_DATUM_POINT || ftype == PRO_FEAT_CSYS ||
                    ftype == PRO_FEAT_CURVE || ftype == PRO_FEAT_DATUM_QUILT ||
                    ftype == PRO_FEAT_DATUM_SURF) {
                    ProFeatureGeomitemVisit(&f, PRO_CURVE, ext_collect_active_geom_visit, NULL, &geom_refs);
                    ProFeatureGeomitemVisit(&f, PRO_AXIS, ext_collect_active_geom_visit, NULL, &geom_refs);
                    ProFeatureGeomitemVisit(&f, PRO_POINT, ext_collect_active_geom_visit, NULL, &geom_refs);
                    ProFeatureGeomitemVisit(&f, PRO_CSYS, ext_collect_active_geom_visit, NULL, &geom_refs);
                    ProFeatureGeomitemVisit(&f, PRO_QUILT, ext_collect_active_geom_visit, NULL, &geom_refs);
                    if (ftype == PRO_FEAT_DATUM) {
                        ProFeatureGeomitemVisit(&f, PRO_SURFACE, ext_collect_active_geom_visit, NULL, &geom_refs);
                    }
                } else {
                    ProFeatureGeomitemVisit(&f, PRO_SURFACE, ext_collect_active_geom_visit, NULL, &surfs);
                }
            }
        }

        if (surfs.count > 0) {
            /* Flexible Modeling Mirror Geometry (ProFlexMirror.h + ProFlxmdlOpts.h) */
            mirrored_item_count = surfs.count;
            int *collected_sids = (int *)calloc((size_t)surfs.count, sizeof(int));
            if (!collected_sids) {
                free(surfs.items); free(geom_refs.items);
                ext_emit_error("memory", PRO_TK_OUT_OF_MEMORY, 0, "Out of memory collecting mirror surfaces.");
                return;
            }
            for (int i = 0; i < surfs.count; ++i) collected_sids[i] = surfs.items[i].id;

            ProCollection srf_coll = NULL;
            st = ext_build_surface_collection(solid, collected_sids, surfs.count, &srf_coll);
            free(collected_sids);

            ProElement tree = NULL, mgf_refs = NULL, srf_elem = NULL, flx_opts = NULL;
            if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_GROUP_HEAD);
            if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_MGF_REFS, &mgf_refs);
            if (st == PRO_TK_NO_ERROR) {
                st = ProElementAlloc(PRO_E_STD_SURF_COLLECTION_APPL, &srf_elem);
                if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(srf_elem, srf_coll);
                if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(mgf_refs, NULL, srf_elem);
                if (st != PRO_TK_NO_ERROR && srf_elem) ProElementFree(&srf_elem);
            }
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(mgf_refs, PRO_E_MGF_MIRROR_PLANE, &mirror_plane);
            if (st == PRO_TK_NO_ERROR && geom_refs.count > 0)
                st = ext_elem_add_item_refs(mgf_refs, PRO_E_MGF_DATUMS, geom_refs.items, geom_refs.count);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_FLEX_OPTS_CMPND, &flx_opts);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(flx_opts, PRO_E_FLEX_TRF_SEL_ATT_GEOM, PRO_FLEXMODEL_OPT_NO);
            if (st == PRO_TK_NO_ERROR) {
                st = ext_elem_add_int(flx_opts, PRO_E_FLEX_ATTACH_GEOM,
                                      attach_geom ? PRO_FLEXMODEL_OPT_YES : PRO_FLEXMODEL_OPT_NO);
            }
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(flx_opts, PRO_E_FLEX_CR_RND_GEOM, PRO_FLEXMODEL_OPT_YES);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(flx_opts, PRO_E_FLEX_PROPAGATE_TANGENCY, PRO_FLEXMODEL_OPT_NO);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(flx_opts, PRO_E_FLEX_DFLT_CONDITIONS, PRO_FLEXMODEL_OPT_YES);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(flx_opts, PRO_E_FLEX_MAINTAIN_TOPO, PRO_FLEXMODEL_OPT_NO);

            if (st == PRO_TK_NO_ERROR)
                st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
            if (tree) ProElementFree(&tree);
            if (srf_coll) ProCollectionFree(&srf_coll);
        } else if (geom_refs.count > 0) {
            /* Pure datum / curve / quilt mirror via ProMirror.h */
            mirrored_item_count = geom_refs.count;
            ProElement tree = NULL;
            st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_SRF_MDL);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_SRF_TRANS_TYPE, PRO_SURF_TRANS_TYPE_MIRROR);
            if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_refs(tree, PRO_E_MIRROR_REF_ITEMS, geom_refs.items, geom_refs.count);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(tree, PRO_E_MIRROR_REF_PLANE, &mirror_plane);
            if (st == PRO_TK_NO_ERROR) {
                st = ext_elem_add_int(tree, PRO_E_COPY_NO_COPY,
                                      keep_original ? PRO_MIRROR_KEEP_ORIGINAL : PRO_MIRROR_HIDE_ORIGINAL);
            }
            if (st == PRO_TK_NO_ERROR)
                st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
            if (tree) ProElementFree(&tree);
        } else {
            free(surfs.items); free(geom_refs.items);
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0,
                           "Selected feature_ids have no active geometry items to mirror.");
            return;
        }
        free(surfs.items);
        free(geom_refs.items);
    }

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("mirror_create", st, 0, "Failed to create mirror feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "mirror_mode", &first); jb_str(&out, mirror_mode_out);
    jb_key(&out, "mirrored_item_count", &first); jb_int(&out, mirrored_item_count);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                          OP: sweep_feature                                */
/* ========================================================================= */

static void op_sweep_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *mode_str = NULL;
    if (!jobj_get_string(req, "mode", &mode_str) ||
        (strcmp(mode_str, "protrusion") != 0 && strcmp(mode_str, "cut") != 0)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "sweep_feature requires mode = 'protrusion' or 'cut'.");
        return;
    }
    int is_cut = (strcmp(mode_str, "cut") == 0);

    const char *geom_type_str = "solid";
    jobj_get_string(req, "geometry_type", &geom_type_str);
    int is_surface = 0;
    if (strcmp(geom_type_str, "surface") == 0) is_surface = 1;
    else if (strcmp(geom_type_str, "solid") != 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "geometry_type must be 'solid' or 'surface'.");
        return;
    }
    int cap_ends = 0;
    jobj_get_bool(req, "cap_ends", &cap_ends);
    if (is_surface && is_cut) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "sweep_feature with geometry_type='surface' requires mode='protrusion'.");
        return;
    }

    const char *orient_str = "normal_to_trajectory";
    jobj_get_string(req, "section_orientation", &orient_str);
    int orient_mode = 0; /* 0=normal_to_trajectory, 1=constant_normal, 2=pivot_direction */
    if (strcmp(orient_str, "normal_to_trajectory") == 0) orient_mode = 0;
    else if (strcmp(orient_str, "constant_normal") == 0) orient_mode = 1;
    else if (strcmp(orient_str, "pivot_direction") == 0) orient_mode = 2;
    else {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "section_orientation must be normal_to_trajectory, constant_normal, or pivot_direction.");
        return;
    }

    ProModelitem dir_ref;
    memset(&dir_ref, 0, sizeof(dir_ref));
    if (orient_mode != 0) {
        const jval_t *oref_val = jobj_get(req, "orientation_ref");
        if (!oref_val || oref_val->type == J_NULL) oref_val = jobj_get(req, "direction_ref");
        if (!oref_val || oref_val->type == J_NULL) oref_val = jobj_get(req, "pivot_ref");
        if (ext_resolve_direction_ref(solid, oref_val, &dir_ref) != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0,
                           "constant_normal / pivot_direction requires a valid orientation_ref / direction_ref.");
            return;
        }
    }

    int new_body = 0;
    jobj_get_bool(req, "new_body", &new_body);
    int body_id = -1;
    int has_body_id = jobj_get_int(req, "body_id", &body_id) && body_id >= 0;

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid sweep feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);

    int require_closed = (!is_surface || cap_ends) ? 1 : 0;
    const jval_t *sec_json = jobj_get(req, "section");
    const char *sec_err = "Invalid sweep cross-section.";
    if (!ext_validate_section_json(sec_json, len_to_mm, require_closed, &sec_err)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, sec_err);
        return;
    }

    ProSectionShape pre_shape = PRO_SECSHAPE_EMPTY;
    char sec_diag[768] = {0};
    st = ext_prevalidate_section_2d(sec_json, len_to_mm, require_closed, &pre_shape, sec_diag, sizeof(sec_diag));
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("section", st, 0, sec_diag[0] ? sec_diag : "Sweep cross-section failed validation.");
        return;
    }

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before sweep_feature.");
        return;
    }

    /* Resolve or create trajectory curve collection */
    ProCollection crv_coll = NULL;
    int created_traj_feat_id = -1;
    ProErrorlist errors = {0};

    int traj_crv_id = -1, traj_feat_id = -1;
    const jval_t *traj_edges = jobj_get(req, "trajectory_edge_ids");
    const jval_t *traj_sketch = jobj_get(req, "trajectory_sketch");
    if (!traj_sketch || traj_sketch->type == J_NULL) traj_sketch = jobj_get(req, "trajectory_2d");
    const jval_t *traj_pts3d = jobj_get(req, "trajectory_points_3d_mm");
    if (!traj_pts3d || traj_pts3d->type == J_NULL) traj_pts3d = jobj_get(req, "trajectory_3d_points_mm");

    if (jobj_get_int(req, "trajectory_curve_id", &traj_crv_id) && traj_crv_id >= 0) {
        ProModelitem citem;
        st = ProModelitemInit((ProMdl)solid, traj_crv_id, PRO_CURVE, &citem);
        if (st == PRO_TK_NO_ERROR) st = ext_build_curve_collection_items(&citem, 1, &crv_coll);
    } else if (jobj_get_int(req, "trajectory_feature_id", &traj_feat_id) && traj_feat_id >= 0) {
        ProFeature tf;
        st = ProFeatureInit(solid, traj_feat_id, &tf);
        if (st == PRO_TK_NO_ERROR) st = ext_build_feature_curve_collection(&tf, &crv_coll);
    } else if (traj_edges && traj_edges->type == J_ARRAY && traj_edges->u.array.count > 0) {
        int eids[EXT_MAX_SURFACES];
        int ecount = 0;
        if (!ext_parse_id_array(traj_edges, eids, EXT_MAX_SURFACES, &ecount) || ecount == 0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid trajectory_edge_ids.");
            return;
        }
        ProModelitem eitems[EXT_MAX_SURFACES];
        st = PRO_TK_NO_ERROR;
        for (int i = 0; st == PRO_TK_NO_ERROR && i < ecount; ++i)
            st = ProModelitemInit((ProMdl)solid, eids[i], PRO_EDGE, &eitems[i]);
        if (st == PRO_TK_NO_ERROR) st = ext_build_curve_collection_items(eitems, ecount, &crv_coll);
    } else if (traj_sketch && traj_sketch->type == J_OBJECT) {
        const char *terr = "Invalid trajectory_sketch.";
        if (!ext_validate_section_json(traj_sketch, len_to_mm, 0, &terr)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, terr);
            return;
        }
        ProModelitem tplane, torient, tsecond;
        int thas_sec = 0;
        st = ext_resolve_planar_ref(solid, jobj_get(req, "trajectory_plane"), &tplane);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "trajectory_sketch requires a valid trajectory_plane.");
            return;
        }
        const jval_t *tov = jobj_get(req, "trajectory_orient_ref");
        if (tov && tov->type != J_NULL) {
            st = ext_resolve_orient_ref(solid, tov, &torient);
            if (st != PRO_TK_NO_ERROR) {
                ext_emit_error("reference", st, 0, "Could not resolve trajectory_orient_ref.");
                return;
            }
            thas_sec = ext_find_second_perp_plane(solid, &tplane, &torient, &tsecond);
        } else if (!ext_auto_select_orient_plane(solid, &tplane, &torient, &tsecond, &thas_sec)) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not auto-select orientation plane for trajectory_sketch.");
            return;
        }
        ProFeature tfeat;
        st = ext_create_sketched_curve_internal(
            solid, &tplane, &torient, thas_sec, &tsecond,
            PRO_SEC_VIEW_DIR_SIDE_ONE, PRO_SEC_ORIENT_DIR_RIGHT,
            traj_sketch, len_to_mm, 0, NULL, &tfeat, &errors, sec_diag, sizeof(sec_diag)
        );
        if (st == PRO_TK_NO_ERROR) {
            created_traj_feat_id = tfeat.id;
            st = ext_build_feature_curve_collection(&tfeat, &crv_coll);
        }
    } else if (traj_pts3d && traj_pts3d->type == J_ARRAY && traj_pts3d->u.array.count >= 2 &&
               traj_pts3d->u.array.count <= EXT_MAX_3D_POINTS) {
        int n_pts = (int)traj_pts3d->u.array.count;
        double pts[EXT_MAX_3D_POINTS][3];
        for (int i = 0; i < n_pts; ++i) {
            if (!ext_parse_point3(traj_pts3d->u.array.items[i], pts[i])) {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid 3D point in trajectory_points_3d_mm.");
                return;
            }
        }
        int closed_traj = 0;
        jobj_get_bool(req, "trajectory_closed", &closed_traj);
        int lin_traj = 0;
        const char *interp_s = "spline";
        jobj_get_string(req, "trajectory_interpolation", &interp_s);
        if (strcmp(interp_s, "polyline") == 0) lin_traj = 1;

        ProModelitem csys_item;
        if (ext_resolve_csys(solid, req, "csys_id", "csys_name", &csys_item) != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Part has no CSYS for 3D trajectory curve.");
            return;
        }
        ProFeature tfeat;
        st = ext_create_curve_3d_points_internal(
            solid, &csys_item, pts, n_pts, closed_traj, lin_traj, len_to_mm, NULL, &tfeat, &errors
        );
        if (st == PRO_TK_NO_ERROR) {
            created_traj_feat_id = tfeat.id;
            st = ext_build_feature_curve_collection(&tfeat, &crv_coll);
        }
    } else {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "sweep_feature requires trajectory_curve_id, trajectory_feature_id, trajectory_edge_ids, trajectory_sketch, or trajectory_points_3d_mm.");
        return;
    }

    if (st != PRO_TK_NO_ERROR || !crv_coll) {
        if (created_traj_feat_id >= 0) ext_delete_feature_silent(solid, created_traj_feat_id);
        if (crv_coll) ProCollectionFree(&crv_coll);
        ext_emit_error_ex("sweep_trajectory", st, 0,
                          sec_diag[0] ? sec_diag : "Failed to prepare sweep trajectory curve collection.",
                          &errors, -1, NULL, 0);
        return;
    }

    /* Step 1: Incomplete constant-section Sweep feature (ProSweep.h) */
    ProElement init_tree = NULL, frame_comp = NULL, opt_traj_arr = NULL, opt_traj = NULL,
               sec_sel = NULL, crv_elem = NULL, frame_setup = NULL, holder = NULL,
               dir_comp = NULL, prof_comp = NULL, swp_sec = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(init_tree, PRO_E_FEATURE_TYPE,
                              is_surface ? PRO_FEAT_DATUM_SURF : PRO_FEAT_PROTRUSION);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_FORM, PRO_SWEEP);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_SWEEP_TYPE, PRO_SWEEP_TYPE_MULTI_TRAJ);
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(init_tree, PRO_E_EXT_SURF_CUT_SOLID_TYPE,
                              is_surface ? PRO_SWEEP_FEAT_TYPE_SURFACE : PRO_SWEEP_FEAT_TYPE_SOLID);
    }
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(init_tree, PRO_E_REMOVE_MATERIAL,
                              is_cut ? PRO_SWEEP_MATERIAL_REMOVE : PRO_SWEEP_MATERIAL_ADD);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEAT_FORM_IS_THIN, PRO_SWEEP_FEAT_FORM_NO_THIN);
    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);

    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(init_tree, PRO_E_SWEEP_FRAME_COMP, &frame_comp);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(frame_comp, PRO_E_FRM_OPT_TRAJ, &opt_traj_arr);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(opt_traj_arr, PRO_E_OPT_TRAJ, &opt_traj);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(opt_traj, PRO_E_STD_SEC_METHOD, PRO_SEC_SELECT);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(opt_traj, PRO_E_STD_SEC_SELECT, &sec_sel);
    if (st == PRO_TK_NO_ERROR) {
        st = ProElementAlloc(PRO_E_STD_CURVE_COLLECTION_APPL, &crv_elem);
        if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(crv_elem, crv_coll);
        if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(sec_sel, NULL, crv_elem);
        if (st != PRO_TK_NO_ERROR && crv_elem) ProElementFree(&crv_elem);
    }

    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(frame_comp, PRO_E_FRAME_SETUP, &frame_setup);
    if (st == PRO_TK_NO_ERROR) {
        if (orient_mode == 2) {
            st = ext_elem_add_int(frame_setup, PRO_E_FRM_NORMAL, PRO_FRAME_PIVOT_DIR);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(frame_setup, PRO_E_FRM_PIVOT_DIR, &holder);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(holder, PRO_E_DIRECTION_COMPOUND, &dir_comp);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(dir_comp, PRO_E_DIRECTION_REFERENCE, &dir_ref);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(dir_comp, PRO_E_DIRECTION_FLIP, PRO_DIRECTION_FLIP_ALONG);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(frame_setup, PRO_E_FRM_ORIENT, PRO_FRAME_CONSTANT);
        } else if (orient_mode == 1) {
            st = ext_elem_add_int(frame_setup, PRO_E_FRM_NORMAL, PRO_FRAME_CONST_Z_DIR);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(frame_setup, PRO_E_FRM_CONST_Z, &holder);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(holder, PRO_E_DIRECTION_COMPOUND, &dir_comp);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(dir_comp, PRO_E_DIRECTION_REFERENCE, &dir_ref);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(dir_comp, PRO_E_DIRECTION_FLIP, PRO_DIRECTION_FLIP_ALONG);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(frame_setup, PRO_E_FRM_ORIENT, PRO_FRAME_MIN);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(frame_setup, PRO_E_FRM_USER_X, PRO_FRAME_DEFAULT_START_X);
        } else {
            st = ext_elem_add_int(frame_setup, PRO_E_FRM_NORMAL, PRO_FRAME_NORM_ORIGIN);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(frame_setup, PRO_E_FRM_ORIENT, PRO_FRAME_MIN);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(frame_setup, PRO_E_FRM_USER_X, PRO_FRAME_DEFAULT_START_X);
        }
    }

    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(init_tree, PRO_E_SWEEP_PROF_COMP, &prof_comp);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(prof_comp, PRO_E_SWP_SEC_TYPE, PRO_SWEEP_CONST_SECTION);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(prof_comp, PRO_E_SWEEP_SECTION, &swp_sec);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(swp_sec, PRO_E_STD_SEC_METHOD, PRO_SEC_SKETCH);

    ProFeature sweep_feat;
    memset(&sweep_feat, 0, sizeof(sweep_feat));
    memset(&errors, 0, sizeof(errors));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, &sweep_feat, &errors);
    if (init_tree) ProElementFree(&init_tree);
    if (crv_coll) ProCollectionFree(&crv_coll);

    if (st != PRO_TK_NO_ERROR) {
        if (created_traj_feat_id >= 0) ext_delete_feature_silent(solid, created_traj_feat_id);
        ext_emit_error_ex("sweep_init", st, 0, "Failed to initialize incomplete sweep feature.", &errors, -1, NULL, 0);
        return;
    }

    /* Step 2: Extract tree, populate PRO_E_SKETCHER under PRO_E_SWEEP_PROF_COMP -> PRO_E_SWEEP_SECTION, redefine */
    ProElement ext_tree = NULL;
    st = ProFeatureElemtreeExtract(&sweep_feat, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
    if (st != PRO_TK_NO_ERROR || !ext_tree) {
        ext_delete_feature_silent(solid, sweep_feat.id);
        if (created_traj_feat_id >= 0) ext_delete_feature_silent(solid, created_traj_feat_id);
        ext_emit_error("sweep_extract", st, 0, "Failed to extract element tree for incomplete sweep.");
        return;
    }

    ProElement sketcher_elem = NULL;
    ProSection section = NULL;
    int allocated_sec = 0;
    st = ext_elem_get_by_path3(ext_tree, PRO_E_SWEEP_PROF_COMP, PRO_E_SWEEP_SECTION, PRO_E_SKETCHER, &sketcher_elem);
    if (st == PRO_TK_NO_ERROR && sketcher_elem) {
        ProAppData ptr = NULL;
        if (ProElementSpecialvalueGet(sketcher_elem, NULL, &ptr) == PRO_TK_NO_ERROR && ptr)
            section = (ProSection)ptr;
    }
    if (!section) {
        st = ProSection2DAlloc(&section);
        if (st == PRO_TK_NO_ERROR) {
            allocated_sec = 1;
            if (!sketcher_elem) {
                ProElement pe = NULL, se = NULL;
                st = ext_elem_get_or_add_compound(ext_tree, PRO_E_SWEEP_PROF_COMP, &pe);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_get_or_add_compound(pe, PRO_E_SWEEP_SECTION, &se);
                if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_SKETCHER, &sketcher_elem);
                if (st == PRO_TK_NO_ERROR) st = ProElementSpecialvalueSet(sketcher_elem, (ProAppData)section);
                if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(se, NULL, sketcher_elem);
            } else {
                st = ProElementSpecialvalueSet(sketcher_elem, (ProAppData)section);
            }
        }
    }

    if (st == PRO_TK_NO_ERROR && section) {
        int use_im_circle = 0;
        double circ_cx = 0.0, circ_cy = 0.0, circ_r = 0.0;
        if (sec_json && sec_json->type == J_OBJECT) {
            const char *skind = NULL;
            if (jobj_get_string(sec_json, "kind", &skind) && strcmp(skind, "circle") == 0) {
                double c_mm[2] = {0.0, 0.0}, r_mm = 0.0, d_mm = 0.0;
                const jval_t *cv = jobj_get(sec_json, "center_mm");
                if (cv) ext_parse_point2(cv, c_mm);
                if (!jobj_get_double(sec_json, "radius_mm", &r_mm)) {
                    jobj_get_double(sec_json, "diameter_mm", &d_mm);
                    r_mm = 0.5 * d_mm;
                }
                double inv_u = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;
                circ_cx = c_mm[0] * inv_u;
                circ_cy = c_mm[1] * inv_u;
                circ_r = r_mm * inv_u;
                if (fabs(circ_cx) < 1e-4 || fabs(circ_cy) < 1e-4) {
                    use_im_circle = 1;
                }
            }
        }
        if (use_im_circle)
            ProSectionIntentManagerModeSet(section, PRO_B_TRUE);
        st = ext_add_section_json(section, sec_json, len_to_mm, require_closed);
        if (st == PRO_TK_NO_ERROR && use_im_circle) {
            st = ProSectionIntentManagerModeSet(section, PRO_B_FALSE);
            if (st == PRO_TK_NO_ERROR) {
                ProIntlist dim_ids = NULL;
                int n_dims = 0;
                if (ProSecdimIdsGet(section, &dim_ids, &n_dims) == PRO_TK_NO_ERROR && dim_ids) {
                    for (int di = 0; di < n_dims; ++di) {
                        ProSecdimType dtype = PRO_TK_DIM_TYPE_UNKNOWN;
                        if (ProSecdimTypeGet(section, dim_ids[di], &dtype) == PRO_TK_NO_ERROR) {
                            if (dtype == PRO_TK_DIM_DIA)
                                ProSecdimValueSet(section, dim_ids[di], 2.0 * circ_r);
                            else if (dtype == PRO_TK_DIM_RAD)
                                ProSecdimValueSet(section, dim_ids[di], circ_r);
                        }
                    }
                    ProArrayFree((ProArray *)&dim_ids);
                }
                ProWSecerror im_err = NULL;
                if (ProSecerrorAlloc(&im_err) == PRO_TK_NO_ERROR) {
                    st = ProSectionRegenerate(section, &im_err);
                    if (st != PRO_TK_NO_ERROR)
                        ext_format_sec_errors(&im_err, "ProSectionRegenerate(IM)", st, sec_diag, sizeof(sec_diag));
                    ProSecerrorFree(&im_err);
                }
            }
        } else if (st == PRO_TK_NO_ERROR) {
            const double origin_csys[2] = {0.0, 0.0};
            ProSectionShape solved = PRO_SECSHAPE_EMPTY;
            st = ext_solve_and_validate_section(section, 0, require_closed, origin_csys, &solved, sec_diag, sizeof(sec_diag));
        }
    }
    if (st == PRO_TK_NO_ERROR && is_surface) {
        ProElement swp_attr = NULL;
        st = ext_elem_get_or_add_compound(ext_tree, PRO_E_SWP_ATTR, &swp_attr);
        if (st == PRO_TK_NO_ERROR) {
            st = ext_elem_set_or_add_int(swp_attr, PRO_E_END_SRF_ATTR,
                                         cap_ends ? PRO_SWEEP_END_SRF_CAPPED : PRO_SWEEP_END_SRF_OPEN);
        }
        ext_elem_remove_if_present(ext_tree, PRO_E_BODY);
    } else {
        if (st == PRO_TK_NO_ERROR && is_cut)
            st = ext_elem_set_or_add_int(ext_tree, PRO_E_STD_MATRLSIDE, PRO_SWEEP_MATERIAL_SIDE_TWO);
        if (st == PRO_TK_NO_ERROR)
            st = ext_configure_solid_body(solid, ext_tree, is_cut, has_body_id, body_id, new_body);
    }

    memset(&errors, 0, sizeof(errors));
    if (st == PRO_TK_NO_ERROR)
        st = ext_redefine_feature(&sweep_feat, ext_tree, PRO_FEAT_CR_NO_OPTS, &errors);

    if (allocated_sec && section) ProSectionFree(&section);
    ProFeatureElemtreeFree(&sweep_feat, ext_tree);

    if (st != PRO_TK_NO_ERROR) {
        ext_delete_feature_silent(solid, sweep_feat.id);
        if (created_traj_feat_id >= 0) ext_delete_feature_silent(solid, created_traj_feat_id);
        ext_emit_error_ex("sweep_create", st, 0,
                          sec_diag[0] ? sec_diag : "Failed to complete sweep feature.",
                          &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &sweep_feat, len_to_mm, vol_before, (!is_cut && !is_surface), &receipt))
        return;

    int created_quilt_id = -1;
    int surf_ids[EXT_MAX_SURFACES];
    int surf_count = 0;
    if (is_surface) {
        ProModelitem qitem;
        if (!ext_get_feature_first_geom(&sweep_feat, PRO_QUILT, &qitem) || qitem.id < 0) {
            ext_emit_error_ex("readback", PRO_TK_E_NOT_FOUND, 1,
                              "Sweep surface feature did not produce an active quilt_id.",
                              NULL, sweep_feat.id, receipt.feature_status, receipt.status_flags);
            return;
        }
        created_quilt_id = qitem.id;
        ext_collect_quilt_surfaces(solid, created_quilt_id, &sweep_feat, surf_ids, EXT_MAX_SURFACES, &surf_count, NULL);
    }

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "mode", &first); jb_str(&out, mode_str);
    jb_key(&out, "geometry_type", &first); jb_str(&out, geom_type_str);
    jb_key(&out, "section_orientation", &first); jb_str(&out, orient_str);
    if (is_surface) {
        jb_key(&out, "cap_ends", &first); jb_bool(&out, cap_ends);
        jb_key(&out, "quilt_id", &first); jb_int(&out, created_quilt_id);
        ext_append_int_array(&out, &first, "surface_ids", surf_ids, surf_count);
    }
    if (created_traj_feat_id >= 0) {
        jb_key(&out, "trajectory_feature_id", &first); jb_int(&out, created_traj_feat_id);
    }
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                 OP: blend_feature (Parallel Multi-Section Loft)           */
/* ========================================================================= */

static ProError ext_create_offset_plane_internal(
    ProSolid solid,
    const ProModelitem *base_plane,
    double offset_model,
    ProFeature *feat_out,
    ProModelitem *surf_out,
    ProErrorlist *errors_out
)
{
    ProElement tree = NULL, constrs = NULL, constr = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_DTMPLN_CONSTRAINTS, &constrs);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(constrs, PRO_E_DTMPLN_CONSTRAINT, &constr);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(constr, PRO_E_DTMPLN_CONSTR_TYPE, PRO_DTMPLN_OFFS);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(constr, PRO_E_DTMPLN_CONSTR_REF, base_plane);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(constr, PRO_E_DTMPLN_CONSTR_REF_OFFSET, offset_model);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_DTMPLN_FLIP_DIR, PRO_DTMPLN_FLIP_DIR_NO);

    memset(feat_out, 0, sizeof(*feat_out));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    if (st != PRO_TK_NO_ERROR) return st;
    if (!ext_get_feature_first_geom(feat_out, PRO_SURFACE, surf_out)) {
        ext_delete_feature_silent(solid, feat_out->id);
        return PRO_TK_E_NOT_FOUND;
    }
    return PRO_TK_NO_ERROR;
}

static ProError ext_create_flat_cap_internal(
    ProSolid solid,
    const ProModelitem *plane,
    const ProModelitem *orient_ref,
    int has_second_perp,
    const ProModelitem *second_perp,
    ProSecViewDirType view_dir,
    ProSecOrientDirType orient_dir,
    const jval_t *sec_json,
    double len_to_mm,
    const wchar_t *feat_name_w,
    ProFeature *feat_out,
    ProModelitem *quilt_out,
    ProErrorlist *errors_out,
    char *diag,
    size_t diag_cap
)
{
    ProElement init_tree = NULL, sec_elem = NULL, setup_plane = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &init_tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(init_tree, PRO_E_FEATURE_FORM, PRO_FLAT);
    if (st == PRO_TK_NO_ERROR && feat_name_w && feat_name_w[0])
        st = ext_elem_add_wstr(init_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(init_tree, PRO_E_STD_SECTION, &sec_elem);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(sec_elem, PRO_E_STD_SEC_SETUP_PLANE, &setup_plane);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE, plane);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_VIEW_DIR, (int)view_dir);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_DIR, (int)orient_dir);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(setup_plane, PRO_E_STD_SEC_PLANE_ORIENT_REF, orient_ref);

    memset(feat_out, 0, sizeof(*feat_out));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, init_tree, PRO_FEAT_CR_INCOMPLETE_FEAT, feat_out, errors_out);
    if (init_tree) ProElementFree(&init_tree);
    if (st != PRO_TK_NO_ERROR) return st;

    ProElement ext_tree = NULL;
    st = ProFeatureElemtreeExtract(feat_out, NULL, PRO_FEAT_EXTRACT_NO_OPTS, &ext_tree);
    if (st != PRO_TK_NO_ERROR || !ext_tree) {
        ext_delete_feature_silent(solid, feat_out->id);
        return st == PRO_TK_NO_ERROR ? PRO_TK_GENERAL_ERROR : st;
    }

    ProSection alloc_sec = NULL;
    st = ext_populate_feature_section(
        ext_tree, sec_json, len_to_mm, 1,
        orient_ref, has_second_perp, second_perp,
        &alloc_sec, NULL, NULL, diag, diag_cap
    );
    if (st == PRO_TK_NO_ERROR)
        st = ext_redefine_feature(feat_out, ext_tree, PRO_FEAT_CR_NO_OPTS, errors_out);

    if (alloc_sec) ProSectionFree(&alloc_sec);
    ProFeatureElemtreeFree(feat_out, ext_tree);
    if (st != PRO_TK_NO_ERROR) {
        ext_delete_feature_silent(solid, feat_out->id);
        return st;
    }
    if (!ext_get_feature_first_geom(feat_out, PRO_QUILT, quilt_out)) {
        ext_delete_feature_silent(solid, feat_out->id);
        return PRO_TK_E_NOT_FOUND;
    }
    return PRO_TK_NO_ERROR;
}

static ProError ext_merge_two_quilts_ex(
    ProSolid solid,
    const ProModelitem *q1,
    const ProModelitem *q2,
    ProSrfMrgType merge_type,
    ProSrfMrgQltSide side1,
    ProSrfMrgQltSide side2,
    const wchar_t *feat_name_w,
    ProFeature *feat_out,
    ProModelitem *quilt_out,
    ProErrorlist *errors_out
)
{
    ProElement tree = NULL, qarr = NULL, qc1 = NULL, qc2 = NULL;
    ProError st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_QUILT);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_SRF_MRG_QUILT_ARR, &qarr);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(qarr, PRO_E_SRF_MRG_QUILT_CMPD, &qc1);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(qc1, PRO_E_SRF_MRG_QUILT_REF, q1);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(qc1, PRO_E_SRF_MRG_QUILT_SIDE, (int)side1);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(qarr, PRO_E_SRF_MRG_QUILT_CMPD, &qc2);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(qc2, PRO_E_SRF_MRG_QUILT_REF, q2);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(qc2, PRO_E_SRF_MRG_QUILT_SIDE, (int)side2);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_SRF_MRG_TYPE, (int)merge_type);
    if (st == PRO_TK_NO_ERROR && feat_name_w && feat_name_w[0])
        st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);

    memset(feat_out, 0, sizeof(*feat_out));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, feat_out, errors_out);
    if (tree) ProElementFree(&tree);
    if (st != PRO_TK_NO_ERROR) return st;
    if (!ext_get_feature_first_geom(feat_out, PRO_QUILT, quilt_out)) {
        /* Creo Surface Merge (PRO_FEAT_DATUM_QUILT) absorbs q2 into q1 without
         * creating a brand-new PRO_QUILT geomitem on the merge feature itself. */
        int resolved = 0;
        ProModelitem sitem;
        if (ext_get_feature_first_geom(feat_out, PRO_SURFACE, &sitem)) {
            ProSurface surf = NULL;
            ProQuilt q = NULL;
            int qid = -1;
            if (ProSurfaceInit((ProMdl)solid, sitem.id, &surf) == PRO_TK_NO_ERROR && surf &&
                ProSurfaceQuiltGet(solid, surf, &q) == PRO_TK_NO_ERROR && q &&
                ProQuiltIdGet(q, &qid) == PRO_TK_NO_ERROR && qid >= 0 &&
                ProModelitemInit((ProMdl)solid, qid, PRO_QUILT, quilt_out) == PRO_TK_NO_ERROR) {
                resolved = 1;
            }
        }
        if (!resolved) {
            ProQuilt q = NULL;
            if (ProQuiltInit(solid, q1->id, &q) == PRO_TK_NO_ERROR && q) {
                *quilt_out = *q1;
                resolved = 1;
            } else if (ProQuiltInit(solid, q2->id, &q) == PRO_TK_NO_ERROR && q) {
                *quilt_out = *q2;
                resolved = 1;
            }
        }
        if (!resolved) {
            ext_delete_feature_silent(solid, feat_out->id);
            return PRO_TK_E_NOT_FOUND;
        }
    }
    return PRO_TK_NO_ERROR;
}

static ProError ext_merge_two_quilts_internal(
    ProSolid solid,
    const ProModelitem *q1,
    const ProModelitem *q2,
    ProFeature *feat_out,
    ProModelitem *quilt_out,
    ProErrorlist *errors_out
)
{
    return ext_merge_two_quilts_ex(
        solid, q1, q2,
        PRO_SRF_MRG_JOIN, PRO_SRF_MRG_QLT_SIDE_1, PRO_SRF_MRG_QLT_SIDE_1,
        NULL, feat_out, quilt_out, errors_out
    );
}

static void ext_rollback_features(ProSolid solid, const int *ids, int count)
{
    for (int i = count - 1; i >= 0; --i) {
        if (ids[i] >= 0) ext_delete_feature_silent(solid, ids[i]);
    }
}

static void op_blend_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *mode_str = NULL;
    if (!jobj_get_string(req, "mode", &mode_str) ||
        (strcmp(mode_str, "protrusion") != 0 && strcmp(mode_str, "cut") != 0)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "blend_feature requires mode = 'protrusion' or 'cut'.");
        return;
    }
    int is_cut = (strcmp(mode_str, "cut") == 0);

    const char *geom_type_str = "solid";
    jobj_get_string(req, "geometry_type", &geom_type_str);
    int is_surface = 0;
    if (strcmp(geom_type_str, "surface") == 0) is_surface = 1;
    else if (strcmp(geom_type_str, "solid") != 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "geometry_type must be 'solid' or 'surface'.");
        return;
    }
    int cap_ends = 0;
    jobj_get_bool(req, "cap_ends", &cap_ends);
    if (is_surface && is_cut) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "blend_feature with geometry_type='surface' requires mode='protrusion'.");
        return;
    }
    int require_closed = (!is_surface || cap_ends) ? 1 : 0;

    const jval_t *secs_arr = jobj_get(req, "sections");
    if (!secs_arr || secs_arr->type != J_ARRAY || secs_arr->u.array.count < 2 ||
        secs_arr->u.array.count > EXT_MAX_BLEND_SECTIONS) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "blend_feature requires sections array with 2..32 parallel sections.");
        return;
    }
    int n_secs = (int)secs_arr->u.array.count;

    const char *view_dir_str = "side_one";
    jobj_get_string(req, "view_dir", &view_dir_str);
    ProSecViewDirType view_dir = (strcmp(view_dir_str, "side_two") == 0)
        ? PRO_SEC_VIEW_DIR_SIDE_TWO : PRO_SEC_VIEW_DIR_SIDE_ONE;

    const char *orient_dir_str = "right";
    jobj_get_string(req, "orient_dir", &orient_dir_str);
    ProSecOrientDirType orient_dir = PRO_SEC_ORIENT_DIR_RIGHT;
    if (strcmp(orient_dir_str, "left") == 0) orient_dir = PRO_SEC_ORIENT_DIR_LEFT;
    else if (strcmp(orient_dir_str, "up") == 0) orient_dir = PRO_SEC_ORIENT_DIR_UP;
    else if (strcmp(orient_dir_str, "down") == 0) orient_dir = PRO_SEC_ORIENT_DIR_DOWN;

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid blend feature name.");
            return;
        }
        has_name = 1;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    double offsets_mm[EXT_MAX_BLEND_SECTIONS];
    const jval_t *sec_jsons[EXT_MAX_BLEND_SECTIONS];
    for (int i = 0; i < n_secs; ++i) {
        const jval_t *item = secs_arr->u.array.items[i];
        if (!item || item->type != J_OBJECT) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Each blend section entry must be an object with offset_mm and section.");
            return;
        }
        if (jobj_get_double(item, "offset_mm", &offsets_mm[i])) {
            if (!isfinite(offsets_mm[i])) {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Each blend section offset_mm must be finite.");
                return;
            }
        } else if (i == 0) {
            offsets_mm[0] = 0.0;
        } else {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Each blend section after the first requires a finite offset_mm.");
            return;
        }
        if (i > 0 && offsets_mm[i] <= offsets_mm[i - 1] + 1e-5) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Blend section offset_mm values must be strictly increasing.");
            return;
        }
        sec_jsons[i] = jobj_get(item, "section");
        const char *serr = "Invalid blend section.";
        if (!ext_validate_section_json(sec_jsons[i], len_to_mm, require_closed, &serr)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, serr);
            return;
        }
        ProSectionShape ps = PRO_SECSHAPE_EMPTY;
        char diag[768] = {0};
        st = ext_prevalidate_section_2d(sec_jsons[i], len_to_mm, require_closed, &ps, diag, sizeof(diag));
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("section", st, 0, diag[0] ? diag : "A blend section failed 2D validation.");
            return;
        }
    }

    ProModelitem base_plane;
    st = ext_resolve_planar_ref(solid, jobj_get(req, "sketch_plane"), &base_plane);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve sketch_plane for blend_feature.");
        return;
    }

    ProModelitem orient_ref, second_perp;
    int has_second_perp = 0;
    const jval_t *orient_val = jobj_get(req, "orient_ref");
    if (orient_val && orient_val->type != J_NULL) {
        st = ext_resolve_orient_ref(solid, orient_val, &orient_ref);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "Could not resolve orient_ref for blend_feature.");
            return;
        }
        has_second_perp = ext_find_second_perp_plane(solid, &base_plane, &orient_ref, &second_perp);
    } else if (!ext_auto_select_orient_plane(solid, &base_plane, &orient_ref, &second_perp, &has_second_perp)) {
        ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not auto-select orient_ref for blend_feature.");
        return;
    }

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before blend_feature.");
        return;
    }

    /* Track every created feature for clean rollback on error */
    int created_ids[EXT_MAX_BLEND_SECTIONS * 2 + 8];
    int created_count = 0;
    ProModelitem sec_planes[EXT_MAX_BLEND_SECTIONS];
    ProFeature crv_feats[EXT_MAX_BLEND_SECTIONS];
    ProCollection sec_colls[EXT_MAX_BLEND_SECTIONS];
    memset(sec_colls, 0, sizeof(sec_colls));
    ProErrorlist errors = {0};
    char sec_diag[768] = {0};

    /* Step 1: Parallel offset planes + sketched closed section curves */
    for (int i = 0; i < n_secs; ++i) {
        if (fabs(offsets_mm[i]) < 1e-6) {
            sec_planes[i] = base_plane;
        } else {
            ProFeature pfeat;
            st = ext_create_offset_plane_internal(solid, &base_plane, offsets_mm[i] * inv, &pfeat, &sec_planes[i], &errors);
            if (st != PRO_TK_NO_ERROR) {
                ext_rollback_features(solid, created_ids, created_count);
                ext_emit_error_ex("blend_plane", st, 0, "Failed to create offset datum plane for blend section.", &errors, -1, NULL, 0);
                return;
            }
            created_ids[created_count++] = pfeat.id;
        }

        st = ext_create_sketched_curve_internal(
            solid, &sec_planes[i], &orient_ref, has_second_perp, &second_perp,
            view_dir, orient_dir, sec_jsons[i], len_to_mm, require_closed,
            NULL, &crv_feats[i], &errors, sec_diag, sizeof(sec_diag)
        );
        if (st != PRO_TK_NO_ERROR) {
            for (int k = 0; k < i; ++k) if (sec_colls[k]) ProCollectionFree(&sec_colls[k]);
            ext_rollback_features(solid, created_ids, created_count);
            ext_emit_error_ex("blend_section", st, 0,
                              sec_diag[0] ? sec_diag : "Failed to create sketched curve for blend section.",
                              &errors, -1, NULL, 0);
            return;
        }
        created_ids[created_count++] = crv_feats[i].id;

        st = ext_build_feature_curve_collection(&crv_feats[i], &sec_colls[i]);
        if (st != PRO_TK_NO_ERROR) {
            for (int k = 0; k <= i; ++k) if (sec_colls[k]) ProCollectionFree(&sec_colls[k]);
            ext_rollback_features(solid, created_ids, created_count);
            ext_emit_error("blend_section", st, 0, "Could not collect curves from blend section sketch.");
            return;
        }
    }

    /* Step 2: Boundary Blend loft surface across the N closed section curves (Probbl.h) */
    ProElement bbl_tree = NULL, bbl_crvs = NULL, dir1 = NULL, dir_crvs = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &bbl_tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(bbl_tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(bbl_tree, PRO_E_FEATURE_FORM, PRO_USE_SURFS);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(bbl_tree, PRO_E_DTM_SRF_TYPE, PRO_E_DTM_SRF_TYPE_BND_BLEND);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(bbl_tree, PRO_E_BNBLN_CURVES, &bbl_crvs);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(bbl_crvs, PRO_E_BNBLN_1DIR, &dir1);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(dir1, PRO_E_BNBLN_DIR_CURVES, &dir_crvs);
    for (int i = 0; st == PRO_TK_NO_ERROR && i < n_secs; ++i) {
        ProElement holder = NULL, celem = NULL;
        st = ext_elem_add_compound(dir_crvs, PRO_E_STD_CHAIN_HOLDER, &holder);
        if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_STD_CURVE_COLLECTION_APPL, &celem);
        if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(celem, sec_colls[i]);
        if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(holder, NULL, celem);
        if (st != PRO_TK_NO_ERROR && celem) ProElementFree(&celem);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(dir1, PRO_E_BBL_ADD_CLOSED, PRO_B_FALSE);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(bbl_tree, PRO_E_EXT_SURF_CUT_SOLID_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR && is_surface && !cap_ends && has_name)
        st = ext_elem_add_wstr(bbl_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);

    ProFeature bbl_feat;
    memset(&bbl_feat, 0, sizeof(bbl_feat));
    memset(&errors, 0, sizeof(errors));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, bbl_tree, PRO_FEAT_CR_NO_OPTS, &bbl_feat, &errors);
    if (bbl_tree) ProElementFree(&bbl_tree);
    for (int i = 0; i < n_secs; ++i) if (sec_colls[i]) ProCollectionFree(&sec_colls[i]);

    ProModelitem bbl_quilt;
    if (st == PRO_TK_NO_ERROR) {
        created_ids[created_count++] = bbl_feat.id;
        if (!ext_get_feature_first_geom(&bbl_feat, PRO_QUILT, &bbl_quilt))
            st = PRO_TK_E_NOT_FOUND;
    }
    if (st != PRO_TK_NO_ERROR) {
        ext_rollback_features(solid, created_ids, created_count);
        ext_emit_error_ex("blend_surface", st, 0, "Failed to create boundary blend loft surface across sections.", &errors, -1, NULL, 0);
        return;
    }

    if (is_surface && !cap_ends) {
        ext_write_receipt_t receipt;
        if (!ext_verify_write_receipt(solid, &bbl_feat, len_to_mm, vol_before, 0, &receipt))
            return;
        int surf_ids[EXT_MAX_SURFACES];
        int surf_count = 0;
        ext_collect_quilt_surfaces(solid, bbl_quilt.id, &bbl_feat, surf_ids, EXT_MAX_SURFACES, &surf_count, NULL);

        char model_name[PRO_MDLNAME_SIZE * 4] = {0};
        ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

        jbuf_t out;
        jb_init(&out);
        jb_char(&out, '{');
        int first = 1;
        jb_key(&out, "ok", &first); jb_bool(&out, 1);
        ext_append_receipt_fields(&out, &first, model_name, &receipt);
        jb_key(&out, "mode", &first); jb_str(&out, mode_str);
        jb_key(&out, "geometry_type", &first); jb_str(&out, geom_type_str);
        jb_key(&out, "cap_ends", &first); jb_bool(&out, 0);
        jb_key(&out, "quilt_id", &first); jb_int(&out, bbl_quilt.id);
        ext_append_int_array(&out, &first, "surface_ids", surf_ids, surf_count);
        jb_key(&out, "section_count", &first); jb_int(&out, n_secs);
        jb_key(&out, "total_height_mm", &first); jb_double(&out, offsets_mm[n_secs - 1] - offsets_mm[0]);
        jb_key(&out, "blend_surface_feature_id", &first); jb_int(&out, bbl_feat.id);
        jb_key(&out, "section_curve_feature_ids", &first);
        jb_char(&out, '[');
        for (int i = 0; i < n_secs; ++i) {
            if (i > 0) jb_char(&out, ',');
            jb_int(&out, crv_feats[i].id);
        }
        jb_char(&out, ']');
        jb_char(&out, '}');
        ext_emit_json_line(&out);
        jb_free(&out);
        return;
    }

    /* Step 3: Create start & end planar Fill caps (ProFlatSrf.h) */
    ProFeature cap0_feat, capN_feat;
    ProModelitem cap0_quilt, capN_quilt;
    st = ext_create_flat_cap_internal(
        solid, &sec_planes[0], &orient_ref, has_second_perp, &second_perp,
        view_dir, orient_dir, sec_jsons[0], len_to_mm, NULL,
        &cap0_feat, &cap0_quilt, &errors, sec_diag, sizeof(sec_diag)
    );
    if (st == PRO_TK_NO_ERROR) {
        created_ids[created_count++] = cap0_feat.id;
        st = ext_create_flat_cap_internal(
            solid, &sec_planes[n_secs - 1], &orient_ref, has_second_perp, &second_perp,
            view_dir, orient_dir, sec_jsons[n_secs - 1], len_to_mm, NULL,
            &capN_feat, &capN_quilt, &errors, sec_diag, sizeof(sec_diag)
        );
    }
    if (st == PRO_TK_NO_ERROR) {
        created_ids[created_count++] = capN_feat.id;
    } else {
        ext_rollback_features(solid, created_ids, created_count);
        ext_emit_error_ex("blend_cap", st, 0, "Failed to create start/end cap fill surfaces for blend.", &errors, -1, NULL, 0);
        return;
    }

    /* Step 4: Merge loft quilt + start cap + end cap into closed quilt (ProMerge.h) */
    ProFeature m1_feat, m2_feat;
    ProModelitem m1_quilt, closed_quilt;
    st = ext_merge_two_quilts_internal(solid, &bbl_quilt, &cap0_quilt, &m1_feat, &m1_quilt, &errors);
    if (st == PRO_TK_NO_ERROR) {
        created_ids[created_count++] = m1_feat.id;
        st = ext_merge_two_quilts_ex(
            solid, &m1_quilt, &capN_quilt,
            PRO_SRF_MRG_JOIN, PRO_SRF_MRG_QLT_SIDE_1, PRO_SRF_MRG_QLT_SIDE_1,
            (is_surface && has_name) ? feat_name_w : NULL,
            &m2_feat, &closed_quilt, &errors
        );
    }
    if (st == PRO_TK_NO_ERROR) {
        created_ids[created_count++] = m2_feat.id;
    } else {
        ext_rollback_features(solid, created_ids, created_count);
        ext_emit_error_ex("blend_merge", st, 0, "Failed to merge blend loft and end caps into closed quilt.", &errors, -1, NULL, 0);
        return;
    }

    if (is_surface) {
        ext_write_receipt_t receipt;
        if (!ext_verify_write_receipt(solid, &m2_feat, len_to_mm, vol_before, 0, &receipt))
            return;
        int surf_ids[EXT_MAX_SURFACES];
        int surf_count = 0;
        ext_collect_quilt_surfaces(solid, closed_quilt.id, &m2_feat, surf_ids, EXT_MAX_SURFACES, &surf_count, NULL);

        char model_name[PRO_MDLNAME_SIZE * 4] = {0};
        ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

        jbuf_t out;
        jb_init(&out);
        jb_char(&out, '{');
        int first = 1;
        jb_key(&out, "ok", &first); jb_bool(&out, 1);
        ext_append_receipt_fields(&out, &first, model_name, &receipt);
        jb_key(&out, "mode", &first); jb_str(&out, mode_str);
        jb_key(&out, "geometry_type", &first); jb_str(&out, geom_type_str);
        jb_key(&out, "cap_ends", &first); jb_bool(&out, 1);
        jb_key(&out, "quilt_id", &first); jb_int(&out, closed_quilt.id);
        ext_append_int_array(&out, &first, "surface_ids", surf_ids, surf_count);
        jb_key(&out, "section_count", &first); jb_int(&out, n_secs);
        jb_key(&out, "total_height_mm", &first); jb_double(&out, offsets_mm[n_secs - 1] - offsets_mm[0]);
        jb_key(&out, "blend_surface_feature_id", &first); jb_int(&out, bbl_feat.id);
        jb_key(&out, "section_curve_feature_ids", &first);
        jb_char(&out, '[');
        for (int i = 0; i < n_secs; ++i) {
            if (i > 0) jb_char(&out, ',');
            jb_int(&out, crv_feats[i].id);
        }
        jb_char(&out, ']');
        jb_char(&out, '}');
        ext_emit_json_line(&out);
        jb_free(&out);
        return;
    }

    /* Step 5: Solidify closed quilt into protrusion or cut (ProSolidify.h) */
    ProElement sld_tree = NULL;
    int sld_type = is_cut ? PRO_FEAT_CUT : PRO_FEAT_PROTRUSION;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &sld_tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(sld_tree, PRO_E_FEATURE_TYPE, sld_type);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(sld_tree, PRO_E_FEATURE_FORM, PRO_USE_SURFS);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(sld_tree, PRO_E_PATCH_QUILT, &closed_quilt);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(sld_tree, PRO_E_PATCH_TYPE, sld_type);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(sld_tree, PRO_E_PATCH_MATERIAL_SIDE, PRO_SOLIDIFY_SIDE_ONE);
    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(sld_tree, PRO_E_STD_FEATURE_NAME, feat_name_w);

    ProFeature sld_feat;
    memset(&sld_feat, 0, sizeof(sld_feat));
    memset(&errors, 0, sizeof(errors));
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, sld_tree, PRO_FEAT_CR_NO_OPTS, &sld_feat, &errors);
    if (sld_tree) ProElementFree(&sld_tree);

    if (st != PRO_TK_NO_ERROR) {
        ext_rollback_features(solid, created_ids, created_count);
        ext_emit_error_ex("blend_solidify", st, 0, "Failed to solidify closed blend quilt.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &sld_feat, len_to_mm, vol_before, !is_cut, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "mode", &first); jb_str(&out, mode_str);
    jb_key(&out, "geometry_type", &first); jb_str(&out, geom_type_str);
    jb_key(&out, "section_count", &first); jb_int(&out, n_secs);
    jb_key(&out, "total_height_mm", &first); jb_double(&out, offsets_mm[n_secs - 1] - offsets_mm[0]);
    jb_key(&out, "blend_surface_feature_id", &first); jb_int(&out, bbl_feat.id);
    jb_key(&out, "section_curve_feature_ids", &first);
    jb_char(&out, '[');
    for (int i = 0; i < n_secs; ++i) {
        if (i > 0) jb_char(&out, ',');
        jb_int(&out, crv_feats[i].id);
    }
    jb_char(&out, ']');
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                       OP: tapped_hole_feature                             */
/* ========================================================================= */

typedef struct {
    const char *canonical_iso_id; /* Exact FASTENER_ID in Creo text/hole/ISO.hol */
    double major_diam_mm;
    double pitch_mm;
    double tap_drill_mm;
    int is_coarse;
} ext_metric_thread_t;

/* Verified directly against Creo 13.4 text/hole/ISO.hol */
static const ext_metric_thread_t EXT_ISO_METRIC_TABLE[] = {
    {"M2x.4",     2.0,  0.40,  1.60, 1},
    {"M2.5x.45",  2.5,  0.45,  2.05, 1},
    {"M3x.5",     3.0,  0.50,  2.50, 1},
    {"M3.5x.6",   3.5,  0.60,  2.90, 1},
    {"M4x.7",     4.0,  0.70,  3.30, 1},
    {"M4x.5",     4.0,  0.50,  3.50, 0},
    {"M4x.35",    4.0,  0.35,  3.60, 0},
    {"M5x.8",     5.0,  0.80,  4.20, 1},
    {"M5x.5",     5.0,  0.50,  4.50, 0},
    {"M6x1",      6.0,  1.00,  5.00, 1},
    {"M6x.75",    6.0,  0.75,  5.25, 0},
    {"M6x.5",     6.0,  0.50,  5.50, 0},
    {"M7x1",      7.0,  1.00,  6.00, 1},
    {"M8x1.25",   8.0,  1.25,  6.80, 1},
    {"M8x1",      8.0,  1.00,  7.00, 0},
    {"M8x.75",    8.0,  0.75,  7.25, 0},
    {"M10x1.5",  10.0,  1.50,  8.50, 1},
    {"M10x1.25", 10.0,  1.25,  8.80, 0},
    {"M10x1",    10.0,  1.00,  9.00, 0},
    {"M12x1.75", 12.0,  1.75, 10.20, 1},
    {"M12x1.5",  12.0,  1.50, 10.50, 0},
    {"M12x1",    12.0,  1.00, 11.00, 0},
    {"M14x2",    14.0,  2.00, 12.00, 1},
    {"M14x1.5",  14.0,  1.50, 12.50, 0},
    {"M14x1.25", 14.0,  1.25, 12.80, 0},
    {"M16x2",    16.0,  2.00, 14.00, 1},
    {"M16x1.5",  16.0,  1.50, 14.50, 0},
    {"M16x1",    16.0,  1.00, 15.00, 0},
    {"M18x2.5",  18.0,  2.50, 15.50, 1},
    {"M18x2",    18.0,  2.00, 16.00, 0},
    {"M18x1",    18.0,  1.00, 17.00, 0},
    {"M20x2.5",  20.0,  2.50, 17.50, 1},
    {"M20x2",    20.0,  2.00, 18.00, 0},
    {"M20x1.5",  20.0,  1.50, 18.50, 0},
    {"M22x2.5",  22.0,  2.50, 19.50, 1},
    {"M22x2",    22.0,  2.00, 20.00, 0},
    {"M22x1.5",  22.0,  1.50, 20.50, 0},
    {"M24x3",    24.0,  3.00, 21.00, 1},
    {"M24x2",    24.0,  2.00, 22.00, 0},
    {"M24x1.5",  24.0,  1.50, 22.50, 0},
    {"M27x3",    27.0,  3.00, 24.00, 1},
    {"M27x2",    27.0,  2.00, 25.00, 0},
    {"M27x1.5",  27.0,  1.50, 25.50, 0},
    {"M30x3.5",  30.0,  3.50, 26.50, 1},
    {"M30x2",    30.0,  2.00, 28.00, 0},
    {"M30x1.5",  30.0,  1.50, 28.50, 0},
};

/* Parse inputs like "M6", "M6x1.0", "M6x1", "m3x0.5", "M10x1.5" into an EXT_ISO_METRIC_TABLE row */
static const ext_metric_thread_t *ext_lookup_metric_thread(const char *raw)
{
    if (!raw || (raw[0] != 'M' && raw[0] != 'm')) return NULL;
    char *endptr = NULL;
    double major = strtod(raw + 1, &endptr);
    if (!isfinite(major) || major < 2.0 - 1e-6 || major > 30.0 + 1e-6) return NULL;
    while (*endptr == ' ') ++endptr;

    int has_pitch = 0;
    double pitch = 0.0;
    if (*endptr == 'x' || *endptr == 'X' || *endptr == '*') {
        ++endptr;
        while (*endptr == ' ') ++endptr;
        char *pend = NULL;
        pitch = strtod(endptr, &pend);
        if (pend == endptr || !isfinite(pitch) || pitch <= 0.0) return NULL;
        while (*pend == ' ') ++pend;
        if (*pend != '\0') return NULL;
        has_pitch = 1;
    } else if (*endptr != '\0') {
        return NULL;
    }

    size_t n = sizeof(EXT_ISO_METRIC_TABLE) / sizeof(EXT_ISO_METRIC_TABLE[0]);
    for (size_t i = 0; i < n; ++i) {
        if (fabs(EXT_ISO_METRIC_TABLE[i].major_diam_mm - major) < 1e-4) {
            if (!has_pitch && EXT_ISO_METRIC_TABLE[i].is_coarse)
                return &EXT_ISO_METRIC_TABLE[i];
            if (has_pitch && fabs(EXT_ISO_METRIC_TABLE[i].pitch_mm - pitch) < 1e-4)
                return &EXT_ISO_METRIC_TABLE[i];
        }
    }
    return NULL;
}

static void op_tapped_hole_feature(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *thread_size_raw = NULL;
    if (!jobj_get_string(req, "thread_size", &thread_size_raw)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "tapped_hole_feature requires thread_size (e.g. 'M6x1.0', 'M8', 'M10x1.5').");
        return;
    }
    const ext_metric_thread_t *trow = ext_lookup_metric_thread(thread_size_raw);
    if (!trow) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "Unsupported metric thread_size. Use standard ISO/GB metric M2..M30 (e.g. M3, M6x1.0, M8x1.25, M12x1.75).");
        return;
    }

    const char *series_str = "ISO";
    if (!jobj_get_string(req, "thread_series", &series_str))
        jobj_get_string(req, "standard", &series_str);
    const char *reported_series = series_str;
    if (_stricmp(series_str, "GB") == 0 || _stricmp(series_str, "ISO_METRIC") == 0)
        series_str = "ISO";

    const char *placement_str = NULL;
    if (!jobj_get_string(req, "placement_type", &placement_str) ||
        (strcmp(placement_str, "linear") != 0 &&
         strcmp(placement_str, "coaxial") != 0 &&
         strcmp(placement_str, "on_point") != 0)) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "tapped_hole_feature requires placement_type = 'linear', 'coaxial', or 'on_point'.");
        return;
    }
    int is_coaxial = (strcmp(placement_str, "coaxial") == 0);
    int is_on_point = (strcmp(placement_str, "on_point") == 0);

    const char *depth_type_str = "blind";
    jobj_get_string(req, "depth_type", &depth_type_str);
    int depth_mode = 0; /* 0=blind, 1=through_all, 2=through_next */
    if (strcmp(depth_type_str, "blind") == 0) depth_mode = 0;
    else if (strcmp(depth_type_str, "through_all") == 0) depth_mode = 1;
    else if (strcmp(depth_type_str, "through_next") == 0) depth_mode = 2;
    else {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "depth_type must be blind, through_all, or through_next.");
        return;
    }

    double drill_depth_mm = 0.0;
    if (depth_mode == 0) {
        if (!jobj_get_double(req, "drill_depth_mm", &drill_depth_mm) || !isfinite(drill_depth_mm) || drill_depth_mm <= 1e-6) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Positive drill_depth_mm is required when depth_type is 'blind'.");
            return;
        }
    }

    const char *thrd_depth_type_str = (depth_mode == 0) ? "variable" : "through";
    jobj_get_string(req, "thread_depth_type", &thrd_depth_type_str);
    int thrd_var = 0;
    double thread_depth_mm = 0.0;
    if (strcmp(thrd_depth_type_str, "variable") == 0 || strcmp(thrd_depth_type_str, "blind") == 0) {
        thrd_var = 1;
        if (!jobj_get_double(req, "thread_depth_mm", &thread_depth_mm) || !isfinite(thread_depth_mm) || thread_depth_mm <= 1e-6) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Positive thread_depth_mm is required when thread_depth_type is 'variable'/'blind'.");
            return;
        }
        if (depth_mode == 0 && thread_depth_mm > drill_depth_mm + 1e-6) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "thread_depth_mm cannot exceed drill_depth_mm for a blind tapped hole.");
            return;
        }
    } else if (strcmp(thrd_depth_type_str, "through") != 0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "thread_depth_type must be 'variable', 'blind', or 'through'.");
        return;
    } else {
        thread_depth_mm = (depth_mode == 0) ? drill_depth_mm : (2.0 * trow->major_diam_mm);
    }

    double tap_drill_mm = trow->tap_drill_mm;
    if (jobj_get_double(req, "tap_drill_diameter_mm", &tap_drill_mm)) {
        if (!isfinite(tap_drill_mm) || tap_drill_mm <= 1e-6 || tap_drill_mm >= trow->major_diam_mm - 1e-4) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                           "tap_drill_diameter_mm must be positive and strictly smaller than thread major diameter.");
            return;
        }
    }

    double drill_tip_angle_deg = 118.0;
    jobj_get_double(req, "drill_tip_angle_deg", &drill_tip_angle_deg);
    if (!isfinite(drill_tip_angle_deg) || drill_tip_angle_deg <= 1.0 || drill_tip_angle_deg >= 179.0) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "drill_tip_angle_deg must be in (1, 179).");
        return;
    }

    int has_cbore = 0, has_csink = 0;
    double cbore_diam_mm = 0.0, cbore_depth_mm = 0.0;
    double csink_diam_mm = 0.0, csink_angle_deg = 90.0;
    const jval_t *cb = jobj_get(req, "counterbore");
    if (cb && cb->type != J_NULL) {
        if (cb->type != J_OBJECT ||
            !jobj_get_double(cb, "diameter_mm", &cbore_diam_mm) ||
            !jobj_get_double(cb, "depth_mm", &cbore_depth_mm) ||
            cbore_diam_mm <= trow->major_diam_mm || cbore_depth_mm <= 1e-6) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "counterbore requires diameter_mm > thread major diameter and depth_mm > 0.");
            return;
        }
        has_cbore = 1;
    }
    const jval_t *cs = jobj_get(req, "countersink");
    if (cs && cs->type != J_NULL) {
        if (cs->type != J_OBJECT || !jobj_get_double(cs, "diameter_mm", &csink_diam_mm) || csink_diam_mm <= trow->major_diam_mm) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "countersink requires diameter_mm > thread major diameter.");
            return;
        }
        jobj_get_double(cs, "angle_deg", &csink_angle_deg);
        if (csink_angle_deg <= 1.0 || csink_angle_deg >= 179.0) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "countersink angle_deg must be in (1, 179).");
            return;
        }
        has_csink = 1;
    }

    int reverse_dir = 0;
    jobj_get_bool(req, "reverse_direction", &reverse_dir);
    int add_note = 1;
    jobj_get_bool(req, "add_note", &add_note);
    int body_id = -1;
    int has_body_id = jobj_get_int(req, "body_id", &body_id) && body_id >= 0;

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid tapped hole feature name.");
            return;
        }
        has_name = 1;
    }

    ProModelitem prim_surf, ref1, ref2, coax_axis, hole_pnt;
    double dist1_mm = 0.0, dist2_mm = 0.0;
    st = ext_resolve_planar_ref(solid, jobj_get(req, "placement_surface"), &prim_surf);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve placement_surface for tapped_hole_feature.");
        return;
    }
    if (is_coaxial) {
        st = ext_resolve_axis_ref(solid, jobj_get(req, "axis"), &coax_axis);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "Could not resolve axis reference for coaxial tapped_hole_feature.");
            return;
        }
    } else if (is_on_point) {
        int pid = -1;
        if (!jobj_get_int(req, "point_id", &pid) || pid < 0 ||
            ProModelitemInit((ProMdl)solid, pid, PRO_POINT, &hole_pnt) != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "on_point tapped_hole_feature requires a valid datum point_id.");
            return;
        }
    } else {
        if (ext_resolve_direction_ref(solid, jobj_get(req, "dim_ref1"), &ref1) != PRO_TK_NO_ERROR ||
            ext_resolve_direction_ref(solid, jobj_get(req, "dim_ref2"), &ref2) != PRO_TK_NO_ERROR ||
            !jobj_get_double(req, "dist1_mm", &dist1_mm) ||
            !jobj_get_double(req, "dist2_mm", &dist2_mm)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Linear tapped hole placement requires dim_ref1, dist1_mm, dim_ref2, dist2_mm.");
            return;
        }
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double inv = (len_to_mm > 1e-12) ? (1.0 / len_to_mm) : 1.0;

    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before tapped_hole_feature.");
        return;
    }

    wchar_t w_series[64] = {0};
    wchar_t w_size[64] = {0};
    ext_utf8_to_wide(series_str, w_series, 64);
    ext_utf8_to_wide(trow->canonical_iso_id, w_size, 64);

    /* Build ProHole.h Standard Tapped Hole element tree */
    ProElement tree = NULL, hle_com = NULL, hle_plc = NULL, body_elem = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_HOLE);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_FORM, PRO_HLE_TYPE_SKETCHED);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_HLE_COM, &hle_com);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_TYPE_NEW, PRO_HLE_NEW_TYPE_STANDARD);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_STAN_TYPE, PRO_HLE_TAPPED_TYPE);
    /* Add placeholder PRO_E_HLE_THRDSERIS and PRO_E_HLE_SCREWSIZE, then resolve via Creo hole tables */
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_THRDSERIS, 0);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_FITTYPE, PRO_HLE_CLOSE_FIT);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_SCREWSIZE, 0);
    if (st == PRO_TK_NO_ERROR) st = ProElementHoleThreadSeriesSet(tree, (ProMdl)solid, w_series);
    if (st == PRO_TK_NO_ERROR) st = ProElementHoleScrewSizeSet(tree, (ProMdl)solid, w_size);

    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_ADD_THREAD, PRO_HLE_ADD_THREAD);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_ADD_CBORE, has_cbore ? PRO_HLE_ADD_CBORE : PRO_HLE_NO_CBORE);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_ADD_CSINK, has_csink ? PRO_HLE_ADD_CSINK : PRO_HLE_NO_CSINK);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(hle_com, PRO_E_HLE_HOLEDIAM, tap_drill_mm * inv);

    if (st == PRO_TK_NO_ERROR) {
        ProHleStdDepType sdt = PRO_HLE_STD_VAR_DEPTH;
        if (depth_mode == 1) sdt = PRO_HLE_STD_THRU_ALL_DEPTH;
        else if (depth_mode == 2) sdt = PRO_HLE_STD_THRU_NEXT_DEPTH;
        st = ext_elem_add_int(hle_com, PRO_E_HLE_DEPTH, sdt);
    }
    if (st == PRO_TK_NO_ERROR && has_csink) {
        st = ext_elem_add_double(hle_com, PRO_E_HLE_CSINKANGLE, csink_angle_deg);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(hle_com, PRO_E_HLE_CSINKDIAM, csink_diam_mm * inv);
    }
    if (st == PRO_TK_NO_ERROR && has_cbore) {
        st = ext_elem_add_double(hle_com, PRO_E_HLE_CBOREDEPTH, cbore_depth_mm * inv);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(hle_com, PRO_E_HLE_CBOREDIAM, cbore_diam_mm * inv);
    }
    if (st == PRO_TK_NO_ERROR && depth_mode == 0) {
        st = ext_elem_add_int(hle_com, PRO_E_HLE_DEPTH_DIM_TYPE, PRO_HLE_DEP_SHOULDER_DIM_SCHEME);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(hle_com, PRO_E_HLE_DRILLANGLE, drill_tip_angle_deg);
    }
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(hle_com, PRO_E_HLE_THRD_DEPTH,
                              thrd_var ? PRO_HLE_VARIABLE_THREAD : PRO_HLE_THRU_THREAD);
    }
    /* Per ProHole.h Table Hole:2, PRO_E_HLE_THRDDEPTH & PRO_E_HLE_DRILLDEPTH are mandatory */
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_double(hle_com, PRO_E_HLE_THRDDEPTH, thread_depth_mm * inv);
    if (st == PRO_TK_NO_ERROR) {
        double eff_drill = (depth_mode == 0) ? drill_depth_mm : fmax(thread_depth_mm, 2.0 * trow->major_diam_mm);
        st = ext_elem_add_double(hle_com, PRO_E_HLE_DRILLDEPTH, eff_drill * inv);
    }
    if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_int(hle_com, PRO_E_HLE_CRDIR_FLIP,
                              reverse_dir ? PRO_HLE_CR_IN_SIDE_TWO : PRO_HLE_CR_IN_SIDE_ONE);
    }
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_ADD_EXIT_CSINK, PRO_HLE_NO_EXIT_CSINK);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_ADD_PARAMETERS, PRO_HOLE_ADD_PARAMETERS_FLAG);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_ADD_NOTE, add_note ? PRO_HOLE_ADD_NOTE_FLAG : PRO_HOLE_NO_NOTE_FLAG);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_com, PRO_E_HLE_TOP_CLEARANCE, PRO_HOLE_GEN_CLRNCE);

    /* PRO_E_HLE_PLACEMENT */
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_HLE_PLACEMENT, &hle_plc);
    if (st == PRO_TK_NO_ERROR && is_on_point) {
        /* Per ProHole.h Case I: PRIM_REF = Datum Point, PL_TYPE = ON_PNT, PLCMNT_PLANE = Placement surface */
        st = ext_elem_add_item_ref(hle_plc, PRO_E_HLE_PRIM_REF, &hole_pnt);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_plc, PRO_E_HLE_PL_TYPE, PRO_HLE_PL_TYPE_ON_PNT);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(hle_plc, PRO_E_HLE_PLCMNT_PLANE, &prim_surf);
    } else if (st == PRO_TK_NO_ERROR) {
        st = ext_elem_add_item_ref(hle_plc, PRO_E_HLE_PRIM_REF, &prim_surf);
        if (st == PRO_TK_NO_ERROR && is_coaxial) {
            st = ext_elem_add_int(hle_plc, PRO_E_HLE_PL_TYPE, PRO_HLE_PL_TYPE_COAX);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(hle_plc, PRO_E_HLE_AXIS, &coax_axis);
        } else if (st == PRO_TK_NO_ERROR) {
            int align1 = (fabs(dist1_mm) < 1e-6);
            int align2 = (fabs(dist2_mm) < 1e-6);
            st = ext_elem_add_int(hle_plc, PRO_E_HLE_PL_TYPE, PRO_HLE_PL_TYPE_LIN);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(hle_plc, PRO_E_HLE_DIM_REF1, &ref1);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_plc, PRO_E_HLE_PLC_ALIGN_OPT1, align1 ? PRO_HLE_PLC_ALIGN : PRO_HLE_PLC_NOT_ALIGN);
            if (st == PRO_TK_NO_ERROR && !align1) st = ext_elem_add_double(hle_plc, PRO_E_HLE_DIM_DIST1, dist1_mm * inv);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(hle_plc, PRO_E_HLE_DIM_REF2, &ref2);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(hle_plc, PRO_E_HLE_PLC_ALIGN_OPT2, align2 ? PRO_HLE_PLC_ALIGN : PRO_HLE_PLC_NOT_ALIGN);
            if (st == PRO_TK_NO_ERROR && !align2) st = ext_elem_add_double(hle_plc, PRO_E_HLE_DIM_DIST2, dist2_mm * inv);
        }
    }

    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);

    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_BODY, &body_elem);
    if (st == PRO_TK_NO_ERROR) {
        if (has_body_id) {
            ProModelitem bitem;
            st = ProModelitemInit((ProMdl)solid, body_id, PRO_BODY, &bitem);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
            if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
        } else if (depth_mode == 2) {
            ProSolidBody def_body;
            if (ProSolidDefaultBodyGet(solid, &def_body) == PRO_TK_NO_ERROR) {
                ProModelitem bitem;
                st = ProModelitemInit((ProMdl)solid, def_body.id, PRO_BODY, &bitem);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_SELECTED);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(body_elem, PRO_E_BODY_SELECT, &bitem);
            } else {
                st = ext_elem_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_ALL);
            }
        } else {
            st = ext_elem_add_int(body_elem, PRO_E_BODY_USE, PRO_BODY_USE_ALL);
        }
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("tapped_hole_create", st, 0, "Failed to create standard metric tapped hole feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "standard", &first); jb_str(&out, reported_series);
    jb_key(&out, "thread_series", &first); jb_str(&out, series_str);
    jb_key(&out, "thread_size", &first); jb_str(&out, trow->canonical_iso_id);
    jb_key(&out, "fastener_id", &first); jb_str(&out, trow->canonical_iso_id);
    jb_key(&out, "nominal_diameter_mm", &first); jb_double(&out, trow->major_diam_mm);
    jb_key(&out, "major_diameter_mm", &first); jb_double(&out, trow->major_diam_mm);
    jb_key(&out, "pitch_mm", &first); jb_double(&out, trow->pitch_mm);
    jb_key(&out, "tap_drill_diameter_mm", &first); jb_double(&out, tap_drill_mm);
    jb_key(&out, "placement_type", &first); jb_str(&out, placement_str);
    jb_key(&out, "depth_type", &first); jb_str(&out, depth_type_str);
    if (depth_mode == 0) {
        jb_key(&out, "drill_depth_mm", &first); jb_double(&out, drill_depth_mm);
    }
    jb_key(&out, "thread_depth_type", &first); jb_str(&out, thrd_depth_type_str);
    if (thrd_var) {
        jb_key(&out, "thread_depth_mm", &first); jb_double(&out, thread_depth_mm);
    }
    if (has_cbore) {
        jb_key(&out, "cbore_diameter_mm", &first); jb_double(&out, cbore_diam_mm);
        jb_key(&out, "cbore_depth_mm", &first); jb_double(&out, cbore_depth_mm);
    }
    if (has_csink) {
        jb_key(&out, "csink_diameter_mm", &first); jb_double(&out, csink_diam_mm);
        jb_key(&out, "csink_angle_deg", &first); jb_double(&out, csink_angle_deg);
    }
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          P0 Surfacing Primitives: Boundary Blend, Fill, Quilt Merge       */
/* ========================================================================= */

static ProError ext_resolve_curve_chain_ref(ProSolid solid, const jval_t *ref, ProCollection *coll_out)
{
    *coll_out = NULL;
    if (!ref || ref->type != J_OBJECT)
        return PRO_TK_BAD_INPUTS;

    int id = -1;
    if (jobj_get_int(ref, "curve_id", &id) && id >= 0) {
        ProModelitem item;
        ProError st = ProModelitemInit((ProMdl)solid, id, PRO_CURVE, &item);
        if (st != PRO_TK_NO_ERROR) return st;
        return ext_build_curve_collection_items(&item, 1, coll_out);
    }
    if (jobj_get_int(ref, "edge_id", &id) && id >= 0) {
        ProModelitem item;
        ProError st = ProModelitemInit((ProMdl)solid, id, PRO_EDGE, &item);
        if (st != PRO_TK_NO_ERROR) return st;
        return ext_build_curve_collection_items(&item, 1, coll_out);
    }
    if (jobj_get_int(ref, "feature_id", &id) && id >= 0) {
        ProFeature feat;
        ProError st = ProFeatureInit(solid, id, &feat);
        if (st != PRO_TK_NO_ERROR) return st;
        return ext_build_feature_curve_collection(&feat, coll_out);
    }
    const jval_t *eids_val = jobj_get(ref, "edge_ids");
    if (eids_val && eids_val->type == J_ARRAY && eids_val->u.array.count > 0) {
        int eids[EXT_MAX_SURFACES];
        int ecount = 0;
        if (!ext_parse_id_array(eids_val, eids, EXT_MAX_SURFACES, &ecount) || ecount == 0)
            return PRO_TK_BAD_INPUTS;
        ProModelitem items[EXT_MAX_SURFACES];
        for (int i = 0; i < ecount; ++i) {
            ProError st = ProModelitemInit((ProMdl)solid, eids[i], PRO_EDGE, &items[i]);
            if (st != PRO_TK_NO_ERROR) return st;
        }
        return ext_build_curve_collection_items(items, ecount, coll_out);
    }
    return PRO_TK_BAD_INPUTS;
}

typedef struct {
    int defined;
    int cond_code; /* 0=free, 1=tangent, 2=normal, 3=curvature */
    int has_ref;
    ProModelitem ref_surf;
    int has_stretch;
    double stretch;
} ext_bbl_tan_slot_t;

static ProError ext_add_bbl_dir_curves(
    ProElement bbl_crvs,
    ProElemId dir_elem_id,
    ProCollection *colls,
    int count,
    int closed_flag
)
{
    ProElement dir_comp = NULL, dir_arr = NULL;
    ProError st = ext_elem_add_compound(bbl_crvs, dir_elem_id, &dir_comp);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(dir_comp, PRO_E_BNBLN_DIR_CURVES, &dir_arr);
    for (int i = 0; st == PRO_TK_NO_ERROR && i < count; ++i) {
        ProElement holder = NULL, celem = NULL;
        st = ext_elem_add_compound(dir_arr, PRO_E_STD_CHAIN_HOLDER, &holder);
        if (st == PRO_TK_NO_ERROR) st = ProElementAlloc(PRO_E_STD_CURVE_COLLECTION_APPL, &celem);
        if (st == PRO_TK_NO_ERROR) st = ProElementCollectionSet(celem, colls[i]);
        if (st == PRO_TK_NO_ERROR) st = ProElemtreeElementAdd(holder, NULL, celem);
        if (st != PRO_TK_NO_ERROR && celem) ProElementFree(&celem);
    }
    if (st == PRO_TK_NO_ERROR)
        st = ext_elem_add_int(dir_comp, PRO_E_BBL_ADD_CLOSED, closed_flag ? PRO_B_TRUE : PRO_B_FALSE);
    return st;
}

static void op_surface_boundary_blend(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const jval_t *d1_arr = jobj_get(req, "first_direction");
    if (!d1_arr || d1_arr->type != J_ARRAY || d1_arr->u.array.count < 2 || d1_arr->u.array.count > EXT_MAX_BBL_CURVES) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "surface_boundary_blend requires first_direction with 2..64 curve/edge/sketch references.");
        return;
    }
    int n_d1 = (int)d1_arr->u.array.count;

    const jval_t *d2_arr = jobj_get(req, "second_direction");
    int n_d2 = 0;
    if (d2_arr && d2_arr->type != J_NULL) {
        if (d2_arr->type != J_ARRAY || d2_arr->u.array.count < 2 || d2_arr->u.array.count > EXT_MAX_BBL_CURVES) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                           "second_direction, when provided, requires 2..64 curve/edge/sketch references.");
            return;
        }
        n_d2 = (int)d2_arr->u.array.count;
    }

    int closed_first = 0, closed_second = 0;
    jobj_get_bool(req, "closed_first", &closed_first);
    jobj_get_bool(req, "closed_second", &closed_second);
    if (closed_first && n_d1 < 3) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "closed_first=true requires at least 3 curves in first_direction.");
        return;
    }
    if (closed_second && n_d2 < 3) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "closed_second=true requires at least 3 curves in second_direction.");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid boundary blend feature name.");
            return;
        }
        has_name = 1;
    }

    /* Parse optional boundary_conditions (4 slots: 0=dir1_start, 1=dir1_end, 2=dir2_start, 3=dir2_end) */
    ext_bbl_tan_slot_t bslots[4];
    memset(bslots, 0, sizeof(bslots));
    int any_nonfree_cond = 0;
    const jval_t *bc_arr = jobj_get(req, "boundary_conditions");
    if (bc_arr && bc_arr->type != J_NULL) {
        if (bc_arr->type != J_ARRAY || bc_arr->u.array.count > 4) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "boundary_conditions must be an array of at most 4 items.");
            return;
        }
        for (size_t i = 0; i < bc_arr->u.array.count; ++i) {
            const jval_t *bc = bc_arr->u.array.items[i];
            const char *bname = NULL, *cname = NULL;
            if (!bc || bc->type != J_OBJECT ||
                !jobj_get_string(bc, "boundary", &bname) ||
                !jobj_get_string(bc, "condition", &cname)) {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                               "Each boundary_conditions item requires boundary and condition.");
                return;
            }
            int slot = -1;
            if (strcmp(bname, "dir1_start") == 0) slot = 0;
            else if (strcmp(bname, "dir1_end") == 0) slot = 1;
            else if (strcmp(bname, "dir2_start") == 0) slot = 2;
            else if (strcmp(bname, "dir2_end") == 0) slot = 3;
            else {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                               "boundary must be dir1_start, dir1_end, dir2_start, or dir2_end.");
                return;
            }
            if (slot >= 2 && n_d2 == 0) {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                               "dir2_start / dir2_end boundary conditions require second_direction.");
                return;
            }
            int ccode = 0;
            if (strcmp(cname, "free") == 0) ccode = 0;
            else if (strcmp(cname, "tangent") == 0) ccode = 1;
            else if (strcmp(cname, "normal") == 0) ccode = 2;
            else if (strcmp(cname, "curvature") == 0) ccode = 3;
            else {
                ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                               "condition must be free, tangent, normal, or curvature.");
                return;
            }
            bslots[slot].defined = 1;
            bslots[slot].cond_code = ccode;
            if (ccode != 0) any_nonfree_cond = 1;

            int ref_sid = -1;
            const jval_t *ref_plane = jobj_get(bc, "reference_plane");
            if (jobj_get_int(bc, "reference_surface_id", &ref_sid) && ref_sid >= 0) {
                st = ProModelitemInit((ProMdl)solid, ref_sid, PRO_SURFACE, &bslots[slot].ref_surf);
                if (st != PRO_TK_NO_ERROR) {
                    ext_emit_error("reference", st, 0, "Could not resolve boundary condition reference_surface_id.");
                    return;
                }
                bslots[slot].has_ref = 1;
            } else if (ref_plane && ref_plane->type != J_NULL) {
                st = ext_resolve_planar_ref(solid, ref_plane, &bslots[slot].ref_surf);
                if (st != PRO_TK_NO_ERROR) {
                    ext_emit_error("reference", st, 0, "Could not resolve boundary condition reference_plane.");
                    return;
                }
                bslots[slot].has_ref = 1;
            }
            double stretch = 0.0;
            if (jobj_get_double(bc, "stretch", &stretch)) {
                if (!isfinite(stretch) || stretch <= 0.0) {
                    ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Boundary condition stretch must be > 0.");
                    return;
                }
                bslots[slot].has_stretch = 1;
                bslots[slot].stretch = stretch;
                any_nonfree_cond = 1;
            }
        }
    }

    ProCollection d1_colls[EXT_MAX_BBL_CURVES];
    ProCollection d2_colls[EXT_MAX_BBL_CURVES];
    memset(d1_colls, 0, sizeof(d1_colls));
    memset(d2_colls, 0, sizeof(d2_colls));

    for (int i = 0; i < n_d1; ++i) {
        st = ext_resolve_curve_chain_ref(solid, d1_arr->u.array.items[i], &d1_colls[i]);
        if (st != PRO_TK_NO_ERROR) {
            for (int k = 0; k < i; ++k) if (d1_colls[k]) ProCollectionFree(&d1_colls[k]);
            ext_emit_error("reference", st, 0, "Could not resolve one or more first_direction curve references.");
            return;
        }
    }
    for (int i = 0; i < n_d2; ++i) {
        st = ext_resolve_curve_chain_ref(solid, d2_arr->u.array.items[i], &d2_colls[i]);
        if (st != PRO_TK_NO_ERROR) {
            for (int k = 0; k < n_d1; ++k) if (d1_colls[k]) ProCollectionFree(&d1_colls[k]);
            for (int k = 0; k < i; ++k) if (d2_colls[k]) ProCollectionFree(&d2_colls[k]);
            ext_emit_error("reference", st, 0, "Could not resolve one or more second_direction curve references.");
            return;
        }
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        for (int k = 0; k < n_d1; ++k) if (d1_colls[k]) ProCollectionFree(&d1_colls[k]);
        for (int k = 0; k < n_d2; ++k) if (d2_colls[k]) ProCollectionFree(&d2_colls[k]);
        ext_emit_error("preflight", st, 0, "Could not read solid volume before surface_boundary_blend.");
        return;
    }

    ProElement tree = NULL, bbl_crvs = NULL;
    st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_FORM, PRO_USE_SURFS);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_DTM_SRF_TYPE, PRO_E_DTM_SRF_TYPE_BND_BLEND);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_BNBLN_CURVES, &bbl_crvs);
    if (st == PRO_TK_NO_ERROR) st = ext_add_bbl_dir_curves(bbl_crvs, PRO_E_BNBLN_1DIR, d1_colls, n_d1, closed_first);
    if (st == PRO_TK_NO_ERROR && n_d2 >= 2)
        st = ext_add_bbl_dir_curves(bbl_crvs, PRO_E_BNBLN_2DIR, d2_colls, n_d2, closed_second);

    if (st == PRO_TK_NO_ERROR && any_nonfree_cond) {
        ProElement tan_arr = NULL;
        st = ext_elem_add_compound(tree, PRO_E_BNBLN_TAN_COND, &tan_arr);
        int n_slots = (n_d2 >= 2) ? 4 : 2;
        for (int s = 0; st == PRO_TK_NO_ERROR && s < n_slots; ++s) {
            ProElement bndry = NULL;
            st = ext_elem_add_compound(tan_arr, PRO_E_BNBLN_TNC_BNDRY, &bndry);
            if (st == PRO_TK_NO_ERROR)
                st = ext_elem_add_int(bndry, PRO_E_BNBLN_TAN_COND_TYPE, bslots[s].defined ? bslots[s].cond_code : 0);
            if (st == PRO_TK_NO_ERROR && bslots[s].defined && bslots[s].has_ref) {
                ProElement conn = NULL, sc_cmp = NULL, ref_arr = NULL, ref_s = NULL;
                st = ext_elem_add_compound(bndry, PRO_E_BNBLN_CONNECT_SURF_CHAIN, &conn);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(conn, PRO_E_SURF_CHAIN_CMPND, &sc_cmp);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(sc_cmp, PRO_E_SURF_CHAIN_METHOD, PRO_SURF_CHAIN_METHOD_SELECT);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(sc_cmp, PRO_E_SURF_CHAIN_REF_SURFS, &ref_arr);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(ref_arr, PRO_E_SURF_CHAIN_SURF, &ref_s);
                if (st == PRO_TK_NO_ERROR) st = ext_elem_add_item_ref(ref_s, PRO_E_SURF_CHAIN_REF, &bslots[s].ref_surf);
            }
            if (st == PRO_TK_NO_ERROR)
                st = ext_elem_add_int(bndry, PRO_E_BNBLN_TAN_FLD_TYPE, -1);
            if (st == PRO_TK_NO_ERROR && bslots[s].defined && bslots[s].has_stretch)
                st = ext_elem_add_double(bndry, PRO_E_BNBLN_STRETCH, bslots[s].stretch);
        }
    }

    if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
    if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_EXT_SURF_CUT_SOLID_TYPE, PRO_FEAT_DATUM_SURF);

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProErrorlist errors = {0};
    if (st == PRO_TK_NO_ERROR)
        st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
    if (tree) ProElementFree(&tree);
    for (int k = 0; k < n_d1; ++k) if (d1_colls[k]) ProCollectionFree(&d1_colls[k]);
    for (int k = 0; k < n_d2; ++k) if (d2_colls[k]) ProCollectionFree(&d2_colls[k]);

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("surface_boundary_blend", st, 0,
                          "Failed to create Boundary Blend surface feature.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    ProModelitem qitem;
    if (!ext_get_feature_first_geom(&feat, PRO_QUILT, &qitem) || qitem.id < 0) {
        ext_emit_error_ex("readback", PRO_TK_E_NOT_FOUND, 1,
                          "Boundary Blend feature did not produce an active quilt_id.",
                          NULL, feat.id, receipt.feature_status, receipt.status_flags);
        return;
    }
    int surf_ids[EXT_MAX_SURFACES];
    int surf_count = 0;
    double area_model = 0.0;
    ext_collect_quilt_surfaces(solid, qitem.id, &feat, surf_ids, EXT_MAX_SURFACES, &surf_count, &area_model);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "quilt_id", &first); jb_int(&out, qitem.id);
    ext_append_int_array(&out, &first, "surface_ids", surf_ids, surf_count);
    jb_key(&out, "area_mm2", &first); jb_double(&out, area_model * len_to_mm * len_to_mm);
    jb_key(&out, "first_direction_count", &first); jb_int(&out, n_d1);
    jb_key(&out, "second_direction_count", &first); jb_int(&out, n_d2);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

static void op_surface_fill(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid surface fill feature name.");
            return;
        }
        has_name = 1;
    }

    int sketch_fid = -1, curve_id = -1;
    int has_sketch_fid = jobj_get_int(req, "sketch_feature_id", &sketch_fid) && sketch_fid >= 0;
    int has_curve_id = jobj_get_int(req, "curve_id", &curve_id) && curve_id >= 0;
    const jval_t *sec_json = jobj_get(req, "section");
    int has_inline = (sec_json && sec_json->type == J_OBJECT);

    int source_count = (has_sketch_fid ? 1 : 0) + (has_curve_id ? 1 : 0) + (has_inline ? 1 : 0);
    if (source_count != 1) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0,
                       "surface_fill requires exactly one boundary source: sketch_feature_id, curve_id, or section + sketch_plane.");
        return;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before surface_fill.");
        return;
    }

    ProFeature feat;
    memset(&feat, 0, sizeof(feat));
    ProModelitem quilt_item;
    memset(&quilt_item, 0, sizeof(quilt_item));
    ProErrorlist errors = {0};
    char sec_diag[768] = {0};

    if (has_inline) {
        const char *serr = "Invalid surface_fill section.";
        if (!ext_validate_section_json(sec_json, len_to_mm, 1, &serr)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, serr);
            return;
        }
        ProSectionShape pre_shape = PRO_SECSHAPE_EMPTY;
        st = ext_prevalidate_section_2d(sec_json, len_to_mm, 1, &pre_shape, sec_diag, sizeof(sec_diag));
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("section", st, 0, sec_diag[0] ? sec_diag : "surface_fill section failed closure/solve validation.");
            return;
        }

        ProModelitem sketch_plane, orient_ref, second_perp;
        int has_second_perp = 0;
        st = ext_resolve_planar_ref(solid, jobj_get(req, "sketch_plane"), &sketch_plane);
        if (st != PRO_TK_NO_ERROR) {
            ext_emit_error("reference", st, 0, "surface_fill inline section requires a valid sketch_plane.");
            return;
        }
        const jval_t *orient_val = jobj_get(req, "orient_ref");
        if (orient_val && orient_val->type != J_NULL) {
            st = ext_resolve_orient_ref(solid, orient_val, &orient_ref);
            if (st != PRO_TK_NO_ERROR) {
                ext_emit_error("reference", st, 0, "Could not resolve orient_ref for surface_fill.");
                return;
            }
            has_second_perp = ext_find_second_perp_plane(solid, &sketch_plane, &orient_ref, &second_perp);
        } else if (!ext_auto_select_orient_plane(solid, &sketch_plane, &orient_ref, &second_perp, &has_second_perp)) {
            ext_emit_error("reference", PRO_TK_E_NOT_FOUND, 0, "Could not auto-select orient_ref for surface_fill.");
            return;
        }

        const char *view_dir_str = "side_one";
        jobj_get_string(req, "view_dir", &view_dir_str);
        ProSecViewDirType view_dir = (strcmp(view_dir_str, "side_two") == 0)
            ? PRO_SEC_VIEW_DIR_SIDE_TWO : PRO_SEC_VIEW_DIR_SIDE_ONE;

        const char *orient_dir_str = "right";
        jobj_get_string(req, "orient_dir", &orient_dir_str);
        ProSecOrientDirType orient_dir = PRO_SEC_ORIENT_DIR_RIGHT;
        if (strcmp(orient_dir_str, "left") == 0) orient_dir = PRO_SEC_ORIENT_DIR_LEFT;
        else if (strcmp(orient_dir_str, "up") == 0) orient_dir = PRO_SEC_ORIENT_DIR_UP;
        else if (strcmp(orient_dir_str, "down") == 0) orient_dir = PRO_SEC_ORIENT_DIR_DOWN;

        st = ext_create_flat_cap_internal(
            solid, &sketch_plane, &orient_ref, has_second_perp, &second_perp,
            view_dir, orient_dir, sec_json, len_to_mm,
            has_name ? feat_name_w : NULL,
            &feat, &quilt_item, &errors, sec_diag, sizeof(sec_diag)
        );
    } else {
        /* Mode A: Reference existing closed sketch feature (or curve's owning sketch feature) */
        ProFeature ref_feat;
        memset(&ref_feat, 0, sizeof(ref_feat));
        if (has_sketch_fid) {
            st = ProFeatureInit(solid, sketch_fid, &ref_feat);
            if (st != PRO_TK_NO_ERROR) {
                ext_emit_error("reference", st, 0, "Could not resolve sketch_feature_id for surface_fill.");
                return;
            }
        } else {
            ProGeomitem crv_gitem;
            st = ProModelitemInit((ProMdl)solid, curve_id, PRO_CURVE, (ProModelitem *)&crv_gitem);
            if (st == PRO_TK_NO_ERROR)
                st = ProGeomitemFeatureGet(&crv_gitem, &ref_feat);
            if (st != PRO_TK_NO_ERROR) {
                ext_emit_error("reference", st, 0, "Could not resolve owning sketch feature for curve_id.");
                return;
            }
        }

        ProElement tree = NULL, sec_elem = NULL;
        st = ProElementAlloc(PRO_E_FEATURE_TREE, &tree);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_TYPE, PRO_FEAT_DATUM_SURF);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_int(tree, PRO_E_FEATURE_FORM, PRO_FLAT);
        if (st == PRO_TK_NO_ERROR && has_name) st = ext_elem_add_wstr(tree, PRO_E_STD_FEATURE_NAME, feat_name_w);
        if (st == PRO_TK_NO_ERROR) st = ext_elem_add_compound(tree, PRO_E_STD_SECTION, &sec_elem);
        if (st == PRO_TK_NO_ERROR)
            st = ext_elem_add_item_ref(sec_elem, PRO_E_SEC_USE_SKETCH, (const ProModelitem *)&ref_feat);

        if (st == PRO_TK_NO_ERROR)
            st = ext_create_feature(solid, tree, PRO_FEAT_CR_NO_OPTS, &feat, &errors);
        if (tree) ProElementFree(&tree);
        if (st == PRO_TK_NO_ERROR) {
            if (!ext_get_feature_first_geom(&feat, PRO_QUILT, &quilt_item))
                st = PRO_TK_E_NOT_FOUND;
        }
    }

    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("surface_fill", st, 0,
                          sec_diag[0] ? sec_diag : "Failed to create planar Fill surface feature.",
                          &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    int surf_ids[EXT_MAX_SURFACES];
    int surf_count = 0;
    double area_model = 0.0;
    ext_collect_quilt_surfaces(solid, quilt_item.id, &feat, surf_ids, EXT_MAX_SURFACES, &surf_count, &area_model);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "quilt_id", &first); jb_int(&out, quilt_item.id);
    ext_append_int_array(&out, &first, "surface_ids", surf_ids, surf_count);
    jb_key(&out, "area_mm2", &first); jb_double(&out, area_model * len_to_mm * len_to_mm);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

static void op_quilt_merge(const jval_t *req)
{
    ProSolid solid = NULL;
    ProMdlType mtype = PRO_MDL_PART;
    ProError st = ext_resolve_solid(req, &solid, &mtype, 1);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("model", st, 0, "Target part is not loaded in the attached Creo session.");
        return;
    }

    int qa_id = -1, qb_id = -1;
    if (!jobj_get_int(req, "quilt_a_id", &qa_id) || qa_id < 0 ||
        !jobj_get_int(req, "quilt_b_id", &qb_id) || qb_id < 0 || qa_id == qb_id) {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "quilt_merge requires two distinct non-negative quilt_a_id and quilt_b_id.");
        return;
    }

    const char *mtype_str = "join";
    jobj_get_string(req, "merge_type", &mtype_str);
    ProSrfMrgType mrg_type = PRO_SRF_MRG_JOIN;
    if (strcmp(mtype_str, "join") == 0) mrg_type = PRO_SRF_MRG_JOIN;
    else if (strcmp(mtype_str, "intersect") == 0) mrg_type = PRO_SRF_MRG_INTSCT;
    else {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "merge_type must be 'join' or 'intersect'.");
        return;
    }

    const char *side_a_str = "side_one";
    const char *side_b_str = "side_one";
    jobj_get_string(req, "side_a", &side_a_str);
    jobj_get_string(req, "side_b", &side_b_str);
    ProSrfMrgQltSide side_a = PRO_SRF_MRG_QLT_SIDE_1;
    ProSrfMrgQltSide side_b = PRO_SRF_MRG_QLT_SIDE_1;
    if (strcmp(side_a_str, "side_one") == 0) side_a = PRO_SRF_MRG_QLT_SIDE_1;
    else if (strcmp(side_a_str, "side_two") == 0) side_a = PRO_SRF_MRG_QLT_SIDE_2;
    else {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "side_a must be 'side_one' or 'side_two'.");
        return;
    }
    if (strcmp(side_b_str, "side_one") == 0) side_b = PRO_SRF_MRG_QLT_SIDE_1;
    else if (strcmp(side_b_str, "side_two") == 0) side_b = PRO_SRF_MRG_QLT_SIDE_2;
    else {
        ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "side_b must be 'side_one' or 'side_two'.");
        return;
    }

    const char *feat_name_utf8 = NULL;
    wchar_t feat_name_w[PRO_NAME_SIZE] = {0};
    int has_name = 0;
    if (jobj_get_string(req, "name", &feat_name_utf8)) {
        if (!ext_valid_feature_name(feat_name_utf8, feat_name_w, PRO_NAME_SIZE)) {
            ext_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid quilt merge feature name.");
            return;
        }
        has_name = 1;
    }

    ProModelitem qa, qb;
    st = ProModelitemInit((ProMdl)solid, qa_id, PRO_QUILT, &qa);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve quilt_a_id.");
        return;
    }
    st = ProModelitemInit((ProMdl)solid, qb_id, PRO_QUILT, &qb);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("reference", st, 0, "Could not resolve quilt_b_id.");
        return;
    }

    double len_to_mm = 1.0;
    ext_get_length_unit_to_mm((ProMdl)solid, &len_to_mm);
    double vol_before = 0.0;
    st = ext_read_solid_volume_mm3(solid, len_to_mm, &vol_before, NULL);
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error("preflight", st, 0, "Could not read solid volume before quilt_merge.");
        return;
    }

    ProFeature feat;
    ProModelitem merged_quilt;
    ProErrorlist errors = {0};
    st = ext_merge_two_quilts_ex(
        solid, &qa, &qb, mrg_type, side_a, side_b,
        has_name ? feat_name_w : NULL,
        &feat, &merged_quilt, &errors
    );
    if (st != PRO_TK_NO_ERROR) {
        ext_emit_error_ex("quilt_merge", st, 0, "Failed to merge quilts.", &errors, -1, NULL, 0);
        return;
    }

    ext_write_receipt_t receipt;
    if (!ext_verify_write_receipt(solid, &feat, len_to_mm, vol_before, 0, &receipt))
        return;

    int surf_ids[EXT_MAX_SURFACES];
    int surf_count = 0;
    ext_collect_quilt_surfaces(solid, merged_quilt.id, &feat, surf_ids, EXT_MAX_SURFACES, &surf_count, NULL);

    char model_name[PRO_MDLNAME_SIZE * 4] = {0};
    ext_model_full_name_utf8((ProMdl)solid, mtype, model_name, sizeof(model_name));

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    ext_append_receipt_fields(&out, &first, model_name, &receipt);
    jb_key(&out, "quilt_id", &first); jb_int(&out, merged_quilt.id);
    ext_append_int_array(&out, &first, "surface_ids", surf_ids, surf_count);
    jb_key(&out, "merge_type", &first); jb_str(&out, mtype_str);
    jb_key(&out, "side_a", &first); jb_str(&out, side_a_str);
    jb_key(&out, "side_b", &first); jb_str(&out, side_b_str);
    jb_char(&out, '}');
    ext_emit_json_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                           Extended Op Dispatcher                          */
/* ========================================================================= */

int run_features_ext_op(const char *op, const jval_t *req)
{
    if (!op || !req) return 0;
    if (strcmp(op, "sketch_feature") == 0 || strcmp(op, "sketch_create") == 0) {
        op_sketch_feature(req);
        return 1;
    }
    if (strcmp(op, "shell_feature") == 0) {
        op_shell_feature(req);
        return 1;
    }
    if (strcmp(op, "draft_feature") == 0) {
        op_draft_feature(req);
        return 1;
    }
    if (strcmp(op, "rib_feature") == 0) {
        op_rib_feature(req);
        return 1;
    }
    if (strcmp(op, "mirror_feature") == 0) {
        op_mirror_feature(req);
        return 1;
    }
    if (strcmp(op, "sweep_feature") == 0) {
        op_sweep_feature(req);
        return 1;
    }
    if (strcmp(op, "blend_feature") == 0) {
        op_blend_feature(req);
        return 1;
    }
    if (strcmp(op, "tapped_hole_feature") == 0) {
        op_tapped_hole_feature(req);
        return 1;
    }
    if (strcmp(op, "datum_axis_create") == 0) {
        op_datum_axis_create(req);
        return 1;
    }
    if (strcmp(op, "datum_point_create") == 0) {
        op_datum_point_create(req);
        return 1;
    }
    if (strcmp(op, "datum_csys_create") == 0) {
        op_datum_csys_create(req);
        return 1;
    }
    if (strcmp(op, "datum_curve_3d_points") == 0) {
        op_datum_curve_3d_points(req);
        return 1;
    }
    if (strcmp(op, "surface_boundary_blend") == 0) {
        op_surface_boundary_blend(req);
        return 1;
    }
    if (strcmp(op, "surface_fill") == 0) {
        op_surface_fill(req);
        return 1;
    }
    if (strcmp(op, "quilt_merge") == 0) {
        op_quilt_merge(req);
        return 1;
    }
    return 0;
}

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include <ProAnnotation.h>
#include <ProArray.h>
#include <ProBomballoon.h>
#include <ProCurvedata.h>
#include <ProDimension.h>
#include <ProDrawing.h>
#include <ProDrawingView.h>
#include <ProDtlattach.h>
#include <ProDtlentity.h>
#include <ProDtlitem.h>
#include <ProDtlnote.h>
#include <ProDtlsymdef.h>
#include <ProDtlsyminst.h>
#include <ProDwgtable.h>
#include <ProFeatType.h>
#include <ProFeature.h>
#include <ProGtol.h>
#include <ProGtolAttach.h>
#include <ProMdl.h>
#include <ProModelitem.h>
#include <ProNote.h>
#include <ProPDF.h>
#include <ProPrint.h>
#include <ProSelection.h>
#include <ProSolid.h>
#include <ProUtil.h>
#include <ProView.h>
#include <ProWindows.h>
#include <ProXsec.h>

#include "drawing.h"
#include "json_mini.h"
#include "modeling.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/* ========================================================================= */
/*                           Local JSON & String Helpers                     */
/* ========================================================================= */

static int drw_utf8_to_wide(const char *utf8, wchar_t *dst, size_t dst_cap)
{
    if (!utf8 || !dst || dst_cap == 0)
        return 0;
    if (utf8[0] == '\0') {
        dst[0] = L'\0';
        return 1;
    }
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, dst, (int)dst_cap) > 0;
}

static void drw_trim_wide_trailing(wchar_t *s)
{
    if (!s) return;
    size_t n = wcslen(s);
    while (n > 0 && (s[n - 1] == L'\n' || s[n - 1] == L'\r' || s[n - 1] == L' ' || s[n - 1] == L'\t')) {
        s[--n] = L'\0';
    }
}

static void drw_emit_line(const jbuf_t *b)
{
    if (!b || b->oom || !b->data) {
        const char *err = "{\"ok\":false,\"stage\":\"memory\",\"toolkit_code\":-1,\"created\":false}";
        modeling_emit_json(err, strlen(err));
        return;
    }
    modeling_emit_json(b->data, b->len);
}

static void drw_emit_error(const char *stage, ProError status, int changed, const char *message)
{
    jbuf_t b;
    jb_init(&b);
    jb_char(&b, '{');
    int first = 1;
    jb_key(&b, "ok", &first); jb_bool(&b, 0);
    jb_key(&b, "stage", &first); jb_str(&b, stage ? stage : "drawing");
    jb_key(&b, "toolkit_code", &first); jb_int(&b, (long long)status);
    jb_key(&b, "created", &first); jb_bool(&b, changed ? 1 : 0);
    if (message && message[0]) {
        jb_key(&b, "message", &first); jb_str(&b, message);
    }
    jb_char(&b, '}');
    drw_emit_line(&b);
    jb_free(&b);
}

static int drw_strip_ext(const char *filename, wchar_t *stem_out, size_t stem_cap, ProMdlType *type_out)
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
    return drw_utf8_to_wide(buf, stem_out, stem_cap);
}

static void drw_activate_window(ProDrawing drawing)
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

static void drw_repaint_window(ProDrawing drawing)
{
    if (!drawing) return;
    int win_id = -1;
    if (ProMdlWindowGet((ProMdl)drawing, &win_id) == PRO_TK_NO_ERROR && win_id >= 0) {
        ProWindowRepaint(win_id);
    }
}

/*
 * Creo drawing logical screen coordinates vs physical sheet coordinates (mm):
 * ProDrawingSheetTrfGet returns the sheet-to-screen (or screen-to-sheet) transform.
 * Empirical check on Creo 13.4: for an A3 sheet (420 x 297 mm), ProDrawingSheetSizeGet
 * returns (420, 297) while logical screen X spans 0..1000 and Y spans 0..707.14
 * (scale = 1000.0 / sheet_width_mm). We read ProDrawingSheetTrfGet first and fall back
 * cleanly to 1000.0 / width_mm when the matrix is identity or unavailable.
 */
static void drw_get_sheet_mm_to_screen(ProDrawing drawing, int sheet, double *kx_out, double *ky_out, double *tx_out, double *ty_out)
{
    if (sheet < 1) sheet = 1;
    ProPlotPaperSize psize = A3_SIZE_PLOT;
    double w = 420.0, h = 297.0;
    if (ProDrawingSheetSizeGet(drawing, sheet, &psize, &w, &h) == PRO_TK_NO_ERROR && w > 10.0) {
        if (w < 60.0) { w *= 25.4; h *= 25.4; }
    } else {
        w = 420.0; h = 297.0;
    }

    double kx = 1000.0 / w;
    double ky = 1000.0 / w;
    double tx = 0.0, ty = 0.0;

    ProName sname = {0};
    ProMatrix trf;
    memset(trf, 0, sizeof(trf));
    if (ProDrawingSheetTrfGet(drawing, sheet, sname, trf) == PRO_TK_NO_ERROR) {
        double m00 = trf[0][0];
        double m11 = trf[1][1];
        /* Creo stores translation in row 3 (trf[3][0], trf[3][1]) or col 3 */
        double offx = (fabs(trf[3][0]) > 1e-6) ? trf[3][0] : trf[0][3];
        double offy = (fabs(trf[3][1]) > 1e-6) ? trf[3][1] : trf[1][3];
        if (fabs(m00) > 1.2 && fabs(m00) < 10.0) {
            /* Direct sheet(mm) -> screen transform */
            kx = m00;
            ky = (fabs(m11) > 1.2) ? m11 : m00;
            tx = offx;
            ty = offy;
        } else if (fabs(m00) > 0.05 && fabs(m00) < 0.95) {
            /* Inverse screen -> sheet(mm) transform: x_mm = sx*m00 + offx => sx = (x_mm - offx)/m00 */
            kx = 1.0 / m00;
            ky = (fabs(m11) > 0.05) ? (1.0 / m11) : kx;
            tx = -offx * kx;
            ty = -offy * ky;
        }
    }
    if (kx_out) *kx_out = kx;
    if (ky_out) *ky_out = ky;
    if (tx_out) *tx_out = tx;
    if (ty_out) *ty_out = ty;
}

static double drw_mm_to_screen_scale(ProDrawing drawing, int sheet)
{
    double kx = 1000.0 / 420.0;
    drw_get_sheet_mm_to_screen(drawing, sheet, &kx, NULL, NULL, NULL);
    return kx;
}

static void drw_mm_to_screen(ProDrawing drawing, int sheet, double x_mm, double y_mm, ProPoint3d out_scr)
{
    double kx, ky, tx, ty;
    drw_get_sheet_mm_to_screen(drawing, sheet, &kx, &ky, &tx, &ty);
    out_scr[0] = x_mm * kx + tx;
    out_scr[1] = y_mm * ky + ty;
    out_scr[2] = 0.0;
}

static void drw_screen_outline_to_mm(ProDrawing drawing, int sheet, ProPoint3d outline[2], ProPoint3d out_mm[2])
{
    double kx, ky, tx, ty;
    drw_get_sheet_mm_to_screen(drawing, sheet, &kx, &ky, &tx, &ty);
    double ix = (fabs(kx) > 1e-9) ? (1.0 / kx) : 1.0;
    double iy = (fabs(ky) > 1e-9) ? (1.0 / ky) : 1.0;
    out_mm[0][0] = (outline[0][0] - tx) * ix;
    out_mm[0][1] = (outline[0][1] - ty) * iy;
    out_mm[0][2] = 0.0;
    out_mm[1][0] = (outline[1][0] - tx) * ix;
    out_mm[1][1] = (outline[1][1] - ty) * iy;
    out_mm[1][2] = 0.0;
}

static void drw_apply_view_display_style(ProDrawing drawing, ProView view, const char *style_name)
{
    if (!drawing || !view) return;
    ProDrawingViewDisplay disp;
    memset(&disp, 0, sizeof(disp));
    if (ProDrawingViewDisplayGet(drawing, view, &disp) != PRO_TK_NO_ERROR) {
        disp.style = PRO_DISPSTYLE_HIDDEN_LINE;
        disp.quilt_hlr = PRO_B_FALSE;
        disp.tangent_edge_display = PRO_TANEDGE_DIMMED;
        disp.cable_display = PRO_CABLEDISP_DEFAULT;
        disp.concept_model = PRO_B_FALSE;
        disp.weld_xsec = PRO_B_FALSE;
    }
    if (!style_name || _stricmp(style_name, "hidden_line") == 0 || _stricmp(style_name, "hidden") == 0) {
        disp.style = PRO_DISPSTYLE_HIDDEN_LINE;
        disp.tangent_edge_display = PRO_TANEDGE_DIMMED;
    } else if (_stricmp(style_name, "no_hidden") == 0) {
        disp.style = PRO_DISPSTYLE_NO_HIDDEN;
        disp.tangent_edge_display = PRO_TANEDGE_DIMMED;
    } else if (_stricmp(style_name, "wireframe") == 0) {
        disp.style = PRO_DISPSTYLE_WIREFRAME;
        disp.tangent_edge_display = PRO_TANEDGE_DIMMED;
    } else if (_stricmp(style_name, "shaded_with_edges") == 0 || _stricmp(style_name, "shaded") == 0) {
        disp.style = PRO_DISPSTYLE_SHADED_WITH_EDGES;
        disp.tangent_edge_display = PRO_TANEDGE_NONE;
    }
    ProDrawingViewDisplaySet(drawing, view, &disp);
}

static void drw_clean_template_artifacts(ProDrawing drawing, int sheet)
{
    /* 1. Delete built-in template placeholder symbols (FRONT_VIEW, TOP_VIEW, RIGHT_VIEW, VIEW_TEMPLATE_*) */
    ProDtlsyminst *syms = NULL;
    if (ProDrawingDtlsyminstsCollect(drawing, sheet, &syms) == PRO_TK_NO_ERROR && syms) {
        int n = 0;
        ProArraySizeGet(syms, &n);
        for (int i = 0; i < n; ++i) {
            ProDtlsyminstdata sdata = NULL;
            ProDtlsymdef sdef;
            ProDtlsymdefdata ddata = NULL;
            ProName sname = {0};
            if (ProDtlsyminstDataGet(&syms[i], PRODISPMODE_NUMERIC, &sdata) == PRO_TK_NO_ERROR && sdata) {
                if (ProDtlsyminstdataDefGet(sdata, &sdef) == PRO_TK_NO_ERROR &&
                    ProDtlsymdefDataGet(&sdef, &ddata) == PRO_TK_NO_ERROR && ddata) {
                    ProDtlsymdefdataNameGet(ddata, sname);
                    ProDtlsymdefdataFree(ddata);
                }
                ProDtlsyminstdataFree(sdata);
            }
            if (wcsstr(sname, L"VIEW") != NULL || wcsstr(sname, L"TEMPLATE") != NULL) {
                ProDtlsyminstDelete(&syms[i]);
            }
        }
        ProArrayFree((ProArray *)&syms);
    }

    /* 2. Delete default ANSI template boilerplate tolerance notes (X.X +-0.1, X.XX, ANG) */
    ProDtlnote *notes = NULL;
    if (ProDrawingDtlnotesCollect(drawing, NULL, sheet, &notes) == PRO_TK_NO_ERROR && notes) {
        int n = 0;
        ProArraySizeGet(notes, &n);
        for (int i = 0; i < n; ++i) {
            ProDtlnotedata ndata = NULL;
            if (ProDtlnoteDataGet(&notes[i], NULL, PRODISPMODE_NUMERIC, &ndata) != PRO_TK_NO_ERROR || !ndata)
                continue;
            int is_boilerplate = 0;
            ProDtlnoteline *lines = NULL;
            if (ProDtlnotedataLinesCollect(ndata, &lines) == PRO_TK_NO_ERROR && lines) {
                int nl = 0;
                ProArraySizeGet(lines, &nl);
                for (int li = 0; li < nl && !is_boilerplate; ++li) {
                    ProDtlnotetext *texts = NULL;
                    if (ProDtlnotelineTextsCollect(lines[li], &texts) == PRO_TK_NO_ERROR && texts) {
                        int nt = 0;
                        ProArraySizeGet(texts, &nt);
                        for (int ti = 0; ti < nt; ++ti) {
                            ProLine wline = {0};
                            if (ProDtlnotetextStringGet(texts[ti], wline) == PRO_TK_NO_ERROR) {
                                if (wcsstr(wline, L"X.X") != NULL || wcsstr(wline, L"VIEW_TEMPLATE") != NULL) {
                                    is_boilerplate = 1;
                                    break;
                                }
                            }
                        }
                        ProArrayFree((ProArray *)&texts);
                    }
                }
                ProArrayFree((ProArray *)&lines);
            }
            ProDtlnotedataFree(ndata);
            if (is_boilerplate) {
                ProDtlnoteDelete(&notes[i], NULL);
            }
        }
        ProArrayFree((ProArray *)&notes);
    }
}

static void drw_add_line_mm(ProDrawing drawing, ProView bg_view, int sheet, double x1, double y1, double x2, double y2, double width_mm)
{
    ProPoint3d p1, p2;
    drw_mm_to_screen(drawing, sheet, x1, y1, p1);
    drw_mm_to_screen(drawing, sheet, x2, y2, p2);
    ProCurvedata curve;
    memset(&curve, 0, sizeof(curve));
    if (ProLinedataInit(p1, p2, &curve) != PRO_TK_NO_ERROR)
        return;
    ProDtlentitydata edata = NULL;
    if (ProDtlentitydataAlloc((ProMdl)drawing, &edata) != PRO_TK_NO_ERROR || !edata)
        return;
    ProDtlentitydataCurveSet(edata, &curve);
    if (bg_view) ProDtlentitydataViewSet(edata, bg_view);
    if (width_mm > 0.0) {
        double k = drw_mm_to_screen_scale(drawing, sheet);
        ProDtlentitydataWidthSet(edata, width_mm * k);
    }
    ProDtlentity ent;
    memset(&ent, 0, sizeof(ent));
    if (ProDtlentityCreate((ProMdl)drawing, NULL, edata, &ent) == PRO_TK_NO_ERROR) {
        ProDtlentityDraw(&ent);
    }
    ProDtlentitydataFree(edata);
}

static ProError drw_resolve_drawing(const jval_t *req, ProDrawing *drawing_out)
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
    if (!drw_strip_ext(drawing_name, stem, PRO_MDLNAME_SIZE, &mt))
        return PRO_TK_BAD_INPUTS;
    ProMdl mdl = NULL;
    ProError st = ProMdlnameInit(stem, PRO_MDL_DRAWING, &mdl);
    if (st == PRO_TK_NO_ERROR && mdl)
        *drawing_out = (ProDrawing)mdl;
    return st;
}

static ProError drw_find_view_by_name(ProDrawing drawing, const char *view_name_utf8, ProView *view_out)
{
    if (!view_name_utf8 || !view_name_utf8[0])
        return PRO_TK_BAD_INPUTS;
    wchar_t target[PRO_NAME_SIZE] = {0};
    if (!drw_utf8_to_wide(view_name_utf8, target, PRO_NAME_SIZE))
        return PRO_TK_BAD_INPUTS;

    ProView *views = NULL;
    ProError st = ProDrawingViewsCollect(drawing, &views);
    if (st != PRO_TK_NO_ERROR || !views)
        return st == PRO_TK_NO_ERROR ? PRO_TK_E_NOT_FOUND : st;

    int count = 0;
    ProArraySizeGet(views, &count);
    ProError found = PRO_TK_E_NOT_FOUND;
    for (int i = 0; i < count; ++i) {
        ProName name = {0};
        if (ProDrawingViewNameGet(drawing, views[i], name) == PRO_TK_NO_ERROR &&
            _wcsicmp(name, target) == 0) {
            *view_out = views[i];
            found = PRO_TK_NO_ERROR;
            break;
        }
    }
    ProArrayFree((ProArray *)&views);
    return found;
}

static void drw_emit_point2(jbuf_t *b, double x, double y)
{
    jb_char(b, '[');
    jb_double(b, x);
    jb_char(b, ',');
    jb_double(b, y);
    jb_char(b, ']');
}

static void drw_emit_outline(jbuf_t *b, ProPoint3d outline[2])
{
    jb_char(b, '{');
    int f = 1;
    jb_key(b, "xmin", &f); jb_double(b, outline[0][0]);
    jb_key(b, "ymin", &f); jb_double(b, outline[0][1]);
    jb_key(b, "xmax", &f); jb_double(b, outline[1][0]);
    jb_key(b, "ymax", &f); jb_double(b, outline[1][1]);
    jb_char(b, '}');
}

static const char *drw_view_type_str(ProViewType vt)
{
    switch (vt) {
        case PRO_VIEW_GENERAL: return "general";
        case PRO_VIEW_PROJECTION: return "projection";
        case PRO_VIEW_AUXILIARY: return "auxiliary";
        case PRO_VIEW_DETAIL: return "detail";
        case PRO_VIEW_REVOLVE: return "revolve";
        case PRO_VIEW_COPY_AND_ALIGN: return "copy_and_align";
        case PRO_VIEW_OF_FLAT_TYPE: return "flat";
        default: return "other";
    }
}

static const char *drw_gtol_type_str(ProGtolType gt)
{
    switch (gt) {
        case PROGTOLTYPE_STRAIGHTNESS: return "straightness";
        case PROGTOLTYPE_FLATNESS: return "flatness";
        case PROGTOLTYPE_CIRCULAR: return "circularity";
        case PROGTOLTYPE_CYLINDRICAL: return "cylindricity";
        case PROGTOLTYPE_LINE: return "profile_of_line";
        case PROGTOLTYPE_SURFACE: return "profile_of_surface";
        case PROGTOLTYPE_ANGULAR: return "angularity";
        case PROGTOLTYPE_PERPENDICULAR: return "perpendicularity";
        case PROGTOLTYPE_PARALLEL: return "parallelism";
        case PROGTOLTYPE_POSITION: return "position";
        case PROGTOLTYPE_CONCENTRICITY: return "concentricity";
        case PROGTOLTYPE_SYMMETRY: return "symmetry";
        case PROGTOLTYPE_CIRCULAR_RUNOUT: return "circular_runout";
        case PROGTOLTYPE_TOTAL_RUNOUT: return "total_runout";
        default: return "unknown";
    }
}

static ProGtolType drw_parse_gtol_type(const char *name)
{
    if (!name) return PROGTOLTYPE_UNKNOWN;
    if (_stricmp(name, "straightness") == 0) return PROGTOLTYPE_STRAIGHTNESS;
    if (_stricmp(name, "flatness") == 0) return PROGTOLTYPE_FLATNESS;
    if (_stricmp(name, "circularity") == 0 || _stricmp(name, "roundness") == 0) return PROGTOLTYPE_CIRCULAR;
    if (_stricmp(name, "cylindricity") == 0) return PROGTOLTYPE_CYLINDRICAL;
    if (_stricmp(name, "profile_of_line") == 0 || _stricmp(name, "line") == 0) return PROGTOLTYPE_LINE;
    if (_stricmp(name, "profile_of_surface") == 0 || _stricmp(name, "surface") == 0) return PROGTOLTYPE_SURFACE;
    if (_stricmp(name, "angularity") == 0) return PROGTOLTYPE_ANGULAR;
    if (_stricmp(name, "perpendicularity") == 0 || _stricmp(name, "perpendicular") == 0) return PROGTOLTYPE_PERPENDICULAR;
    if (_stricmp(name, "parallelism") == 0 || _stricmp(name, "parallel") == 0) return PROGTOLTYPE_PARALLEL;
    if (_stricmp(name, "position") == 0) return PROGTOLTYPE_POSITION;
    if (_stricmp(name, "concentricity") == 0 || _stricmp(name, "coaxiality") == 0) return PROGTOLTYPE_CONCENTRICITY;
    if (_stricmp(name, "symmetry") == 0) return PROGTOLTYPE_SYMMETRY;
    if (_stricmp(name, "circular_runout") == 0 || _stricmp(name, "runout") == 0) return PROGTOLTYPE_CIRCULAR_RUNOUT;
    if (_stricmp(name, "total_runout") == 0) return PROGTOLTYPE_TOTAL_RUNOUT;
    return PROGTOLTYPE_UNKNOWN;
}

static const char *drw_tol_type_str(ProDimToleranceType tt)
{
    switch (tt) {
        case PRO_TOL_DEFAULT: return "nominal";
        case PRO_TOL_LIMITS: return "limits";
        case PRO_TOL_PLUS_MINUS: return "plus_minus";
        case PRO_TOL_PLUS_MINUS_SYM: return "symmetric";
        case PRO_DIM_TOL_SYM_SUPERSCRIPT: return "symmetric_superscript";
        case PRO_DIM_TOL_BASIC: return "basic";
        default: return "other";
    }
}

/* ========================================================================= */
/*                    Visitors for drawing_inspect_full                      */
/* ========================================================================= */

typedef struct {
    ProDrawing drawing;
    jbuf_t *out;
    int first_item;
    int count;
    int max_items;
    int only_displayed;
} dim_visit_ctx_t;

static ProError drw_dim_visit_cb(ProDimension *dim, ProError status, ProAppData app_data)
{
    (void)status;
    dim_visit_ctx_t *ctx = (dim_visit_ctx_t *)app_data;
    if (!ctx || ctx->count >= ctx->max_items)
        return PRO_TK_NO_ERROR;

    ProBoolean displayed = PRO_B_TRUE;
    if (ctx->only_displayed) {
        if (ProDrawingDimensionIsDisplayed(ctx->drawing, dim, &displayed) != PRO_TK_NO_ERROR ||
            displayed != PRO_B_TRUE) {
            return PRO_TK_NO_ERROR;
        }
    }

    double val = 0.0;
    double upper = 0.0, lower = 0.0;
    ProDimToleranceType tol_type = PRO_TOL_DEFAULT;
    ProName sym = {0};
    ProView view = NULL;
    ProName view_name = {0};
    ProPoint3d pos = {0.0, 0.0, 0.0};
    int has_pos = 0;
    int sheet = 0;

    if (ProDimensionDisplayedValueGet(dim, &val) != PRO_TK_NO_ERROR)
        ProDimensionValueGet(dim, &val);
    ProDimensionSymbolGet(dim, sym);
    ProDimensionToltypeGet(dim, &tol_type);
    ProDimensionToleranceGet(dim, &upper, &lower);
    if (ProDrawingDimensionViewGet(ctx->drawing, dim, &view) == PRO_TK_NO_ERROR && view) {
        ProDrawingViewNameGet(ctx->drawing, view, view_name);
        ProDrawingViewSheetGet(ctx->drawing, view, &sheet);
    }
    if (ProDrawingDimensionPosGet(ctx->drawing, dim, pos) == PRO_TK_NO_ERROR)
        has_pos = 1;

    if (!ctx->first_item) jb_char(ctx->out, ',');
    ctx->first_item = 0;
    ctx->count += 1;

    jb_char(ctx->out, '{');
    int f = 1;
    jb_key(ctx->out, "id", &f); jb_int(ctx->out, dim->id);
    jb_key(ctx->out, "type", &f); jb_str(ctx->out, dim->type == PRO_REF_DIMENSION ? "reference" : "dimension");
    jb_key(ctx->out, "symbol", &f); jb_wstr(ctx->out, sym);
    jb_key(ctx->out, "value", &f); jb_double(ctx->out, val);
    jb_key(ctx->out, "tolerance_type", &f); jb_str(ctx->out, drw_tol_type_str(tol_type));
    jb_key(ctx->out, "upper_tol", &f); jb_double(ctx->out, upper);
    jb_key(ctx->out, "lower_tol", &f); jb_double(ctx->out, lower);
    if (view_name[0]) {
        jb_key(ctx->out, "view", &f); jb_wstr(ctx->out, view_name);
    }
    if (sheet > 0) {
        jb_key(ctx->out, "sheet", &f); jb_int(ctx->out, sheet);
    }
    if (has_pos) {
        jb_key(ctx->out, "location", &f); drw_emit_point2(ctx->out, pos[0], pos[1]);
    }
    jb_char(ctx->out, '}');
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProDrawing drawing;
    jbuf_t *out;
    int first_item;
    int count;
} gtol_visit_ctx_t;

static ProError drw_gtol_visit_cb(ProGtol *gtol, ProError status, ProAppData app_data)
{
    (void)status;
    gtol_visit_ctx_t *ctx = (gtol_visit_ctx_t *)app_data;
    if (!ctx) return PRO_TK_NO_ERROR;

    ProGtolType gtype = PROGTOLTYPE_UNKNOWN;
    ProGtolTypeGet(gtol, &gtype);
    wchar_t *primary = NULL, *secondary = NULL, *tertiary = NULL;
    ProGtolDatumReferencesGet(gtol, &primary, &secondary, &tertiary);
    wchar_t *prefix = NULL, *suffix = NULL, *right_text = NULL;
    ProGtolPrefixGet(gtol, &prefix);
    ProGtolSuffixGet(gtol, &suffix);
    ProGtolRightTextGet(gtol, &right_text);

    wchar_t **comp_values = NULL, **comp_pri = NULL, **comp_sec = NULL, **comp_ter = NULL;
    ProGtolCompositeGet(gtol, &comp_values, &comp_pri, &comp_sec, &comp_ter);

    ProLineEnvelope env;
    memset(env, 0, sizeof(env));
    int has_env = (ProGtolEnvelopeGet(gtol, NULL, env) == PRO_TK_NO_ERROR);

    if (!ctx->first_item) jb_char(ctx->out, ',');
    ctx->first_item = 0;
    ctx->count += 1;

    jb_char(ctx->out, '{');
    int f = 1;
    jb_key(ctx->out, "id", &f); jb_int(ctx->out, gtol->id);
    jb_key(ctx->out, "type", &f); jb_str(ctx->out, drw_gtol_type_str(gtype));
    if (comp_values) {
        int n = 0;
        ProArraySizeGet(comp_values, &n);
        if (n > 0 && comp_values[0]) {
            jb_key(ctx->out, "value", &f); jb_wstr(ctx->out, comp_values[0]);
        }
    }
    if (primary && primary[0]) { jb_key(ctx->out, "primary_datum", &f); jb_wstr(ctx->out, primary); }
    if (secondary && secondary[0]) { jb_key(ctx->out, "secondary_datum", &f); jb_wstr(ctx->out, secondary); }
    if (tertiary && tertiary[0]) { jb_key(ctx->out, "tertiary_datum", &f); jb_wstr(ctx->out, tertiary); }
    if (prefix && prefix[0]) { jb_key(ctx->out, "prefix", &f); jb_wstr(ctx->out, prefix); }
    if (suffix && suffix[0]) { jb_key(ctx->out, "suffix", &f); jb_wstr(ctx->out, suffix); }
    if (right_text && right_text[0]) { jb_key(ctx->out, "right_text", &f); jb_wstr(ctx->out, right_text); }
    if (has_env) {
        double xmin = env[0][0], xmax = env[0][0], ymin = env[0][1], ymax = env[0][1];
        for (int k = 1; k < 4; ++k) {
            if (env[k][0] < xmin) xmin = env[k][0];
            if (env[k][0] > xmax) xmax = env[k][0];
            if (env[k][1] < ymin) ymin = env[k][1];
            if (env[k][1] > ymax) ymax = env[k][1];
        }
        jb_key(ctx->out, "bbox", &f);
        jb_char(ctx->out, '{');
        int bf = 1;
        jb_key(ctx->out, "xmin", &bf); jb_double(ctx->out, xmin);
        jb_key(ctx->out, "ymin", &bf); jb_double(ctx->out, ymin);
        jb_key(ctx->out, "xmax", &bf); jb_double(ctx->out, xmax);
        jb_key(ctx->out, "ymax", &bf); jb_double(ctx->out, ymax);
        jb_char(ctx->out, '}');
    }
    jb_char(ctx->out, '}');

    if (primary) ProWstringFree(primary);
    if (secondary) ProWstringFree(secondary);
    if (tertiary) ProWstringFree(tertiary);
    if (prefix) ProWstringFree(prefix);
    if (suffix) ProWstringFree(suffix);
    if (right_text) ProWstringFree(right_text);
    if (comp_values) ProWstringproarrayFree(comp_values);
    if (comp_pri) ProWstringproarrayFree(comp_pri);
    if (comp_sec) ProWstringproarrayFree(comp_sec);
    if (comp_ter) ProWstringproarrayFree(comp_ter);
    return PRO_TK_NO_ERROR;
}

static void drw_emit_note_lines(jbuf_t *out, ProDtlnotedata ndata)
{
    ProDtlnoteline *lines = NULL;
    jb_char(out, '[');
    if (ProDtlnotedataLinesCollect(ndata, &lines) == PRO_TK_NO_ERROR && lines) {
        int n_lines = 0;
        ProArraySizeGet(lines, &n_lines);
        for (int li = 0; li < n_lines; ++li) {
            if (li > 0) jb_char(out, ',');
            ProDtlnotetext *texts = NULL;
            jbuf_t line_buf;
            jb_init(&line_buf);
            if (ProDtlnotelineTextsCollect(lines[li], &texts) == PRO_TK_NO_ERROR && texts) {
                int n_texts = 0;
                ProArraySizeGet(texts, &n_texts);
                for (int ti = 0; ti < n_texts; ++ti) {
                    ProLine wline = {0};
                    if (ProDtlnotetextStringGet(texts[ti], wline) == PRO_TK_NO_ERROR && wline[0]) {
                        char utf8[2048] = {0};
                        WideCharToMultiByte(CP_UTF8, 0, wline, -1, utf8, sizeof(utf8), NULL, NULL);
                        jb_raw(&line_buf, utf8);
                    }
                }
                ProArrayFree((ProArray *)&texts);
            }
            jb_str(out, line_buf.data ? line_buf.data : "");
            jb_free(&line_buf);
        }
        ProArrayFree((ProArray *)&lines);
    }
    jb_char(out, ']');
}

/* ========================================================================= */
/*                    0. drawing_create_silent                               */
/* ========================================================================= */

static void op_drawing_create_silent(const jval_t *req)
{
    const char *drawing_str = NULL, *model_str = NULL, *template_str = NULL;
    if (!jobj_get_string(req, "drawing", &drawing_str) ||
        !jobj_get_string(req, "model", &model_str) ||
        !jobj_get_string(req, "template", &template_str)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "drawing, model, and template are required.");
        return;
    }

    ProMdlName drw_stem = {0}, mdl_stem = {0}, tmpl_stem = {0};
    ProMdlType drw_type = PRO_MDL_DRAWING, mdl_type = PRO_MDL_PART, tmpl_type = PRO_MDL_DRAWING;
    if (!drw_strip_ext(drawing_str, drw_stem, PRO_MDLNAME_SIZE, &drw_type) ||
        !drw_strip_ext(model_str, mdl_stem, PRO_MDLNAME_SIZE, &mdl_type) ||
        !drw_strip_ext(template_str, tmpl_stem, PRO_MDLNAME_SIZE, &tmpl_type)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid drawing, model, or template name.");
        return;
    }

    ProModel new_model;
    memset(&new_model, 0, sizeof(new_model));
    wcscpy_s(new_model.name, PRO_NAME_SIZE, mdl_stem);
    wcscpy_s(new_model.type, PRO_TYPE_SIZE, mdl_type == PRO_MDL_ASSEMBLY ? L"ASM" : L"PRT");

    ProName new_name = {0}, dwg_tmpl = {0};
    wcscpy_s(new_name, PRO_NAME_SIZE, drw_stem);
    wcscpy_s(dwg_tmpl, PRO_NAME_SIZE, tmpl_stem);

    ProDrawing drawing = NULL;
    ProDwgcreateErrs errors;
    memset(&errors, 0, sizeof(errors));

    /* Critically omit PRODWGCREATE_SHOW_ERROR_DIALOG so missing preset views NEVER pop a modal dialog */
    ProError st = ProDrawingFromTmpltCreate(
        new_name,
        dwg_tmpl,
        &new_model,
        PRODWGCREATE_DISPLAY_DRAWING,
        &drawing,
        &errors
    );
    if (st != PRO_TK_NO_ERROR && st != PRO_TK_DWGCREATE_ERRORS) {
        drw_emit_error("drawing_create", st, 0, "Creo ProDrawingFromTmpltCreate failed.");
        return;
    }
    if (!drawing) {
        ProMdl mdl = NULL;
        if (ProMdlnameInit(drw_stem, PRO_MDL_DRAWING, &mdl) == PRO_TK_NO_ERROR)
            drawing = (ProDrawing)mdl;
    }
    if (!drawing) {
        drw_emit_error("drawing_create", st, 0, "Drawing handle was not returned after creation.");
        return;
    }

    ProMdlDisplay((ProMdl)drawing);
    int win_id = -1;
    if (ProObjectwindowMdlnameCreate(drw_stem, PRO_DRAWING, &win_id) == PRO_TK_NO_ERROR && win_id >= 0) {
        ProWindowActivate(win_id);
        ProMdlDisplay((ProMdl)drawing);
    }
    int clean_template = 1;
    jobj_get_bool(req, "clean_template_placeholders", &clean_template);
    if (clean_template) {
        drw_clean_template_artifacts(drawing, 1);
    }
    drw_repaint_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "drawing", &f); jb_wstr(&out, drw_stem);
    jb_key(&out, "template_warnings", &f); jb_bool(&out, st == PRO_TK_DWGCREATE_ERRORS);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                       1. drawing_inspect_full                             */
/* ========================================================================= */

static void op_drawing_inspect_full(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    int max_dims = 500;
    jobj_get_int(req, "max_dimensions", &max_dims);
    if (max_dims < 1) max_dims = 1;
    if (max_dims > 5000) max_dims = 5000;

    ProMdlName drw_name = {0};
    ProMdlMdlnameGet((ProMdl)drawing, drw_name);

    int num_sheets = 0, cur_sheet = 1;
    ProDrawingSheetsCount(drawing, &num_sheets);
    ProDrawingCurrentSheetGet(drawing, &cur_sheet);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    jb_key(&out, "protocol", &first); jb_int(&out, 5);
    jb_key(&out, "drawing", &first); jb_wstr(&out, drw_name);
    jb_key(&out, "current_sheet", &first); jb_int(&out, cur_sheet);
    jb_key(&out, "sheet_count", &first); jb_int(&out, num_sheets);

    /* Key .dtl drawing options */
    jb_key(&out, "options", &first);
    jb_char(&out, '{');
    {
        int of = 1;
        static const wchar_t *opt_names[] = {
            L"projection_type", L"text_height", L"drawing_units",
            L"tol_display", L"default_dec_places", L"dim_text_gap"
        };
        static const char *opt_keys[] = {
            "projection_type", "text_height", "drawing_units",
            "tol_display", "default_dec_places", "dim_text_gap"
        };
        for (size_t i = 0; i < sizeof(opt_names) / sizeof(opt_names[0]); ++i) {
            ProName oname = {0};
            ProLine oval = {0};
            wcscpy_s(oname, PRO_NAME_SIZE, opt_names[i]);
            if (ProDrawingSetupOptionGet(drawing, oname, oval) == PRO_TK_NO_ERROR) {
                drw_trim_wide_trailing(oval);
                jb_key(&out, opt_keys[i], &of);
                jb_wstr(&out, oval);
            }
        }
    }
    jb_char(&out, '}');

    /* Sheets */
    jb_key(&out, "sheets", &first);
    jb_char(&out, '[');
    for (int s = 1; s <= num_sheets; ++s) {
        if (s > 1) jb_char(&out, ',');
        ProPlotPaperSize psize = A4_SIZE_PLOT;
        double w = 0.0, h = 0.0, sc = 1.0;
        ProDrawingSheetSizeGet(drawing, s, &psize, &w, &h);
        ProDrawingScaleGet(drawing, NULL, s, &sc);
        jb_char(&out, '{');
        int sf = 1;
        jb_key(&out, "sheet", &sf); jb_int(&out, s);
        jb_key(&out, "active", &sf); jb_bool(&out, s == cur_sheet);
        jb_key(&out, "width", &sf); jb_double( &out, w);
        jb_key(&out, "height", &sf); jb_double(&out, h);
        jb_key(&out, "scale", &sf); jb_double(&out, sc);
        jb_char(&out, '}');
    }
    jb_char(&out, ']');

    /* Linked solid models */
    ProSolid *solids = NULL;
    int n_solids = 0;
    jb_key(&out, "models", &first);
    jb_char(&out, '[');
    if (ProDrawingSolidsCollect(drawing, &solids) == PRO_TK_NO_ERROR && solids) {
        ProArraySizeGet(solids, &n_solids);
        for (int i = 0; i < n_solids; ++i) {
            if (i > 0) jb_char(&out, ',');
            ProMdlName mname = {0};
            ProMdlType mtype = PRO_MDL_PART;
            ProMdlMdlnameGet((ProMdl)solids[i], mname);
            ProMdlTypeGet((ProMdl)solids[i], &mtype);
            jb_char(&out, '{');
            int mf = 1;
            jb_key(&out, "name", &mf); jb_wstr(&out, mname);
            jb_key(&out, "type", &mf); jb_str(&out, mtype == PRO_MDL_ASSEMBLY ? "asm" : "prt");
            jb_char(&out, '}');
        }
    }
    jb_char(&out, ']');

    /* Views */
    ProView *views = NULL;
    jb_key(&out, "views", &first);
    jb_char(&out, '[');
    if (ProDrawingViewsCollect(drawing, &views) == PRO_TK_NO_ERROR && views) {
        int n_views = 0;
        ProArraySizeGet(views, &n_views);
        for (int i = 0; i < n_views; ++i) {
            if (i > 0) jb_char(&out, ',');
            ProName vname = {0};
            int vsheet = 0;
            double vscale = 1.0;
            ProViewType vtype = PRO_VIEW_GENERAL;
            ProPoint3d outline[2];
            memset(outline, 0, sizeof(outline));
            ProDrawingViewNameGet(drawing, views[i], vname);
            ProDrawingViewSheetGet(drawing, views[i], &vsheet);
            ProDrawingViewScaleGet(drawing, views[i], &vscale);
            ProDrawingViewTypeGet(drawing, views[i], &vtype);
            ProDrawingViewOutlineGet(drawing, views[i], outline);
            ProPoint3d outline_mm[2];
            drw_screen_outline_to_mm(drawing, vsheet > 0 ? vsheet : 1, outline, outline_mm);

            jb_char(&out, '{');
            int vf = 1;
            jb_key(&out, "name", &vf); jb_wstr(&out, vname);
            jb_key(&out, "sheet", &vf); jb_int(&out, vsheet);
            jb_key(&out, "type", &vf); jb_str(&out, drw_view_type_str(vtype));
            jb_key(&out, "scale", &vf); jb_double(&out, vscale);
            jb_key(&out, "bounds", &vf); drw_emit_outline(&out, outline_mm);
            jb_char(&out, '}');
        }
        ProArrayFree((ProArray *)&views);
    }
    jb_char(&out, ']');

    /* Displayed dimensions (both drawing-owned & solid-owned shown on drawing) */
    jb_key(&out, "dimensions", &first);
    jb_char(&out, '[');
    {
        dim_visit_ctx_t dctx;
        dctx.drawing = drawing;
        dctx.out = &out;
        dctx.first_item = 1;
        dctx.count = 0;
        dctx.max_items = max_dims;
        dctx.only_displayed = 1;

        ProDrawingDimensionVisit(drawing, PRO_DIMENSION, drw_dim_visit_cb, NULL, &dctx);
        ProDrawingDimensionVisit(drawing, PRO_REF_DIMENSION, drw_dim_visit_cb, NULL, &dctx);
        for (int i = 0; i < n_solids && dctx.count < max_dims; ++i) {
            ProSolidDimensionVisit(solids[i], PRO_B_FALSE, drw_dim_visit_cb, NULL, &dctx);
            ProSolidDimensionVisit(solids[i], PRO_B_TRUE, drw_dim_visit_cb, NULL, &dctx);
        }
    }
    jb_char(&out, ']');

    /* Detail notes across all sheets */
    jb_key(&out, "notes", &first);
    jb_char(&out, '[');
    {
        int nfirst = 1;
        for (int s = 1; s <= num_sheets; ++s) {
            ProDtlnote *notes = NULL;
            if (ProDrawingDtlnotesCollect(drawing, NULL, s, &notes) == PRO_TK_NO_ERROR && notes) {
                int n_notes = 0;
                ProArraySizeGet(notes, &n_notes);
                for (int ni = 0; ni < n_notes; ++ni) {
                    ProDtlnotedata ndata = NULL;
                    if (ProDtlnoteDataGet(&notes[ni], NULL, PRODISPMODE_NUMERIC, &ndata) != PRO_TK_NO_ERROR || !ndata)
                        continue;
                    ProBoolean is_disp = PRO_B_TRUE;
                    ProDtlnotedataIsDisplayed(ndata, &is_disp);
                    ProDtlattach attach = NULL;
                    ProDtlattachType atype = PRO_DTLATTACHTYPE_FREE;
                    ProView aview = NULL;
                    ProVector loc = {0.0, 0.0, 0.0};
                    ProSelection asel = NULL;
                    int has_loc = 0;
                    if (ProDtlnotedataAttachmentGet(ndata, &attach) == PRO_TK_NO_ERROR && attach) {
                        if (ProDtlattachGet(attach, &atype, &aview, loc, &asel) == PRO_TK_NO_ERROR)
                            has_loc = 1;
                        ProDtlattachFree(attach);
                    }
                    if (!nfirst) jb_char(&out, ',');
                    nfirst = 0;
                    jb_char(&out, '{');
                    int nf = 1;
                    jb_key(&out, "id", &nf); jb_int(&out, notes[ni].id);
                    jb_key(&out, "sheet", &nf); jb_int(&out, s);
                    jb_key(&out, "displayed", &nf); jb_bool(&out, is_disp == PRO_B_TRUE);
                    if (has_loc) {
                        jb_key(&out, "location", &nf); drw_emit_point2(&out, loc[0], loc[1]);
                    }
                    jb_key(&out, "lines", &nf); drw_emit_note_lines(&out, ndata);
                    jb_char(&out, '}');
                    ProDtlnotedataFree(ndata);
                }
                ProArrayFree((ProArray *)&notes);
            }
        }
    }
    jb_char(&out, ']');

    /* Geometric Tolerances (GD&T) in drawing & linked solids */
    jb_key(&out, "gtols", &first);
    jb_char(&out, '[');
    {
        gtol_visit_ctx_t gctx;
        gctx.drawing = drawing;
        gctx.out = &out;
        gctx.first_item = 1;
        gctx.count = 0;
        ProMdlGtolVisit((ProMdl)drawing, drw_gtol_visit_cb, NULL, &gctx);
        for (int i = 0; i < n_solids; ++i) {
            ProMdlGtolVisit((ProMdl)solids[i], drw_gtol_visit_cb, NULL, &gctx);
        }
    }
    jb_char(&out, ']');

    /* Tables (BOM & title blocks) */
    jb_key(&out, "tables", &first);
    jb_char(&out, '[');
    {
        ProDwgtable *tables = NULL;
        if (ProDrawingTablesCollect(drawing, &tables) == PRO_TK_NO_ERROR && tables) {
            int n_tables = 0;
            ProArraySizeGet(tables, &n_tables);
            for (int ti = 0; ti < n_tables; ++ti) {
                if (ti > 0) jb_char(&out, ',');
                int rows = 0, cols = 0, tsheet = 0;
                ProDwgtableRowsCount(&tables[ti], &rows);
                ProDwgtableColumnsCount(&tables[ti], &cols);
                ProDwgtableSegSheetGet(&tables[ti], 0, &tsheet);
                ProBoolean from_fmt = PRO_B_FALSE;
                ProDwgtableIsFromFormat(&tables[ti], &from_fmt);

                jb_char(&out, '{');
                int tf = 1;
                jb_key(&out, "id", &tf); jb_int(&out, tables[ti].id);
                jb_key(&out, "sheet", &tf); jb_int(&out, tsheet);
                jb_key(&out, "rows", &tf); jb_int(&out, rows);
                jb_key(&out, "columns", &tf); jb_int(&out, cols);
                jb_key(&out, "from_format", &tf); jb_bool(&out, from_fmt == PRO_B_TRUE);
                jb_key(&out, "cells", &tf);
                jb_char(&out, '[');
                int max_r = rows > 100 ? 100 : rows;
                int max_c = cols > 30 ? 30 : cols;
                for (int r = 1; r <= max_r; ++r) {
                    if (r > 1) jb_char(&out, ',');
                    jb_char(&out, '[');
                    for (int c = 1; c <= max_c; ++c) {
                        if (c > 1) jb_char(&out, ',');
                        ProWstring *clines = NULL;
                        jbuf_t cbuf;
                        jb_init(&cbuf);
                        if (ProDwgtableCelltextGet(&tables[ti], c, r, PRODWGTABLE_NORMAL, &clines) == PRO_TK_NO_ERROR && clines) {
                            int nc = 0;
                            ProArraySizeGet(clines, &nc);
                            for (int li = 0; li < nc; ++li) {
                                if (li > 0) jb_char(&cbuf, ' ');
                                if (clines[li] && clines[li][0]) {
                                    char utf8[1024] = {0};
                                    WideCharToMultiByte(CP_UTF8, 0, clines[li], -1, utf8, sizeof(utf8), NULL, NULL);
                                    jb_raw(&cbuf, utf8);
                                }
                            }
                            ProWstringproarrayFree(clines);
                        }
                        jb_str(&out, cbuf.data ? cbuf.data : "");
                        jb_free(&cbuf);
                    }
                    jb_char(&out, ']');
                }
                jb_char(&out, ']');
                jb_char(&out, '}');
            }
            ProArrayFree((ProArray *)&tables);
        }
    }
    jb_char(&out, ']');

    /* Symbol instances across sheets */
    jb_key(&out, "symbols", &first);
    jb_char(&out, '[');
    {
        int sfirst = 1;
        for (int s = 1; s <= num_sheets; ++s) {
            ProDtlsyminst *syms = NULL;
            if (ProDrawingDtlsyminstsCollect(drawing, s, &syms) == PRO_TK_NO_ERROR && syms) {
                int n_syms = 0;
                ProArraySizeGet(syms, &n_syms);
                for (int si = 0; si < n_syms; ++si) {
                    ProDtlsyminstdata sdata = NULL;
                    ProDtlsymdef sdef;
                    ProDtlsymdefdata defdata = NULL;
                    ProName sname = {0};
                    if (ProDtlsyminstDataGet(&syms[si], PRODISPMODE_NUMERIC, &sdata) == PRO_TK_NO_ERROR && sdata) {
                        if (ProDtlsyminstdataDefGet(sdata, &sdef) == PRO_TK_NO_ERROR &&
                            ProDtlsymdefDataGet(&sdef, &defdata) == PRO_TK_NO_ERROR && defdata) {
                            ProDtlsymdefdataNameGet(defdata, sname);
                            ProDtlsymdefdataFree(defdata);
                        }
                        ProDtlsyminstdataFree(sdata);
                    }
                    if (!sfirst) jb_char(&out, ',');
                    sfirst = 0;
                    jb_char(&out, '{');
                    int sf = 1;
                    jb_key(&out, "id", &sf); jb_int(&out, syms[si].id);
                    jb_key(&out, "sheet", &sf); jb_int(&out, s);
                    jb_key(&out, "name", &sf); jb_wstr(&out, sname);
                    jb_char(&out, '}');
                }
                ProArrayFree((ProArray *)&syms);
            }
        }
    }
    jb_char(&out, ']');

    if (solids) ProArrayFree((ProArray *)&solids);

    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                       2. drawing_set_options                              */
/* ========================================================================= */

static void op_drawing_set_options(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const jval_t *opts = jobj_get(req, "options");
    if (!opts || opts->type != J_OBJECT || opts->u.object.count == 0) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Provide a non-empty 'options' object.");
        return;
    }

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int first = 1;
    jb_key(&out, "ok", &first); jb_bool(&out, 1);
    jb_key(&out, "applied", &first);
    jb_char(&out, '{');
    int af = 1;
    for (size_t i = 0; i < opts->u.object.count; ++i) {
        const char *k = opts->u.object.pairs[i].key;
        const jval_t *v = opts->u.object.pairs[i].value;
        const char *vs = NULL;
        if (!jval_as_string(v, &vs)) {
            jb_free(&out);
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "All drawing setup option values must be strings.");
            return;
        }
        ProName oname = {0};
        ProLine oval = {0}, actual = {0};
        if (!drw_utf8_to_wide(k, oname, PRO_NAME_SIZE) || !drw_utf8_to_wide(vs, oval, PRO_LINE_SIZE)) {
            jb_free(&out);
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid UTF-8 in drawing setup option.");
            return;
        }
        st = ProDrawingSetupOptionSet(drawing, oname, oval);
        if (st != PRO_TK_NO_ERROR) {
            jb_free(&out);
            drw_emit_error("drawing_options", st, 1, "Creo rejected one of the drawing setup options.");
            return;
        }
        if (ProDrawingSetupOptionGet(drawing, oname, actual) == PRO_TK_NO_ERROR) {
            drw_trim_wide_trailing(actual);
            jb_key(&out, k, &af); jb_wstr(&out, actual);
        } else {
            jb_key(&out, k, &af); jb_str(&out, vs);
        }
    }
    jb_char(&out, '}');
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    2b. drawing_create_general_view                        */
/* ========================================================================= */

static void drw_fill_orientation_matrix(const char *orient, ProMatrix m)
{
    memset(m, 0, sizeof(ProMatrix));
    m[3][3] = 1.0;
    if (!orient || _stricmp(orient, "FRONT") == 0) {
        m[0][0] = 1.0; m[1][1] = 1.0; m[2][2] = 1.0;
    } else if (_stricmp(orient, "BACK") == 0) {
        m[0][0] = -1.0; m[1][1] = 1.0; m[2][2] = -1.0;
    } else if (_stricmp(orient, "TOP") == 0) {
        m[0][0] = 1.0; m[1][2] = -1.0; m[2][1] = 1.0;
    } else if (_stricmp(orient, "BOTTOM") == 0) {
        m[0][0] = 1.0; m[1][2] = 1.0; m[2][1] = -1.0;
    } else if (_stricmp(orient, "RIGHT") == 0) {
        m[0][2] = -1.0; m[1][1] = 1.0; m[2][0] = 1.0;
    } else if (_stricmp(orient, "LEFT") == 0) {
        m[0][2] = 1.0; m[1][1] = 1.0; m[2][0] = -1.0;
    } else {
        /* Standard ISO trimetric / isometric projection (Rx(35.264 deg) * Ry(-45 deg)) */
        double ca = cos(-45.0 * M_PI / 180.0), sa = sin(-45.0 * M_PI / 180.0);
        double cb = cos(35.2643897 * M_PI / 180.0), sb = sin(35.2643897 * M_PI / 180.0);
        /* Row 0: x_screen, Row 1: y_screen, Row 2: z_screen */
        m[0][0] = ca;       m[0][1] = 0.0; m[0][2] = -sa;
        m[1][0] = sb * sa;  m[1][1] = cb;  m[1][2] = sb * ca;
        m[2][0] = cb * sa;  m[2][1] = -sb; m[2][2] = cb * ca;
    }
}

static void op_drawing_create_general_view(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const char *view_name = NULL, *orient = "FRONT";
    if (!jobj_get_string(req, "view_name", &view_name)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "view_name is required.");
        return;
    }
    jobj_get_string(req, "orientation", &orient);

    const jval_t *pt = jobj_get(req, "position");
    double px = 0.0, py = 0.0;
    if (!pt || pt->type != J_ARRAY || pt->u.array.count != 2 ||
        !jval_as_double(pt->u.array.items[0], &px) || !jval_as_double(pt->u.array.items[1], &py)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "position [x, y] is required.");
        return;
    }

    int sheet = 1;
    jobj_get_int(req, "sheet", &sheet);
    if (sheet < 1) sheet = 1;
    double scale = -1.0;
    jobj_get_double(req, "scale", &scale);
    int exploded = 0;
    jobj_get_bool(req, "exploded", &exploded);

    ProSolid solid = NULL;
    const char *model_name = NULL;
    if (jobj_get_string(req, "model", &model_name) && model_name[0]) {
        ProMdlName stem = {0};
        ProMdlType mt = PRO_MDL_PART;
        if (drw_strip_ext(model_name, stem, PRO_MDLNAME_SIZE, &mt)) {
            ProMdl mdl = NULL;
            if (ProMdlnameInit(stem, mt, &mdl) == PRO_TK_NO_ERROR)
                solid = (ProSolid)mdl;
        }
    }
    if (!solid) {
        ProDrawingCurrentsolidGet(drawing, &solid);
    }
    if (!solid) {
        ProSolid *solids = NULL;
        if (ProDrawingSolidsCollect(drawing, &solids) == PRO_TK_NO_ERROR && solids) {
            int ns = 0;
            ProArraySizeGet(solids, &ns);
            if (ns > 0) solid = solids[0];
            ProArrayFree((ProArray *)&solids);
        }
    }
    if (!solid) {
        drw_emit_error("model", PRO_TK_E_NOT_FOUND, 0, "No solid model associated with the drawing.");
        return;
    }

    drw_activate_window(drawing);
    ProMatrix mat;
    drw_fill_orientation_matrix(orient, mat);
    ProPoint3d pos;
    drw_mm_to_screen(drawing, sheet, px, py, pos);
    ProView new_view = NULL;
    st = ProDrawingGeneralviewCreate(drawing, solid, sheet, exploded ? PRO_B_TRUE : PRO_B_FALSE, pos, scale, mat, &new_view);
    if (st != PRO_TK_NO_ERROR || !new_view) {
        drw_emit_error("general_view_create", st, 0, "Creo ProDrawingGeneralviewCreate failed.");
        return;
    }

    ProName vname_w = {0};
    if (drw_utf8_to_wide(view_name, vname_w, PRO_NAME_SIZE)) {
        ProDrawingViewNameSet(drawing, new_view, vname_w);
    }
    const char *disp_style = (_stricmp(orient, "ISOMETRIC") == 0 || _stricmp(orient, "TRIMETRIC") == 0)
        ? "shaded_with_edges" : "hidden_line";
    jobj_get_string(req, "display_style", &disp_style);
    drw_apply_view_display_style(drawing, new_view, disp_style);
    ProDrawingViewRegenerate(drawing, new_view);
    drw_repaint_window(drawing);

    ProPoint3d outline[2], outline_mm[2];
    memset(outline, 0, sizeof(outline));
    ProDrawingViewOutlineGet(drawing, new_view, outline);
    drw_screen_outline_to_mm(drawing, sheet, outline, outline_mm);
    double actual_scale = scale;
    ProDrawingViewScaleGet(drawing, new_view, &actual_scale);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "view", &f); jb_str(&out, view_name);
    jb_key(&out, "orientation", &f); jb_str(&out, orient);
    jb_key(&out, "display_style", &f); jb_str(&out, disp_style);
    jb_key(&out, "sheet", &f); jb_int(&out, sheet);
    jb_key(&out, "scale", &f); jb_double(&out, actual_scale);
    jb_key(&out, "bounds", &f); drw_emit_outline(&out, outline_mm);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    2c. drawing_create_projected_view                      */
/* ========================================================================= */

static void op_drawing_create_projected_view(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const char *parent_name = NULL, *view_name = NULL;
    if (!jobj_get_string(req, "parent_view", &parent_name) ||
        !jobj_get_string(req, "view_name", &view_name)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "parent_view and view_name are required.");
        return;
    }

    const jval_t *pt = jobj_get(req, "position");
    double px = 0.0, py = 0.0;
    if (!pt || pt->type != J_ARRAY || pt->u.array.count != 2 ||
        !jval_as_double(pt->u.array.items[0], &px) || !jval_as_double(pt->u.array.items[1], &py)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "position [x, y] is required.");
        return;
    }

    int exploded = 0;
    jobj_get_bool(req, "exploded", &exploded);

    ProView parent_view = NULL;
    st = drw_find_view_by_name(drawing, parent_name, &parent_view);
    if (st != PRO_TK_NO_ERROR || !parent_view) {
        drw_emit_error("parent_view", st, 0, "Parent view was not found in the drawing.");
        return;
    }

    drw_activate_window(drawing);
    int vsheet = 1;
    ProDrawingViewSheetGet(drawing, parent_view, &vsheet);
    if (vsheet < 1) vsheet = 1;
    ProPoint3d pos;
    drw_mm_to_screen(drawing, vsheet, px, py, pos);
    ProView new_view = NULL;
    st = ProDrawingProjectedviewCreate(drawing, parent_view, exploded ? PRO_B_TRUE : PRO_B_FALSE, pos, &new_view);
    if (st != PRO_TK_NO_ERROR || !new_view) {
        drw_emit_error("projected_view_create", st, 0, "Creo ProDrawingProjectedviewCreate failed.");
        return;
    }

    ProName vname_w = {0};
    if (drw_utf8_to_wide(view_name, vname_w, PRO_NAME_SIZE)) {
        ProDrawingViewNameSet(drawing, new_view, vname_w);
    }
    const char *disp_style = "hidden_line";
    jobj_get_string(req, "display_style", &disp_style);
    drw_apply_view_display_style(drawing, new_view, disp_style);
    ProDrawingViewRegenerate(drawing, new_view);
    drw_repaint_window(drawing);

    ProPoint3d outline[2], outline_mm[2];
    memset(outline, 0, sizeof(outline));
    ProDrawingViewOutlineGet(drawing, new_view, outline);
    drw_screen_outline_to_mm(drawing, vsheet, outline, outline_mm);
    double actual_scale = 1.0;
    ProDrawingViewScaleGet(drawing, new_view, &actual_scale);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "view", &f); jb_str(&out, view_name);
    jb_key(&out, "parent_view", &f); jb_str(&out, parent_name);
    jb_key(&out, "scale", &f); jb_double(&out, actual_scale);
    jb_key(&out, "bounds", &f); drw_emit_outline(&out, outline_mm);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    2d. drawing_move_view                                  */
/* ========================================================================= */

static void op_drawing_move_view(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }
    const char *view_name = NULL;
    if (!jobj_get_string(req, "view", &view_name)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "view name is required.");
        return;
    }
    ProView view = NULL;
    st = drw_find_view_by_name(drawing, view_name, &view);
    if (st != PRO_TK_NO_ERROR || !view) {
        drw_emit_error("view", st, 0, "Drawing view was not found.");
        return;
    }

    drw_activate_window(drawing);
    int vsheet = 1;
    ProDrawingViewSheetGet(drawing, view, &vsheet);
    if (vsheet < 1) vsheet = 1;
    double k = drw_mm_to_screen_scale(drawing, vsheet);
    ProPoint3d before_outline[2], before_mm[2];
    memset(before_outline, 0, sizeof(before_outline));
    ProDrawingViewOutlineGet(drawing, view, before_outline);
    drw_screen_outline_to_mm(drawing, vsheet, before_outline, before_mm);

    ProVector vec_mm = {0.0, 0.0, 0.0};
    const jval_t *delta_val = jobj_get(req, "delta");
    const jval_t *target_val = jobj_get(req, "target_center");
    if (delta_val && delta_val->type == J_ARRAY && delta_val->u.array.count == 2 &&
        jval_as_double(delta_val->u.array.items[0], &vec_mm[0]) &&
        jval_as_double(delta_val->u.array.items[1], &vec_mm[1])) {
        /* use explicit relative delta in mm */
    } else if (target_val && target_val->type == J_ARRAY && target_val->u.array.count == 2) {
        double tx = 0.0, ty = 0.0;
        if (!jval_as_double(target_val->u.array.items[0], &tx) || !jval_as_double(target_val->u.array.items[1], &ty)) {
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "target_center must contain numeric [x, y].");
            return;
        }
        double cx = 0.5 * (before_mm[0][0] + before_mm[1][0]);
        double cy = 0.5 * (before_mm[0][1] + before_mm[1][1]);
        vec_mm[0] = tx - cx;
        vec_mm[1] = ty - cy;
    } else {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Provide either delta [dx, dy] or target_center [x, y].");
        return;
    }

    ProVector vec_scr = {vec_mm[0] * k, vec_mm[1] * k, 0.0};
    st = ProDrawingViewMove(drawing, view, vec_scr);
    if (st != PRO_TK_NO_ERROR) {
        drw_emit_error("view_move", st, 0, "Creo ProDrawingViewMove failed.");
        return;
    }
    ProDrawingViewRegenerate(drawing, view);
    drw_repaint_window(drawing);

    ProPoint3d after_outline[2], after_mm[2];
    memset(after_outline, 0, sizeof(after_outline));
    ProDrawingViewOutlineGet(drawing, view, after_outline);
    drw_screen_outline_to_mm(drawing, vsheet, after_outline, after_mm);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "moved", &f); jb_bool(&out, 1);
    jb_key(&out, "view", &f); jb_str(&out, view_name);
    jb_key(&out, "delta", &f); drw_emit_point2(&out, vec_mm[0], vec_mm[1]);
    jb_key(&out, "bounds", &f); drw_emit_outline(&out, after_mm);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    3. drawing_create_section_view                         */
/* ========================================================================= */

typedef struct {
    wchar_t target_name[PRO_NAME_SIZE];
    int plane_id;
    int found;
} find_datum_plane_ctx_t;

static ProError drw_collect_plane_surf_cb(ProGeomitem *item, ProError status, ProAppData app_data)
{
    (void)status;
    int *out_id = (int *)app_data;
    if (item && item->type == PRO_SURFACE) {
        *out_id = item->id;
        return PRO_TK_E_FOUND;
    }
    return PRO_TK_NO_ERROR;
}

static ProError drw_find_plane_feat_cb(ProFeature *feat, ProError status, ProAppData app_data)
{
    (void)status;
    find_datum_plane_ctx_t *ctx = (find_datum_plane_ctx_t *)app_data;
    ProFeattype ftype = PRO_FEAT_FIRST_FEAT;
    if (ProFeatureTypeGet(feat, &ftype) != PRO_TK_NO_ERROR || ftype != PRO_FEAT_DATUM)
        return PRO_TK_NO_ERROR;
    ProName fname = {0};
    if (ProModelitemNameGet((ProModelitem *)feat, fname) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    if (_wcsicmp(fname, ctx->target_name) != 0)
        return PRO_TK_NO_ERROR;

    int surf_id = -1;
    ProFeatureGeomitemVisit(feat, PRO_SURFACE, drw_collect_plane_surf_cb, NULL, &surf_id);
    if (surf_id > 0) {
        ctx->plane_id = surf_id;
        ctx->found = 1;
        return PRO_TK_E_FOUND;
    }
    return PRO_TK_NO_ERROR;
}

static int drw_find_datum_plane_surface_id(ProSolid solid, const char *plane_name_utf8, int *plane_id_out)
{
    wchar_t target[PRO_NAME_SIZE] = {0};
    if (!drw_utf8_to_wide(plane_name_utf8, target, PRO_NAME_SIZE))
        return 0;

    ProModelitem item;
    if (ProModelitemByNameInit((ProMdl)solid, PRO_SURFACE, target, &item) == PRO_TK_NO_ERROR) {
        *plane_id_out = item.id;
        return 1;
    }
    if (ProModelitemByNameInit((ProMdl)solid, PRO_FEATURE, target, &item) == PRO_TK_NO_ERROR) {
        int surf_id = -1;
        ProFeatureGeomitemVisit((ProFeature *)&item, PRO_SURFACE, drw_collect_plane_surf_cb, NULL, &surf_id);
        if (surf_id > 0) {
            *plane_id_out = surf_id;
            return 1;
        }
    }
    find_datum_plane_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    wcscpy_s(ctx.target_name, PRO_NAME_SIZE, target);
    ProSolidFeatVisit(solid, drw_find_plane_feat_cb, NULL, &ctx);
    if (ctx.found) {
        *plane_id_out = ctx.plane_id;
        return 1;
    }
    return 0;
}

typedef struct {
    wchar_t name[PRO_NAME_SIZE];
    int found;
} find_xsec_ctx_t;

static ProError drw_find_xsec_cb(ProXsec *xsec, ProAppData app_data)
{
    find_xsec_ctx_t *ctx = (find_xsec_ctx_t *)app_data;
    if (!xsec || !ctx) return PRO_TK_NO_ERROR;
    if (_wcsicmp(xsec->xsec_name, ctx->name) == 0) {
        ctx->found = 1;
        return PRO_TK_E_FOUND;
    }
    return PRO_TK_NO_ERROR;
}

static int drw_solid_has_xsec(ProSolid solid, const wchar_t *xsec_name)
{
    find_xsec_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    wcscpy_s(ctx.name, PRO_NAME_SIZE, xsec_name);
    ProSolidXsecVisit(solid, drw_find_xsec_cb, &ctx);
    return ctx.found;
}

static void op_drawing_create_section_view(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const char *parent_name = NULL, *view_name = NULL, *section_name = NULL, *datum_plane = NULL;
    const char *section_area = "full";
    if (!jobj_get_string(req, "parent_view", &parent_name) ||
        !jobj_get_string(req, "view_name", &view_name) ||
        !jobj_get_string(req, "section_name", &section_name)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "parent_view, view_name, and section_name are required.");
        return;
    }
    jobj_get_string(req, "datum_plane", &datum_plane);
    jobj_get_string(req, "section_area", &section_area);

    const jval_t *pt = jobj_get(req, "position");
    double px = 0.0, py = 0.0;
    if (!pt || pt->type != J_ARRAY || pt->u.array.count != 2 ||
        !jval_as_double(pt->u.array.items[0], &px) || !jval_as_double(pt->u.array.items[1], &py)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "position must be a [x, y] coordinate array.");
        return;
    }

    ProView parent_view = NULL;
    st = drw_find_view_by_name(drawing, parent_name, &parent_view);
    if (st != PRO_TK_NO_ERROR || !parent_view) {
        drw_emit_error("parent_view", st, 0, "Parent view was not found in the drawing.");
        return;
    }

    ProSolid solid = NULL;
    st = ProDrawingCurrentsolidGet(drawing, &solid);
    if (st != PRO_TK_NO_ERROR || !solid) {
        ProSolid *solids = NULL;
        if (ProDrawingSolidsCollect(drawing, &solids) == PRO_TK_NO_ERROR && solids) {
            int ns = 0;
            ProArraySizeGet(solids, &ns);
            if (ns > 0) solid = solids[0];
            ProArrayFree((ProArray *)&solids);
        }
    }
    if (!solid) {
        drw_emit_error("model", PRO_TK_E_NOT_FOUND, 0, "Drawing has no associated 3D solid model.");
        return;
    }

    ProName xsec_wname = {0};
    if (!drw_utf8_to_wide(section_name, xsec_wname, PRO_NAME_SIZE)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid section_name.");
        return;
    }

    /* Create planar 3D cross-section if datum_plane was provided (reuse existing section of same name cleanly) */
    int xsec_created = 0;
    if (datum_plane && datum_plane[0] && !drw_solid_has_xsec(solid, xsec_wname)) {
        int plane_id = -1;
        if (!drw_find_datum_plane_surface_id(solid, datum_plane, &plane_id)) {
            drw_emit_error("datum_plane", PRO_TK_E_NOT_FOUND, 0, "Specified datum_plane was not found in the 3D model.");
            return;
        }
        ProModelitem plane_item;
        memset(&plane_item, 0, sizeof(plane_item));
        plane_item.owner = (ProMdl)solid;
        plane_item.id = plane_id;
        plane_item.type = PRO_SURFACE;
        ProSelection plane_sel = NULL;
        ProError xst = ProSelectionAlloc(NULL, &plane_item, &plane_sel);
        if (xst == PRO_TK_NO_ERROR && plane_sel) {
            ProMdlName xsec_mname = {0};
            wcscpy_s(xsec_mname, PRO_MDLNAME_SIZE, xsec_wname);
            ProXsecMdlname xsec_hdl = NULL;
            xst = ProXSectionPlanarCreate(
                solid,
                xsec_mname,
                plane_sel,
                PRO_XSECTYPE_MODEL,
                NULL,
                0,
                PRO_XSEC_MODEL_EXCLUDE,
                NULL,
                NULL,
                &xsec_hdl
            );
            ProSelectionFree(&plane_sel);
            if (xsec_hdl) ProXsecMdlnameFree(&xsec_hdl);
        }
        if (xst == PRO_TK_NO_ERROR) {
            xsec_created = 1;
        } else if (xst != PRO_TK_E_FOUND && !drw_solid_has_xsec(solid, xsec_wname)) {
            drw_emit_error("xsec_create", xst, 0, "Failed to create 3D planar cross-section on datum_plane.");
            return;
        }
    }

    drw_activate_window(drawing);
    int vsheet = 1;
    ProDrawingViewSheetGet(drawing, parent_view, &vsheet);
    if (vsheet < 1) vsheet = 1;
    ProPoint3d pos;
    drw_mm_to_screen(drawing, vsheet, px, py, pos);
    ProView new_view = NULL;
    st = ProDrawingProjectedviewCreate(drawing, parent_view, PRO_B_FALSE, pos, &new_view);
    if (st != PRO_TK_NO_ERROR || !new_view) {
        drw_emit_error("section_view_create", st, xsec_created, "Failed to create projected view for section.");
        return;
    }

    ProDrawingViewSectionAreaType area_type = PRO_VIEW_SECTION_AREA_FULL;
    if (_stricmp(section_area, "half") == 0)
        area_type = PRO_VIEW_SECTION_AREA_HALF;

    int show_arrows = 1;
    jobj_get_bool(req, "show_arrows", &show_arrows);
    st = ProDrawingView2DSectionSet(
        drawing,
        new_view,
        xsec_wname,
        area_type,
        NULL,
        NULL,
        show_arrows ? parent_view : NULL
    );
    if (st != PRO_TK_NO_ERROR) {
        drw_emit_error("section_attach", st, 1, "Created projected view but failed to apply 2D cross-section.");
        return;
    }

    ProName vname_w = {0};
    if (drw_utf8_to_wide(view_name, vname_w, PRO_NAME_SIZE)) {
        ProDrawingViewNameSet(drawing, new_view, vname_w);
    }

    const char *disp_style = "no_hidden";
    jobj_get_string(req, "display_style", &disp_style);
    drw_apply_view_display_style(drawing, new_view, disp_style);

    double scale = 0.0;
    if (jobj_get_double(req, "scale", &scale) && scale > 0.0) {
        ProDrawingViewScaleSet(drawing, new_view, scale);
    }

    ProDrawingViewRegenerate(drawing, new_view);
    drw_repaint_window(drawing);
    ProPoint3d outline[2], outline_mm[2];
    memset(outline, 0, sizeof(outline));
    ProDrawingViewOutlineGet(drawing, new_view, outline);
    drw_screen_outline_to_mm(drawing, vsheet, outline, outline_mm);
    double actual_scale = 1.0;
    ProDrawingViewScaleGet(drawing, new_view, &actual_scale);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "view", &f); jb_str(&out, view_name);
    jb_key(&out, "parent_view", &f); jb_str(&out, parent_name);
    jb_key(&out, "section_name", &f); jb_str(&out, section_name);
    jb_key(&out, "xsec_created", &f); jb_bool(&out, xsec_created);
    jb_key(&out, "scale", &f); jb_double(&out, actual_scale);
    jb_key(&out, "bounds", &f); drw_emit_outline(&out, outline_mm);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    4. drawing_create_detail_view                          */
/* ========================================================================= */

static void op_drawing_create_detail_view(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const char *parent_name = NULL, *view_name = NULL;
    double radius = 15.0, scale = 2.0;
    if (!jobj_get_string(req, "parent_view", &parent_name) ||
        !jobj_get_string(req, "view_name", &view_name)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "parent_view and view_name are required.");
        return;
    }
    jobj_get_double(req, "radius", &radius);
    jobj_get_double(req, "scale", &scale);

    const jval_t *center_val = jobj_get(req, "center");
    const jval_t *loc_val = jobj_get(req, "position");
    double cx = 0.0, cy = 0.0, lx = 0.0, ly = 0.0;
    if (!center_val || center_val->type != J_ARRAY || center_val->u.array.count != 2 ||
        !jval_as_double(center_val->u.array.items[0], &cx) || !jval_as_double(center_val->u.array.items[1], &cy) ||
        !loc_val || loc_val->type != J_ARRAY || loc_val->u.array.count != 2 ||
        !jval_as_double(loc_val->u.array.items[0], &lx) || !jval_as_double(loc_val->u.array.items[1], &ly) ||
        radius <= 0.0 || scale <= 0.0) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "center [x,y], position [x,y], positive radius and positive scale are required.");
        return;
    }

    ProView parent_view = NULL;
    st = drw_find_view_by_name(drawing, parent_name, &parent_view);
    if (st != PRO_TK_NO_ERROR || !parent_view) {
        drw_emit_error("parent_view", st, 0, "Parent view was not found in the drawing.");
        return;
    }

    int vsheet = 1;
    ProDrawingViewSheetGet(drawing, parent_view, &vsheet);
    if (vsheet < 1) vsheet = 1;
    double k = drw_mm_to_screen_scale(drawing, vsheet);
    double cx_s = cx * k, cy_s = cy * k, rad_s = radius * k;

    /* Build closed circular spline boundary around (cx_s, cy_s) with `rad_s` */
    enum { N_PTS = 9 };
    double *par_arr = NULL;
    ProPoint3d *pnt_arr = NULL;
    ProVector *tan_arr = NULL;
    ProArrayAlloc(N_PTS, sizeof(double), 1, (ProArray *)&par_arr);
    ProArrayAlloc(N_PTS, sizeof(ProPoint3d), 1, (ProArray *)&pnt_arr);
    ProArrayAlloc(N_PTS, sizeof(ProVector), 1, (ProArray *)&tan_arr);
    for (int i = 0; i < N_PTS; ++i) {
        double theta = (2.0 * M_PI * i) / (N_PTS - 1);
        par_arr[i] = (double)i / (double)(N_PTS - 1);
        pnt_arr[i][0] = cx_s + rad_s * cos(theta);
        pnt_arr[i][1] = cy_s + rad_s * sin(theta);
        pnt_arr[i][2] = 0.0;
        tan_arr[i][0] = -rad_s * sin(theta) * 2.0 * M_PI;
        tan_arr[i][1] = rad_s * cos(theta) * 2.0 * M_PI;
        tan_arr[i][2] = 0.0;
    }

    ProCurvedata curve_data;
    memset(&curve_data, 0, sizeof(curve_data));
    st = ProSplinedataInit(par_arr, pnt_arr, tan_arr, N_PTS, &curve_data);
    if (st != PRO_TK_NO_ERROR) {
        ProArrayFree((ProArray *)&par_arr);
        ProArrayFree((ProArray *)&pnt_arr);
        ProArrayFree((ProArray *)&tan_arr);
        drw_emit_error("detail_boundary", st, 0, "Failed to initialize circular detail boundary spline.");
        return;
    }

    ProSelection ref_sel = NULL;
    ProPoint3d ref_pt = {cx_s, cy_s, 0.0};
    ProSelectionAlloc(NULL, NULL, &ref_sel);
    if (ref_sel) {
        ProSelectionViewSet(parent_view, &ref_sel);
        ProSelectionPoint3dSet(ref_pt, &ref_sel);
    }

    drw_activate_window(drawing);
    ProPoint3d loc;
    drw_mm_to_screen(drawing, vsheet, lx, ly, loc);
    ProView detail_view = NULL;
    st = ProDrawingViewDetailCreate(drawing, parent_view, ref_sel, &curve_data, loc, &detail_view);

    if (ref_sel) ProSelectionFree(&ref_sel);
    ProArrayFree((ProArray *)&par_arr);
    ProArrayFree((ProArray *)&pnt_arr);
    ProArrayFree((ProArray *)&tan_arr);

    if (st != PRO_TK_NO_ERROR || !detail_view) {
        drw_emit_error("detail_view_create", st, 0, "Failed to create detail drawing view.");
        return;
    }

    ProName vname_w = {0};
    if (drw_utf8_to_wide(view_name, vname_w, PRO_NAME_SIZE)) {
        ProDrawingViewNameSet(drawing, detail_view, vname_w);
    }
    drw_apply_view_display_style(drawing, detail_view, "no_hidden");
    ProDrawingViewScaleSet(drawing, detail_view, scale);
    ProDrawingViewRegenerate(drawing, detail_view);
    drw_repaint_window(drawing);

    ProPoint3d outline[2], outline_mm[2];
    memset(outline, 0, sizeof(outline));
    ProDrawingViewOutlineGet(drawing, detail_view, outline);
    drw_screen_outline_to_mm(drawing, vsheet, outline, outline_mm);
    double actual_scale = scale;
    ProDrawingViewScaleGet(drawing, detail_view, &actual_scale);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "view", &f); jb_str(&out, view_name);
    jb_key(&out, "parent_view", &f); jb_str(&out, parent_name);
    jb_key(&out, "scale", &f); jb_double(&out, actual_scale);
    jb_key(&out, "bounds", &f); drw_emit_outline(&out, outline_mm);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    5. drawing_show_annotations                            */
/* ========================================================================= */

typedef struct {
    ProDrawing drawing;
    int erased;
} zero_dim_ctx_t;

static ProError drw_erase_zero_dim_cb(ProDimension *dim, ProError status, ProAppData app_data)
{
    (void)status;
    zero_dim_ctx_t *ctx = (zero_dim_ctx_t *)app_data;
    if (!ctx || !dim) return PRO_TK_NO_ERROR;
    ProBoolean disp = PRO_B_FALSE;
    if (ProDrawingDimensionIsDisplayed(ctx->drawing, dim, &disp) != PRO_TK_NO_ERROR || disp != PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    double val = 1.0;
    if (ProDimensionDisplayedValueGet(dim, &val) != PRO_TK_NO_ERROR)
        ProDimensionValueGet(dim, &val);
    if (fabs(val) < 1e-4) {
        ProAnnotation annot;
        memset(&annot, 0, sizeof(annot));
        annot.id = dim->id;
        annot.type = dim->type;
        annot.owner = dim->owner;
        if (ProDrawingAnnotationErase(ctx->drawing, &annot) == PRO_TK_NO_ERROR) {
            ctx->erased += 1;
        }
    }
    return PRO_TK_NO_ERROR;
}

typedef struct {
    ProDrawing drawing;
    ProView target_view;
    ProDimension dims[128];
    ProPoint3d pos_mm[128];
    double values[128];
    int count;
    double k;
} view_dim_collect_t;

static ProError drw_collect_view_dims_cb(ProDimension *dim, ProError status, ProAppData app_data)
{
    (void)status;
    view_dim_collect_t *ctx = (view_dim_collect_t *)app_data;
    if (!ctx || !dim || ctx->count >= 128) return PRO_TK_NO_ERROR;
    ProBoolean disp = PRO_B_FALSE;
    if (ProDrawingDimensionIsDisplayed(ctx->drawing, dim, &disp) != PRO_TK_NO_ERROR || disp != PRO_B_TRUE)
        return PRO_TK_NO_ERROR;
    ProView dv = NULL;
    if (ProDrawingDimensionViewGet(ctx->drawing, dim, &dv) != PRO_TK_NO_ERROR || dv != ctx->target_view)
        return PRO_TK_NO_ERROR;
    ProPoint3d pos_s = {0.0, 0.0, 0.0};
    if (ProDrawingDimensionPosGet(ctx->drawing, dim, pos_s) != PRO_TK_NO_ERROR)
        return PRO_TK_NO_ERROR;
    double val = 0.0;
    if (ProDimensionDisplayedValueGet(dim, &val) != PRO_TK_NO_ERROR)
        ProDimensionValueGet(dim, &val);
    int idx = ctx->count++;
    ctx->dims[idx] = *dim;
    ctx->pos_mm[idx][0] = pos_s[0] / ctx->k;
    ctx->pos_mm[idx][1] = pos_s[1] / ctx->k;
    ctx->pos_mm[idx][2] = 0.0;
    ctx->values[idx] = val;
    return PRO_TK_NO_ERROR;
}

static int drw_disperse_crowded_dims(ProDrawing drawing, ProView view)
{
    int vsheet = 1;
    ProDrawingViewSheetGet(drawing, view, &vsheet);
    if (vsheet < 1) vsheet = 1;
    double k = drw_mm_to_screen_scale(drawing, vsheet);
    if (k < 1e-6) k = 1.0;

    ProPoint3d out_s[2], out_mm[2];
    memset(out_s, 0, sizeof(out_s));
    if (ProDrawingViewOutlineGet(drawing, view, out_s) != PRO_TK_NO_ERROR)
        return 0;
    drw_screen_outline_to_mm(drawing, vsheet, out_s, out_mm);
    double cx = 0.5 * (out_mm[0][0] + out_mm[1][0]);
    double cy = 0.5 * (out_mm[0][1] + out_mm[1][1]);
    double rx = 0.5 * (out_mm[1][0] - out_mm[0][0]);
    double ry = 0.5 * (out_mm[1][1] - out_mm[0][1]);

    view_dim_collect_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.drawing = drawing;
    ctx.target_view = view;
    ctx.k = k;

    ProDrawingDimensionVisit(drawing, PRO_DIMENSION, drw_collect_view_dims_cb, NULL, &ctx);
    ProSolid *solids = NULL;
    if (ProDrawingSolidsCollect(drawing, &solids) == PRO_TK_NO_ERROR && solids) {
        int ns = 0;
        ProArraySizeGet(solids, &ns);
        for (int si = 0; si < ns; ++si) {
            ProSolidDimensionVisit(solids[si], PRO_B_FALSE, drw_collect_view_dims_cb, NULL, &ctx);
        }
        ProArrayFree((ProArray *)&solids);
    }

    if (ctx.count < 2) return 0;

    /* Identify dimensions that are crowded (< 12mm from another dimension) and fan them cleanly around the view */
    int crowded[128] = {0};
    int crowded_count = 0;
    for (int i = 0; i < ctx.count; ++i) {
        for (int j = i + 1; j < ctx.count; ++j) {
            double dx = ctx.pos_mm[i][0] - ctx.pos_mm[j][0];
            double dy = ctx.pos_mm[i][1] - ctx.pos_mm[j][1];
            if (dx * dx + dy * dy < 144.0) { /* < 12mm apart */
                if (!crowded[i]) { crowded[i] = 1; crowded_count++; }
                if (!crowded[j]) { crowded[j] = 1; crowded_count++; }
            }
        }
    }
    if (crowded_count < 2) return 0;

    /* Spread crowded dimensions cleanly around distinct angles outside the view outline */
    static const double fan_angles_deg[] = { 135.0, 165.0, 200.0, 225.0, 45.0, 20.0, -25.0, -50.0, 110.0, -110.0 };
    int moved = 0;
    int slot = 0;
    for (int i = 0; i < ctx.count; ++i) {
        if (!crowded[i]) continue;
        double ang = fan_angles_deg[slot % (int)(sizeof(fan_angles_deg) / sizeof(fan_angles_deg[0]))] * M_PI / 180.0;
        double ring = 1.0 + 0.14 * (double)(slot / 6);
        double tx_mm = cx + (rx + 12.0) * ring * cos(ang);
        double ty_mm = cy + (ry + 12.0) * ring * sin(ang);
        ProPoint3d target_s;
        drw_mm_to_screen(drawing, vsheet, tx_mm, ty_mm, target_s);
        if (ProDrawingDimensionMove(drawing, &ctx.dims[i], target_s) == PRO_TK_NO_ERROR) {
            moved += 1;
        }
        slot += 1;
    }
    return moved;
}

static void op_drawing_show_annotations(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    int show_dims = 1, show_axes = 1, show_notes = 0, show_gtols = 1, show_surf_fin = 1, show_datums = 1, cleanup = 1, erase_zero = 1;
    jobj_get_bool(req, "show_dimensions", &show_dims);
    jobj_get_bool(req, "show_axes", &show_axes);
    jobj_get_bool(req, "show_notes", &show_notes);
    jobj_get_bool(req, "show_gtols", &show_gtols);
    jobj_get_bool(req, "show_surface_finish", &show_surf_fin);
    jobj_get_bool(req, "show_datum_tags", &show_datums);
    jobj_get_bool(req, "cleanup_dimensions", &cleanup);
    jobj_get_bool(req, "erase_zero_dimensions", &erase_zero);

    const char *target_view_name = NULL;
    jobj_get_string(req, "view", &target_view_name);

    drw_activate_window(drawing);

    ProView *views = NULL;
    int n_views = 0;
    ProView single_view = NULL;
    if (target_view_name && target_view_name[0]) {
        st = drw_find_view_by_name(drawing, target_view_name, &single_view);
        if (st != PRO_TK_NO_ERROR || !single_view) {
            drw_emit_error("view", st, 0, "Specified view was not found in the drawing.");
            return;
        }
        n_views = 1;
    } else {
        st = ProDrawingViewsCollect(drawing, &views);
        if (st != PRO_TK_NO_ERROR || !views) {
            drw_emit_error("views", st, 0, "Drawing has no views.");
            return;
        }
        ProArraySizeGet(views, &n_views);
    }

    int processed_views = 0;
    int cleanup_ok = 0;
    for (int i = 0; i < n_views; ++i) {
        ProView v = single_view ? single_view : views[i];
        if (show_dims) {
            ProAnnotationByViewShow(drawing, v, PRO_DIMENSION);
            ProAnnotationByViewShow(drawing, v, PRO_REF_DIMENSION);
        }
        if (show_axes) ProAnnotationByViewShow(drawing, v, PRO_AXIS);
        if (show_datums) ProAnnotationByViewShow(drawing, v, PRO_SET_DATUM_TAG);
        if (show_gtols) ProAnnotationByViewShow(drawing, v, PRO_GTOL);
        if (show_surf_fin) ProAnnotationByViewShow(drawing, v, PRO_SURF_FIN);
        if (show_notes) ProAnnotationByViewShow(drawing, v, PRO_NOTE);
        processed_views += 1;
    }

    /* Erase meaningless 0.00 sketch locating dimensions before running cleanup */
    int erased_zero_dims = 0;
    if (erase_zero) {
        zero_dim_ctx_t zctx;
        zctx.drawing = drawing;
        zctx.erased = 0;
        ProDrawingDimensionVisit(drawing, PRO_DIMENSION, drw_erase_zero_dim_cb, NULL, &zctx);
        ProSolid *solids = NULL;
        if (ProDrawingSolidsCollect(drawing, &solids) == PRO_TK_NO_ERROR && solids) {
            int ns = 0;
            ProArraySizeGet(solids, &ns);
            for (int si = 0; si < ns; ++si) {
                ProSolidDimensionVisit(solids[si], PRO_B_FALSE, drw_erase_zero_dim_cb, NULL, &zctx);
                ProSolidDimensionVisit(solids[si], PRO_B_TRUE, drw_erase_zero_dim_cb, NULL, &zctx);
            }
            ProArrayFree((ProArray *)&solids);
        }
        erased_zero_dims = zctx.erased;
    }

    int dispersed_dims = 0;
    if (cleanup) {
        for (int i = 0; i < n_views; ++i) {
            ProView v = single_view ? single_view : views[i];
            if (ProDrawingDimensionsCleanup(drawing, v) == PRO_TK_NO_ERROR)
                cleanup_ok += 1;
            dispersed_dims += drw_disperse_crowded_dims(drawing, v);
        }
    }
    if (views) ProArrayFree((ProArray *)&views);
    drw_repaint_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "views_processed", &f); jb_int(&out, processed_views);
    jb_key(&out, "erased_zero_dimensions", &f); jb_int(&out, erased_zero_dims);
    jb_key(&out, "dispersed_crowded_dimensions", &f); jb_int(&out, dispersed_dims);
    jb_key(&out, "cleanup_applied", &f); jb_int(&out, cleanup_ok);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                        6. drawing_add_note                                */
/* ========================================================================= */

static void op_drawing_add_note(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const jval_t *lines_val = jobj_get(req, "lines");
    const jval_t *pos_val = jobj_get(req, "position");
    double px = 0.0, py = 0.0;
    if (!lines_val || lines_val->type != J_ARRAY || lines_val->u.array.count == 0 ||
        !pos_val || pos_val->type != J_ARRAY || pos_val->u.array.count != 2 ||
        !jval_as_double(pos_val->u.array.items[0], &px) || !jval_as_double(pos_val->u.array.items[1], &py)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "lines (non-empty array) and position ([x, y]) are required.");
        return;
    }

    int sheet = 1;
    if (jobj_get_int(req, "sheet", &sheet) && sheet > 0) {
        ProDrawingCurrentSheetSet(drawing, sheet);
    } else {
        sheet = 1;
    }
    const char *font_name = "chfntf";
    jobj_get_string(req, "font", &font_name);
    double text_height_mm = 3.5;
    jobj_get_double(req, "text_height_mm", &text_height_mm);
    if (text_height_mm <= 0.5) text_height_mm = 3.5;

    ProDtlnotedata ndata = NULL;
    st = ProDtlnotedataAlloc((ProMdl)drawing, &ndata);
    if (st != PRO_TK_NO_ERROR || !ndata) {
        drw_emit_error("note_alloc", st, 0, "Failed to allocate detail note data.");
        return;
    }

    ProTextStyle tstyle = NULL;
    if (ProTextStyleAlloc(&tstyle) == PRO_TK_NO_ERROR && tstyle) {
        wchar_t wfont[64] = {0};
        if (drw_utf8_to_wide(font_name, wfont, 64)) {
            ProTextStyleFontSet(tstyle, wfont);
        }
        double k_txt = drw_mm_to_screen_scale(drawing, sheet);
        ProTextStyleHeightSet(tstyle, text_height_mm * k_txt);
    }

    for (size_t i = 0; i < lines_val->u.array.count; ++i) {
        const char *lstr = NULL;
        if (!jval_as_string(lines_val->u.array.items[i], &lstr)) {
            if (tstyle) ProTextStyleFree(&tstyle);
            ProDtlnotedataFree(ndata);
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "All note lines must be strings.");
            return;
        }
        ProLine wline = {0};
        if (!drw_utf8_to_wide(lstr, wline, PRO_LINE_SIZE)) {
            if (tstyle) ProTextStyleFree(&tstyle);
            ProDtlnotedataFree(ndata);
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid UTF-8 in note line.");
            return;
        }
        ProDtlnotetext text = NULL;
        ProDtlnoteline line = NULL;
        ProDtlnotetextAlloc(&text);
        ProDtlnotetextStringSet(text, wline);
        if (tstyle) ProDtlnotetextStyleSet(text, tstyle);
        ProDtlnotelineAlloc(&line);
        ProDtlnotelineTextAdd(line, text);
        ProDtlnotedataLineAdd(ndata, line);
    }
    if (tstyle) ProTextStyleFree(&tstyle);

    ProDtlattach attach = NULL;
    ProPoint3d loc_scr;
    drw_mm_to_screen(drawing, sheet, px, py, loc_scr);
    st = ProDtlattachAlloc(PRO_DTLATTACHTYPE_FREE, NULL, loc_scr, NULL, &attach);
    if (st != PRO_TK_NO_ERROR || !attach) {
        ProDtlnotedataFree(ndata);
        drw_emit_error("note_attach", st, 0, "Failed to allocate free attachment for detail note.");
        return;
    }
    ProDtlnotedataAttachmentSet(ndata, attach);
    ProDtlnotedataDisplayedSet(ndata, PRO_B_TRUE);

    ProDtlnote note;
    memset(&note, 0, sizeof(note));
    st = ProDtlnoteCreate((ProMdl)drawing, NULL, ndata, &note);
    ProDtlattachFree(attach);
    ProDtlnotedataFree(ndata);

    if (st != PRO_TK_NO_ERROR) {
        drw_emit_error("note_create", st, 0, "Creo failed to create the detail note.");
        return;
    }
    ProDtlnoteShow(&note);
    drw_repaint_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "note_id", &f); jb_int(&out, note.id);
    jb_key(&out, "line_count", &f); jb_int(&out, (long long)lines_val->u.array.count);
    jb_key(&out, "position", &f); drw_emit_point2(&out, px, py);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                         7. drawing_add_gdt                                */
/* ========================================================================= */

static void op_drawing_add_gdt(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const char *gtype_str = NULL, *value_str = NULL;
    const char *primary = NULL, *secondary = NULL, *tertiary = NULL;
    const char *prefix = NULL, *suffix = NULL;
    if (!jobj_get_string(req, "gtol_type", &gtype_str) ||
        !jobj_get_string(req, "tolerance_value", &value_str)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "gtol_type and tolerance_value are required.");
        return;
    }
    jobj_get_string(req, "primary_datum", &primary);
    jobj_get_string(req, "secondary_datum", &secondary);
    jobj_get_string(req, "tertiary_datum", &tertiary);
    jobj_get_string(req, "prefix", &prefix);
    jobj_get_string(req, "suffix", &suffix);

    const jval_t *pos_val = jobj_get(req, "position");
    double px = 0.0, py = 0.0;
    if (!pos_val || pos_val->type != J_ARRAY || pos_val->u.array.count != 2 ||
        !jval_as_double(pos_val->u.array.items[0], &px) || !jval_as_double(pos_val->u.array.items[1], &py)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "position [x, y] is required.");
        return;
    }

    ProGtolType gtype = drw_parse_gtol_type(gtype_str);
    if (gtype == PROGTOLTYPE_UNKNOWN) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Unsupported gtol_type.");
        return;
    }

    int sheet = 1;
    if (jobj_get_int(req, "sheet", &sheet) && sheet > 0) {
        ProDrawingCurrentSheetSet(drawing, sheet);
    } else {
        sheet = 1;
    }

    ProGtolAttach attach = NULL;
    st = ProGtolAttachAlloc((ProMdl)drawing, &attach);
    if (st != PRO_TK_NO_ERROR || !attach) {
        drw_emit_error("gtol_attach", st, 0, "Failed to allocate GD&T attachment.");
        return;
    }

    Pro3dPnt loc;
    drw_mm_to_screen(drawing, sheet, px, py, loc);
    st = ProGtolAttachFreeSet(attach, NULL, loc);
    if (st != PRO_TK_NO_ERROR) {
        ProGtolAttachFree(&attach);
        drw_emit_error("gtol_attach", st, 0, "Failed to set free placement on GD&T attachment.");
        return;
    }

    wchar_t wval[128] = {0};
    drw_utf8_to_wide(value_str, wval, 128);
    ProGtol gtol;
    memset(&gtol, 0, sizeof(gtol));
    st = ProMdlGtolCreate((ProMdl)drawing, gtype, attach, wval, &gtol);
    ProGtolAttachFree(&attach);
    if (st != PRO_TK_NO_ERROR) {
        drw_emit_error("gtol_create", st, 0, "Creo failed to create the GD&T feature control frame.");
        return;
    }

    wchar_t wp[64] = {0}, ws[64] = {0}, wt[64] = {0};
    if (primary && primary[0]) drw_utf8_to_wide(primary, wp, 64);
    if (secondary && secondary[0]) drw_utf8_to_wide(secondary, ws, 64);
    if (tertiary && tertiary[0]) drw_utf8_to_wide(tertiary, wt, 64);
    if (wp[0] || ws[0] || wt[0]) {
        ProGtolDatumReferencesSet(&gtol, wp[0] ? wp : NULL, ws[0] ? ws : NULL, wt[0] ? wt : NULL);
    }
    if (prefix && prefix[0]) {
        wchar_t wpre[64] = {0};
        drw_utf8_to_wide(prefix, wpre, 64);
        ProGtolPrefixSet(&gtol, wpre);
    }
    if (suffix && suffix[0]) {
        wchar_t wsuf[64] = {0};
        drw_utf8_to_wide(suffix, wsuf, 64);
        ProGtolSuffixSet(&gtol, wsuf);
    }
    ProAnnotationShow((ProAnnotation *)&gtol, NULL, NULL);
    drw_repaint_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "gtol_id", &f); jb_int(&out, gtol.id);
    jb_key(&out, "gtol_type", &f); jb_str(&out, drw_gtol_type_str(gtype));
    jb_key(&out, "tolerance_value", &f); jb_str(&out, value_str);
    jb_key(&out, "position", &f); drw_emit_point2(&out, px, py);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                    8. drawing_add_bom_table                               */
/* ========================================================================= */

static void op_drawing_add_bom_table(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const jval_t *pos_val = jobj_get(req, "position");
    double px = 0.0, py = 0.0;
    if (!pos_val || pos_val->type != J_ARRAY || pos_val->u.array.count != 2 ||
        !jval_as_double(pos_val->u.array.items[0], &px) || !jval_as_double(pos_val->u.array.items[1], &py)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "position [x, y] is required.");
        return;
    }

    int sheet = 0;
    if (jobj_get_int(req, "sheet", &sheet) && sheet > 0) {
        ProDrawingCurrentSheetSet(drawing, sheet);
    }

    drw_activate_window(drawing);

    const char *table_template = NULL;
    jobj_get_string(req, "table_template", &table_template);
    const char *balloon_view_name = NULL;
    jobj_get_string(req, "balloon_view", &balloon_view_name);
    int create_balloons = 0;
    jobj_get_bool(req, "create_balloons", &create_balloons);

    ProDwgtable table;
    memset(&table, 0, sizeof(table));
    int created_rows = 0, created_cols = 0;
    int balloons_created = 0;

    if (table_template && table_template[0]) {
        /* Retrieve repeat-region .tbl template and optionally create native BOM balloons */
        wchar_t wpath[PRO_PATH_SIZE] = {0};
        if (!drw_utf8_to_wide(table_template, wpath, PRO_PATH_SIZE)) {
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid table_template path.");
            return;
        }
        wchar_t *sep = wcsrchr(wpath, L'\\');
        if (!sep) sep = wcsrchr(wpath, L'/');
        ProPath dir_path = {0};
        ProMdlName tbl_name = {0};
        if (sep) {
            size_t dlen = (size_t)(sep - wpath);
            wcsncpy_s(dir_path, PRO_PATH_SIZE, wpath, dlen);
            wcscpy_s(tbl_name, PRO_MDLNAME_SIZE, sep + 1);
        } else {
            wcscpy_s(tbl_name, PRO_MDLNAME_SIZE, wpath);
        }
        wchar_t *ext = wcsrchr(tbl_name, L'.');
        if (ext && _wcsicmp(ext, L".tbl") == 0) *ext = L'\0';

        ProPoint3d origin = {px, py, 0.0};
        st = ProDwgtableByOriginRetrieve(drawing, tbl_name, dir_path, 0, origin, NULL, NULL, &table);
        if (st != PRO_TK_NO_ERROR) {
            drw_emit_error("bom_template", st, 0, "Failed to retrieve BOM table template (.tbl).");
            return;
        }
        ProDrawingTablesUpdate(drawing);
        ProDwgtableRowsCount(&table, &created_rows);
        ProDwgtableColumnsCount(&table, &created_cols);

        if (create_balloons) {
            ProView bview = NULL;
            if (balloon_view_name && balloon_view_name[0] &&
                drw_find_view_by_name(drawing, balloon_view_name, &bview) == PRO_TK_NO_ERROR && bview) {
                if (ProBomballoonCreate(drawing, &table, -1, bview) == PRO_TK_NO_ERROR) {
                    balloons_created = 1;
                    ProBomballoonClean(drawing, bview, PRO_B_TRUE, PRO_B_FALSE, 15.0, PRO_B_FALSE, 0.0, PRO_B_FALSE, 12.0, PRO_B_FALSE);
                }
            } else if (ProBomballoonAllCreate(drawing, &table, -1) == PRO_TK_NO_ERROR) {
                balloons_created = 1;
            }
        }
    } else {
        /* Build native drawing table directly from supplied headers + rows */
        const jval_t *rows_val = jobj_get(req, "rows");
        const jval_t *widths_val = jobj_get(req, "column_widths");
        double row_height = 7.0;
        jobj_get_double(req, "row_height", &row_height);
        if (row_height <= 0.0) row_height = 7.0;

        if (!rows_val || rows_val->type != J_ARRAY || rows_val->u.array.count == 0) {
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Provide either table_template or a non-empty rows matrix.");
            return;
        }
        const jval_t *row0 = rows_val->u.array.items[0];
        if (!row0 || row0->type != J_ARRAY || row0->u.array.count == 0 || row0->u.array.count > 50) {
            drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "rows must be a 2D array with 1..50 columns.");
            return;
        }
        int n_rows = (int)rows_val->u.array.count;
        int n_cols = (int)row0->u.array.count;

        double widths[50];
        ProHorzJust justs[50];
        for (int c = 0; c < n_cols; ++c) {
            widths[c] = 28.0;
            if (widths_val && widths_val->type == J_ARRAY && (size_t)c < widths_val->u.array.count) {
                double w = 28.0;
                if (jval_as_double(widths_val->u.array.items[c], &w) && w > 1.0)
                    widths[c] = w;
            }
            justs[c] = PROHORZJUST_CENTER;
        }
        double *heights = (double *)calloc((size_t)n_rows, sizeof(double));
        if (!heights) {
            drw_emit_error("memory", PRO_TK_GENERAL_ERROR, 0, "Out of memory allocating table rows.");
            return;
        }
        for (int r = 0; r < n_rows; ++r) heights[r] = row_height;

        ProDwgtabledata tdata = NULL;
        st = ProDwgtabledataAlloc(&tdata);
        if (st != PRO_TK_NO_ERROR || !tdata) {
            free(heights);
            drw_emit_error("bom_alloc", st, 0, "Failed to allocate drawing table data.");
            return;
        }
        ProPoint3d origin;
        drw_mm_to_screen(drawing, sheet > 0 ? sheet : 1, px, py, origin);
        ProDwgtabledataOriginSet(tdata, origin);
        ProDwgtabledataSizetypeSet(tdata, PRODWGTABLESIZE_SCREEN);
        ProDwgtabledataColumnsSet(tdata, n_cols, widths, justs);
        ProDwgtabledataRowsSet(tdata, n_rows, heights);

        st = ProDrawingTableCreate(drawing, tdata, 1, &table);
        ProDwgtabledataFree(&tdata);
        free(heights);
        if (st != PRO_TK_NO_ERROR) {
            drw_emit_error("bom_create", st, 0, "Creo failed to create the BOM drawing table.");
            return;
        }

        for (int r = 0; r < n_rows; ++r) {
            const jval_t *rv = rows_val->u.array.items[r];
            if (!rv || rv->type != J_ARRAY) continue;
            for (int c = 0; c < n_cols && (size_t)c < rv->u.array.count; ++c) {
                const char *cell_str = NULL;
                if (!jval_as_string(rv->u.array.items[c], &cell_str) || !cell_str[0])
                    continue;
                wchar_t wcell[256] = {0};
                if (!drw_utf8_to_wide(cell_str, wcell, 256))
                    continue;
                ProWstring *lines_arr = NULL;
                ProArrayAlloc(1, sizeof(ProWstring), 1, (ProArray *)&lines_arr);
                lines_arr[0] = wcell;
                ProDwgtableTextEnter(&table, c + 1, r + 1, lines_arr);
                ProArrayFree((ProArray *)&lines_arr);
            }
        }
        ProDwgtableDisplay(&table);
        created_rows = n_rows;
        created_cols = n_cols;
    }

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "table_id", &f); jb_int(&out, table.id);
    jb_key(&out, "rows", &f); jb_int(&out, created_rows);
    jb_key(&out, "columns", &f); jb_int(&out, created_cols);
    jb_key(&out, "balloons_created", &f); jb_bool(&out, balloons_created);
    jb_key(&out, "position", &f); drw_emit_point2(&out, px, py);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                       9. drawing_export_2d                                */
/* ========================================================================= */

static void op_drawing_export_2d(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    const char *format_str = NULL, *dest_str = NULL;
    if (!jobj_get_string(req, "format", &format_str) || !jobj_get_string(req, "destination", &dest_str)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "format (PDF/DXF/DWG) and destination path are required.");
        return;
    }
    ProPath wdest = {0};
    if (!drw_utf8_to_wide(dest_str, wdest, PRO_PATH_SIZE)) {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Invalid destination file path.");
        return;
    }

    if (_stricmp(format_str, "PDF") == 0) {
        int dpi = 300;
        jobj_get_int(req, "dpi", &dpi);
        if (dpi < 100) dpi = 100;
        if (dpi > 600) dpi = 600;
        int searchable = 1;
        jobj_get_bool(req, "searchable_text", &searchable);

        ProPDFOptions pdf_opts = NULL;
        st = ProPDFoptionsAlloc(&pdf_opts);
        if (st != PRO_TK_NO_ERROR || !pdf_opts) {
            drw_emit_error("export_pdf", st, 0, "Failed to allocate ProPDFOptions.");
            return;
        }
        ProPDFoptionsIntpropertySet(pdf_opts, PRO_PDFOPT_EXPORT_MODE, PRO_PDF_2D_DRAWING);
        ProPDFoptionsIntpropertySet(pdf_opts, PRO_PDFOPT_FONT_STROKE,
            searchable ? PRO_PDF_USE_TRUE_TYPE_FONTS : PRO_PDF_STROKE_ALL_FONTS);
        ProPDFoptionsBoolpropertySet(pdf_opts, PRO_PDFOPT_SEARCHABLE_TEXT, searchable ? PRO_B_TRUE : PRO_B_FALSE);
        ProPDFoptionsIntpropertySet(pdf_opts, PRO_PDFOPT_RASTER_DPI, dpi);
        ProPDFoptionsBoolpropertySet(pdf_opts, PRO_PDFOPT_LAUNCH_VIEWER, PRO_B_FALSE);
        ProPDFoptionsIntpropertySet(pdf_opts, PRO_PDFOPT_SHEETS, PRINT_ALL_SHEETS);

        st = ProPDFExport((ProMdl)drawing, wdest, pdf_opts);
        ProPDFoptionsFree(pdf_opts);
        if (st != PRO_TK_NO_ERROR) {
            drw_emit_error("export_pdf", st, 0, "Creo ProPDFExport failed.");
            return;
        }
    } else if (_stricmp(format_str, "DXF") == 0 || _stricmp(format_str, "DWG") == 0) {
        ProImportExportFile fmt = (_stricmp(format_str, "DWG") == 0) ? PRO_DWG_FILE : PRO_DXF_FILE;
        Pro2dExportdata edata = NULL;
        if (Pro2dExportdataAlloc(&edata) == PRO_TK_NO_ERROR && edata) {
            Pro2dExportdataSheetoptionSet(edata, PRO2DEXPORT_ALL);
            st = Pro2dExport(fmt, wdest, (ProMdl)drawing, edata);
            Pro2dExportdataFree(edata);
        } else {
            st = Pro2dExport(fmt, wdest, (ProMdl)drawing, NULL);
        }
        if (st != PRO_TK_NO_ERROR) {
            drw_emit_error("export_2d", st, 0, "Creo Pro2dExport (DXF/DWG) failed.");
            return;
        }
    } else {
        drw_emit_error("input", PRO_TK_BAD_INPUTS, 0, "Unsupported format. Use PDF, DXF, or DWG.");
        return;
    }

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "format", &f); jb_str(&out, format_str);
    jb_key(&out, "destination", &f); jb_str(&out, dest_str);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*          10. drawing_draw_gb_frame (GB/T 14689 + GB/T 10609.1)            */
/* ========================================================================= */

static void drw_set_table_cell_utf8(ProDwgtable *table, int col, int row, const char *utf8_text)
{
    if (!table || !utf8_text || !utf8_text[0]) return;
    wchar_t wcell[256] = {0};
    if (!drw_utf8_to_wide(utf8_text, wcell, 256)) return;
    ProWstring *lines_arr = NULL;
    ProArrayAlloc(1, sizeof(ProWstring), 1, (ProArray *)&lines_arr);
    lines_arr[0] = wcell;
    ProDwgtableTextEnter(table, col, row, lines_arr);
    ProArrayFree((ProArray *)&lines_arr);
}

static void op_drawing_draw_gb_frame(const jval_t *req)
{
    ProDrawing drawing = NULL;
    ProError st = drw_resolve_drawing(req, &drawing);
    if (st != PRO_TK_NO_ERROR || !drawing) {
        drw_emit_error("drawing", st, 0, "The requested Creo drawing is not loaded in session.");
        return;
    }

    int sheet = 1;
    jobj_get_int(req, "sheet", &sheet);
    if (sheet < 1) sheet = 1;

    drw_activate_window(drawing);
    ProDrawingCurrentSheetSet(drawing, sheet);

    /* Remove any residual template placeholders before drawing clean GB frame */
    drw_clean_template_artifacts(drawing, sheet);

    ProPlotPaperSize psize = A3_SIZE_PLOT;
    double sw = 420.0, sh = 297.0;
    if (ProDrawingSheetSizeGet(drawing, sheet, &psize, &sw, &sh) == PRO_TK_NO_ERROR && sw > 10.0) {
        if (sw < 60.0) { sw *= 25.4; sh *= 25.4; }
    } else {
        sw = 420.0; sh = 297.0;
    }

    /* GB/T 14689 margins: a = 25mm binding edge on left; c = 6mm (A4/A3) or 10mm (A2/A1/A0) */
    double left = 25.0;
    double c = (sw >= 500.0) ? 10.0 : 6.0;
    double bx0 = left, by0 = c, bx1 = sw - c, by1 = sh - c;

    ProView bg_view = NULL;
    ProDrawingBackgroundViewGet(drawing, sheet, &bg_view);

    /* Draw GB inner border (thick 0.7mm solid lines) */
    drw_add_line_mm(drawing, bg_view, sheet, bx0, by0, bx1, by0, 0.7);
    drw_add_line_mm(drawing, bg_view, sheet, bx1, by0, bx1, by1, 0.7);
    drw_add_line_mm(drawing, bg_view, sheet, bx1, by1, bx0, by1, 0.7);
    drw_add_line_mm(drawing, bg_view, sheet, bx0, by1, bx0, by0, 0.7);

    /* Draw GB centering marks at the 4 midpoints (extending 5mm inside border) */
    double mx = 0.5 * (bx0 + bx1), my = 0.5 * (by0 + by1);
    drw_add_line_mm(drawing, bg_view, sheet, mx, by0 - c, mx, by0 + 5.0, 0.5);
    drw_add_line_mm(drawing, bg_view, sheet, mx, by1 + c, mx, by1 - 5.0, 0.5);
    drw_add_line_mm(drawing, bg_view, sheet, bx0 - 5.0, my, bx0 + 5.0, my, 0.5);
    drw_add_line_mm(drawing, bg_view, sheet, bx1 + c, my, bx1 - 5.0, my, 0.5);

    /* Draw GB/T 10609.1 standard 180 x 56 mm title block anchored cleanly at lower-right inner border */
    const char *part_name = "工程零件";
    const char *drawing_no = "EA-001";
    const char *material = "45钢";
    const char *scale_label = "1:1";
    const char *mass_str = "-";
    const char *designer = "EngiAxis";
    const char *reviewer = "";
    const char *company = "EngiAxis 维界工程";
    const char *projection = "第一视角";
    const char *sheet_str = "共1页 第1页";
    jobj_get_string(req, "part_name", &part_name);
    jobj_get_string(req, "drawing_no", &drawing_no);
    jobj_get_string(req, "material", &material);
    jobj_get_string(req, "scale_label", &scale_label);
    jobj_get_string(req, "mass_str", &mass_str);
    jobj_get_string(req, "designer", &designer);
    jobj_get_string(req, "reviewer", &reviewer);
    jobj_get_string(req, "company", &company);
    jobj_get_string(req, "projection_label", &projection);
    jobj_get_string(req, "sheet_label", &sheet_str);

    double tb_w = (sw < 320.0) ? 160.0 : 180.0;
    double tb_h = 34.0; /* 4 rows x 8.5mm = exact 34.0mm height */
    double k = drw_mm_to_screen_scale(drawing, sheet);

    /* ProDwgtabledataColumnsSet/RowsSet with PRODWGTABLESIZE_SCREEN uses sheet drawing units (mm) directly */
    double ratio = tb_w / 180.0;
    double col_w[6] = {
        20.0 * ratio, 34.0 * ratio, 24.0 * ratio,
        46.0 * ratio, 18.0 * ratio, 38.0 * ratio
    };
    ProHorzJust col_j[6] = {
        PROHORZJUST_CENTER, PROHORZJUST_CENTER, PROHORZJUST_CENTER,
        PROHORZJUST_CENTER, PROHORZJUST_CENTER, PROHORZJUST_CENTER
    };
    double row_h[4] = { 8.5, 8.5, 8.5, 8.5 };

    ProDwgtabledata tdata = NULL;
    int table_id = -1;
    if (ProDwgtabledataAlloc(&tdata) == PRO_TK_NO_ERROR && tdata) {
        ProPoint3d tb_origin;
        drw_mm_to_screen(drawing, sheet, bx1 - tb_w, by0 + tb_h, tb_origin);
        ProDwgtabledataOriginSet(tdata, tb_origin);
        ProDwgtabledataSizetypeSet(tdata, PRODWGTABLESIZE_SCREEN);
        ProDwgtabledataColumnsSet(tdata, 6, col_w, col_j);
        ProDwgtabledataRowsSet(tdata, 4, row_h);

        ProDwgtable tb;
        memset(&tb, 0, sizeof(tb));
        if (ProDrawingTableCreate(drawing, tdata, 1, &tb) == PRO_TK_NO_ERROR) {
            table_id = tb.id;
            ProDwgtableCharheightSet(&tb, 2.8);
            /* Row 1: 设计 / 签名 | 图样名称 | 材料 */
            drw_set_table_cell_utf8(&tb, 1, 1, "设计");
            drw_set_table_cell_utf8(&tb, 2, 1, designer);
            drw_set_table_cell_utf8(&tb, 3, 1, "图样名称");
            drw_set_table_cell_utf8(&tb, 4, 1, part_name);
            drw_set_table_cell_utf8(&tb, 5, 1, "材料");
            drw_set_table_cell_utf8(&tb, 6, 1, material);
            /* Row 2: 审核 | 图样代号 | 比例 */
            drw_set_table_cell_utf8(&tb, 1, 2, "审核");
            drw_set_table_cell_utf8(&tb, 2, 2, reviewer[0] ? reviewer : "-");
            drw_set_table_cell_utf8(&tb, 3, 2, "图样代号");
            drw_set_table_cell_utf8(&tb, 4, 2, drawing_no);
            drw_set_table_cell_utf8(&tb, 5, 2, "比例");
            drw_set_table_cell_utf8(&tb, 6, 2, scale_label);
            /* Row 3: 批准 | 投影视角 | 质量 */
            drw_set_table_cell_utf8(&tb, 1, 3, "批准");
            drw_set_table_cell_utf8(&tb, 2, 3, "-");
            drw_set_table_cell_utf8(&tb, 3, 3, "投影视角");
            drw_set_table_cell_utf8(&tb, 4, 3, projection);
            drw_set_table_cell_utf8(&tb, 5, 3, "质量");
            drw_set_table_cell_utf8(&tb, 6, 3, mass_str);
            /* Row 4: 标准 | 制图单位 | 页码 */
            drw_set_table_cell_utf8(&tb, 1, 4, "标准");
            drw_set_table_cell_utf8(&tb, 2, 4, "GB/T");
            drw_set_table_cell_utf8(&tb, 3, 4, "制图单位");
            drw_set_table_cell_utf8(&tb, 4, 4, company);
            drw_set_table_cell_utf8(&tb, 5, 4, "页码");
            drw_set_table_cell_utf8(&tb, 6, 4, sheet_str);
            ProDwgtableDisplay(&tb);
        }
        ProDwgtabledataFree(&tdata);
    }

    drw_repaint_window(drawing);

    jbuf_t out;
    jb_init(&out);
    jb_char(&out, '{');
    int f = 1;
    jb_key(&out, "ok", &f); jb_bool(&out, 1);
    jb_key(&out, "created", &f); jb_bool(&out, 1);
    jb_key(&out, "sheet_width_mm", &f); jb_double(&out, sw);
    jb_key(&out, "sheet_height_mm", &f); jb_double(&out, sh);
    jb_key(&out, "screen_scale", &f); jb_double(&out, k);
    jb_key(&out, "title_block_table_id", &f); jb_int(&out, table_id);
    jb_char(&out, '}');
    drw_emit_line(&out);
    jb_free(&out);
}

/* ========================================================================= */
/*                           Drawing JSON Dispatcher                         */
/* ========================================================================= */

int run_drawing_op(const char *op, const jval_t *req)
{
    if (!op || !req) return 0;
    if (strcmp(op, "drawing_create_silent") == 0) {
        op_drawing_create_silent(req);
        return 1;
    }
    if (strcmp(op, "drawing_inspect_full") == 0) {
        op_drawing_inspect_full(req);
        return 1;
    }
    if (strcmp(op, "drawing_set_options") == 0) {
        op_drawing_set_options(req);
        return 1;
    }
    if (strcmp(op, "drawing_create_general_view") == 0) {
        op_drawing_create_general_view(req);
        return 1;
    }
    if (strcmp(op, "drawing_create_projected_view") == 0) {
        op_drawing_create_projected_view(req);
        return 1;
    }
    if (strcmp(op, "drawing_move_view") == 0) {
        op_drawing_move_view(req);
        return 1;
    }
    if (strcmp(op, "drawing_create_section_view") == 0) {
        op_drawing_create_section_view(req);
        return 1;
    }
    if (strcmp(op, "drawing_create_detail_view") == 0) {
        op_drawing_create_detail_view(req);
        return 1;
    }
    if (strcmp(op, "drawing_show_annotations") == 0) {
        op_drawing_show_annotations(req);
        return 1;
    }
    if (strcmp(op, "drawing_add_note") == 0) {
        op_drawing_add_note(req);
        return 1;
    }
    if (strcmp(op, "drawing_add_gdt") == 0) {
        op_drawing_add_gdt(req);
        return 1;
    }
    if (strcmp(op, "drawing_add_bom_table") == 0) {
        op_drawing_add_bom_table(req);
        return 1;
    }
    if (strcmp(op, "drawing_export_2d") == 0) {
        op_drawing_export_2d(req);
        return 1;
    }
    if (strcmp(op, "drawing_draw_gb_frame") == 0) {
        op_drawing_draw_gb_frame(req);
        return 1;
    }
    return 0;
}

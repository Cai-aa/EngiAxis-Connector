#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

#include <ProCore.h>
#include <ProMdl.h>
#include <ProSkeleton.h>
#include "geometry.h"
#include "json_mini.h"
#include "modeling.h"

int valid_name(const wchar_t *text, size_t maximum)
{
    size_t length = wcslen(text);
    if (length == 0 || length > maximum)
        return 0;
    for (size_t i = 0; i < length; ++i) {
        wchar_t ch = text[i];
        if ((ch < L'a' || ch > L'z') && (ch < L'A' || ch > L'Z') &&
            (ch < L'0' || ch > L'9') && ch != L'_' && ch != L'-')
            return 0;
    }
    return 1;
}

static void json_name(const wchar_t *name)
{
    char utf8[4 * PRO_MDLNAME_SIZE] = {0};
    WideCharToMultiByte(CP_UTF8, 0, name, -1, utf8, sizeof(utf8), NULL, NULL);
    putchar('"');
    for (const unsigned char *ch = (const unsigned char *)utf8; *ch; ++ch) {
        if (*ch == '"' || *ch == '\\')
            printf("\\%c", *ch);
        else if (*ch < 32)
            printf("\\u%04x", (unsigned int)*ch);
        else
            putchar(*ch);
    }
    putchar('"');
}

void fail(const char *stage, ProError status, int changed)
{
    jbuf_t b;
    jb_init(&b);
    jb_char(&b, '{');
    int first = 1;
    jb_key(&b, "ok", &first); jb_bool(&b, 0);
    jb_key(&b, "stage", &first); jb_str(&b, stage ? stage : "error");
    jb_key(&b, "toolkit_code", &first); jb_int(&b, (long long)status);
    jb_key(&b, "created", &first); jb_bool(&b, changed ? 1 : 0);
    jb_char(&b, '}');
    if (b.oom || !b.data) {
        const char *fallback = "{\"ok\":false,\"stage\":\"memory\",\"toolkit_code\":-1,\"created\":false}";
        modeling_emit_json(fallback, strlen(fallback));
    } else {
        modeling_emit_json(b.data, b.len);
    }
    jb_free(&b);
}

static void report_model(ProAssembly assembly, wchar_t *requested, int changed)
{
    ProMdl skeleton = NULL;
    ProMdlName name;
    ProBoolean is_skeleton = PRO_B_FALSE;
    ProError status = ProAsmSkeletonGet(assembly, &skeleton);
    if (status == PRO_TK_E_NOT_FOUND && !changed) {
        const char *none_json = "{\"ok\":true,\"present\":false,\"created\":false}";
        modeling_emit_json(none_json, strlen(none_json));
        return;
    }
    if (status == PRO_TK_NO_ERROR)
        status = ProMdlIsSkeleton(skeleton, &is_skeleton);
    if (status == PRO_TK_NO_ERROR)
        status = ProMdlMdlnameGet(skeleton, name);
    if (status == PRO_TK_NO_ERROR && (!is_skeleton || (requested && _wcsicmp(name, requested) != 0)))
        status = PRO_TK_GENERAL_ERROR;
    if (status != PRO_TK_NO_ERROR) {
        fail("readback", status, changed);
        return;
    }
    jbuf_t b;
    jb_init(&b);
    jb_char(&b, '{');
    int first = 1;
    jb_key(&b, "ok", &first); jb_bool(&b, 1);
    jb_key(&b, "present", &first); jb_bool(&b, 1);
    jb_key(&b, "created", &first); jb_bool(&b, changed ? 1 : 0);
    jb_key(&b, "skeleton", &first); jb_wstr(&b, name);
    jb_char(&b, '}');
    if (!b.oom && b.data)
        modeling_emit_json(b.data, b.len);
    else
        fail("memory", PRO_TK_GENERAL_ERROR, changed);
    jb_free(&b);
}

static void create_skeleton(ProAssembly assembly, wchar_t *requested, wchar_t *template_name)
{
    ProMdl skeleton = NULL;
    ProMdl template_model = NULL;
    ProMdlName name;
    ProError status = ProAsmSkeletonGet(assembly, &skeleton);
    if (status == PRO_TK_NO_ERROR) {
        status = ProMdlMdlnameGet(skeleton, name);
        if (status == PRO_TK_NO_ERROR && _wcsicmp(name, requested) == 0)
            report_model(assembly, requested, 0);
        else
            fail("existing_skeleton", status == PRO_TK_NO_ERROR ? PRO_TK_E_FOUND : status, 0);
        return;
    }
    if (status != PRO_TK_E_NOT_FOUND) {
        fail("preflight", status, 0);
        return;
    }
    if (template_name) {
        wcscpy_s(name, PRO_MDLNAME_SIZE, template_name);
        status = ProMdlnameInit(name, PRO_MDL_PART, &template_model);
        if (status != PRO_TK_NO_ERROR) {
            fail("template", status, 0);
            return;
        }
    }
    wcscpy_s(name, PRO_MDLNAME_SIZE, requested);
    status = ProAsmSkeletonMdlnameCreate(assembly, name, template_model, &skeleton);
    if (status != PRO_TK_NO_ERROR) {
        fail("create", status, 0);
        return;
    }
    report_model(assembly, requested, 1);
}

static int skel_utf8_to_wide_stem(const char *raw, wchar_t *dst, size_t cap, size_t max_len)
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

int run_skeleton_json_op(const char *op, const jval_t *req)
{
    int is_inspect = strcmp(op, "skeleton_inspect") == 0;
    int is_create = strcmp(op, "skeleton_create") == 0;
    if (!is_inspect && !is_create)
        return 0;

    const char *asm_str = NULL;
    ProMdlName asm_name = {0};
    if (!jobj_get_string(req, "assembly", &asm_str) ||
        !skel_utf8_to_wide_stem(asm_str, asm_name, PRO_MDLNAME_SIZE, PRO_MDLNAME_SIZE - 1)) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return 1;
    }

    wchar_t req_name[PRO_MDLNAME_SIZE] = {0};
    wchar_t tmpl_name[PRO_MDLNAME_SIZE] = {0};
    int has_tmpl = 0;
    if (is_create) {
        const char *name_str = NULL;
        if (!jobj_get_string(req, "name", &name_str) ||
            !skel_utf8_to_wide_stem(name_str, req_name, PRO_MDLNAME_SIZE, 31)) {
            fail("input", PRO_TK_BAD_INPUTS, 0);
            return 1;
        }
        const char *tmpl_str = NULL;
        if (jobj_get_string(req, "template", &tmpl_str) && *tmpl_str) {
            if (!skel_utf8_to_wide_stem(tmpl_str, tmpl_name, PRO_MDLNAME_SIZE, PRO_MDLNAME_SIZE - 1)) {
                fail("input", PRO_TK_BAD_INPUTS, 0);
                return 1;
            }
            has_tmpl = 1;
        }
    }

    ProMdl assembly = NULL;
    ProError status = ProMdlnameInit(asm_name, PRO_MDL_ASSEMBLY, &assembly);
    if (status != PRO_TK_NO_ERROR) {
        fail("assembly", status, 0);
        return 1;
    }
    if (is_inspect)
        report_model((ProAssembly)assembly, NULL, 0);
    else
        create_skeleton((ProAssembly)assembly, req_name, has_tmpl ? tmpl_name : NULL);
    return 1;
}

int wmain(int argc, wchar_t **argv)
{
    ProProcessHandle process = {0};
    ProBoolean random_choice = PRO_B_FALSE;
    ProMdl assembly = NULL;
    ProMdlName assembly_name;
    ProError status;
    int inspect = argc == 3 && wcscmp(argv[1], L"inspect") == 0;
    int create = (argc == 4 || argc == 5) && wcscmp(argv[1], L"create") == 0;
    int geometry = argc >= 3 && geometry_command(argv[1]);
    int json_mode = modeling_json_command(argc, argv);
    int serve_mode = modeling_serve_command(argc, argv);

    if (argc == 2 && wcscmp(argv[1], L"protocol") == 0) {
        puts("{\"ok\":true,\"protocol\":6,\"capabilities\":[\"serve\",\"execute_batch\",\"preview_sketch_frame\"]}");
        return 0;
    }
    if (!json_mode && !serve_mode &&
        ((!inspect && !create && !geometry) || !valid_name(argv[2], PRO_MDLNAME_SIZE - 1) ||
         (create && (!valid_name(argv[3], 31) ||
                     (argc == 5 && !valid_name(argv[4], PRO_MDLNAME_SIZE - 1)))))) {
        fail("input", PRO_TK_BAD_INPUTS, 0);
        return 0;
    }

    status = ProEngineerConnect("", "", "", NULL, PRO_B_FALSE, 8, &random_choice, &process);
    if (status != PRO_TK_NO_ERROR) {
        fail("connect", status, 0);
        return 0;
    }

    if (serve_mode)
        run_modeling_serve();
    else if (json_mode)
        run_modeling_json();
    else if (geometry)
        run_geometry(argc, argv);
    else {
        wcscpy_s(assembly_name, PRO_MDLNAME_SIZE, argv[2]);
        status = ProMdlnameInit(assembly_name, PRO_MDL_ASSEMBLY, &assembly);
        if (status != PRO_TK_NO_ERROR)
            fail("assembly", status, 0);
        else if (inspect)
            report_model((ProAssembly)assembly, NULL, 0);
        else
            create_skeleton((ProAssembly)assembly, argv[3], argc == 5 ? argv[4] : NULL);
    }

    fflush(stdout);
    status = ProEngineerDisconnect(&process, 5);
    if (status != PRO_TK_NO_ERROR)
        fprintf(stderr, "Creo Toolkit disconnect returned %d.\n", (int)status);
    return 0;
}

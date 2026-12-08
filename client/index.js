window.__ModuleLoader__.load({ id: "engiaxis-connector-suite", factory: (require) => {
var module = { exports: {} }; var exports = module.exports;
"use strict";
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name2 in all)
    __defProp(target, name2, { get: all[name2], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

// packages/dsh-client/src/index.ts
var index_exports = {};
__export(index_exports, {
  CONNECTOR_PANEL_ID: () => CONNECTOR_PANEL_ID,
  ConnectorPanel: () => ConnectorPanel,
  ConnectorSidebarIcon: () => ConnectorSidebarIcon,
  apply: () => apply,
  inject: () => inject,
  name: () => name
});
module.exports = __toCommonJS(index_exports);

// packages/dsh-client/src/ConnectorPanel.tsx
var import_react = require("react");
var import_jsx_runtime = require("react/jsx-runtime");
function ConnectorSidebarIcon({ size = 18 }) {
  return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(
    "svg",
    {
      width: size,
      height: size,
      viewBox: "0 0 24 24",
      fill: "none",
      stroke: "currentColor",
      strokeWidth: 1.75,
      strokeLinecap: "round",
      strokeLinejoin: "round",
      "aria-hidden": "true",
      children: [
        /* @__PURE__ */ (0, import_jsx_runtime.jsx)("path", { d: "M12 3 4.5 7.3v9.4L12 21l7.5-4.3V7.3L12 3Z" }),
        /* @__PURE__ */ (0, import_jsx_runtime.jsx)("path", { d: "M12 12 4.5 7.3M12 12l7.5-4.7M12 12v9" }),
        /* @__PURE__ */ (0, import_jsx_runtime.jsx)("circle", { cx: "12", cy: "12", r: "1.6", fill: "currentColor", stroke: "none" })
      ]
    }
  );
}
function detectDshTheme() {
  if (typeof document === "undefined") return "light";
  if (document.body?.hasAttribute("data-ds-dark-theme")) return "dark";
  if (document.documentElement?.getAttribute("data-theme") === "dark") return "dark";
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return document.body?.hasAttribute("data-ds-dark-theme") ? "dark" : "light";
  }
  return "light";
}
function ConnectorPanel({ t, sendPromptToSession }) {
  const iframeRef = (0, import_react.useRef)(null);
  const lang = t?.("langCode") ?? (typeof document !== "undefined" ? document.documentElement.lang : "zh");
  const title = t?.("title") ?? "EngiAxis Connector";
  (0, import_react.useEffect)(() => {
    const pushTheme = () => {
      const win = iframeRef.current?.contentWindow;
      if (!win) return;
      win.postMessage({
        type: "engiaxis-dsh-theme",
        theme: detectDshTheme(),
        lang
      }, "*");
    };
    const onMessage = (event) => {
      const iframeWin = iframeRef.current?.contentWindow;
      if (!iframeWin || event.source !== iframeWin) return;
      const msg = event.data;
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "engiaxis-dsh-ready") {
        pushTheme();
        return;
      }
      if (msg.type === "engiaxis-dsh-send-prompt" && typeof msg.requestId === "string" && typeof msg.prompt === "string") {
        const requestId = msg.requestId;
        const prompt = msg.prompt;
        const projectDir = typeof msg.projectDir === "string" && msg.projectDir.trim() ? msg.projectDir.trim() : void 0;
        if (!sendPromptToSession) {
          iframeWin.postMessage({
            type: "engiaxis-dsh-send-prompt-result",
            requestId,
            ok: false,
            error: "DeepSeek Harness session controller is unavailable in this view."
          }, "*");
          return;
        }
        void sendPromptToSession(prompt, projectDir ? { projectDir } : void 0).then(
          () => {
            iframeWin.postMessage({
              type: "engiaxis-dsh-send-prompt-result",
              requestId,
              ok: true
            }, "*");
          },
          (err) => {
            iframeWin.postMessage({
              type: "engiaxis-dsh-send-prompt-result",
              requestId,
              ok: false,
              error: err instanceof Error ? err.message : String(err)
            }, "*");
          }
        );
      }
    };
    window.addEventListener("message", onMessage);
    const observer = typeof MutationObserver !== "undefined" && document.body ? new MutationObserver(() => {
      pushTheme();
    }) : null;
    if (observer && document.body) {
      observer.observe(document.body, { attributes: true, attributeFilter: ["data-ds-dark-theme", "class"] });
    }
    pushTheme();
    return () => {
      window.removeEventListener("message", onMessage);
      observer?.disconnect();
    };
  }, [lang, sendPromptToSession]);
  return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(
    "div",
    {
      style: {
        position: "relative",
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        paddingTop: "var(--dsh-frame-top-clearance, 0px)",
        boxSizing: "border-box",
        background: "transparent"
      },
      children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(
        "iframe",
        {
          ref: iframeRef,
          src: "connector/app",
          title,
          onLoad: () => {
            iframeRef.current?.contentWindow?.postMessage({
              type: "engiaxis-dsh-theme",
              theme: detectDshTheme(),
              lang
            }, "*");
          },
          style: {
            width: "100%",
            height: "100%",
            flex: 1,
            border: "none",
            display: "block",
            background: "transparent"
          }
        }
      )
    }
  );
}

// packages/dsh-client/src/locales.ts
var zh = {
  navLabel: "EngiAxis \u8FDE\u63A5\u5668",
  title: "EngiAxis \u5DE5\u7A0B\u8F6F\u4EF6\u8FDE\u63A5\u5DE5\u4F5C\u533A",
  langCode: "zh"
};
var en = {
  navLabel: "EngiAxis Connector",
  title: "EngiAxis Engineering Software Connections",
  langCode: "en"
};

// packages/dsh-client/src/index.ts
var name = "ui-engiaxis-connector";
var inject = ["slots", "locale", "layout"];
var NS = "engiaxis.connector";
var CONNECTOR_PANEL_ID = "engiaxis-connector";
function resolveTargetWorkspaceId(workspaces, byId) {
  const items = workspaces?.list.getSnapshot().items ?? [];
  if (items.length === 0) return void 0;
  const currentSessionId = Object.values(byId).find((item) => (item.retainedBy?.mainView ?? 0) > 0)?.id;
  if (currentSessionId) {
    const currentWsId = items.find((item) => item.sessionIds?.includes(currentSessionId))?.workspaceId;
    if (currentWsId) return currentWsId;
  }
  let recentWsId;
  let recentTime = Number.NEGATIVE_INFINITY;
  for (const item of items) {
    if (!item.workspaceId) continue;
    let wsLatest = Number.NEGATIVE_INFINITY;
    for (const sid of item.sessionIds ?? []) {
      const updatedAt = byId[sid]?.updatedAt;
      if (typeof updatedAt === "number") wsLatest = Math.max(wsLatest, updatedAt);
    }
    if (wsLatest === Number.NEGATIVE_INFINITY && item.createdAt) {
      const parsed = Date.parse(item.createdAt);
      if (!Number.isNaN(parsed)) wsLatest = parsed;
    }
    if (recentWsId === void 0 || wsLatest > recentTime) {
      recentWsId = item.workspaceId;
      recentTime = wsLatest;
    }
  }
  return recentWsId ?? items[0]?.workspaceId;
}
function normalizeDirForCompare(p) {
  return p.trim().replace(/[\\/]+$/u, "").replaceAll("\\", "/").toLowerCase();
}
function apply(ctx) {
  ctx.effect(() => ctx.locale.register(NS, { zh, en }), "ui-engiaxis-connector: dictionaries");
  const t = ctx.locale.bind(NS);
  const sendPromptToSession = async (promptText, options) => {
    const sessions = ctx.get?.("sessions");
    if (!sessions) {
      throw new Error("DeepSeek Harness session controller is not available.");
    }
    const workspaces = ctx.get?.("workspaces");
    const uiWorkspace = ctx.get?.("uiWorkspace");
    const byId = sessions.list.getSnapshot().byId;
    const requestedDir = options?.projectDir?.trim();
    let sessionId;
    if (requestedDir) {
      const targetNorm = normalizeDirForCompare(requestedDir);
      const items = workspaces?.list.getSnapshot().items ?? [];
      let matchedWsId = items.find(
        (item) => typeof item.path === "string" && normalizeDirForCompare(item.path) === targetNorm
      )?.workspaceId;
      if (!matchedWsId && typeof workspaces?.create === "function") {
        try {
          const createdWs = await workspaces.create({ path: requestedDir });
          if (createdWs?.workspaceId) matchedWsId = createdWs.workspaceId;
        } catch {
        }
      }
      sessionId = matchedWsId ? await sessions.create({ workspaceId: matchedWsId }) : await sessions.create({ cwd: requestedDir });
    } else {
      const workspaceId = resolveTargetWorkspaceId(workspaces, byId);
      sessionId = await sessions.create(workspaceId ? { workspaceId } : void 0);
    }
    uiWorkspace?.openSession(sessionId);
    await sessions.using(sessionId, { source: "engiaxisConnectorPrompt" }, async (reference) => {
      await reference.ready;
      const session = reference.binding.session;
      const submission = session.beginSubmission({ mode: "queue", text: promptText, attachments: [] });
      const result = await session.prompt([{ type: "text", text: promptText }], "queue", void 0, submission.requestId);
      if (!result.ok) {
        throw new Error(result.error?.message ?? "Failed to submit prompt to session.");
      }
    });
    ctx.layout.selectPanel(null);
  };
  ctx.effect(function* () {
    yield ctx.slots.inject("main", () => ctx.slots.register(
      {
        name: "main",
        key: CONNECTOR_PANEL_ID,
        locale: NS,
        inject: () => ({ sendPromptToSession })
      },
      ConnectorPanel
    ));
    yield ctx.slots.inject("sidebar.panellist", () => ctx.slots.register(
      {
        name: "sidebar.panellist",
        id: CONNECTOR_PANEL_ID,
        order: 20,
        locale: NS,
        label: () => t("navLabel")
      },
      ConnectorSidebarIcon
    ));
  }, "ui-engiaxis-connector: panel & sidebar");
}
return module.exports; } });

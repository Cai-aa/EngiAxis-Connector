window.__ModuleLoader__.load({ id: "engiaxis-connector-suite", factory: (require) => {
var __ENGIAXIS_DSH_EDITION__ = "suite";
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
  CONNECTOR_MENTIONS_URL: () => CONNECTOR_MENTIONS_URL,
  CONNECTOR_PANEL_ID: () => CONNECTOR_PANEL_ID,
  ConnectorPanel: () => ConnectorPanel,
  ConnectorSidebarIcon: () => ConnectorSidebarIcon,
  SOFTWARE_MENTION_RULE_ID: () => SOFTWARE_MENTION_RULE_ID,
  SOFTWARE_MENTION_SCHEME: () => SOFTWARE_MENTION_SCHEME,
  SOFTWARE_MENTION_SOURCE: () => SOFTWARE_MENTION_SOURCE,
  SoftwareReferenceChip: () => SoftwareReferenceChip,
  apply: () => apply,
  dshClientMetaForEdition: () => dshClientMetaForEdition,
  formatSoftwareMention: () => formatSoftwareMention,
  inject: () => inject,
  invalidateSoftwareMentionCache: () => invalidateSoftwareMentionCache,
  name: () => name,
  parseSoftwareMention: () => parseSoftwareMention,
  rankSoftwareMentions: () => rankSoftwareMentions,
  registerSoftwareMentions: () => registerSoftwareMentions,
  softwareMentionRule: () => softwareMentionRule
});
module.exports = __toCommonJS(index_exports);

// packages/dsh-client/src/ConnectorPanel.tsx
var import_react = require("react");

// packages/dsh-client/src/software-mentions.tsx
var import_jsx_runtime = require("react/jsx-runtime");
var SOFTWARE_MENTION_SOURCE = "engiaxis-software";
var SOFTWARE_MENTION_RULE_ID = "engiaxis-software";
var SOFTWARE_MENTION_SCHEME = "engiaxis-software:";
var CONNECTOR_MENTIONS_URL = "connector/api/mentions";
var CACHE_TTL_MS = 2e3;
var SOFTWARE_MENTION_WIRE_EXACT = /^@\[([^\]\n]+)\]\(engiaxis-software:([^)?\s]+)(?:\?mcp=([^)\s]+))?\)$/u;
var SOFTWARE_MENTION_WIRE_STICKY = /@\[([^\]\n]+)\]\(engiaxis-software:([^)?\s]+)(?:\?mcp=([^)\s]+))?\)/uy;
function safeDecode(raw) {
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}
function formatSoftwareMention(input) {
  const safeLabel = input.label.replace(/[\]\r\n]+/gu, " ").trim() || input.id;
  const encodedId = encodeURIComponent(input.id);
  const server = input.mcpServerName?.trim();
  const uri = server && server !== input.id ? `${SOFTWARE_MENTION_SCHEME}${encodedId}?mcp=${encodeURIComponent(server)}` : `${SOFTWARE_MENTION_SCHEME}${encodedId}`;
  return `@[${safeLabel}](${uri})`;
}
function parseSoftwareMention(ref) {
  const match = SOFTWARE_MENTION_WIRE_EXACT.exec(ref.trim());
  if (!match) return null;
  const label = match[1];
  const id = safeDecode(match[2]);
  const mcpServerName = match[3] ? safeDecode(match[3]) : id;
  return { label, id, mcpServerName };
}
var softwareMentionRule = {
  id: SOFTWARE_MENTION_RULE_ID,
  order: 15,
  match(text, from) {
    for (let start = text.indexOf("@", from); start >= 0; start = text.indexOf("@", start + 1)) {
      SOFTWARE_MENTION_WIRE_STICKY.lastIndex = start;
      const hit = SOFTWARE_MENTION_WIRE_STICKY.exec(text);
      if (!hit) continue;
      const label = hit[1];
      const id = safeDecode(hit[2]);
      const mcpServerName = hit[3] ? safeDecode(hit[3]) : id;
      return {
        id: SOFTWARE_MENTION_RULE_ID,
        start,
        end: start + hit[0].length,
        data: { label, id, mcpServerName }
      };
    }
    return void 0;
  }
};
function SoftwareReferenceChip({
  node,
  raw,
  interactive,
  openConnector,
  t
}) {
  const { label, mcpServerName } = node.data;
  const clickable = Boolean(interactive && openConnector);
  const titleHint = t?.("mentionOpenTitle");
  const title = titleHint ? `${label} (${mcpServerName}) \xB7 ${titleHint}` : `${label} (${mcpServerName}) \xB7 ${raw}`;
  const handleActivate = () => {
    if (clickable) openConnector?.();
  };
  return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(
    "span",
    {
      role: clickable ? "button" : void 0,
      tabIndex: clickable ? 0 : void 0,
      title,
      onClick: clickable ? handleActivate : void 0,
      onKeyDown: clickable ? (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          handleActivate();
        }
      } : void 0,
      style: {
        display: "inline-flex",
        alignItems: "baseline",
        gap: "3px",
        padding: "0 5px",
        borderRadius: "var(--dsw-radius-sm, 6px)",
        lineHeight: "inherit",
        verticalAlign: "baseline",
        color: "var(--dsw-alias-state-business-primary, #2563eb)",
        background: "var(--dsw-alias-state-business-tertiary, rgba(37, 99, 235, 0.1))",
        cursor: clickable ? "pointer" : "default",
        fontWeight: 500,
        maxWidth: "260px"
      },
      children: [
        /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { "aria-hidden": "true", children: "@" }),
        /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }, children: label })
      ]
    }
  );
}
function isOrderedSubsequence(haystack, needle) {
  let pos = 0;
  for (let i = 0; i < needle.length; i += 1) {
    const found = haystack.indexOf(needle[i], pos);
    if (found < 0) return false;
    pos = found + 1;
  }
  return true;
}
function rankSoftwareMentions(items, rawQuery) {
  const query = rawQuery.trim().toLowerCase();
  if (!query) return items;
  const scored = [];
  items.forEach((item, index) => {
    const primary = [
      item.id.toLowerCase(),
      item.title.toLowerCase(),
      item.titleZh.toLowerCase(),
      item.mcpServerName.toLowerCase()
    ];
    const secondary = [
      item.category.toLowerCase(),
      ...item.keywords.map((k) => k.toLowerCase())
    ];
    let score = Number.POSITIVE_INFINITY;
    if (primary.some((p) => p === query)) {
      score = 0;
    } else if (primary.some((p) => p.startsWith(query))) {
      score = 1;
    } else if (primary.some((p) => p.includes(query))) {
      score = 2;
    } else if (secondary.some((s) => s === query || s.startsWith(query))) {
      score = 3;
    } else if (secondary.some((s) => s.includes(query))) {
      score = 4;
    } else if (primary.some((p) => isOrderedSubsequence(p, query))) {
      score = 5;
    }
    if (Number.isFinite(score)) {
      scored.push({ item, score, index });
    }
  });
  scored.sort((a, b) => a.score - b.score || Number(b.item.connected) - Number(a.item.connected) || a.index - b.index);
  return scored.map((entry) => entry.item);
}
var cachesByUrl = /* @__PURE__ */ new Map();
function getMentionCache(url) {
  let entry = cachesByUrl.get(url);
  if (!entry) {
    entry = { items: null, fetchedAt: 0, inflight: null };
    cachesByUrl.set(url, entry);
  }
  return entry;
}
function invalidateSoftwareMentionCache(mentionsUrl) {
  if (mentionsUrl) {
    cachesByUrl.delete(mentionsUrl);
    return;
  }
  cachesByUrl.clear();
}
function normalizeMentionItems(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const entry of raw) {
    if (!entry || typeof entry !== "object") continue;
    const obj = entry;
    if (typeof obj.id !== "string" || !obj.id.trim()) continue;
    const id = obj.id.trim();
    const title = typeof obj.title === "string" && obj.title.trim() ? obj.title.trim() : id;
    const titleZh = typeof obj.titleZh === "string" && obj.titleZh.trim() ? obj.titleZh.trim() : title;
    const category = obj.category === "cad" || obj.category === "cae" || obj.category === "eda" || obj.category === "ia" || obj.category === "custom" ? obj.category : "custom";
    const kind = obj.kind === "custom" ? "custom" : "adapter";
    const mcpServerName = typeof obj.mcpServerName === "string" && obj.mcpServerName.trim() ? obj.mcpServerName.trim() : id;
    const connected = obj.connected === true;
    const state = typeof obj.state === "string" ? obj.state : connected ? "connected" : "configured";
    const toolCount = typeof obj.toolCount === "number" && Number.isFinite(obj.toolCount) ? obj.toolCount : null;
    const keywords = Array.isArray(obj.keywords) ? obj.keywords.filter((k) => typeof k === "string") : [];
    out.push({ id, kind, title, titleZh, category, mcpServerName, connected, state, toolCount, keywords });
  }
  return out;
}
async function fetchSoftwareMentions(fetchImpl, signal, mentionsUrl = CONNECTOR_MENTIONS_URL) {
  if (signal.aborted) return [];
  const cache = getMentionCache(mentionsUrl);
  const now = Date.now();
  if (cache.items !== null && now - cache.fetchedAt < CACHE_TTL_MS) {
    return cache.items;
  }
  if (!cache.inflight) {
    let request = null;
    request = (async () => {
      try {
        const res = await fetchImpl(mentionsUrl, {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store"
        });
        if (!res.ok) return [];
        const data = await res.json();
        const items2 = normalizeMentionItems(data?.items);
        cache.items = items2;
        cache.fetchedAt = Date.now();
        return items2;
      } catch {
        return [];
      } finally {
        if (cache.inflight === request) cache.inflight = null;
      }
    })();
    cache.inflight = request;
  }
  const items = await cache.inflight;
  return signal.aborted ? [] : items;
}
function formatCandidateDescription(item, t) {
  const categoryLabel = item.category === "custom" ? t("mentionCustomMcp") : item.category.toUpperCase();
  const statusLabel = item.connected ? t("mentionConnected") : t("mentionConfigured");
  const parts = [categoryLabel, statusLabel];
  if (item.toolCount !== null && item.toolCount > 0) {
    parts.push(`${item.toolCount}${t("mentionToolsSuffix")}`);
  }
  return parts.join(" \xB7 ");
}
function withOptionalService(ctx, serviceName, callback, label) {
  if (typeof ctx.inject === "function") {
    ctx.effect(() => {
      const fork = ctx.inject([serviceName], callback);
      return () => {
        fork?.dispose?.();
      };
    }, label);
    return;
  }
  if (ctx.get?.(serviceName) !== void 0) {
    callback(ctx);
  }
}
function registerSoftwareMentions(ctx, options) {
  const { localeNamespace, t, openConnector } = options;
  const sourceName = options.sourceName?.trim() || SOFTWARE_MENTION_SOURCE;
  const mentionsUrl = options.mentionsUrl?.trim() || CONNECTOR_MENTIONS_URL;
  const pluginLabel = options.pluginLabel?.trim() || "ui-engiaxis-connector";
  const fetchImpl = options.fetchImpl ?? (typeof fetch === "function" ? fetch.bind(globalThis) : void 0);
  if (typeof ctx.on === "function") {
    ctx.effect(() => ctx.on("connection/reset", () => invalidateSoftwareMentionCache(mentionsUrl)), `${pluginLabel}: mention cache reset`);
  }
  const remote = ctx.get?.("remote");
  if (typeof remote?.$on === "function") {
    ctx.effect(() => remote.$on("plugin-manager/changed", () => invalidateSoftwareMentionCache(mentionsUrl)), `${pluginLabel}: mention cache reload`);
  }
  withOptionalService(ctx, "inputTriggers", (scope) => {
    const inputTriggers = scope.get?.("inputTriggers");
    if (!inputTriggers || typeof inputTriggers.registerSource !== "function") return;
    const source = {
      trigger: "@",
      name: sourceName,
      order: -10,
      showGroupTitle: false,
      async candidates(_session, { query, quoted, signal }) {
        if (quoted === true || !fetchImpl) return [];
        const all = await fetchSoftwareMentions(fetchImpl, signal, mentionsUrl);
        if (signal.aborted || all.length === 0) return [];
        const isZh = t("langCode") === "zh";
        const section = t("mentionSection");
        return rankSoftwareMentions(all, query).map((item) => {
          const displayLabel = isZh ? item.titleZh : item.title;
          return {
            name: item.id,
            label: displayLabel,
            description: formatCandidateDescription(item, t),
            section,
            icon: ConnectorSidebarIcon,
            value: JSON.stringify({
              id: item.id,
              label: displayLabel,
              mcpServerName: item.mcpServerName
            })
          };
        });
      },
      onPick({ candidate }) {
        if (!candidate.value) return void 0;
        let parsed;
        try {
          parsed = JSON.parse(candidate.value);
        } catch {
          return void 0;
        }
        const id = typeof parsed.id === "string" ? parsed.id : candidate.name;
        const label = typeof parsed.label === "string" && parsed.label.trim() ? parsed.label.trim() : candidate.label ?? id;
        const mcpServerName = typeof parsed.mcpServerName === "string" && parsed.mcpServerName.trim() ? parsed.mcpServerName.trim() : id;
        const ref = formatSoftwareMention({ id, label, mcpServerName });
        return {
          insert: {
            source: sourceName,
            ref,
            label,
            clipboardText: `@${label}`
          }
        };
      },
      openReference() {
        openConnector();
        return true;
      },
      codec: {
        clipboardText: (ref) => {
          const parsed = parseSoftwareMention(ref);
          return parsed ? `@${parsed.label}` : ref;
        },
        serialize: (ref) => Promise.resolve(ref)
      }
    };
    scope.effect(() => {
      try {
        return inputTriggers.registerSource(source);
      } catch {
        return () => {
        };
      }
    }, `${pluginLabel}: @ software source`);
  }, `${pluginLabel}: inputTriggers`);
  withOptionalService(ctx, "uiConversation", (scope) => {
    const uiConversation = scope.get?.("uiConversation");
    if (uiConversation?.userText && typeof uiConversation.userText.register === "function") {
      scope.effect(
        () => {
          try {
            return uiConversation.userText.register(softwareMentionRule);
          } catch {
            return () => {
            };
          }
        },
        `${pluginLabel}: user-text software rule`
      );
    }
    scope.effect(
      () => {
        try {
          return scope.slots.inject("conversation.user.text.node", () => scope.slots.register(
            {
              name: "conversation.user.text.node",
              key: SOFTWARE_MENTION_RULE_ID,
              priority: 100,
              locale: localeNamespace,
              inject: () => ({ openConnector })
            },
            SoftwareReferenceChip
          ));
        } catch {
          return () => {
          };
        }
      },
      `${pluginLabel}: user-text software chip`
    );
  }, `${pluginLabel}: uiConversation`);
}

// packages/dsh-client/src/ConnectorPanel.tsx
var import_jsx_runtime2 = require("react/jsx-runtime");
function ConnectorSidebarIcon({ size = 18 }) {
  return /* @__PURE__ */ (0, import_jsx_runtime2.jsxs)(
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
        /* @__PURE__ */ (0, import_jsx_runtime2.jsx)("path", { d: "M12 3 4.5 7.3v9.4L12 21l7.5-4.3V7.3L12 3Z" }),
        /* @__PURE__ */ (0, import_jsx_runtime2.jsx)("path", { d: "M12 12 4.5 7.3M12 12l7.5-4.7M12 12v9" }),
        /* @__PURE__ */ (0, import_jsx_runtime2.jsx)("circle", { cx: "12", cy: "12", r: "1.6", fill: "currentColor", stroke: "none" })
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
function ConnectorPanel({ t, routePrefix = "connector", sendPromptToSession }) {
  const iframeRef = (0, import_react.useRef)(null);
  const lang = t?.("langCode") ?? (typeof document !== "undefined" ? document.documentElement.lang : "zh");
  const title = t?.("title") ?? "EngiAxis Connector";
  const [view, setView] = (0, import_react.useState)("connections");
  const cleanPrefix = routePrefix.replace(/^\/+|\/+$/g, "") || "connector";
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
      if (msg.type === "engiaxis-dsh-connections-changed") {
        invalidateSoftwareMentionCache();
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
  return /* @__PURE__ */ (0, import_jsx_runtime2.jsxs)(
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
      children: [
        /* @__PURE__ */ (0, import_jsx_runtime2.jsxs)("div", { style: { display: "flex", gap: 6, padding: "6px 8px", flex: "0 0 auto" }, children: [
          /* @__PURE__ */ (0, import_jsx_runtime2.jsx)("button", { type: "button", onClick: () => setView("connections"), style: { border: 0, borderRadius: 6, padding: "5px 10px", cursor: "pointer", color: "inherit", background: view === "connections" ? "rgba(59,130,246,.18)" : "transparent" }, children: "\u8F6F\u4EF6\u8FDE\u63A5" }),
          /* @__PURE__ */ (0, import_jsx_runtime2.jsx)("button", { type: "button", onClick: () => setView("viewer"), style: { border: 0, borderRadius: 6, padding: "5px 10px", cursor: "pointer", color: "inherit", background: view === "viewer" ? "rgba(59,130,246,.18)" : "transparent" }, children: "\u5DE5\u7A0B Viewer" })
        ] }),
        /* @__PURE__ */ (0, import_jsx_runtime2.jsx)(
          "iframe",
          {
            ref: iframeRef,
            src: view === "viewer" ? `${cleanPrefix}/viewer` : `${cleanPrefix}/app`,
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
      ]
    }
  );
}

// packages/dsh-client/src/locales.ts
var zh = {
  navLabel: "EngiAxis Suite",
  title: "EngiAxis \u5DE5\u7A0B\u8F6F\u4EF6\u8FDE\u63A5\u5DE5\u4F5C\u533A",
  langCode: "zh",
  mentionSection: "\u5DF2\u8FDE\u63A5\u7684\u5DE5\u7A0B\u8F6F\u4EF6",
  mentionConnected: "\u5DF2\u8FDE\u63A5",
  mentionConfigured: "\u5DF2\u914D\u7F6E",
  mentionCustomMcp: "\u81EA\u5B9A\u4E49 MCP",
  mentionToolsSuffix: " \u5DE5\u5177",
  mentionOpenTitle: "\u70B9\u51FB\u6253\u5F00\u8FDE\u63A5\u5668\u9762\u677F"
};
var en = {
  navLabel: "EngiAxis Suite",
  title: "EngiAxis Engineering Software Connections",
  langCode: "en",
  mentionSection: "Connected software",
  mentionConnected: "Connected",
  mentionConfigured: "Configured",
  mentionCustomMcp: "Custom MCP",
  mentionToolsSuffix: " tools",
  mentionOpenTitle: "Click to open Connector panel"
};
var EDITION_LABELS = {
  suite: {
    navZh: "EngiAxis Suite",
    navEn: "EngiAxis Suite",
    titleZh: zh.title,
    titleEn: en.title
  },
  trio: {
    navZh: "EngiAxis Trio",
    navEn: "EngiAxis Trio",
    titleZh: "EngiAxis \u7814\u53D1\u4E09\u5408\u4E00\u8FDE\u63A5\u5DE5\u4F5C\u533A",
    titleEn: "EngiAxis Trio Software Connections"
  },
  cad: {
    navZh: "EngiAxis CAD",
    navEn: "EngiAxis CAD",
    titleZh: "EngiAxis CAD \u8FDE\u63A5\u5DE5\u4F5C\u533A",
    titleEn: "EngiAxis CAD Connections"
  },
  cae: {
    navZh: "EngiAxis CAE",
    navEn: "EngiAxis CAE",
    titleZh: "EngiAxis CAE \u8FDE\u63A5\u5DE5\u4F5C\u533A",
    titleEn: "EngiAxis CAE Connections"
  },
  eda: {
    navZh: "EngiAxis EDA",
    navEn: "EngiAxis EDA",
    titleZh: "EngiAxis EDA \u8FDE\u63A5\u5DE5\u4F5C\u533A",
    titleEn: "EngiAxis EDA Connections"
  },
  ia: {
    navZh: "EngiAxis IA",
    navEn: "EngiAxis IA",
    titleZh: "EngiAxis \u5DE5\u4E1A\u81EA\u52A8\u5316\u8FDE\u63A5\u5DE5\u4F5C\u533A",
    titleEn: "EngiAxis IA Connections"
  }
};
function localizedDictsForEdition(edition) {
  const labels = EDITION_LABELS[edition] ?? EDITION_LABELS.suite;
  return {
    zh: { ...zh, navLabel: labels.navZh, title: labels.titleZh },
    en: { ...en, navLabel: labels.navEn, title: labels.titleEn }
  };
}

// packages/dsh-client/src/index.ts
var VALID_CLIENT_EDITIONS = /* @__PURE__ */ new Set(["cad", "cae", "eda", "ia", "trio", "suite"]);
var SIDEBAR_ORDER_BY_EDITION = {
  suite: 21,
  trio: 22,
  cad: 23,
  cae: 24,
  eda: 25,
  ia: 26
};
function normalizeClientEdition(raw) {
  const lower = typeof raw === "string" ? raw.trim().toLowerCase() : void 0;
  return lower && VALID_CLIENT_EDITIONS.has(lower) ? lower : "suite";
}
function dshClientMetaForEdition(rawEdition) {
  const edition = normalizeClientEdition(rawEdition);
  const isSuite = edition === "suite";
  const routePrefix = isSuite ? "connector" : `connector-${edition}`;
  return {
    edition,
    pluginName: isSuite ? "ui-engiaxis-connector" : `ui-engiaxis-connector-${edition}`,
    localeNamespace: isSuite ? "engiaxis.connector" : `engiaxis.connector.${edition}`,
    panelId: isSuite ? "engiaxis-connector" : `engiaxis-connector-${edition}`,
    routePrefix,
    mentionsUrl: `${routePrefix}/api/mentions`,
    mentionSource: isSuite ? "engiaxis-software" : `engiaxis-software-${edition}`,
    sidebarOrder: SIDEBAR_ORDER_BY_EDITION[edition]
  };
}
var DEFAULT_CLIENT_META = dshClientMetaForEdition(
  typeof __ENGIAXIS_DSH_EDITION__ === "string" ? __ENGIAXIS_DSH_EDITION__ : "suite"
);
var name = DEFAULT_CLIENT_META.pluginName;
var inject = ["slots", "locale", "layout"];
var CONNECTOR_PANEL_ID = DEFAULT_CLIENT_META.panelId;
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
function apply(ctx, config) {
  const explicitEdition = config && typeof config === "object" && typeof config.edition === "string" ? config.edition : void 0;
  const meta = explicitEdition ? dshClientMetaForEdition(explicitEdition) : DEFAULT_CLIENT_META;
  const dicts = localizedDictsForEdition(meta.edition);
  ctx.effect(() => {
    try {
      return ctx.locale.register(meta.localeNamespace, dicts);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (/already has locale|already registered/i.test(msg)) {
        return () => {
        };
      }
      throw err;
    }
  }, `${meta.pluginName}: dictionaries`);
  const t = ctx.locale.bind(meta.localeNamespace);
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
        key: meta.panelId,
        locale: meta.localeNamespace,
        inject: () => ({ sendPromptToSession, routePrefix: meta.routePrefix })
      },
      ConnectorPanel
    ));
    yield ctx.slots.inject("sidebar.panellist", () => ctx.slots.register(
      {
        name: "sidebar.panellist",
        id: meta.panelId,
        order: meta.sidebarOrder,
        locale: meta.localeNamespace,
        label: () => t("navLabel")
      },
      ConnectorSidebarIcon
    ));
  }, `${meta.pluginName}: panel & sidebar`);
  registerSoftwareMentions(ctx, {
    localeNamespace: meta.localeNamespace,
    t,
    openConnector: () => ctx.layout.selectPanel(meta.panelId),
    sourceName: meta.mentionSource,
    mentionsUrl: meta.mentionsUrl,
    pluginLabel: meta.pluginName
  });
}
return module.exports; } });

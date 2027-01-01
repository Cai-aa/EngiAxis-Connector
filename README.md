# EngiAxis Connector (维界工程软件连接器)

Version: **v1.18.2-beta.1** | Unified 6-Platform Plugin Distribution Repository | 🌐 官方网站：**[https://engiaxis.com/](https://engiaxis.com/)**

将 **CAD / CAE / EDA / 工业自动化（IA）** 工业软件（SolidWorks `v0.7.0`、CATIA V5、UG / Siemens NX `v1.0.0`、Creo Parametric `v1.2.0`（协议 v7 · 227 工具）、AutoCAD `v1.0.0`、EPLAN、Abaqus、Ansys Workbench / Fluent / ICEM CFD / AEDT、COMSOL、CST、ANSA、HyperWorks、Adams、CalculiX、DIgSILENT PowerFactory `v0.2.0`、嘉立创EDA `v1.0.0`、KiCad、Keysight ADS、西门子博途 PLC `v2.3.0` / HMI / 上位机、CAXA 电子图板、汇川离线点表审阅 `v0.1.0`、PCSCHEMATIC 电气自动化 V17 `v0.6.6`、ABB RobotStudio 离线仿真 `v0.3.1` 等 34 款条目）一键接入六大主流 AI 桌面端（ChatGPT / DeepSeek Harness / Antigravity 2.0 / 腾讯 WorkBuddy / 豆包桌面端 / Claude Desktop）与 10+ MCP 客户端，内置可视化**软件连接面板**、**统一离线工程视图器**、**三层技能管理**与**工程案例空间**。

> 🌐 **官方网站**：[https://engiaxis.com/](https://engiaxis.com/)  
> **一个仓库，六端统一分发**：直接粘贴 `https://github.com/Cai-aa/EngiAxis-Connector`（或 `Cai-aa/EngiAxis-Connector`）或下载对应平台离线包（含 Claude Desktop `.mcpb`）即可安装。

---

## ASTER-6X · Creo Parametric

Windows 上启动 Creo，连接并激活 CAD、Trio 或 Suite 后，在「案例空间」搜索 ASTER-6X，点击「一键复现」。可用原生工具时创建工装盘并装配，其他情况下导入随附的完整 STEP。案例为静态装配。

On Windows, start Creo and connect it in an activated CAD, Trio or Suite edition. Search Case Space for ASTER-6X and run the case. It builds a native chuck when available or imports the bundled STEP assembly. This is a static model.

## 1. ChatGPT 桌面端 / Codex

1. 打开 **ChatGPT Desktop** → **自定义 (Customize)** → **插件 (Plugins)** → **添加 (Add)** → **添加插件市场 (Add Plugin Marketplace)**。
2. 输入 **`Cai-aa/EngiAxis-Connector`** 并点击 **添加市场**。
3. 按需选择版本（`engiaxis-connector-suite` / `trio` / `cad` / `cae` / `eda` / `ia`）点击 **+** 安装并固定到左侧栏。

> **添加市场排查提示**：
> - 若报 **`Failed to connect to github.com:443`**（本机 Git 未走代理超时）：直接把「来源」换成国内镜像 `https://gh-proxy.org/https://github.com/Cai-aa/EngiAxis-Connector.git` 或 `https://ghfast.top/https://github.com/Cai-aa/EngiAxis-Connector.git`；或开启代理 TUN 模式 / 配置 `git config --global http.proxy http://127.0.0.1:<端口>`；也可下载 `*-chatgpt-marketplace.zip` 解压后填本地文件夹路径。
> - 若报 **`marketplace 'engiaxis-connector' is already added from a different source`**：先在插件页「管理 ↗」移除旧市场；或完全退出 Codex 后删除 `%USERPROFILE%\.codex\config.toml` 中的 `[marketplaces.engiaxis-connector]` 一整段再重新添加。

## 2. DeepSeek Harness (`dsh`)

> ⚠️ **单版本安装提示**：同一台电脑的 DeepSeek Harness **仅需安装并启用 1 个版本**（例如全能版 `suite` 已包含全部单科功能），切勿同时启用多个 `engiaxis-connector-*` 版本，否则会触发 `locale namespace "engiaxis.connector"` 冲突。
> 💡 **新版 24 小时内立刻安装**：DeepSeek Harness 内置 pnpm 默认开启 24 小时新包冷静期；如需在发版 24 小时内立刻装到最新 `v1.18.2-beta.1`，请在「+ 添加插件」直接输入精确版本号（如 `engiaxis-connector-suite@1.18.2-beta.1`）或下载 Releases 离线包安装。本地目录（`link:`）离线安装不会自动跟随市场升级，升级时请覆盖目录或改用在线包名安装。
> **免费工具套件 + 授权版核心能力**：DSH 版免费内置 **高密度通用 MCP 控制台 + 跨客户端 MCP 一键搬家/反向同步**；四端开放 **双视图（分栏 / Bento 看板）技能管理与 6 套免费工程模板**；激活软件授权后解锁 **运行环境检测与零环境独立运行时引擎（免管理员、免改 PATH 自动部署 Python 3.12 / uv / Node 22）**、**授权专属 Skill** 与 **案例空间一键复现**。

### 方式 A：通过 npm 包名安装（推荐，支持中国大陆镜像源与原生一键在线更新）
1. 打开 **DeepSeek Harness** → 左侧 **插件** → 点击右上角 **+ 添加插件**。
2. 在上方主输入框输入包名即可安装（国内可选「中国大陆镜像源」加速，自动同步 `npmmirror`），后续发新版时插件列表自动提示一键 **更新**：
   - 全能版（Suite，四合一）：`engiaxis-connector-suite`
   - 研发三合一版（Trio，CAD + CAE + EDA）：`engiaxis-connector-trio`
   - CAD 专版：`engiaxis-connector-cad`
   - CAE 专版：`engiaxis-connector-cae`
   - EDA 专版：`engiaxis-connector-eda`
   - 工业自动化专版（IA）：`engiaxis-connector-ia`

### 方式 B：直接粘贴 GitHub 仓库地址 / CLI 安装
```bash
# 桌面版 (Desktop)
dsh plugin --profile desktop add https://github.com/Cai-aa/EngiAxis-Connector

# 网页版 (Web)
dsh plugin --profile web add https://github.com/Cai-aa/EngiAxis-Connector
```

## 3. Antigravity 2.0 (`agy`)

直接把下面这句话发给你的 Antigravity Agent 即可自动完成安装与校验：

> 请帮我安装/更新 EngiAxis Connector（Antigravity 版）：https://github.com/Cai-aa/EngiAxis-Connector 。先阅读 README.md 和 docs/INSTALL_AGENT.md，使用项目提供的统一安装器（install.ps1 / install.sh），优先使用已有 Node.js 或 Antigravity 自带运行环境。保留其他插件、账号设置和聊天记录，不要强制退出当前客户端。安装后核对 .agy-install.json 版本并告诉我结果；需要重启时最后提醒我。

如需单版本或三合一离线包（Trio / CAD / CAE / EDA / IA），请在 [GitHub Releases](https://github.com/Cai-aa/EngiAxis-Connector/releases) 下载对应 `*-antigravity.zip`。

## 4. 腾讯 WorkBuddy 桌面端 / CodeBuddy

在 WorkBuddy / CodeBuddy 中添加插件市场并安装对应版本：

```text
/plugin marketplace add Cai-aa/EngiAxis-Connector
/plugin install engiaxis-connector-suite
```

（其他版本可替换为 `engiaxis-connector-trio` / `cad` / `cae` / `eda` / `ia`，也可从 [GitHub Releases](https://github.com/Cai-aa/EngiAxis-Connector/releases) 下载 `*-workbuddy.zip` 运行 `Install-WorkBuddy.ps1`。首次通过连接器接入新工程软件后，请前往 WorkBuddy **「MCP 服务管理」** 对该服务点击一次蓝色 **「信任」** 按钮即可正式启用。）

## 5. 豆包桌面端 (`Doubao Desktop`)

### 方式 A：`npx` 免下载 1 分钟接入（推荐，无需下载 ZIP，需本机已装 Node.js）
1. 打开 **豆包电脑版（本地电脑模式）** → 对话框下方点 **「连接器 → 添加/管理连接器 → 新建自定义连接器」**。
2. **服务器名称**：`engiaxis-connector-suite`（其他版本对应改为 `-trio` / `-cad` / `-cae` / `-eda` / `-ia`）。
3. **传输类型**：从默认的 `HTTP` 切换为 **`STDIO`**。
4. **命令**：Windows 填 `npx.cmd`（或 `npx`），macOS / Linux 填 `npx`。
5. **参数**：
   - 国际网络：`-y engiaxis-connector-suite`
   - 中国大陆镜像加速（推荐）：`--registry=https://registry.npmmirror.com -y engiaxis-connector-suite`
6. **环境变量**：**全部留空**，点「保存」并在对话输入框的「连接器」菜单中打开开关；对话里说 **「打开 EngiAxis 软件连接面板」** 即可获得本机永久固定链接（`http://127.0.0.1:48766/?token=...`），右键「固定标签页」常驻。

### 方式 B：离线压缩包安装（含原生右侧边栏扩展，离线环境推荐）
- 从 [GitHub Releases](https://github.com/Cai-aa/EngiAxis-Connector/releases) 下载 `engiaxis-connector-suite-v1.18.2-beta.1-doubao.zip`（或仓库目录 `plugins/doubao/engiaxis-connector-suite`），运行 `Install-Doubao.ps1`（macOS/Linux 运行 `bash ./install.sh`）。
- **极简 1 行接入（0 参数、0 环境变量）**：脚本自动生成锁定本机 Node 路径的免参启动器 `engiaxis-doubao.cmd`（macOS/Linux 为 `engiaxis-doubao.sh`）并复制到剪贴板；在豆包电脑版「新建自定义连接器（STDIO）」中名称填 `engiaxis-connector-suite`，命令直接 `Ctrl+V` 粘贴这 1 行路径，**参数和环境变量全部留空**保存即可（后续 34 款软件全部热推送，无需逐个配置或重启豆包）。
- **双形态常驻 UI**：既可点击本机永久固定链接（`http://127.0.0.1:48766/?token=...`）在豆包右键「固定标签页」，也可在 `chrome://extensions`（或 `doubao://extensions`）加载随包附带的 `doubao-extension/` MV3 扩展，实现右上角图标一键滑出原生右侧边栏。

## 6. Claude Desktop / Claude Cowork & Claude Code

### 方式 A：下载 `.mcpb` 离线扩展包一键安装（推荐，免配置 Node）
1. 从 [GitHub Releases](https://github.com/Cai-aa/EngiAxis-Connector/releases) 下载对应版本的 `engiaxis-connector-<edition>-v1.18.2-beta.1-claude-desktop.mcpb`（如 `engiaxis-connector-suite-v1.18.2-beta.1-claude-desktop.mcpb`）。
2. 直接双击 `.mcpb` 文件，或在 **Claude Desktop** 中打开 **Settings → Extensions → Install Extension...** 选择该文件一键安装。
3. 安装后即启用单入口按需 MCP 聚合网关与原生 MCP Apps 内嵌控制面板（同时支持 `http://127.0.0.1:48766/?token=...` 本机固定 Web 面板独立窗口兜底）。

### 方式 B：Claude Cowork / Claude Code 插件市场直装（`.claude-plugin`）
```text
/plugin marketplace add Cai-aa/EngiAxis-Connector
/plugin install engiaxis-connector-suite
```
（其他版本可替换为 `engiaxis-connector-trio` / `cad` / `cae` / `eda` / `ia`。）

### 方式 C：`claude_desktop_config.json` 通过 `npx` 接入
在 `Claude/claude_desktop_config.json` 的 `mcpServers` 中添加：
```json
{
  "mcpServers": {
    "engiaxis-connector-suite": {
      "command": "npx",
      "args": ["-y", "engiaxis-connector-suite", "--primary-host", "claude-desktop"]
    }
  }
}
```

---

## 产品版本与授权说明

| 版本 SKU | 插件标识 | 覆盖软件 |
| :--- | :--- | :--- |
| `EA-CONN-SUITE` | `engiaxis-connector-suite` | 全部 34 款 CAD + CAE + EDA + 工业自动化软件（28 款支持一键接入） |
| `EA-CONN-TRIO` | `engiaxis-connector-trio` | 研发三合一：全部 27 款 CAD + CAE + EDA 软件（21 款支持一键接入） |
| `EA-CONN-CAD` | `engiaxis-connector-cad` | SolidWorks (`v0.7.0`)、CATIA V5、UG / Siemens NX (`v1.0.0`)、Creo Parametric (`v1.2.0`)、AutoCAD (`v1.0.0`)、EPLAN 等 8 款 |
| `EA-CONN-CAE` | `engiaxis-connector-cae` | Abaqus、Ansys (Workbench / Fluent / ICEM CFD / AEDT)、COMSOL、CST、ANSA、HyperWorks、Adams、CalculiX、DIgSILENT PowerFactory (`v0.2.0`) 等 15 款 |
| `EA-CONN-EDA` | `engiaxis-connector-eda` | Keysight ADS、嘉立创EDA (`v1.0.0`)、KiCad、Altium Designer 共 4 款 |
| `EA-CONN-IA` | `engiaxis-connector-ia` | EPLAN 电气设计、西门子博途 PLC (`v2.3.0`)、西门子博途 HMI、上位机（Visual Studio / Modbus TCP）、CAXA 电子图板（2D）、汇川离线点表审阅 (`v0.1.0`)、PCSCHEMATIC 电气自动化 V17 (`v0.6.6`)、ABB RobotStudio 离线仿真 (`v0.3.1`) 共 8 款 |

- 首次安装后在插件面板「授权与设置」输入卡密（`EA-SUITE-XXXX-XXXX-XXXX` 等）或离线证书（`EA1.xxx`）激活，证书持久保存在 `~/.engiaxis-connector/license.key`，**六端共用同一份授权**，重启电脑、断网或开关 WSL 均不会失效。
- 全部 36 个离线安装包（6 版本 × 6 平台，含 30 个 `.zip` 与 6 个 Claude Desktop `.mcpb`）及 `SHA256SUMS.txt` 见 [Releases](https://github.com/Cai-aa/EngiAxis-Connector/releases)。

### 官方网站与激活码获取

- 🌐 **官方网站**：[https://engiaxis.com/](https://engiaxis.com/)
- 🛒 **官方小店直达链接**：[https://b23.tv/NDy3FNX](https://b23.tv/NDy3FNX)（一次买断 · 持续更新 · 六端通用）
- 📱 或使用手机扫描下方二维码查看商品并获取激活码：

<p align="left">
  <a href="https://b23.tv/NDy3FNX" target="_blank" rel="noopener noreferrer">
    <img src="./assets/activation-store.png" alt="EngiAxis Connector 激活码获取" width="260" />
  </a>
</p>

## 免责声明 / Trademark Notice

EngiAxis Connector 为独立第三方集成工具，与上述工程软件厂商无隶属、赞助或官方授权关系；相关软件名称仅用于说明兼容性，其商标归各自权利人所有。

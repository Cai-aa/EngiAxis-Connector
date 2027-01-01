# EngiAxis Connector — All-in-One Suite (CAD + CAE + EDA + IA) — 豆包桌面端版 (Doubao Desktop Plugin)

EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化） · `v1.18.2-beta.1` · SKU `EA-CONN-SUITE`

## 核心特性 / Features

- **`npx` 免下载极速接入（推荐）**：无需下载 ZIP、无需运行安装脚本；在豆包「新建自定义连接器（STDIO）」中直接填命令 `npx`（Windows 也可填 `npx.cmd`）、参数填 `-y engiaxis-connector-suite`（国内加速可加 `--registry=https://registry.npmmirror.com`），环境变量全部留空即可启动。
- **离线包免参启动器（含原生右侧边栏扩展）**：若需完全离线或加载原生右侧边栏扩展，运行一键脚本 `Install-Doubao.ps1` 自动生成免参启动器 `engiaxis-doubao.cmd`（macOS/Linux 为 `engiaxis-doubao.sh`）并复制到剪贴板。
- **单入口 MCP 聚合网关（Single-Entry MCP Hub）**：在豆包中只需添加**一次**本连接器，后续在可视化工作区点击 `+` 启用或关闭全部 34 款 CAD / CAE / EDA / 工业自动化软件时，工具自动聚合并通过 `notifications/tools/list_changed` 热推送到豆包，**无需手动添加多个连接器，无需重启豆包**。
- **永久固定标签页 UI**：本地工作区使用版本专属首选端口 `http://127.0.0.1:48766/?token=...` 与持久化令牌（`~/.engiaxis-connector/doubao-ui-token`），支持多版本共存且重启电脑或重启豆包后直接刷新恢复。
- **可选原生右侧边栏扩展（MV3 `sidePanel`）**：随包附带极轻量 `doubao-extension/` 扩展；在豆包地址栏打开 `chrome://extensions`（或 `doubao://extensions`）开启开发者模式并加载该目录后，点击豆包右上角 **EngiAxis 图标**即可从右侧滑出原生常驻工作区。
- **三层技能管理自动同步**：自动识别豆包活动 Profile 的 `.doubao/agent_mode/workspace/.user_skills` 目录，支持「我的技能 + 免费模板库 + 授权专属 Skill（如 `fluent-aircraft-cfd`）」一键管理。
- **纯 Node 双通道在线自动更新**：在工作区「授权与设置」一键检测并原地升级（GitHub Release ZIP + `npmmirror` 镜像兜底，完整保留软件授权、聚合清单、启动器与固定链接）。

## 快速安装 / Quick Install

> **重要前提（桌面端客户端）**：本机工程软件桥接仅支持 **豆包桌面端客户端（本地电脑模式）**，不支持在浏览器网页版豆包中安装使用。

### 方式 A：`npx` 免下载接入（最简单，无需解压 ZIP，需本机已装 Node.js）

> 请确认处于 **豆包电脑版 · 本地电脑模式**（豆包限制自定义 STDIO 连接器仅在本地电脑生效）。

1. 打开 **豆包桌面端** → 对话框下方点 **「连接器」→「添加/管理连接器」** → **「新建自定义连接器」**。
2. **服务器名称**：填 `engiaxis-connector-suite`。
3. **传输类型**：从默认的 `HTTP` 切换为 **`STDIO`**。
4. **命令**：Windows 填 `npx.cmd`（或 `npx`），macOS / Linux 填 `npx`。
5. **参数**：
   - 正常网络环境：`-y engiaxis-connector-suite`
   - 国内直连镜像加速（推荐）：`--registry=https://registry.npmmirror.com -y engiaxis-connector-suite`
   - 每次自动拉最新版可写为：`engiaxis-connector-suite@latest`
6. **环境变量**：**全部留空**，点 **「保存」** 并在对话框下方的连接器菜单开启开关即可。
7. 在豆包对话里说 **「打开 EngiAxis 软件连接面板」**，点击返回的固定链接（`http://127.0.0.1:48766/?token=...`），右键「固定标签页」常驻。

### 日常使用说明 / Daily Usage（配置一次，长期可用）

- **无需为每个新任务重新连接**：在豆包桌面端配置并启用一次后，连接器即保持可用状态。
- **标准操作流**：先打开电脑上的目标工程软件（如 SolidWorks、Creo、Ansys、KiCad 等），再直接在豆包对话框描述工程需求即可；切换软件或开启新对话无需重新配置连接器。

### 方式 B：离线压缩包一键安装（含原生右侧边栏扩展，离线环境推荐）

#### 第 1 步：运行一键准备脚本

Windows（PowerShell）：
```powershell
.\Install-Doubao.ps1
```

macOS / Linux：
```bash
bash ./install.sh
```

脚本会自动完成 4 件事：
1. 生成免参免环境变量的本机启动器 `engiaxis-doubao.cmd`（macOS/Linux 为 `engiaxis-doubao.sh`，已锁定当前 Node 绝对路径）并自动将这 **1 行路径**复制到剪贴板；
2. 生成参考配置文件 `doubao-mcp-config.json` 与备用入口 `doubao-mcp.mjs`；
3. 生成/复用本机永久固定 UI 链接并写入 `doubao-extension/local-url.json`；
4. 将基础 `SKILL.md` 同步到豆包 `.user_skills` 目录。

### 第 2 步：在豆包中添加唯一连接器（仅需填 2 项，0 参数 0 环境变量）

> 请确认处于 **豆包电脑版 · 本地电脑模式**（豆包限制自定义 STDIO 连接器仅在本地电脑生效）。

1. 打开 **豆包桌面端** → 对话输入框下方点 **「连接器」→「添加连接器 / 管理连接器」**（或左侧 **「技能•连接器」→「管理」→「连接器」**）→ 点击 **「新建自定义连接器」**。
2. **服务器名称**：填 `engiaxis-connector-suite`。
3. **传输类型**：选 **`STDIO`**。
4. **命令**：直接 **`Ctrl+V`** 粘贴脚本复制好的 1 行路径（即本目录下的 `engiaxis-doubao.cmd` / `engiaxis-doubao.sh`）。
5. **参数 / 环境变量**：**全部留空，不用填任何内容！**
6. 点击 **「保存」** 并在对话输入框的「连接器」菜单里打开开关即可。

> **备用填法**（若个别企业安全策略禁止运行 `.cmd`）：命令填 `node`（或本机 `node.exe` 路径），**参数只填 1 行**本目录下的 `doubao-mcp.mjs`，**环境变量依然全部留空**。

### 第 3 步：打开可视化工作区（任选一种）

- **方式 A（零门槛固定标签页）**：在豆包本地任务会话中让 AI 调用 `connector_open_ui`，直接点击返回的固定链接（或粘贴脚本输出的 `Fixed UI URL` 到豆包标签页），右键标签页选择 **「固定标签页」**。
- **方式 B（右上角图标 · 原生右侧边栏）**：在豆包地址栏输入 `chrome://extensions`（或 `doubao://extensions`）→ 打开右上角 **开发者模式** → 点击 **加载已解压的扩展程序** → 选择本目录下的 `doubao-extension` 文件夹 → 点击工具栏 **EngiAxis 图标** 即可从右侧滑出工作区。

## 支持的工程软件 (34)

- **SolidWorks** (SolidWorks) — `solidworks`
- **CATIA V5** (CATIA V5) — `catia`
- **UG / Siemens NX** (UG / Siemens NX) — `nx`
- **Creo Parametric** (Creo Parametric) — `creo`
- **Inventor** (Inventor) — `inventor`
- **AutoCAD** (AutoCAD) — `autocad`
- **Autodesk Fusion** (Autodesk Fusion) — `fusion`
- **EPLAN** (EPLAN) — `eplan`
- **Abaqus** (Abaqus) — `abaqus`
- **Ansys Workbench** (Ansys Workbench) — `ansys-workbench`
- **Ansys Fluent** (Ansys Fluent) — `ansys-fluent`
- **Ansys ICEM CFD** (Ansys ICEM CFD) — `ansys-icem`
- **Ansys Electronics Desktop** (Ansys Electronics Desktop (AEDT)) — `ansys-aedt`
- **COMSOL Multiphysics** (COMSOL Multiphysics) — `comsol`
- **CST Studio Suite** (CST Studio Suite) — `cst`
- **BETA CAE ANSA** (BETA CAE ANSA) — `ansa`
- **HyperWorks** (HyperWorks) — `hyperworks`
- **STAR-CCM+** (STAR-CCM+) — `star-ccm`
- **FloTHERM** (FloTHERM) — `flotherm`
- **Adams** (Adams) — `adams`
- **FLAC3D** (FLAC3D) — `flac3d`
- **CalculiX** (CalculiX (开源有限元)) — `calculix`
- **DIgSILENT PowerFactory** (PowerFactory 电力系统仿真) — `powerfactory`
- **EasyEDA Pro (JLC EDA)** (嘉立创EDA 专业版 (EasyEDA Pro)) — `easyeda-pro`
- **KiCad** (KiCad) — `kicad`
- **Altium Designer** (Altium Designer) — `altium-designer`
- **Keysight ADS** (Keysight ADS (先进设计系统)) — `ads`
- **Siemens TIA PLC** (西门子博途 PLC) — `siemens-tia-plc`
- **Siemens TIA HMI** (西门子博途 HMI) — `siemens-tia-hmi`
- **Upper Computer (Visual Studio)** (上位机（Visual Studio）) — `siemens-upper-computer`
- **CAXA 2D Exchange** (CAXA 电子图板 (2D)) — `caxa-cad-2d`
- **Inovance Offline Review** (汇川离线点表审阅) — `inovance-offline-review`
- **PCSCHEMATIC Automation V17** (PCSCHEMATIC 电气自动化 V17) — `pcschematic-automation`
- **ABB RobotStudio Offline** (ABB RobotStudio 离线仿真) — `robotstudio-offline`

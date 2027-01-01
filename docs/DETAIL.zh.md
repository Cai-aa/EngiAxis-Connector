# EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化）

> 版本 `v1.18.2-beta.1` · SKU `EA-CONN-SUITE` · 包名 `engiaxis-connector-suite`

> ✅ **多版本并存与独立激活**：各 `engiaxis-connector-*` 版本均拥有独立的侧边栏入口、路由与分版本授权存储（`~/.engiaxis-connector/licenses/<edition>.key`），支持在同一 DeepSeek Harness 内同时安装多个版本（如同时装 `cad` + `eda`）并各自独立激活，互不冲突；购买 `suite` / `trio` 高版本时仍可自动覆盖所含单科版本。
> 💡 **新版本 24 小时内立刻安装**：DeepSeek Harness 内置 pnpm 默认有 24 小时新包冷静期，若刚发版时默认装成了上一版，在「+ 添加插件」直接输入精确版本号 `engiaxis-connector-suite@1.18.2-beta.1` 即可立即安装最新版（或使用 Releases 离线包）。

EngiAxis Connector 为 **DeepSeek Harness**（Web / Desktop）提供原生左侧边栏工程连接工作区，一键打通本机 CAD / CAE / EDA 工业软件 MCP 桥接、实时联动 `mcp-manager` 托管集群，并内置可复现的工程案例空间与软件授权管理。

## 核心功能

- **原生侧边栏工作区**：在 DeepSeek Harness 左侧导航栏新增 **EngiAxis 连接器** 入口，完整呈现「软件连接」「案例空间（21 个精选工程案例）」「授权激活与多宿主同步」。
- **实时联动 `mcp-manager`**：一键配置自动隔离创建 Python/Node 运行环境、执行 stdio 工具握手探测，并通过带版本校验的 `mcp-manager` Settings 实时挂载，无需重启即可在对话中调用工程工具。
- **一键发送到当前对话**：在案例空间解锁完整工程提示词后，可一键直发当前 DeepSeek Harness 会话执行并自动切换回对话界面。
- **内置 Agent 工具与工程 Skill**：进程内直接提供 `connector_status`、`connector_setup`、`connector_probe`、`connector_toggle`、`connector_uninstall`、`connector_list_cases`、`connector_get_case_prompt`、`connector_sync_host` 及配套领域规范 Skill。
- **软件授权支持**：支持在线兑换卡密（`EA-...`，激活后自动签发本机永久离线授权）与离线 Ed25519 授权码（`EA1.xxx`）。

## 支持软件清单（已接入 28 款 / 共 34 款）

| 工程软件 | 适配器 ID | 领域 | 状态 | 说明 |
| :--- | :--- | :---: | :---: | :--- |
| **SolidWorks** (SolidWorks) | `solidworks` | CAD | 已接入 | 三维机械与装配设计 |
| **CATIA V5** (CATIA V5) | `catia` | CAD | 已接入 | 高端曲面与整机设计 |
| **UG / Siemens NX** (UG / Siemens NX) | `nx` | CAD | 已接入 | 复杂造型与数控编程 |
| **Creo Parametric** (Creo Parametric) | `creo` | CAD | 已接入 | 参数化实体与机构设计 |
| **Inventor** (Inventor) | `inventor` | CAD | 规划中 | 三维机械与钣金设计 |
| **AutoCAD** (AutoCAD) | `autocad` | CAD | 已接入 | 二维制图、审图算量与出图 |
| **Autodesk Fusion** (Autodesk Fusion) | `fusion` | CAD | 规划中 | 自由造型与制造加工 |
| **EPLAN** (EPLAN) | `eplan` | CAD | 已接入 | 电气原理图与布线设计 |
| **Abaqus** (Abaqus) | `abaqus` | CAE | 已接入 | 非线性结构有限元 |
| **Ansys Workbench** (Ansys Workbench) | `ansys-workbench` | CAE | 已接入 | 结构热力协同仿真 |
| **Ansys Fluent** (Ansys Fluent) | `ansys-fluent` | CAE | 已接入 | 通用计算流体力学 |
| **Ansys ICEM CFD** (Ansys ICEM CFD) | `ansys-icem` | CAE | 已接入 | 六面体与流体网格划分 |
| **Ansys Electronics Desktop (AEDT)** (Ansys Electronics Desktop) | `ansys-aedt` | CAE | 已接入 | 高频电磁与电机仿真 |
| **COMSOL Multiphysics** (COMSOL Multiphysics) | `comsol` | CAE | 已接入 | 多物理场耦合仿真 |
| **CST Studio Suite** (CST Studio Suite) | `cst` | CAE | 已接入 | 全波电磁与天线仿真 |
| **BETA CAE ANSA** (BETA CAE ANSA) | `ansa` | CAE | 已接入 | 几何清理与网格前处理 |
| **HyperWorks** (HyperWorks) | `hyperworks` | CAE | 已接入 | 有限元建模与拓扑优化 |
| **STAR-CCM+** (STAR-CCM+) | `star-ccm` | CAE | 规划中 | 多相流与气动热仿真 |
| **FloTHERM** (FloTHERM) | `flotherm` | CAE | 规划中 | 电子设备与芯片散热 |
| **Adams** (Adams) | `adams` | CAE | 已接入 | 多体机构动力学仿真 |
| **FLAC3D** (FLAC3D) | `flac3d` | CAE | 规划中 | 三维岩土与地下力学 |
| **CalculiX (开源有限元)** (CalculiX) | `calculix` | CAE | 已接入 | 开源结构与热力有限元 |
| **PowerFactory 电力系统仿真** (DIgSILENT PowerFactory) | `powerfactory` | CAE | 已接入 | 电力系统建模与潮流仿真 |
| **嘉立创EDA 专业版 (EasyEDA Pro)** (EasyEDA Pro (JLC EDA)) | `easyeda-pro` | EDA | 已接入 | 原理图与 PCB 设计 |
| **KiCad** (KiCad) | `kicad` | EDA | 已接入 | 开源电路与 PCB 设计 |
| **Altium Designer** (Altium Designer) | `altium-designer` | EDA | 规划中 | 高速多层 PCB 设计 |
| **Keysight ADS (先进设计系统)** (Keysight ADS) | `ads` | EDA | 已接入 | 射频微波与高速电路 |
| **西门子博途 PLC** (Siemens TIA PLC) | `siemens-tia-plc` | IA | 已接入 | 西门子梯形图与逻辑设计 |
| **西门子博途 HMI** (Siemens TIA HMI) | `siemens-tia-hmi` | IA | 已接入 | 经典面板画面与变量检查 |
| **上位机（Visual Studio）** (Upper Computer (Visual Studio)) | `siemens-upper-computer` | IA | 已接入 | 上位机与工业通信开发 |
| **CAXA 电子图板 (2D)** (CAXA 2D Exchange) | `caxa-cad-2d` | IA | 已接入 | 电气与装配二维图交换 |
| **汇川离线点表审阅** (Inovance Offline Review) | `inovance-offline-review` | IA | 已接入 | 汇川点表与绑定审阅 |
| **PCSCHEMATIC 电气自动化 V17** (PCSCHEMATIC Automation V17) | `pcschematic-automation` | IA | 已接入 | 电气原理图、气动与报表 |
| **ABB RobotStudio 离线仿真** (ABB RobotStudio Offline) | `robotstudio-offline` | IA | 已接入 | 工业机器人离线仿真与路径 |

## 快速开始

> **在 DeepSeek Harness 桌面端添加插件**：点击左侧 **「插件」→「添加插件」→ 选择镜像**，输入精确版本包名 `engiaxis-connector-suite` 安装（本机工程软件桥接需在桌面端使用，无法安装在浏览器网页版中）。

1. 点击 DeepSeek Harness 左侧边栏的 **EngiAxis 连接器** 图标打开工作区。
2. 进入 **授权与设置**，粘贴激活兑换码（`EA-...`）或离线授权码（`EA1.xxx`）完成激活。
3. 在 **软件连接** 页面，点击已检测到软件右侧的 **+**（一键配置接入），等待实时挂载完成。
4. 切换到 **案例空间** 浏览工程工作流，点击 **发送到当前对话** 即可开始自动化建模/仿真/PCB 设计。

## 独立第三方免责声明

EngiAxis Connector 为独立第三方连接工具，与上述 CAD、CAE、EDA 工程软件厂商无隶属、赞助或官方授权关系；相关软件名称仅用于说明兼容性，其商标归各自权利人所有。

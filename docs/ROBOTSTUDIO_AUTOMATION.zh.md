# ABB RobotStudio 2025.3 离线插件 0.3.0 接入提案

新增独立 IA 源模块的接入资料与不可变锁。源码已上传到
[AI4 固定提交](https://github.com/S2mon123/AI4-Industrial-Automation/tree/5162af1e1a75f39595ae7c358c9cf3cb6aed4118/MCP/RobotStudio-Offline)，
[源码 PR #8](https://github.com/S2mon123/AI4-Industrial-Automation/pull/8)供评审。
[源码锁](robotstudio-mcp.lock.json)固定真实提交、模块 Git tree、catalog 原始 blob、
工具/依赖/自有原生桥接摘要，不引用浮动 main。

本提案沿用仓库已有独立模块接入提案方式，只增加文档、锁和只读校验脚本，
不修改生成 runtime、已有软件、五端配置、版别、产品许可或市场发布。
**实际 Suite 桌面软件登记为 NOT RUN**。候选目录契约是维护者构建端的映射资料，
不是已被运行时自动发现的注册声明。

## 安装与入口

从锁定 revision 取完整 MCP/RobotStudio-Offline 子目录，使用隔离 Python 3.12，
安装 requirements.txt（运行仅标准库），以 argv 数组替换绝对解释器/模块路径。
独立入口 `python -u <module>/start_mcp.py`，46 个工具；先 initialize、
notifications/initialized、tools/list、rs_environment，再 rs_health 确认 Add-In。
CLI/MCP 共享逻辑，stdout 仅 JSON-RPC。

要求 Windows x64、RobotStudio **2025.3 / 25.3.11371.0 / .NET Framework 4.8**，
原厂安装的匹配 RobotWare 6.16.0025 和模型。通过 ROBOTSTUDIO_ROOT 明确本机安装，
用模块 scripts/install.ps1 安装自己的三个 Addins 文件；需正常目录写权限。
重复安装与卸载保留其他插件和用户工程。配置/IPC 凭据留本地，不进入 Git。

用户必须持有合法有效的 ABB Premium 或 ABB 明确适用于该版本/用途的运行权限。
试用、教育许可须遵守期限、资格和允许用途；商业使用需相应商业授权。
界面状态或 API 有效仅是技术观测，不证明授权来源、商业权利或再分发许可。
插件不安装/生成许可证，不绕过授权，也不测试未经授权环境。

本机 RW6 拒绝中文控制器系统路径；源码、工作站、CLI 可用中文目录，运行资源
固定在单独 ASCII 本地工作区。路径穿越/reparse point、未知系统与实体控制器均拒绝，
连接前验证专用本机系统身份、127.0.0.1 与 IsVirtual，不扫描现场网络。

## 原厂与工程验证

通过公开 CLI 在空白 Station 中导入 IRB6700-235/2.65，创建独立 RW6 虚拟系统、
实体、笔具/TCP/载荷/工件、原生目标和 MoveJ/MoveL 路径。采样验证关节和显式环境，
RAPID 原厂编译零错误并从控制器实际导出。保存关闭重开后完整书写 EngiAxis。
最终版本原厂记录为 86.52 秒、
3114 个实际 TCP 样本和
713 段采样留痕。TCP Trace 和额外笔迹分开。

普通变更配额在运行中耗尽后仍可停止和查询；RAPID 停止得到独立读回。
工作站字节匹配证明、载入前拒绝篡改、载荷变化使旧验证失效、运行中改场景拒绝、
请求去重/冲突、暂停恢复、错误坐标/载荷及安装所有权边界均有相应测试。
13 项 Python 回归、Ruff/类型检查、官方 MCP 客户端和实际 C# 核心测试通过。
中文路径“清洁安装”仅指临时描述文件/版本元数据夹具，不代表新电脑原厂加载。
源码/Codex 包与真实 Suite 1.18.0 发布清单校验函数通过；新 checkout 重建 DLL 字节一致。

源码包只含自有源码/二进制、MIT/NOTICE 与脱敏摘要。ABB 软件、模型、工程、
Pack & Go、备份、许可证/密钥、凭据、PDB 和原始机器日志均不分发。
本地原厂 Pack & Go 可能含原厂材料，不以“可导出”推导“可公开再分发”。

## 维护者复核

运行 `python scripts/check_robotstudio_proposal.py --source-root <锁定源码checkout>`，
核对实际 commit、tree、catalog 和资产摘要。按源码 README 准备合法授权本机环境，
再独立验证安装/登记、探测、超时/对账、五端工具同步、卸载及权限边界。
详情见[脱敏验收](robotstudio-integration-verification.json)及固定源码 docs/VERIFICATION.md。

通用 API 不代表所有机器人变体/CAD 转换器已实测；速度和 fine 有记录，通用区域
编辑、Smart Components、通用虚拟 I/O、视频录制仍未验收。碰撞仅是离散环境采样，
不作连续/自碰撞认证；实际接触力、油墨、材料去除等工艺物理不属于本案例。
本提案不是已市场发布、原厂背书或实体机器人就绪声明。

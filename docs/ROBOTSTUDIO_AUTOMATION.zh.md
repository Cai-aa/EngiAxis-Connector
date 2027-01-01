# ABB RobotStudio 2025.3 离线插件 0.3.1 接入提案

固定 [AI4 源码提交](https://github.com/S2mon123/AI4-Industrial-Automation/tree/7c4a733dfb57655d6e4c7c919110d0d940bc1292/MCP/RobotStudio-Offline)，
沿用 [源码 PR #8](https://github.com/S2mon123/AI4-Industrial-Automation/pull/8) 与本接入提案。
[源码锁](robotstudio-mcp.lock.json)记录实际 commit、模块 Git tree、catalog 原始 blob 和工具/自有资产摘要。
只更新 RobotStudio 的接入资料；不修改生成 runtime、既有软件、版别/许可、五端配置或市场发布。
实际 Suite 桌面宿主登记为 **NOT RUN**，映射文件是维护者构建资料，不是自动注册声明。

## 安装与本次补丁

完整取锁定 `MCP/RobotStudio-Offline`，Python 3.12，标准库运行，47 个工具。
独立入口 `python -u <模块绝对路径>/start_mcp.py`；先 MCP initialize / initialized / tools/list，
再 `rs_environment` 和 `rs_health`。CLI/MCP 共用服务，协议 stdout 仅 JSON。

可被动探测唯一匹配安装；多安装时用 ROBOTSTUDIO_ROOT 或 -RobotStudioRoot 显式选择。
`scripts/install.ps1` 默认只读、用户目录 ASCII 缓存、自动回环端口和独立 031 安装名。
离线写入显式传 -AllowOfflineWrites，并保存后正常重启专用原厂进程。
外置配置传 -SettingsPath；MCP/CLI 的 ENGIAXIS_RS_SETTINGS 指向同一文件。
UTF-8 配置、中文空格路径、非 E 盘临时元数据安装、重复安装、端口/所有权冲突、失败回滚和卸载已测。
该文件系统夹具没有运行原厂副本，不能代表另一台机器或另一磁盘的真实 ABB 加载验收。
安装仅写自己的三个 Addins 文件，需正常目录写权限；不提权、不改许可、不覆盖旧插件/用户工程。

补丁修复外置配置传递、响应 ID/操作绑定、提交后坏响应误报参数错误及 worker 超时语义；
持久请求回执用于跨客户端重启对账，未知任务不自动重发。默认禁用原厂写入。
断开会先停止本插件拥有的运行并确认，再释放 PC SDK 客户端；不请求关闭 VC。
重连不自动恢复，旧验证失效；未确认停止阻断新运动/场景修改。
路径更新真正改变 MoveJ/MoveL 并原生回读；指令/使能参数、机器人/场景/工具/工件/载荷均绑定验证。
通用轨迹默认不绘墨；pen_down 仅规划标注，书写案例显式使用实际 TCP 高度窗附加几何。

## 原厂与工程证据

本机仅实测 **2025.3 / 25.3.11371.0 / net48 x64 / RW6.16.0025 / IRB6700-235/2.65**。
公开 CLI 完成新虚拟工作站、工具/载荷/工件、原生路径、离散障碍物检查、RAPID 编译/回读、
几何/载荷改动失效、保存关闭重开、断开停止/重连再验证及暂停恢复。
最终书写 85.8 仿真秒，
3746 个实际 TCP 样本，
839 段采样留痕，RAPID 已停止。
运行中耗尽普通变更配额后，停止/状态仍可用。Pack & Go 和站点保存在私有工作区，不上传。
41 项工具原厂 PASS，4 项离线 PASS；CAD 导入和计划导出本轮 NOT RUN，不推导为全部工具通过。
38 项 Python 测试、Ruff/类型检查、官方 MCP 客户端、C# 核心回归通过。
隔离源码重建四个自有资产逐字节一致；源码 ZIP 确定性与嵌套内容排除审计通过。
实际 Suite 1.18.0 清单函数在隔离 harness 通过，不代表真实宿主登记通过。

## 兼容与合法许可

其他 2025 Build、RobotWare、机器人/CAD 转换器与第二台机器均 NOT RUN，不能由更低版本通过推定。
2026/.NET 10 明确不支持本 net48 包，须单独移植。详细矩阵、安装例子和恢复步骤在锁定源码 docs 中。
仅允许专用本机、固定身份、原厂 IsVirtual 且 loopback 的 VC；不扫描网络、不接实体机器人。
当前采样链路限制六轴固定基座、单工具/工件和静态工件。碰撞仅离散显式环境采样，
不作连续/自碰撞认证、力控或接触/材料物理仿真；通用 I/O、Smart Components、视频等高级功能未验收。

离线点列/配置探测不使用 ABB 运行时；引用 ABB.Robotics.RobotStudio.dll 的原厂 Station
Add-In 运行需要适用 Premium 权限。VC 创建另需合法匹配 RobotWare/原厂介质及其选项许可。
合法试用/教育许可须由 ABB 明确允许相应用途、期限和资格；商业使用须有适用商业授权。
界面、API 或日志有效只证明技术状态，不证明授权来源、商业权利或再分发权。
源码/提案不分发 ABB 软件、模型、工程、Pack & Go、备份、许可证/密钥、凭据或原始机器日志。
原厂本地导出不等于许可公开再分发，不生成或绕过授权。

依据：[2025.3 发布说明](https://developercenter.robotstudio.com/api/robotstudio/articles/releases/robotstudio-sdk-2025-3.html)、
[SDK 设计/运行授权](https://developercenter.robotstudio.com/api/robotstudio/articles/Introduction/Installation.html)、
[2026.1 ABI 变更](https://developercenter.robotstudio.com/api/robotstudio/articles/releases/robotstudio-sdk-2026-1.html)。
当前 SDK 安装网页已更新到 2026，不能把新版系统要求误当成 2025 要求。

## 维护者复核

`python scripts/check_robotstudio_proposal.py --source-root <锁定源码checkout>` 校验真实源码锁。
再在合法、匹配原厂环境核对桌面登记、工具同步、清洁安装/卸载、实际权限与超时对账。
本提案未合并、未发布，也不声明原厂背书或实体设备就绪。

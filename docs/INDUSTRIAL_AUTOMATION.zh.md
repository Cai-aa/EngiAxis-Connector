# 工业自动化 · Siemens PLC 2.3.0 / HMI 与上位机 2.2.0 接入说明

三个 MCP 源目录按固定提交由现有 source 适配器拉取；本 PR 同步更新 root runtime、DSH host 及宿主/版本发布镜像中的引用。此文档的锁文件用于核对源码，不是新增的动态注册入口。完整授权宿主安装和市场发布仍需接入方验收。

[版本锁定清单](siemens-mcp.lock.json) 固定源码提交、目录 Git tree 和目录索引 SHA-256。以该提交的 [catalog.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/4075a146aa3af634b479393aa3f6cf31a45a9c96/catalog.json) 获取中英文文案、图标、提示词、启动参数和环境变量；不要引用旧版 plugins/chatgpt 或浮动 main。

| 条目 | 源码子目录 | 入口 | 只读健康检查 | 默认工具数 |
|---|---|---|---|---:|
| Siemens TIA PLC | MCP/Siemens-TIA-PLC | start_mcp.py | plc_bridge_health | 33 |
| Siemens TIA HMI | MCP/Siemens-TIA-HMI | start_mcp.py | hmi_bridge_health | 7 |
| 上位机（Visual Studio） | MCP/Siemens-Upper-Computer | src/server.py | upper_health | 9 |

## 发布端接入

1. 在 Windows x64 按 revision 取完整子目录。对 Git 原始 blob 校验 catalogSha256，按模块核对 pyproject.toml 版本。保留 SKILL.md 和引用资料；保留 prebuilt 文件原始字节，按 bridge.json 核对 SHA-256。无需打包 Siemens 官方 DLL。
2. 为每个模块准备隔离 Python 3.12，安装该目录 requirements.txt。使用 catalog.json 的 argv 数组，将 {python}、{module} 替换为绝对路径。每项只启动一个 STDIO 服务。默认不授予工程写权限，不设置现场端点。
3. 依次执行 initialize、notifications/initialized、tools/list，再调用对应健康工具。仅协议就绪并不代表工程已连接。缺少 TIA 或原生桥接时仍应能列工具；关闭 stdin 后应退出。
4. PLC 和经典 WinCC 面板支持 V21；本机 .NET Framework 4.8 运行预编译桥接，SIEMENS_TIA_V21_ROOT 指向 Portal V21 根目录。上位机可用 SIEMENS_UPPER_PROFILE 传入本地配置，Modbus 和模板生成无需 Visual Studio；编译 WinForms 才需要支持 .NET 10 的 SDK。

## 复核

在所选模块根目录，用已安装依赖的解释器执行 `python tests/probe.py`。可用 [完整验收步骤](https://github.com/S2mon123/AI4-Industrial-Automation/blob/4075a146aa3af634b479393aa3f6cf31a45a9c96/VERIFICATION.zh-CN.md) 复核离线 PLC 生成、HMI 副本保护和 Modbus 回环。WinCC Classic 测试工程需已配置启动画面；多面板时采用 Hmi_List 返回的软件名称。现场设备、真实屏幕和五端分发需分别验收。

## PLC 2.3.0 增补

新增 `plc_build_scl_offline`、`plc_export_source_bundle`、`plc_compile_report`；原编译工具遇到真实编译错误会返回失败，并保留诊断正文。SCL新建要求create模式和新的本机绝对目录；既有工程编译仍要求write及精确授权测试AP21。依赖导出只接受SCL、写新目录并核对真实文件，不宣称任意库依赖闭包。

本机Tia V21 2100.0.121.1 / S7-1214C V4.2：包内真实MCP从SCL生成两个FC、软件编译、保存关闭、独立进程重开源正文一致；故意错误返回原厂诊断。原LAD原厂回归软件0错0警告、硬件0错1条保护级别警告。12项输入保护、并发第二MCP拒绝、诊断/依赖导出及三个模块协议/EOF通过。保留过渡候选一次Portal回读异常，独立进程重验通过，底层原厂根因未确认。

[源码中的验证步骤和证据](https://github.com/S2mon123/AI4-Industrial-Automation/blob/4075a146aa3af634b479393aa3f6cf31a45a9c96/MCP/Siemens-TIA-PLC/docs/SCL_DIAGNOSTICS.zh-CN.md) 及 [开源对比/兼容矩阵](https://github.com/S2mon123/AI4-Industrial-Automation/blob/4075a146aa3af634b479393aa3f6cf31a45a9c96/MCP/Siemens-TIA-PLC/docs/OPENSOURCE_REVIEW.zh-CN.md) 说明已测范围。其他CPU/Build、V18/V20/V21.1、FB/DB/UDT全面范围、Unified、实机和第二台无SDK电脑未获本轮支持承诺。HMI与上位机维持2.2.0业务功能；HMI共享入口只同步错误处理代码，未增加原生画面能力。

公开仓库提供已生成的JS发布镜像，缺少原始packages/core构建源；维护者需把本PR清单变化同步到原始构建工程并重新生成。版本号沿用Connector1.10.0，不代替维护者决定下次发行号。许可判断、宿主正式配置和其他适配器不改；没有执行合并或发布。

# 工业自动化 · Siemens MCP 2.2.0 接入说明

本提案提供三个可独立拉取的 MCP 源目录，供 EngiAxis 发布流程接入。当前发行版不会自动读取本提案的清单。Suite 分类、五端同步、授权、@ 呼出和市场条目仍需由连接器构建端生成。

[版本锁定清单](siemens-mcp.lock.json) 固定源码提交、目录 Git tree 和目录索引 SHA-256。以该提交的 [catalog.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/5dbef2e4aa3ddd507f80e33869259e8e73525dbb/catalog.json) 获取中英文文案、图标、提示词、启动参数和环境变量；不要引用旧版 plugins/chatgpt 或浮动 main。

| 条目 | 源码子目录 | 入口 | 只读健康检查 | 默认工具数 |
|---|---|---|---|---:|
| Siemens TIA PLC | MCP/Siemens-TIA-PLC | start_mcp.py | plc_bridge_health | 30 |
| Siemens TIA HMI | MCP/Siemens-TIA-HMI | start_mcp.py | hmi_bridge_health | 7 |
| 上位机（Visual Studio） | MCP/Siemens-Upper-Computer | src/server.py | upper_health | 9 |

## 发布端接入

1. 在 Windows x64 按 revision 取完整子目录。对 Git 原始 blob 校验 catalogSha256，按模块核对 pyproject.toml 版本。保留 SKILL.md 和引用资料；保留 prebuilt 文件原始字节，按 bridge.json 核对 SHA-256。无需打包 Siemens 官方 DLL。
2. 为每个模块准备隔离 Python 3.12，安装该目录 requirements.txt。使用 catalog.json 的 argv 数组，将 {python}、{module} 替换为绝对路径。每项只启动一个 STDIO 服务。默认不授予工程写权限，不设置现场端点。
3. 依次执行 initialize、notifications/initialized、tools/list，再调用对应健康工具。仅协议就绪并不代表工程已连接。缺少 TIA 或原生桥接时仍应能列工具；关闭 stdin 后应退出。
4. PLC 和经典 WinCC 面板支持 V21；本机 .NET Framework 4.8 运行预编译桥接，SIEMENS_TIA_V21_ROOT 指向 Portal V21 根目录。上位机可用 SIEMENS_UPPER_PROFILE 传入本地配置，Modbus 和模板生成无需 Visual Studio；编译 WinForms 才需要支持 .NET 10 的 SDK。

## 复核

在所选模块根目录，用已安装依赖的解释器执行 `python tests/probe.py`。可用 [完整验收步骤](https://github.com/S2mon123/AI4-Industrial-Automation/blob/5dbef2e4aa3ddd507f80e33869259e8e73525dbb/VERIFICATION.zh-CN.md) 复核离线 PLC 生成、HMI 副本保护和 Modbus 回环。WinCC Classic 测试工程需已配置启动画面；多面板时采用 Hmi_List 返回的软件名称。现场设备、真实屏幕和五端分发需分别验收。

## 汇川离线候选

汇川 AutoShop 0.12.0 作为独立条目接入，使用自己的源码锁和受限兼容矩阵；不改变上述西门子版本与范围。见 [接入、实测及发布门槛](INOVANCE_AUTOMATION.zh.md)。

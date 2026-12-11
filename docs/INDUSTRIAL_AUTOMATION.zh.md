# 工业自动化插件

[AI4 Industrial Automation](https://github.com/S2mon123/AI4-Industrial-Automation) 提供三款可独立安装的 Codex 插件。

| 插件 | 功能 | 本机依赖 |
| --- | --- | --- |
| Siemens TIA PLC | 梯形图设计、离线工程编译和 PLC 工程维护 | Windows、TIA Portal V21、STEP 7、Openness、.NET SDK、Python |
| Siemens TIA HMI | 经典 HMI 画面导出、离线编辑、预览及副本编译 | Windows、TIA Portal V21、WinCC Classic、Openness、.NET SDK、Python |
| 上位机（Visual Studio） | Modbus 点表检查、本机回环联调、WinForms 起步模板 | Windows、Python；构建示例需要 .NET 10 SDK |

Codex 市场通过 Git 子目录安装各插件，并锁定到同一个源码提交。请先按该仓库的 [README](https://github.com/S2mon123/AI4-Industrial-Automation#readme) 构建本机运行组件，再从 EngiAxis Connector 的 Codex 市场安装对应插件。Siemens 软件和 SDK 的安装与授权由用户本机管理。

## EngiAxis Connector Suite 面板

目标是在 Suite 的 CAD、CAE、EDA 旁增加“工业自动化”分类，按上表列出三个条目。Suite 面板的分类和连接清单由它的发布运行时生成。市场条目的安装由 Codex 管理。Suite 面板支持需要在上游的目录、适配器状态和 UI 源码中接入这三个条目，经验证后生成并发布新的 Suite 运行时。

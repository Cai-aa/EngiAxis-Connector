# 汇川 AutoShop MCP 0.12.0 接入候选

本次新增 `inovance-autoshop-plc` 工业自动化条目，保留西门子与 CAXA 原有版本锁。源码固定在 [AI4 提交 c34d8969](https://github.com/S2mon123/AI4-Industrial-Automation/tree/c34d8969d8a480746dfb55e8d2dc7824b60750cf/MCP/Inovance-AutoShop-PLC)，[源码锁](inovance-mcp.lock.json) 记录提交、目录 Git tree 与原始 catalog blob SHA-256。不是浮动 main。

## 接入内容

- 单个 Python 3.12 x64 STDIO 入口 `start_mcp.py`、31 工具、健康工具 `autoshop_health`；沿用现有 source / python / launch 清单字段，不增加未经实现的 manifest 字段。
- root runtime、DSH host 及 ChatGPT/WorkBuddy/豆包各版镜像共 20 处同步注册；分类为 IA。既有适配器定义和许可证判断不改。
- `AUTOSHOP_ROOT` 或 `AUTOSHOP_EXE`/已注册安装用于探测；仅判软件存在，支持版本以模块内指纹检查为准。新条目的标准磁盘候选显式返回空数组，避免未知 ID 产生 undefined 路径；不猜版本。
- buildEnv 为新工作区设置 `AUTOSHOP_MCP_WORKSPACE`，传 UTF-8/无缓冲变量。显式 AUTOSHOP_ROOT 优先；没有配置时按已发现 AutoShop.exe 的父目录处理。
- 仅这个模块以 `--require-hashes -r requirements.txt` 安装依赖；原有通用解析会把每行 `--hash` 当成包名 argv，不能用于此模块的完整哈希锁。其他适配器依赖路径不变。Python 上下限均锁 3.12。
- 源目录必须含完整 worker/运行配置/指纹。模块健康检查再次核对 native/worker-lock.json；不使用预期为 Siemens prebuilt 布局的 bridgeManifestFile 字段。无厂商文件分发。

## 实测范围

| 项目 | 结果 |
|---|---|
| 源码包中文/空格位置解包、新虚拟环境哈希安装、实际 MCP 列出31工具 | PASS（本机 Windows） |
| AutoShop 4.12.0.0：H5U/H3U/H3U-XA/H2U-XP/H1U-XP 最小内部 LD，新建、首次整理、两轮干净原厂编译与新进程重开 | PASS，仅 M 内部逻辑 |
| H5U / H3U 自定义双网络（并联/串联/常闭/线圈） | PASS，其他三型号自定义双网络 NOT RUN |
| H5U 新写 ST+MAIN CALL、缺符号真诊断、恢复；CLI 正例0/负例1 | PASS |
| 52 项离线测试、31工具协议/EOF、原有三个西门子模块探活 | PASS；上位机在测试环境补装声明的 pymodbus 后通过 |
| `node scripts/check-autoshop-integration.mjs` | 检查20镜像语法、版本、探测映射、入口、环境及依赖 argv；见结果记录 |
| `node runtime/connector.mjs status --edition ia --home <隔离目录>` | 本机 PASS，列出6个 IA 条目（含 EPLAN 的跨分类项），识别 AutoShop；未写正式宿主配置 |
| Connector setup、自动网络下载依赖、许可证后的实际五端安装与 GUI 展示 | NOT RUN，没有把 status 当安装通过 |
| 第二台机器、其他 AutoShop Build、A8、物理 PLC、下载 | NOT RUN / 不提供 |

源码内 [验证步骤与脱敏证据](https://github.com/S2mon123/AI4-Industrial-Automation/blob/c34d8969d8a480746dfb55e8d2dc7824b60750cf/MCP/Inovance-AutoShop-PLC/docs/VERIFICATION.zh-CN.md) 可复核所有原生结果。源码 ZIP 和本机完整原生步骤记录由开发交付保留，客户工程不上传。

## 边界和发布门槛

这是受限离线试用候选，原厂软件需合法安装，并有 .NET 8 **x86** 运行时。社区 MIT worker 使用未公开的本地厂商接口，不是官方 SDK；更新 Build 后一律重新核对并验证，不因目录识别53个名称就宣称支持53款 CPU。H123U ST、运动/通讯/定时计数器全库、任意已有工程增量编辑或迁移没有此轮证据。InoTouchPad 工具只涉及 CSV/静态辅助，不作为原生自动绘图上架。

当前公开仓库提供的是已构建 JS 发布镜像，没有 packages/core 的原始 TypeScript 与构建工程；本 PR 对20处发布镜像做同内容的局部同步，并添加独立回归脚本。维护者合并前需将条目及依赖参数修正回写原始构建源，重新生成镜像，并在有有效授权的隔离宿主完成 setup、探活、卸载/回滚及目标市场验收。许可证校验、UAC、安全边界未更改，未借测试绕过授权。

没有合并、发布或覆盖现有版本。上架前还需独立确认厂商软件条款、社区接口的可分发边界及目标宿主安装行为。MIT 许可已保留源代码和通知，不能替代厂商软件授权。

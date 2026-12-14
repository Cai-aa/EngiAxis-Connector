# CAXA 2D MCP 0.5.1 接入提案

建议作为工业自动化类别中的电气及装配图辅助模块接入。维护者可使用 [caxa-mcp.lock.json](caxa-mcp.lock.json) 锁定源码提交与目录。源码提交 [dde628ad012629d5208f19085a6a4e1c59fd5093](https://github.com/S2mon123/AI4-Industrial-Automation/tree/dde628ad012629d5208f19085a6a4e1c59fd5093/MCP/CAXA-CAD-2D) 已上传至源仓分支，源仓合入提案见 [PR #3](https://github.com/S2mon123/AI4-Industrial-Automation/pull/3)。当前仅建议试用，不宣称所有版本或五端验收通过。

模块位于 MCP/CAXA-CAD-2D，单目录可运行。使用隔离 Python 3.12 安装 requirements.txt，以 catalog.json 的 argv 替换解释器与模块绝对路径，运行 server.py。工具数为 29。健康工具 caxa_health。不设置 CAXA_MCP_MODE 默认为只读。CAXA_MCP_WORKSPACE 必须是已存在的本地专用目录。多版本安装可用 CAXA_INSTALL_ROOT 指定含 Bin64 的目录。

initialize、notifications/initialized、tools/list、caxa_health 完成后，核对实际版本与能力。DETECTED 仅表示找到受支持 Build。执行需要本机中文 CAXA 2024 24.0.0.17670 和交互桌面，写入经本机确认。程序启动独立进程对副本操作，经 DXF 交换保存 EXB 并回读，不能接管用户活动窗口。无 CAD 可用离线制图、DXF/PDF 和校验功能。免安装包不依赖用户预装 Python，正式连接器可复用自己的隔离运行时。

支持图层与文字属性、图块插入及属性修改、基础图元修改、接线检查，以及矢量装配图 PDF 重建。重建不能恢复原 CAD 的参数化装配、关联尺寸和原始层名。人工文字区域数据为用户提供的可选 sidecar，不属于通用 OCR。

离线验收命令为 python tests/check.py、python tests/extra.py、python tests/release.py、python tests/assembly_test.py。实机测试可选择 python tests/host_trial.py --run-local-caxa 和 python tests/panel_trial.py --run-local-caxa。前者涵盖新建、半径修改、另存重开与源文件摘要，后者涵盖块插入和 K1 改 K11 回读。两个实机脚本直接验证执行核心，没有自动点击用户许可弹窗。

正式宿主的面板条目、分发、权限、超时及生命周期由发布端接入。MCP 操作超时建议至少 300 秒。写任务 RESULT_UNKNOWN 时保留作业与进程证据，先对账再重试。未验证跨机器、多 Build、活动文档控制及 CRX 编译。此文档和版本锁只描述候选源码，未改动 EngiAxis 生成发行产物。

本提案仅增加可复核的接入文档与不可变源码锁。面板条目、构建端模块清单、运行时打包及客户端发布尚待 EngiAxis 维护者评审集成。

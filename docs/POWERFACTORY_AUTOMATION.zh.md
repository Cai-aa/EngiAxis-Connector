# PowerFactory 原厂接口 MCP 0.2.0 接入提案

建议作为 CAE 类别中的电力系统仿真模块接入。独立源模块已经上传到 [S2mon123/AI4-Industrial-Automation 的固定提交](https://github.com/S2mon123/AI4-Industrial-Automation/tree/fed30e02ca29662baa497c0f6f96407c5a654e57/MCP/PowerFactory)，来源和验证范围可独立复核。[源码锁](powerfactory-mcp.lock.json) 固定提交、目录 Git tree、catalog 原始 SHA-256 和实际工具契约摘要。

## 发布端接入

1. 按锁定提交取完整 `MCP/PowerFactory` 子目录，保留 Python 包、根 SKILL、引用知识库、配置示例、工具契约、测试和许可声明。该模块原创代码遵循源仓 MIT，不包含原厂二进制、pyd、DLL、数据库、示例 PFD、许可凭证或文档全文。
2. 在 Windows x64 配置隔离 CPython 3.12，安装 `requirements.txt`。其简单行固定了全部运行依赖版本，适配现有 requirements 解析。严格哈希安装使用 `runtime-requirements-lock.txt`。原厂 PowerFactory 需要由用户合法安装并具备相应许可，不通过 PyPI 下载替代原厂 powerfactory 模块。
3. 用绝对路径替换 catalog 的 `{python}`、`{module}`，运行 `python -u <module>/start_mcp.py`，每项一个 stdio 服务。使用 [候选目录项](powerfactory-catalog-entry.mjs) 映射现有 source/launch/buildEnv 字段，发布端仍需评审加入其构建源。
4. 依次 initialize、notifications/initialized、tools/list、pf_health。`pf_health` 检查环境，不消费许可，不表示已连接。再调用 pf_connect 和 pf_context 检查实际原厂模块、解释器位数、版本、工作区及当前许可模块。

## 运行与授权边界

默认启动原厂 `/readonlymode`，数据库限定本地 SQLite。外部 `GetApplicationExt` 创建自有 Engine worker，不附着用户已打开的 GUI。显式 `PF_INSTALL_DIR` 可选择安装，`PF_PYTHON_EXECUTABLE` 可选择匹配解释器，`PFBRIDGE_CONFIG` 指向配置 JSON。

写入需要用户明确授权、初始化的新本地工作区、`allow_write=true`、被标记的离线工程及逐次 `confirm=true`。原 PFD 先复制、摘要校验再导入新文件夹。复杂操作不自动重试，超时或 worker 退出返回结果不确定，先重新连接和回读再判断。

工具覆盖工程/案例、对象/类型/单位/引用、拓扑、离线建模与复制、平衡交流潮流、结果与原厂 CSV 核对、原厂单线图 SVG、保存重开和静态储能注入。当前为 28 个工具，实际能力以 [39 项矩阵](https://github.com/S2mon123/AI4-Industrial-Automation/tree/fed30e02ca29662baa497c0f6f96407c5a654e57/MCP/PowerFactory/docs/CAPABILITY_MATRIX.md) 为准。

## 原厂验收与复现

本机实测 PowerFactory 模块 `24.0.2`、文件版本 `24.0.2.0`、CPython 3.12.7 x64。独立 SP 标签未确认。47 项自动化测试、源码及 Codex 兼容包生成通过。安装后的实际 CLI 完成 45 阶段，实际 MCP 完成 47 阶段，包含隔离副本、原厂求解、保存关闭重开、源输入保护及卸载保留检查。

原厂教程副本包含 8 母线、10 线路、2 台两绕组变压器、3 台同步机和 7 个负荷。66 个教程量和 9 个合成量通过原厂 ElmRes/ComRes CSV 与直接属性核对，绝对容差 1e-6。两条路径来自同一次原厂求解，不等价于独立求解器验证。单线图使用 IntGrfnet.Show 和 ComWr.ExportGraphicTab 原厂导出，SVG 含 400 个图形元素，未使用 Computer Use、鼠标键盘、屏幕截图或 Application.Show。

```powershell
python -m pip install -r requirements.txt
python -m pip install -e '.[mcp,dev]'
python -m pytest -q
python scripts/acceptance_entrypoints.py --output runs/public-review
```

公开入口脚本只经子进程通信，不直接导入 Controller、NativeSession 或原厂模块。示例与合法许可缺失时保留 BLOCKED。公共证据清理了本机路径，保留数值、原厂返回码、SDK 摘要和验证范围，原始工程与完整日志仅在贡献者本机保留。[验收摘要](https://github.com/S2mon123/AI4-Industrial-Automation/tree/fed30e02ca29662baa497c0f6f96407c5a654e57/MCP/PowerFactory/docs/ACCEPTANCE.md) 包含清理后的记录。

## 未验证范围

储能目前只验证 ElmGenstat 的稳态正负注入，SOC/RMS/EMT、专用 DC Battery、PV 独立建模、三绕组、标准 PDF 模板、PFD 导出及 2025/2026 均未完成验收。嵌套 ComPython 受原厂限制，已有 GUI 会话绑定未验证。

本 PR 按现有 Siemens/CAXA 源码接入提案方式增加说明、不可变锁和候选目录项。正式面板、分类授权、构建生成、运行时安装、签名和多端分发需由维护者评审及分别验收，当前仍为 NOT RUN。

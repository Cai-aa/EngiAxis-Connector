# 汇川离线点表审阅 0.1.0 独立接入候选

遵循[维护者关于纯离线版本的建议](https://github.com/Cai-aa/EngiAxis-Connector/pull/4#issuecomment-8082164329)。原PR#4已归档合入审阅文档，本提案使用新ID，不重开该PR，不更改归档研究模块的准入状态。本PR只增加docs说明和锁定资料，基于Connector1.11.4（43f077394dcbe6a070170b01f2937f6884885716），不手改生成的runtime/host/plugins/清单或技能。

## 必须选择干净的分发提交

运行态来源为仓库[S2mon123/AI4-Industrial-Automation](https://github.com/S2mon123/AI4-Industrial-Automation/tree/f1c90e083280a0db88d8ff063e2dbcde610826c3)的独立分发分支distribution/inovance-offline-review-0.1.0，固定SHA **f1c90e083280a0db88d8ff063e2dbcde610826c3**；[源码锁](inovance-offline.lock.json)记录模块tree、原始catalog和实际codeload tarball SHA。

**不得把main或开发分支的完整归档替换为运行态来源。** 开发提交[ a815b973 ](https://github.com/S2mon123/AI4-Industrial-Automation/commit/a815b973bb2537242b9da96cfa3db81b752d9a96)是在主仓增加独立子模块，保留其他工程产品的预编译桥接；它只用于代码合入审阅。分发分支从独立根快照构建，整个GitHub tarball仅32个Python/JSON/Markdown/文本/SVG文件，连临时下载阶段都不包含其他模块或研究资产。该分发分支不作为删除主仓其他模块的PR。PROVENANCE.json记录开发来源，模块tree与开发子目录一致。

完整分发树无研究EXE/DLL、NativeInterop.cs或其他C#实现、IAT/固定偏移、工程后台、被禁用的原生工具、wheel或解释器。原来的0.12.x研究源码和未签名worker在原分支保留且准入继续BLOCKED，本模块不启用它们。标准MCP依赖wheel可含平台扩展；“分发源码无二进制”不冒充整个Python环境无平台库或已获企业终端认证。

## 入口和可用功能

ID inovance-offline-review；子目录MCP/Inovance-Offline-Review；版本0.1.0；入口start_mcp.py；STDIO；健康工具inovance_offline_health；共7工具：归一化导出、快照对比、绑定审阅、批量审阅、合同检查和新报告生成。无需安装AutoShop或InoTouchPad，也不连接设备。仅报告工具在工作区reports的新目录写JSON/Markdown，所有输入摘要保持不变。

环境变量INOVANCE_OFFLINE_WORKSPACE优先，兼容AUTOSHOP_MCP_WORKSPACE；专用目录由宿主初始化。Windows CPython3.12 x64隔离环境按argv形式`--require-hashes -r requirements.txt`安装30个固定包；无Pillow、图像预览或工程运行库。完整字段沿用catalog现有结构，没有臆造可自动激活的manifest字段。

建议中文副标题 **汇川点表与绑定审阅**（9字，7<=length<=12）。原创文本SVG icon.svg可供构建侧规范审阅；长度检查不等于维护者全套目录单测。两条catalog提示词只使用实际公开工具，机器步骤见examples/workflows.json，并已经真实MCP执行：

1. normalize base.csv后按hmi.json审阅绑定，PASS。
2. compare base.csv/next.csv后生成报告，正确发现INT/BOOL类型不匹配并保存FAIL审阅报告；这是期望发现的问题，不是服务或程序编译成功。

输入仅是用户导出的H5uTcpMonitor GB2312逗号表/UTF16 BOM同批双表或明确映射的CSV/TSV和声明JSON。缺方向/地址/比例等信息保留UNKNOWN；UB地址不推断为Modbus。点表差异不是程序等价/迁移证明，InoTouchPad绑定审阅不是原生画面、控件编辑或实屏运行验收。

## 真实远端验收

[验证汇总](inovance-offline-verification.json)记录实际拉取的新分发SHA。整个codeload归档盘点32文件、0研究/编译资产；raw的catalog、files.lock及PROVENANCE与归档一致。逐文件SHA校验通过；全新Windows CPython3.12环境以已验证清华wheel原锁哈希作无网络安装、pip check通过；从下载源码的真实STDIO入口跑7工具、两提示词、坏参数/缺软件/旧原生工具拒绝、UNKNOWN、报告字节/输入不变及EOF均PASS。

12个本地和新安装环境测试通过，包含GB2312/UTF16同批双表、绑定缺失/冲突/类型/范围、路径/公式拒绝、分发白名单和额外缓存/二进制拒绝、意外运行时导入拒绝、Git core.autocrlf=true真实归档的全锁字节检查。归档文件改字节后的校验也拒绝。

首个纯文本分发提交9778a11含额外来源JSON的CRLF/Git-LF锁不一致，被远端验收拒绝并保留记录。已将来源JSON纳入统一LF构建与锁，并增加真实Git归档回归；这里只锁定重新通过的f1c90e08，未放宽hash。Python HTTPS曾遇TLS EOF，保留记录；curl正常证书验证取得归档/raw后完成复验，未关闭TLS校验。

## 留给构建侧和未测项

维护者可据此安排纯离线候选集成：在原始构建工程统一处理固定SHA/子目录下载、argv哈希安装、独立工作区创建、IA面板/技能/模板、图标规范与全套测试。完整授权宿主安装/卸载/回滚、第二台和其他平台、安全产品认证、市场发布NOT RUN；本PR不宣称已上架。研究接口安全与厂商评估仍独立BLOCKED，不因新模块可运行而放宽。

不合并PR、不发布市场、不提权、不改系统防护/正式配置，不用Computer Use，不进行设备连接/扫描/下装。西门子与其他模块未改写。


## 完整插件源码文件索引

已通过GitHub API按不可变分发SHA再次核对32个文件，均为普通文本文件；以下是完整模块的组成，不是只有文档的占位工程。完整源码保存在AI4，EngiAxis按维护者要求保留docs-only接入方式，避免复制或手改五端构建产物。

| 类别 | 已上传文件 |
|---|---|
| MCP统一入口和7工具服务 | [start_mcp.py](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/start_mcp.py)、[src/service.py](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/src/service.py) |
| CSV解析、路径保护、差异和绑定核心 | [src/core.py](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/src/core.py) |
| Skill工作流和边界 | [SKILL.md](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/SKILL.md) |
| 工具JSON契约及目录元数据 | [tools.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/tools.json)、[catalog-entry.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/catalog-entry.json) |
| 独立环境版本/依赖哈希锁 | [pyproject.toml](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/pyproject.toml)、[requirements.txt](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/requirements.txt) |
| 依赖许可与模块版权 | [dependency-notices.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/dependency-notices.json)、[THIRD_PARTY_NOTICES.md](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/THIRD_PARTY_NOTICES.md) |
| 合成示例和提示词可执行步骤 | [examples/workflows.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/examples/workflows.json)、[examples/hmi.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/examples/hmi.json) |
| 可复现白名单打包 | [tools/package.py](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/tools/package.py) |
| 真实MCP/解析/分发回归 | [tests/probe.py](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/tests/probe.py)、[tests/test_distribution.py](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/tests/test_distribution.py) |
| 中英文安装使用和原创图标 | [README.zh-CN.md](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/README.zh-CN.md)、[icon.svg](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/icon.svg) |
| 逐项验证与源码内证据 | [docs/VERIFICATION.md](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/docs/VERIFICATION.md)、[docs/evidence/offline-review.json](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/MCP/Inovance-Offline-Review/docs/evidence/offline-review.json) |

顶层[完整文件哈希清单](https://github.com/S2mon123/AI4-Industrial-Automation/blob/f1c90e083280a0db88d8ff063e2dbcde610826c3/files.lock.json)及PROVENANCE同时在纯离线分发树中。测试脚本、CSV样本、README.md及LICENSE等其余文件也由该清单覆盖。源码审阅PR：[AI4 #6](https://github.com/S2mon123/AI4-Industrial-Automation/pull/6)；运行态拉取仍使用本锁的纯离线分发SHA，不替换为主仓/开发PR整档。

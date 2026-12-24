# 汇川 AutoShop 0.12.1 修复候选（仍阻塞正式准入）

按[维护者反馈](https://github.com/Cai-aa/EngiAxis-Connector/pull/4#issuecomment-8028687194)更新现有PR#4，保留历史、正常追加提交，不强推。当前基线v1.11.3（18809c4a42616d8301cb733ad7b1f4f855ed051d）；最终相对该基线只增3个docs文件。此前v1.9.5上的20份生成产物手改已从本提案差异中移除，使用维护者当前版本原始字节；原始构建侧接入留待维护者决定。

## 不可变源码与实际远端复验

源码仓[S2mon123/AI4-Industrial-Automation PR#4](https://github.com/S2mon123/AI4-Industrial-Automation/pull/4)已正常快进至[修复提交9a5a7332](https://github.com/S2mon123/AI4-Industrial-Automation/commit/9a5a7332fc51e79300c2c98cb9f259026a31d876)；另保留独立fix/inovance-distribution-integrity修复分支。模块ID inovance-autoshop-plc，版本0.12.1，目录MCP/Inovance-AutoShop-PLC，入口start_mcp.py，STDIO，健康工具autoshop_health，库存31工具。[锁清单](inovance-mcp.lock.json)记录该SHA、目录tree、原始catalog blob和GitHub tarball SHA-256。

验证使用实际GitHub raw和[codeload tarball](https://codeload.github.com/S2mon123/AI4-Industrial-Automation/tar.gz/9a5a7332fc51e79300c2c98cb9f259026a31d876)，不是本地文件或旧归档加补丁；实际GitHub干净克隆额外设置core.autocrlf=true。归档中4个worker资产逐字节核对原始锁；新建Windows CPython3.12 x64虚拟环境，使用先前已验证的清华mirror wheel及原requirements哈希作无网络安装、pip check，再从新归档的start_mcp.py走initialize/tools/list/tools/call/EOF。

## 本轮状态

| 项目 | 结果 |
|---|---|
| 原0.12.0两个JSON锁CRLF/LF失配 | 旧GitHub归档已复现FAIL；问题确认，未掩盖 |
| 0.12.1发布字节与锁 | PASS：deps.json LF 06ab5935…、runtimeconfig.json LF ca866623…；EXE/DLL字节不变 |
| 新提交GitHub raw / tarball四资产 | PASS，完整SHA相同，不在运行时归一化或允许两组hash |
| 新归档干净安装 / pip check / 实际STDIO / CSV | PASS，原生执行明确拒绝，工作区不变 |
| 实际GitHub core.autocrlf=true克隆 | PASS，四资产和实际MCP入口通过 |
| 四资产逐一篡改、JSON LF改CRLF | PASS，均被实际MCP健康/入口拒绝，工作区不变 |
| 本地Git blob/归档、打包正例和篡改负例 | PASS；负例退出1、不生成ZIP |
| 清华/阿里镜像 | 各31个wheel原哈希下载、新环境无网络哈希安装/pip check/MCP通过；两源字节一致 |
| PyPI主站 | 本地阶段100秒超时，BLOCKED_TIMEOUT，未关闭TLS或更换锁来凑通过 |
| 离线单元测试 | 58项PASS；模拟子进程测试不作为原生功能证据 |
| 原生worker、厂商编程/编译执行 | BLOCKED，本轮没有执行；历史0.12.0证据不能当本版本可用支持 |
| 独立安全评估、厂商许可/受支持替代API | BLOCKED，开发方静态复核不能代签准入 |
| Defender/SAC/企业终端认证、其他平台/第二台、五端安装发布 | NOT RUN |

机器可核对的[远端状态与检查记录](inovance-review-status.json)包含raw四资产SHA、tarball SHA及各次MCP结果；源码内[本地阶段证据和安全评估](https://github.com/S2mon123/AI4-Industrial-Automation/blob/9a5a7332fc51e79300c2c98cb9f259026a31d876/MCP/Inovance-AutoShop-PLC/docs/MAINTAINER_REVIEW_0.12.1.zh-CN.md)标明当时尚未推送的阶段，该历史NOT RUN不冒充本轮远端验收。

## 执行门禁与正式准入

新候选保留CSV/绑定等离线审阅。七个依赖社区worker的入口在验证资产后返回NATIVE_BACKEND_SECURITY_REVIEW_REQUIRED，底层worker_call也拒绝，没有环境变量开关绕过独立评估。worker_asset_integrity=VERIFIED与native_compile=false同时成立是预期状态。

IAT Hook/固定MFC/VC偏移实现未被改写或执行；worker仍NotSigned。完整源码仍含研究二进制，即使执行门禁生效也不称企业安全可分发安装包。未改Defender/SAC/UAC、签名、许可、进程保护，不以GUI、预览、复制或私有函数调用代替原生支持证据。没有厂商支持的后台接口或独立准入前继续阻塞。

本文件与锁只是审阅提案，不是宿主manifest的新字段或动态注册入口。维护者同意准入后，再由原始构建工程统一处理`--require-hashes -r requirements.txt`的argv安装路径、原创SVG、IA清单/技能/UI模板、AUTOSHOP_MCP_WORKSPACE建目录及五端授权安装/卸载验收。中文副标题提案“汇川离线审阅”6字，仅验证长度<=12，不称目录全套测试通过。

未合并PR、发布市场、连接/扫描/下装真实设备、提权或使用Computer Use。西门子PR#5及其他模块未改写或重做。

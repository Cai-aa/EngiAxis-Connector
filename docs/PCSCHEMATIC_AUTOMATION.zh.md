# PCSCHEMATIC Automation V17 插件0.6.6接入提案

建议作为 IA 电气设计模块接入。独立原厂模块已上传到
[AI4固定源码提交](https://github.com/S2mon123/AI4-Industrial-Automation/tree/c0d116710142ab19c4c1dae5a775823e481567ec/MCP/PCSCHEMATIC)，
[源码评审PR](https://github.com/S2mon123/AI4-Industrial-Automation/pull/7)保留提交记录。
[源码锁](pcschematic-mcp.lock.json)固定实际commit、模块Git tree、catalog原始blob摘要、
工具/依赖契约及原创原生模块摘要，不使用不存在的githubRef。

这是可复现的原厂插件源码接入候选，**不是已在Suite登记或已市场发布的声明**。
本提案不修改打包runtime、现有32项软件、版别/授权或其它适配器。
[候选目录契约](pcschematic-catalog-entry.json)明确标为提案，需维护者在实际源构建中映射，
不假设它已经是当前runtime支持的注册格式。

## 源码与启动

1. 按锁定提交取完整`MCP/PCSCHEMATIC`子目录。原创代码MIT，保留0.1.0原型与来源。
   唯一随附DLL是本项目原创固定报表模块，位于`native-module/prebuilt`，带源码、
   构建摘要、复编译脚本和FreePascal运行库许可/链接例外。没有厂商EXE、SDK/TLB、
   符号/数据库/手册、授权或用户工程。源码模块约1MB，大wheel缓存不进Git。
2. Windows使用隔离Python3.12x64，安装`requirements.txt`精确版本；严格哈希安装使用
   `scripts/Install.ps1 -Python <解释器>`及`requirements.lock`。离线缓存可用
   `Prepare-Wheelhouse.ps1`在独立目录准备，再以`-Wheelhouse <缓存> -Offline`安装。
   41个依赖已从公开PyPI按原始SHA256验证，不依赖贡献者的本机缓存或全局Python。
3. 根据catalog的argv数组替换`{python}`、`{module}`，运行
   `python -u <module>/scripts/mcp_entry.py`。`PCSCHEMATIC_CONFIG`指向明确的绝对JSON路径，
   或使用模块自己的`local.json`。配置实际V17程序、独立工作区和运行缓存，不采用固定驱动器。
4. 启动后依次initialize、notifications/initialized、tools/list、`pcschematic_health`。
   46个工具使用`{arguments:{...}}`参数包。健康检查保持被动，不代表已连接原厂。
   原厂`connect`另行验证版本、位数、自有进程与文档身份。

默认只读。原厂接入使用有来源记录的任务私有V17安装副本；离线写入需明确`allow_write`
及隔离目录标记。源文件摘要和唯一job_id绑定完整输入，超时保留UNKNOWN，不盲目重放。
保留用户原有CAD实例，退出仅清理自有桥接/CAD进程；不自动注册COM或改变授权/系统PATH。

## 已验证的原厂能力

实测基线为**Automation17.0.2.56 x86 / 原厂类型库2.6 / Python3.12x64**。
来源发现、传输就绪、离线解析与真实原厂实测分别记状态。

- 真实原厂库/元件记录绑定，原生可编辑PRO、逐个符号与声明线段、原厂端口和关系读回，
  保存关闭重开，以及原厂PDF和新鲜列表。图形线、计数或相同位号不能代替电气连接证据。
- 单电控弹簧复位5/2由V17原厂核心与操纵符号在新文档中组合，保留5个真实CAD端口，
  六条管线路径、两对明确隔离及组合/标签保存重开通过。原厂源库文件保持原样。
- 关联机械页使用实际MECTYPE尺寸及已有设备组，自动排布采用明确图面行宽/间距；
  多个表示仍为一个设计实例，教学导轨/保留区不进入硬件数。
- 部件/BOM、PLC及端子公式页由真实V17 UpdateLists填充，保存重开读回；重复更新12→12页。
  三个选中料号的原厂设计数量各为1；双栏和续页独立解析，采购数量保留未知。
- 报表可经直接COM或原创进程内模块调用原厂ExecuteModule。只执行固定UpdateLists，
  检查源码/构建摘要、随机标记、PID和当前工程，最终必须校验原厂填充值。
  不开放任意DLL/脚本入口，不安装MIF菜单，不修改原厂二进制或全局登记。

[去标识验收记录](pcschematic-integration-verification.json)和
[固定源码公开验收摘要](https://github.com/S2mon123/AI4-Industrial-Automation/blob/c0d116710142ab19c4c1dae5a775823e481567ec/MCP/PCSCHEMATIC/docs/PUBLIC_ACCEPTANCE-0.6.6.md)
包含148项原候选回归、149项仓库分发回归及1项实际文件系统跳过的区别。
仓库目录入口、公开CLI原厂报表重验、source/Codex包及生成后的完整性清单通过。
新样例经公开CLI从空白工程创建，未用旧用户工程冒充从零绘图。

## 复现与维护者验收

```powershell
python -m pip install -r requirements.txt
python scripts/verify_package.py
python scripts/check_integration.py
# 按模块README准备任务私有V17副本、新隔离工作区和明确离线写入配置后：
python scripts/reproduce_completion.py --config <absolute-config.json>
```

维护者仍需将固定源码纳入实际source/profile/software构建，提供V17路径、工作区、
只读默认值和显式离线写入配置，然后在隔离宿主验证安装、软件发现、工具挂载、
启停、异常与卸载。正式Suite接入、多端分发、签名和市场发布仍为**NOT RUN**。
本提案不升级产品版本、不改变已有软件列表或许可。

## 边界

原生CAD气路不是压力/流量/阀态求解；机械包络不是已选柜体的安装孔位、散热或净距设计。
真实阀/线圈/端子/柜体/导轨选型、额定条件、现场数据和采购/包装/附件规则需要证据。
原厂报告的设计数量不等于可采购数量。所有厂家完整PLC FILE宏、远端/共享库、PLC下载及
现场安全没有由本轮扩大为通用保证。缺少来源不可默默回退或捏造。
图纸经验仍待用户视觉审阅，当前Skill仅记录技术契约和已验证边界。

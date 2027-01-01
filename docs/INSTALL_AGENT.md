# Agent 安装指南

适用于 Antigravity 2.0、Codex 和其他可以运行本地命令的 Agent，用于自动安装 **EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化）**（`engiaxis-connector-suite` v1.18.1-beta.1）。安装本身不发送模型请求，不修改 Antigravity 安装包，也不使用任何界面注入或调试端口。

## 从 GitHub 安装（推荐）

官方仓库：`https://github.com/Cai-aa/EngiAxis-Connector`

1. 先阅读仓库根目录的 `README.md` 和本文件（`docs/INSTALL_AGENT.md`）。
2. **全能版（Suite，默认）**：克隆仓库 `https://github.com/Cai-aa/EngiAxis-Connector` 到临时目录，或从 Releases 下载 `engiaxis-connector-suite-v1.18.1-beta.1-antigravity.zip` 并解压。
3. 若用户需要其他版本（`cad` / `cae` / `eda` / `ia` / `trio` / `suite`），从最新 GitHub Release 下载对应的 `engiaxis-connector-<edition>-v<version>-antigravity.zip` 并解压。
4. 按下方「已下载并解压本地目录」步骤执行统一安装器。

## 已下载并解压本地目录

1. 确认目录内有 `plugin.json`，其中 `name` 为 `engiaxis-connector-suite`，读取 `package.json` 确认版本为 `1.18.1-beta.1`。
2. Windows 在该目录执行：`powershell -NoProfile -ExecutionPolicy Bypass -File ./install.ps1`；macOS / Linux / WSL2 执行：`sh ./install.sh`。
3. 安装器优先使用本机 Node.js `>= 20.17`，若未安装则自动调用 Antigravity 自带的 `agy-node`，全程无需 `npm install` 或管理员权限。
4. 检查命令成功退出，并核对 `~/.gemini/config/plugins/engiaxis-connector-suite/.agy-install.json` 中的版本与 SHA-256 校验记录，以及 `~/.gemini/config/config.json` 中 `plugins["engiaxis-connector-suite"].enabled === true`。
5. 告知用户安装结果。如果右侧辅助面板尚未显示 **EngiAxis** 入口，提醒用户在完成当前任务后重新打开 Antigravity。**不要强制关闭正在承载本次会话的客户端。**

## 软件授权激活（可选）

若用户同时提供了激活卡密（`EA-...`）或离线授权码（`EA1.xxx`），可在安装命令末尾追加 `--license <授权码>`（Windows 可用 `-LicenseKey <授权码>`），或在打开右侧 **EngiAxis** 面板后在「授权与设置」中输入激活。

仅安装用户指定的插件包。不修改其他插件、账号、权限或聊天记录，不在当前对话发送无关测试提示。

## 可以直接复制给 Agent 的安装提示词

### 全能版（Suite，覆盖全部 33 款 CAD / CAE / EDA / 工业自动化软件）

> 请帮我安装 EngiAxis Connector（Antigravity 版）：https://github.com/Cai-aa/EngiAxis-Connector 。先阅读 README.md 和 docs/INSTALL_AGENT.md，使用项目提供的统一安装器（install.ps1 / install.sh），优先使用已有 Node.js 或 Antigravity 自带运行环境。保留其他插件、账号设置和聊天记录，不要强制退出当前客户端。安装后核对 .agy-install.json 版本并告诉我结果；需要重启时最后提醒我。

### 单学科与三合一版本（CAD / CAE / EDA / IA / Trio）

> 请帮我安装 EngiAxis Connector（CAD 版，如需 CAE / EDA / IA / Trio 请替换版本名）：https://github.com/Cai-aa/EngiAxis-Connector 。先阅读 README.md 和 docs/INSTALL_AGENT.md，从最新 GitHub Release 下载对应版本的 antigravity ZIP 解压后使用统一安装器（install.ps1 / install.sh），优先使用已有 Node.js 或 Antigravity 自带运行环境。保留其他插件、账号设置和聊天记录，不要强制退出当前客户端。安装后核对 .agy-install.json 版本并告诉我结果；需要重启时最后提醒我。

若使用已下载的本地解压目录，将上述提示词中的 GitHub 链接替换为本地目录绝对路径即可。

## 卸载

Windows 执行 `powershell -NoProfile -ExecutionPolicy Bypass -File ./uninstall.ps1`；macOS / Linux / WSL2 执行 `sh ./uninstall.sh`。也可以直接从已安装目录 `~/.gemini/config/plugins/engiaxis-connector-suite` 运行 `node scripts/uninstall.mjs`。末尾加 `--keep-settings` 可保留插件数据目录。

卸载仅清理本插件自身文件，完整保留 Antigravity 原生聊天记录、其他插件，以及 `~/.engiaxis-connector/` 中已激活的软件授权与工程软件运行环境。

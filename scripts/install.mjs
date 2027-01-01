import { createHash, randomUUID } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { accessSync, constants as fsConstants, cpSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const PLUGIN_ID = "engiaxis-connector-suite";
const EDITION = "suite";
const EDITION_SKU = "EA-CONN-SUITE";
const EDITION_NAME_ZH = "EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化）";
const EXPECTED_VERSION = "1.18.1-beta.1";
const PACKAGE_ITEMS = ['assets', 'bundled-mcp', 'docs', 'rules', 'runtime', 'scripts', 'sidecars', 'skills', 'package.json', 'plugin.json', 'mcp_config.json', 'README.md', 'install.ps1', 'uninstall.ps1', 'install.sh', 'uninstall.sh'];

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');

function readFlag(args, name) {
  const idx = args.indexOf(name);
  return idx >= 0 && idx + 1 < args.length ? args[idx + 1] : undefined;
}

function safeLstat(p) {
  try { return lstatSync(p); } catch (err) { if (err?.code === 'ENOENT' || err?.code === 'ENOTDIR') return null; throw err; }
}

function resolveAllowedRootLink(resolvedRoot) {
  let realRoot;
  try { realRoot = realpathSync.native(resolvedRoot); } catch { throw new Error('目标目录符号链接无效'); }
  if (!statSync(realRoot).isDirectory()) throw new Error('目标目录符号链接必须指向文件夹');
  if (resolve(dirname(realRoot)) === resolve(realRoot)) throw new Error('目标目录符号链接不能指向根目录');
  return realRoot;
}

function resolvePaths(homeArg) {
  const home = resolve(homeArg || homedir());
  if (safeLstat(home)?.isSymbolicLink()) throw new Error('目标主目录不能是符号链接');
  let root = join(home, '.gemini');
  if (safeLstat(root)?.isSymbolicLink()) {
    if (process.platform !== 'win32') throw new Error('目标 .gemini 目录不能是符号链接');
    root = resolveAllowedRootLink(root);
  }
  return {
    home,
    root,
    config: join(root, 'config', 'config.json'),
    installed: join(root, 'config', 'plugins', PLUGIN_ID),
    data: join(root, 'antigravity', 'plugin_data', PLUGIN_ID),
    sidecars: join(root, 'antigravity', 'sidecar_data', PLUGIN_ID),
  };
}

function assertOwnedPath(root, target) {
  const resolvedRoot = resolve(root);
  const resolvedTarget = resolve(target);
  const rel = relative(resolvedRoot, resolvedTarget);
  if (!rel || rel.startsWith('..') || isAbsolute(rel)) throw new Error('目标路径越界');
  let cur = resolvedRoot;
  for (const part of rel.split(/[\\/]/)) {
    cur = join(cur, part);
    if (safeLstat(cur)?.isSymbolicLink()) throw new Error('目标路径包含符号链接');
  }
  return resolvedTarget;
}

function assertNoSymlinks(target) {
  const st = safeLstat(target);
  if (!st) return;
  if (st.isSymbolicLink()) throw new Error('目录中不能包含符号链接: ' + target);
  if (st.isDirectory()) {
    for (const name of readdirSync(target)) assertNoSymlinks(join(target, name));
  }
}

function atomicWriteJson(targetPath, value) {
  mkdirSync(dirname(targetPath), { recursive: true });
  const tmp = join(dirname(targetPath), '.ea-' + randomUUID() + '.tmp');
  try {
    writeFileSync(tmp, JSON.stringify(value, null, 2) + '\n', 'utf8');
    renameSync(tmp, targetPath);
  } finally {
    try { unlinkSync(tmp); } catch {}
  }
}

function readConfigJson(configPath) {
  if (!existsSync(configPath)) return {};
  const parsed = JSON.parse(readFileSync(configPath, 'utf8'));
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Antigravity config.json 格式无效，已取消修改');
  }
  return parsed;
}

function collectFilesRecursive(rootDir, currentDir = rootDir, out = []) {
  for (const name of readdirSync(currentDir).sort()) {
    const full = join(currentDir, name);
    const st = lstatSync(full);
    if (st.isSymbolicLink()) throw new Error('安装包不能包含符号链接: ' + name);
    if (st.isDirectory()) {
      collectFilesRecursive(rootDir, full, out);
    } else if (st.isFile()) {
      const rel = relative(rootDir, full).replaceAll('\\', '/');
      out.push({ path: rel, full });
    }
  }
  return out;
}

function detectNodeCommandForMcp() {
  if (process.env.ELECTRON_RUN_AS_NODE === '1') {
    const probe = spawnSync('node', ['-v'], { encoding: 'utf8', windowsHide: true });
    if (probe.status === 0 && probe.stdout) {
      const m = /^v(\d+)\.(\d+)/.exec(probe.stdout.trim());
      if (m && (Number(m[1]) > 20 || (Number(m[1]) === 20 && Number(m[2]) >= 17))) {
        return { command: 'node', extraEnv: {} };
      }
    }
    return { command: process.execPath, extraEnv: { ELECTRON_RUN_AS_NODE: '1' } };
  }
  return { command: 'node', extraEnv: {} };
}

function buildConcreteMcpConfig(installedDir) {
  const runtime = detectNodeCommandForMcp();
  const connectorJs = join(installedDir, 'runtime', 'connector.mjs');
  const bundledDir = join(installedDir, 'bundled-mcp');
  const pubKeyPath = join(installedDir, 'runtime', 'public-key.pem');
  const actUrlPath = join(installedDir, 'runtime', 'activation-url.txt');
  const env = {
    ...runtime.extraEnv,
    ENGIAXIS_PRIMARY_HOST: 'antigravity',
    ENGIAXIS_PLUGIN_ROOT: installedDir,
    ENGIAXIS_BUNDLED_MCP_DIR: bundledDir,
    ENGIAXIS_PUBLIC_KEY_PATH: pubKeyPath,
  };
  if (existsSync(actUrlPath)) {
    const url = readFileSync(actUrlPath, 'utf8').trim();
    if (url) env.ENGIAXIS_ACTIVATION_URL = url;
  }
  return {
    mcpServers: {
      [PLUGIN_ID]: {
        command: runtime.command,
        args: [connectorJs, 'mcp', '--edition', EDITION],
        cwd: installedDir,
        env,
      },
    },
  };
}

async function moveDirWithRetry(fromDir, toDir) {
  for (let i = 0; ; i += 1) {
    try {
      renameSync(fromDir, toDir);
      return;
    } catch (err) {
      if (err?.code === 'EXDEV') {
        cpSync(fromDir, toDir, { recursive: true, force: true });
        rmSync(fromDir, { recursive: true, force: true });
        return;
      }
      if (i >= 20 || !['EPERM', 'EACCES', 'EBUSY'].includes(err?.code)) throw err;
      await new Promise((r) => setTimeout(r, 100));
    }
  }
}

function isWsl() {
  return process.platform === 'linux' && Boolean(process.env.WSL_DISTRO_NAME || process.env.WSL_INTEROP);
}

function hasStandardPosixNode() {
  return ['/usr/local/bin/node', '/usr/bin/node', '/bin/node'].some((p) => {
    try { accessSync(p, fsConstants.X_OK); return true; } catch { return false; }
  });
}

async function main() {
  const [major, minor] = process.versions.node.split('.').map(Number);
  if (major < 20 || (major === 20 && minor < 17)) {
    throw new Error('需要 Node.js 20.17 或更高版本（当前: ' + process.versions.node + '）');
  }
  const args = process.argv.slice(2);
  const homeArg = readFlag(args, '--home');
  const licenseKey = readFlag(args, '--license');
  const jsonMode = args.includes('--json');

  const sourceRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
  const pluginMeta = JSON.parse(readFileSync(join(sourceRoot, 'plugin.json'), 'utf8'));
  const pkgMeta = JSON.parse(readFileSync(join(sourceRoot, 'package.json'), 'utf8'));
  if (pluginMeta.name !== PLUGIN_ID || pkgMeta.version !== pluginMeta.version) {
    throw new Error('插件清单名称或版本校验失败');
  }

  const paths = resolvePaths(homeArg);
  assertOwnedPath(paths.root, paths.installed);
  assertOwnedPath(paths.root, paths.config);
  assertOwnedPath(paths.root, paths.data);

  if (existsSync(paths.installed)) {
    const existingManifestPath = join(paths.installed, 'plugin.json');
    if (existsSync(existingManifestPath)) {
      const existingMeta = JSON.parse(readFileSync(existingManifestPath, 'utf8'));
      if (existingMeta.name !== PLUGIN_ID) {
        throw new Error('目标安装目录包含其他插件: ' + existingMeta.name);
      }
    }
  }

  const txId = randomUUID();
  const stageDir = assertOwnedPath(paths.root, join(paths.data, 'staging', txId));
  const backupDir = assertOwnedPath(paths.root, join(paths.data, 'backups', txId, 'plugin'));
  mkdirSync(stageDir, { recursive: true });

  let backedUp = false;
  let promoted = false;
  try {
    for (const item of PACKAGE_ITEMS) {
      const src = join(sourceRoot, item);
      if (!existsSync(src)) continue;
      assertNoSymlinks(src);
      const dst = join(stageDir, item);
      mkdirSync(dirname(dst), { recursive: true });
      cpSync(src, dst, { recursive: true, force: true });
    }

    // Materialize concrete installed paths in mcp_config.json so Antigravity launches reliably regardless of cwd.
    const materializedMcp = buildConcreteMcpConfig(paths.installed);
    writeFileSync(join(stageDir, 'mcp_config.json'), JSON.stringify(materializedMcp, null, 2) + '\n', 'utf8');

    const stagedFiles = collectFilesRecursive(stageDir).map(({ path, full }) => ({
      path,
      sha256: sha256(readFileSync(full)),
    }));
    const receipt = {
      id: PLUGIN_ID,
      edition: EDITION,
      sku: EDITION_SKU,
      version: pluginMeta.version || EXPECTED_VERSION,
      installedAt: new Date().toISOString(),
      sourceRoot,
      files: stagedFiles,
    };
    atomicWriteJson(join(stageDir, '.agy-install.json'), receipt);

    mkdirSync(dirname(paths.installed), { recursive: true });
    let inPlaceUpgrade = false;
    if (existsSync(paths.installed)) {
      mkdirSync(dirname(backupDir), { recursive: true });
      try {
        await moveDirWithRetry(paths.installed, backupDir);
      } catch {
        cpSync(paths.installed, backupDir, { recursive: true, force: true });
        try {
          rmSync(paths.installed, { recursive: true, force: true, maxRetries: 6, retryDelay: 100 });
        } catch (rmErr) {
          if (!['EPERM', 'EACCES', 'EBUSY'].includes(rmErr?.code)) throw rmErr;
          // Live Antigravity holds the plugin root cwd handle on Windows; overwrite files in-place safely.
          inPlaceUpgrade = true;
        }
      }
      backedUp = true;
    }

    if (inPlaceUpgrade) {
      const staleCommercial = join(paths.installed, 'skills', 'fluent-aircraft-cfd');
      try { if (existsSync(staleCommercial)) rmSync(staleCommercial, { recursive: true, force: true }); } catch {}
      cpSync(stageDir, paths.installed, { recursive: true, force: true });
    } else {
      await moveDirWithRetry(stageDir, paths.installed);
    }
    promoted = true;

    // Verify SHA-256 of every installed file after atomic swap.
    for (const entry of receipt.files) {
      const actual = sha256(readFileSync(join(paths.installed, entry.path)));
      if (actual !== entry.sha256) {
        throw new Error('安装后文件 SHA-256 校验失败: ' + entry.path);
      }
    }

    // Enable plugin in ~/.gemini/config/config.json while preserving all other plugins & settings.
    const config = readConfigJson(paths.config);
    if (!config.plugins || typeof config.plugins !== 'object' || Array.isArray(config.plugins)) {
      config.plugins = {};
    }
    const prevEntry = config.plugins[PLUGIN_ID];
    const baseEntry = prevEntry && typeof prevEntry === 'object' && !Array.isArray(prevEntry) ? prevEntry : {};
    config.plugins[PLUGIN_ID] = { ...baseEntry, enabled: true };
    atomicWriteJson(paths.config, config);

    let licenseResult = null;
    if (licenseKey) {
      const connectorJs = join(paths.installed, 'runtime', 'connector.mjs');
      const pubKey = join(paths.installed, 'runtime', 'public-key.pem');
      const act = spawnSync(process.execPath, [connectorJs, 'activate', licenseKey, '--edition', EDITION, '--public-key', pubKey], {
        encoding: 'utf8',
        windowsHide: true,
        env: process.env,
      });
      licenseResult = { ok: act.status === 0, stdout: (act.stdout || '').trim(), stderr: (act.stderr || '').trim() };
    }

    const result = {
      ok: true,
      id: PLUGIN_ID,
      edition: EDITION,
      sku: EDITION_SKU,
      version: receipt.version,
      installedDir: paths.installed,
      configPath: paths.config,
      receiptPath: join(paths.installed, '.agy-install.json'),
      fileCount: receipt.files.length,
      ...(licenseResult ? { license: licenseResult } : {}),
    };

    if (jsonMode) {
      console.log(JSON.stringify(result, null, 2));
    } else {
      console.log(`已安装 ${EDITION_NAME_ZH} v${result.version} (${PLUGIN_ID})`);
      console.log(`安装目录: ${result.installedDir}`);
      console.log(`配置文件: ${result.configPath}`);
      console.log(`安装凭证: ${result.receiptPath} (${result.fileCount} 个文件 SHA-256 校验通过)`);
      if (licenseResult) {
        console.log(licenseResult.ok ? '软件授权已激活。' : ('授权激活提示: ' + (licenseResult.stderr || licenseResult.stdout)));
      }
      console.log('安装过程中未关闭 Antigravity，也未修改其他插件、账号或聊天记录。');
      console.log('完成当前任务后重新打开 Antigravity，即可在右侧辅助面板打开 EngiAxis 软件连接工作区。');
      if (isWsl() && !/^\/(?:usr\/local\/bin|usr\/bin|bin)\//.test(process.execPath) && !hasStandardPosixNode()) {
        console.log(`WSL2 提示：当前 Node.js 位于 ${process.execPath}，若插件未加载建议执行：sudo ln -sf "${process.execPath}" /usr/local/bin/node`);
      }
    }
  } catch (err) {
    if (promoted && backedUp && existsSync(backupDir)) {
      try {
        rmSync(paths.installed, { recursive: true, force: true, maxRetries: 6, retryDelay: 100 });
        await moveDirWithRetry(backupDir, paths.installed);
      } catch {}
    }
    throw err;
  } finally {
    try { rmSync(stageDir, { recursive: true, force: true }); } catch {}
  }
}

main().catch((err) => {
  console.error('安装失败：' + (err instanceof Error ? err.message : String(err)));
  process.exitCode = 1;
});

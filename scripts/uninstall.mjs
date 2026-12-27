import { randomUUID } from 'node:crypto';
import { existsSync, lstatSync, mkdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';

const PLUGIN_ID = "engiaxis-connector-suite";
const EDITION_NAME_ZH = "EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化）";

function readFlag(args, name) {
  const idx = args.indexOf(name);
  return idx >= 0 && idx + 1 < args.length ? args[idx + 1] : undefined;
}

function safeLstat(p) {
  try { return lstatSync(p); } catch (err) { if (err?.code === 'ENOENT' || err?.code === 'ENOTDIR') return null; throw err; }
}

function resolvePaths(homeArg) {
  const home = resolve(homeArg || homedir());
  if (safeLstat(home)?.isSymbolicLink()) throw new Error('目标主目录不能是符号链接');
  let root = join(home, '.gemini');
  if (safeLstat(root)?.isSymbolicLink()) {
    if (process.platform !== 'win32') throw new Error('目标 .gemini 目录不能是符号链接');
    const realRoot = realpathSync.native(root);
    if (!statSync(realRoot).isDirectory()) throw new Error('目标目录符号链接无效');
    root = realRoot;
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
  return resolvedTarget;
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

function main() {
  const args = process.argv.slice(2);
  const homeArg = readFlag(args, '--home');
  const keepSettings = args.includes('--keep-settings');
  const jsonMode = args.includes('--json');
  process.chdir(tmpdir());

  const paths = resolvePaths(homeArg);
  assertOwnedPath(paths.root, paths.installed);
  assertOwnedPath(paths.root, paths.config);
  assertOwnedPath(paths.root, paths.data);
  assertOwnedPath(paths.root, paths.sidecars);

  let removedPluginDir = false;
  if (existsSync(paths.installed)) {
    const manifestPath = join(paths.installed, 'plugin.json');
    if (existsSync(manifestPath)) {
      const meta = JSON.parse(readFileSync(manifestPath, 'utf8'));
      if (meta.name !== PLUGIN_ID) {
        throw new Error('安装目录不属于当前插件，已取消删除: ' + meta.name);
      }
    }
    rmSync(paths.installed, { recursive: true, force: true, maxRetries: 8, retryDelay: 100 });
    removedPluginDir = true;
  }

  let updatedConfig = false;
  if (existsSync(paths.config)) {
    const cfg = JSON.parse(readFileSync(paths.config, 'utf8'));
    if (cfg && typeof cfg === 'object' && !Array.isArray(cfg) && cfg.plugins && typeof cfg.plugins === 'object' && PLUGIN_ID in cfg.plugins) {
      delete cfg.plugins[PLUGIN_ID];
      atomicWriteJson(paths.config, cfg);
      updatedConfig = true;
    }
  }

  const purgedPaths = [];
  if (!keepSettings) {
    for (const dir of [paths.data, paths.sidecars]) {
      if (existsSync(dir)) {
        rmSync(dir, { recursive: true, force: true, maxRetries: 8, retryDelay: 100 });
        purgedPaths.push(dir);
      }
    }
  }

  const result = {
    ok: true,
    id: PLUGIN_ID,
    removedPluginDir,
    updatedConfig,
    purged: !keepSettings,
    purgedPaths,
  };

  if (jsonMode) {
    console.log(JSON.stringify(result, null, 2));
  } else {
    console.log(`已卸载 ${EDITION_NAME_ZH} (${PLUGIN_ID})。`);
    console.log(keepSettings ? '已保留插件数据目录。' : '已清理插件数据与伴生缓存目录。');
    console.log('原生聊天记录、其他插件及 ~/.engiaxis-connector 授权/软件运行环境均已完整保留。');
  }
}

try {
  main();
} catch (err) {
  console.error('卸载失败：' + (err instanceof Error ? err.message : String(err)));
  process.exitCode = 1;
}

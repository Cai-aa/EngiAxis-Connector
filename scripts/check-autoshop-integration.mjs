import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join, win32 } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import vm from 'node:vm';

const root = dirname(dirname(fileURLToPath(import.meta.url)));
function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((item) => {
    if (item.name === '.git' || item.name === 'node_modules') return [];
    const full = join(dir, item.name);
    return item.isDirectory() ? walk(full) : /\.(mjs|js)$/u.test(item.name) ? [full] : [];
  });
}
const files = walk(root).filter((file) => /^var SIEMENS_IA_GITHUB_OWNER =/mu.test(readFileSync(file, 'utf8')));
assert.equal(files.length, 20, 'Update the mirror inventory when the release layout changes');
let reference;
for (const file of files) {
  const syntax = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8', windowsHide: true });
  assert.equal(syntax.status, 0, syntax.stderr);
  const source = readFileSync(file, 'utf8');
  const catalog = source.slice(source.indexOf('var SOFTWARE_CATALOG ='), source.indexOf('function adapterCategories'));
  const ids = [...catalog.matchAll(/^    id: "([^"]+)"/gmu)].map((match) => match[1]);
  assert.equal(new Set(ids).size, 31);
  const block = catalog.match(/^  \{\n    id: "inovance-autoshop-plc",[\s\S]*?^  \}/mu)?.[0];
  assert.ok(block, file);
  reference ??= block;
  assert.equal(block, reference, 'All release artifacts must use the same adapter definition');
  const context = { process: { env: {} }, join3: join, pathApiFor: () => win32 };
  const adapter = vm.runInNewContext(`(${block})`, context);
  assert.equal(adapter.source.minSourceVersion, '0.12.0');
  assert.match(adapter.source.githubRef, /^[0-9a-f]{40}$/u, 'No floating branch or placeholder ref');
  assert.equal(adapter.minPythonMinor, 12);
  assert.equal(adapter.maxPythonMinor, 12);
  assert.equal(adapter.launch.kind, 'python-script');
  assert.equal(adapter.launch.scripts.length, 1);
  assert.equal(adapter.launch.scripts[0], 'start_mcp.py');
  const env = adapter.buildEnv({ homeDir: 'D:/隔离 用户', discoveredExecutable: 'D:\\AutoShop\\AutoShop.exe' });
  assert.equal(env.AUTOSHOP_ROOT, 'D:\\AutoShop');
  assert.ok(env.AUTOSHOP_MCP_WORKSPACE.endsWith('inovance-autoshop-plc'));
  context.process.env.AUTOSHOP_ROOT = 'D:/explicit root';
  assert.equal(adapter.buildEnv({ homeDir: 'D:/隔离 用户', discoveredExecutable: 'D:\\other\\AutoShop.exe' }).AUTOSHOP_ROOT, 'D:/explicit root');
  assert.equal(adapter.buildEnv({ homeDir: 'D:/隔离 用户' }).PYTHONUTF8, '1');
  const paths = source.match(/var PATH_COMMANDS = (\{[\s\S]*?^\});/mu)?.[1];
  const commands = vm.runInNewContext(`(${paths})`);
  assert.ok(ids.every((id) => typeof commands[id] === 'string'), 'Every catalogue item needs a PATH command');
  assert.equal(commands['inovance-autoshop-plc'], 'AutoShop.exe');
  for (const name of ['ENV_DISCOVERY_RULES', 'WINDOWS_DISCOVERY_RULES']) {
    const literal = source.match(new RegExp(`var ${name} = (\\{[\\s\\S]*?^\\});`, 'mu'))?.[1];
    const rules = vm.runInNewContext(`(${literal})`, { win322: win32 });
    assert.ok(rules['inovance-autoshop-plc']);
  }
  assert.match(source, /case "inovance-autoshop-plc":\s*\/\/[^\n]*\n\s*return \[\];/u);
  // Execute the real dependency argument expression with both paths. Do not turn --hash into a package name.
  const expression = source.match(/const deps = spec\.id === "inovance-autoshop-plc"[\s\S]*?;/u)?.[0];
  assert.ok(expression);
  const argsFor = (id) => vm.runInNewContext(`${expression}\nArray.from(deps)`, {
    spec: { id }, reqPath: 'D:/中文 路径/requirements.txt', baseDeps: ['mcp==1.27.1'], extraDeps: []
  });
  assert.equal(JSON.stringify(argsFor('inovance-autoshop-plc')), JSON.stringify(['--require-hashes', '-r', 'D:/中文 路径/requirements.txt']));
  assert.equal(JSON.stringify(argsFor('siemens-tia-plc')), JSON.stringify(['mcp==1.27.1']));
}
console.log(`PASS: ${files.length} syntax/catalog/discovery/launch/dependency mirrors. Full host setup and native PLC runtime are not tested here.`);

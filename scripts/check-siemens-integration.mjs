import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import vm from 'node:vm';

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const lock = JSON.parse(readFileSync(join(root, 'docs/siemens-mcp.lock.json'), 'utf8'));
assert.match(lock.revision, /^[a-f0-9]{40}$/u);
assert.match(lock.catalogSha256, /^[a-f0-9]{64}$/u);
assert.deepEqual(lock.modules.map((m) => [m.id, m.version]), [
  ['siemens-tia-plc', '2.3.0'], ['siemens-tia-hmi', '2.2.0'], ['siemens-upper-computer', '2.2.0']
]);
function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    if (entry.name === '.git' || entry.name === 'node_modules') return [];
    const full = join(dir, entry.name);
    return entry.isDirectory() ? walk(full) : /\.(mjs|js)$/u.test(entry.name) ? [full] : [];
  });
}
const files = walk(root).filter((path) => /^var SIEMENS_IA_GITHUB_OWNER =/mu.test(readFileSync(path, 'utf8')));
assert.equal(files.length, 20, 'Review changed host/edition artifact inventory');
const references = new Map();
for (const path of files) {
  const syntax = spawnSync(process.execPath, ['--check', path], { encoding: 'utf8', windowsHide: true });
  assert.equal(syntax.status, 0, syntax.stderr);
  const text = readFileSync(path, 'utf8');
  assert.equal(text.match(/^var SIEMENS_IA_PINNED_REVISION = "([a-f0-9]+)";/mu)?.[1], lock.revision, path);
  for (const item of lock.modules) {
    const escaped = item.id.replace(/[.*+?^${}()|[\]\\]/gu, '\\$&');
    const block = text.match(new RegExp(`^  \\{\\n    id: "${escaped}",[\\s\\S]*?^  \\}`, 'mu'))?.[0];
    assert.ok(block, `${path}: ${item.id}`);
    references.set(item.id, references.get(item.id) ?? block);
    assert.equal(block, references.get(item.id), 'Host/edition artifacts disagree on source metadata');
    const spec = vm.runInNewContext(`(${block})`, { IA_SIEMENS_REPO: 'https://example.invalid/MCP', SIEMENS_IA_GITHUB_OWNER: 'S2mon123', SIEMENS_IA_PINNED_REVISION: lock.revision });
    assert.equal(spec.source.githubRef, lock.revision);
    assert.equal(spec.source.minSourceVersion, item.version);
    assert.equal(spec.source.repoSubpath, item.directory);
    assert.equal(spec.launch.kind, 'python-script');
    assert.equal(spec.launch.scripts.length, 1);
    assert.equal(spec.launch.scripts[0], item.entry);
    if (item.id === 'siemens-tia-plc') {
      assert.ok(spec.capabilities.some((v) => v.includes('v2.3.0 (33 tools')));
      assert.ok(spec.source.requiredSourceFiles.includes('src/v21/packages.lock.json'));
      assert.equal(spec.source.bridgeManifestFile, 'bridge.json');
      assert.ok(spec.supportedVersionsEn.includes('2100.0.121.1'));
      assert.ok(spec.capabilities.some((v) => v.includes('independent-process')));
    }
  }
}
console.log(`PASS: ${files.length} host/runtime artifact syntax, pinned source locks, 33/7/9 metadata and independent entry contracts. Full host install is NOT RUN.`);

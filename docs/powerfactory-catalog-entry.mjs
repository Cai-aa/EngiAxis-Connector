// Candidate catalog mapping for maintainer review. No registration side effects.
import { win32 } from 'node:path';

export default {
  "id": "powerfactory",
  "title": "DIgSILENT PowerFactory",
  "titleZh": "PowerFactory 电力系统仿真",
  "subtitleEn": "Native API and authorized offline power-system studies",
  "subtitleZh": "原厂接口与授权离线电力系统研究",
  "category": "cae",
  "integration": "source",
  "runtime": "python",
  "minPythonMinor": 12,
  "platformWindowsOnly": true,
  "sourceUrl": "https://github.com/S2mon123/AI4-Industrial-Automation/tree/fed30e02ca29662baa497c0f6f96407c5a654e57/MCP/PowerFactory",
  "prerequisitesEn": "User-installed licensed PowerFactory and matching x64 CPython. Read-only by default. Vendor binaries are not bundled.",
  "prerequisitesZh": "需要用户本机原厂授权及匹配的 x64 Python。默认只读，不分发原厂二进制。",
  "supportedVersionsEn": "Native-tested baseline 24.0.2 / 24.0.2.0, CPython 3.12.7 x64",
  "supportedVersionsZh": "原厂实测基线 24.0.2 / 24.0.2.0，CPython 3.12.7 x64",
  "capabilities": [
    "Offline project and model inspection",
    "Authorized PFD copy/import and editing",
    "Native balanced AC load flow and CSV cross-check",
    "Native single-line SVG export and save/reopen verification"
  ],
  "iconFile": null,
  "source": {
    "repo": "AI4-Industrial-Automation",
    "githubOwner": "S2mon123",
    "githubRef": "fed30e02ca29662baa497c0f6f96407c5a654e57",
    "repoSubpath": "MCP/PowerFactory",
    "bundledDir": "powerfactory",
    "minSourceVersion": "0.2.0",
    "requiredSourceFiles": [
      "start_mcp.py",
      "cli.py",
      "requirements.txt",
      "runtime-requirements-lock.txt",
      "pyproject.toml",
      "module.json",
      "tools.json",
      "SKILL.md",
      "src/powerfactory_bridge/native.py"
    ]
  },
  "launch": {
    "kind": "python-script",
    "scripts": [
      "start_mcp.py"
    ],
    "unbuffered": true
  }
,
  buildEnv: ({ discoveredExecutable } = {}) => ({
    ...(discoveredExecutable ? { PF_INSTALL_DIR: /PowerFactory\.exe$/iu.test(discoveredExecutable) ? win32.dirname(discoveredExecutable) : discoveredExecutable } : {}),
    PYTHONUTF8: '1',
    PYTHONUNBUFFERED: '1',
  }),
};

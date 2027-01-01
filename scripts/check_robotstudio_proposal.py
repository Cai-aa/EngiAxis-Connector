"""Read-only verification of this proposal against immutable source Git blobs."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    lock = json.loads((root / "docs/robotstudio-mcp.lock.json").read_text(encoding="utf-8"))
    source = args.source_root.resolve()
    def git(*command):
        return subprocess.check_output(["git", "-c", "safe.directory=" + source.as_posix(), "-C", str(source), *command])
    assert git("rev-parse", "HEAD").decode().strip() == lock["revision"]
    raw = git("show", "HEAD:" + lock["catalog"])
    assert hashlib.sha256(raw).hexdigest() == lock["catalogSha256"]
    module = lock["modules"][0]
    assert git("rev-parse", "HEAD:" + module["directory"]).decode().strip() == module["tree"]
    for path, digest in module["sha256"].items():
        assert hashlib.sha256(git("show", "HEAD:" + module["directory"] + "/" + path)).hexdigest() == digest, path
    catalog = json.loads(raw)
    item = next(x for x in catalog["modules"] if x["id"] == module["id"])
    assert item["version"] == module["version"] == "0.3.1" and item["health"] == module["health"]
    tools = json.loads(git("show", "HEAD:" + module["directory"] + "/tools.json"))
    assert len(tools) == module["tools"] == 47
    proposal = json.loads((root / "docs/robotstudio-catalog-entry.json").read_text(encoding="utf-8"))
    assert proposal["source"]["githubRef"] == lock["revision"]
    assert proposal["catalog_entry"] == item and not proposal["existing_runtime_registration"]
    assert lock["formalSuiteDesktopRegistration"] == "NOT RUN" and not lock["marketRelease"]
    print(json.dumps({"status":"PASS","revision":lock["revision"],"assets":len(module["sha256"]),"desktop_registration":"NOT RUN"}))


if __name__ == "__main__":
    main()

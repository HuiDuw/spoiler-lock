"""Generate spoiler-free public metadata from the audited pack bytes."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor, valid_pack_id, validate_pack_invariants
from spoiler_lock.pack_coverage import fact_episodes
from spoiler_lock.schemas import SpoilerPack

ASSETS = ROOT / "extension/assets"
SEED = "frieren_s1"


def generate(coverage=None):
    catalog = json.loads((ROOT / "hub/catalog.json").read_bytes())
    registry = {"format": 1, "revision": catalog["revision"], "packs": []}
    paths = [*sorted((ROOT / "hub/packs").glob("*.json")), *sorted((ROOT / "data/packs").glob("*.json"))]
    if sorted(p.stem for p in paths) != sorted(catalog["packs"]):
        raise ValueError("每个知识包必须有且仅有一条目录配置")
    for path in paths:
        body = path.read_bytes().replace(b"\r\n", b"\n")
        pack = SpoilerPack.model_validate_json(body)
        pid = pack.pack_id
        if not valid_pack_id(pid) or pid != path.stem:
            raise ValueError(f"{path.name} ID 不匹配")
        _, report = AntiSpoilerPackAuditor().audit_and_clean(pack.model_copy(deep=True))
        if report.findings:
            raise ValueError(f"{pid} 存在提前揭晓的内容")
        inv_errors = validate_pack_invariants(pack, pid)
        if inv_errors:
            raise ValueError(inv_errors[0])
        cfg = catalog["packs"][pid]
        if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", cfg["version"]):
            raise ValueError(f"{pid} 版本号错误")
        digest = hashlib.sha256(body).hexdigest()
        registry["packs"].append({
            "id": pid, "title": pack.title, "aliases": cfg.get("aliases", pack.aliases),
            "version": cfg["version"], "edition": cfg["edition"], "episodes": pack.total_episodes,
            "timed": len({f.revealed_at_ep for f in pack.facts if f.revealed_at_ms is not None}),
            "schema": pack.schema_version, "builtin": path.parent == ROOT / "data/packs",
            "bytes": len(body), "sha256": digest,
        })
        # Keep the wire catalog compatible with existing clients. Remote revisions with
        # different pack bytes cannot inherit a stale coverage count from this snapshot.
        if coverage is not None:
            coverage[digest] = len(fact_episodes(pack))
    return registry


def check_versions(old, registry):
    if old == registry:
        return
    before = {e["id"]: e for e in old["packs"]}
    if registry["revision"] <= old["revision"]:
        raise ValueError("目录变更须递增 revision")

    def version(row):
        return tuple(map(int, row["version"].split(".")))

    for entry in registry["packs"]:
        previous = before.get(entry["id"])
        if previous and (version(entry) < version(previous) or
                         (entry["sha256"] != previous["sha256"] and version(entry) == version(previous))):
            raise ValueError(f"{entry['id']} 版本必须递增")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--compare-parent", action="store_true", help="CI checkout must include HEAD^")
    args = parser.parse_args()
    coverage = {}
    registry = generate(coverage)
    dest = ASSETS / "registry.json"
    if dest.exists():
        check_versions(json.loads(dest.read_bytes()), registry)
    if args.compare_parent:
        relative = dest.relative_to(ROOT).as_posix()
        tracked = subprocess.check_output(["git", "ls-tree", "HEAD^", "--", relative], cwd=ROOT)
        if tracked:
            previous = subprocess.check_output(["git", "show", "HEAD^:" + relative], cwd=ROOT)
            check_versions(json.loads(previous), registry)
    outputs = {
        dest: json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
        ASSETS / "pack_coverage.json": json.dumps(coverage, sort_keys=True, indent=2) + "\n",
        ASSETS / "hub_seed.json": (ROOT / f"hub/packs/{SEED}.json").read_text(encoding="utf8"),
        ASSETS / "packs_bundle.json": json.dumps({
            p.stem: json.loads(p.read_bytes()) for p in sorted((ROOT / "data/packs").glob("*.json"))
        }, ensure_ascii=False),
    }
    if len(outputs[dest].encode("utf-8")) > 1024 * 1024:
        raise ValueError("目录超过浏览器 1 MiB 限制")
    for path, content in outputs.items():
        if args.check:
            if not path.exists() or path.read_text(encoding="utf8") != content:
                raise ValueError(f"{path.name} 已过期，请运行 python scripts/build_hub.py")
        else:
            path.write_text(content, encoding="utf8", newline="\n")
    subprocess.run(["node", "scripts/check_hub.js"], cwd=ROOT, check=True)
    print(f"Hub r{registry['revision']} · {len(registry['packs'])} packs")


if __name__ == "__main__":
    main()

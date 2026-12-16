"""B 站 Chrome MV3 扩展清单与 Protobuf 无损编解码器校验测试。"""

import json
import shutil
import subprocess
from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT

EXT_DIR = PROJECT_ROOT / "extension"


def test_extension_manifest_and_referenced_files() -> None:
    manifest_path = EXT_DIR / "manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["manifest_version"] == 3
    assert (EXT_DIR / manifest["background"]["service_worker"]).exists()
    assert (EXT_DIR / manifest["action"]["default_popup"]).exists()
    for size in ("16", "48", "128"):
        assert (EXT_DIR / manifest["icons"][size]).exists()
        assert (EXT_DIR / manifest["action"]["default_icon"][size]).exists()

    for cs in manifest["content_scripts"]:
        for css_file in cs.get("css", []):
            assert (EXT_DIR / css_file).exists()
        for js_file in cs["js"]:
            assert (EXT_DIR / js_file).exists(), f"缺少内容脚本: {js_file}"


def test_protobuf_codec_lossless_roundtrip_via_node() -> None:
    node_bin = shutil.which("node")
    assert node_bin is not None, "当前环境缺少 node 用于验证扩展 Protobuf 编解码器"

    codec_path = (EXT_DIR / "protobuf_codec.js").as_posix()
    script = f"""
const assert = require('assert');
const codec = require({json.dumps(codec_path)});

const sample = [
  {{ id: 1001, progressMs: 12000, content: '嘟嘟噜！' }},
  {{ id: 1002, progressMs: 25000, content: '打工战士其实就是约翰·提托' }},
  {{ id: 1003, progressMs: 38000, content: '这一幕助手好可爱' }}
];

const encoded = codec.buildTestSegReply(sample);
const decoded = codec.decodeSegReply(encoded);
assert.strictEqual(decoded.elems.length, 3);
assert.strictEqual(decoded.elems[0].content, '嘟嘟噜！');
assert.strictEqual(decoded.elems[1].content, '打工战士其实就是约翰·提托');

// 模拟过滤掉第 1 条剧透弹幕（index=1）
const keep = new Set([0, 2]);
const filteredBytes = codec.encodeSegReply(decoded, keep);
const redecoded = codec.decodeSegReply(filteredBytes);

assert.strictEqual(redecoded.elems.length, 2);
assert.strictEqual(redecoded.elems[0].id, '1001');
assert.strictEqual(redecoded.elems[0].content, '嘟嘟噜！');
assert.strictEqual(redecoded.elems[1].id, '1003');
assert.strictEqual(redecoded.elems[1].progressMs, 38000);
assert.strictEqual(redecoded.elems[1].content, '这一幕助手好可爱');
console.log('PROTOBUF_ROUNDTRIP_OK');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "PROTOBUF_ROUNDTRIP_OK" in proc.stdout


def test_bridge_registered_before_player_requests() -> None:
    manifest = json.loads((EXT_DIR / "manifest.json").read_text(encoding="utf-8"))
    scripts = {cs["world"]: cs for cs in manifest["content_scripts"]}
    assert scripts["MAIN"]["run_at"] == scripts["ISOLATED"]["run_at"] == "document_start"
    assert scripts["ISOLATED"]["js"] == ["semantic_data.js", "semantic.js", "context.js", "textcnn_runtime.js", "hub_core.js", "shelf.js", "trial.js", "page_shield.js", "content.js"]

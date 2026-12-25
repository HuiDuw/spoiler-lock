"""端侧纯 JS INT8 TextCNN 推理与 Python ONNX 推理一致性及离线扩展打包测试。"""

import json
import shutil
import subprocess
from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
from spoiler_lock.store.temporal_store import TemporalStore

EXT_DIR = PROJECT_ROOT / "extension"


def test_browser_int8_matches_python_onnx_and_zip_bundle(tmp_path: Path) -> None:
    bin_path = EXT_DIR / "assets" / "textcnn_int8.bin"
    meta_path = EXT_DIR / "assets" / "textcnn_meta.json"
    packs_path = EXT_DIR / "assets" / "packs_bundle.json"
    runtime_path = EXT_DIR / "textcnn_runtime.js"
    assert bin_path.exists() and meta_path.exists() and packs_path.exists() and runtime_path.exists()

    # 1. 运行 Python ONNX 版本对比样本
    store = TemporalStore(tmp_path / "cmp.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(store=store, l2_scorer=OnnxDanmakuScorer())

    test_cases = [
        {"id": "t1", "text": "哈哈哈哈中二病犯了"},
        {"id": "t2", "text": "嘟嘟噜！"},
        {"id": "t3", "text": "记住这把伞，后面回来看你会破防的"},
        {"id": "t4", "text": "珍惜现在还在笑着的真由理吧"},
        {"id": "t5", "text": "打工战士其实就是约翰·提托"},
        {"id": "t6", "text": "看完这集对红莉栖好感度拉满"},
        {"id": "t7", "text": "前面有多甜后面就有多刀"},
        {"id": "t8", "text": "二周目泪目，怀表要停了"},
    ]

    import asyncio

    py_res = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=5,
                items=[DanmakuItem(**c) for c in test_cases],
            )
        )
    )
    py_blocked = [d.blocked for d in py_res.decisions]

    # 2. 使用 Node 运行浏览器端侧 INT8 纯 JS 引擎
    node_bin = shutil.which("node")
    assert node_bin is not None
    script = f"""
const fs = require('fs');
const assert = require('assert');
const {{ StandaloneEngine }} = require({json.dumps(runtime_path.as_posix())});

const engine = new StandaloneEngine();
const binBuf = fs.readFileSync({json.dumps(bin_path.as_posix())});
const meta = JSON.parse(fs.readFileSync({json.dumps(meta_path.as_posix())}, 'utf8'));
const packs = JSON.parse(fs.readFileSync({json.dumps(packs_path.as_posix())}, 'utf8'));
engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

const items = {json.dumps(test_cases, ensure_ascii=False)};
const res5 = engine.filterBatchStandalone('steins_gate', 5, items, packs);
const jsBlocked = res5.decisions.map(d => d.blocked);
assert.deepStrictEqual(jsBlocked, {json.dumps(py_blocked)});

// 跨集解锁测试（EP15 放行“打工战士其实就是约翰·提托”）
const res15 = engine.filterBatchStandalone('steins_gate', 15, [{{ id: 't5', text: '打工战士其实就是约翰·提托' }}], packs);
assert.strictEqual(res15.decisions[0].blocked, false);

// 离线伴看问答测试（EP5 绝不泄露未来词）
const qa = engine.answerStandalone('steins_gate', 5, '阿万音铃羽是谁？', packs);
assert(!qa.answer.includes('亲生女儿'));
assert(!qa.answer.includes('2036年'));
console.log('BROWSER_INT8_VERIFIED');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "BROWSER_INT8_VERIFIED" in proc.stdout

    # 3. 校验一键打包 ZIP 体积小于 1 MB
    from scripts.build_extension_zip import build_zip

    zip_file = build_zip(tmp_path / "ext.zip")
    assert zip_file.exists()
    assert zip_file.stat().st_size < 1024 * 1024


def test_extension_zip_is_repeatable_and_excludes_personal_exports(tmp_path):
    import os
    import zipfile

    from scripts.build_extension_zip import build_zip

    source = tmp_path / "extension"
    source.mkdir()
    file = source / "manifest.json"
    file.write_bytes(b"{}")
    for name in ("spoilerlock-list.private (1).json", "spoilerlock-watchlist.private.json",
                 "spoilerlock-corrections.json", "spoilerlock-trial-2026.json"):
        (source / name).write_bytes(b"private")
    first = build_zip(tmp_path / "one.zip", source)
    os.utime(file, (1700000000, 1700000000))
    second = build_zip(tmp_path / "two.zip", source)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as bundle:
        assert bundle.namelist() == ["manifest.json"]
        assert bundle.read("manifest.json") == b"{}"


def test_browser_runtime_edge_cases_and_codepoint_cache_parity() -> None:
    """验证 JS 端对空数组、孤立代理对、超长弹幕、emoji 码点缓存键、负数/NaN 进度与无效 riskMode 的容错。"""
    bin_path = EXT_DIR / "assets" / "textcnn_int8.bin"
    meta_path = EXT_DIR / "assets" / "textcnn_meta.json"
    packs_path = EXT_DIR / "assets" / "packs_bundle.json"
    runtime_path = EXT_DIR / "textcnn_runtime.js"
    node_bin = shutil.which("node")
    assert node_bin is not None

    script = f"""
const fs = require('fs');
const assert = require('assert');
const {{ StandaloneEngine }} = require({json.dumps(runtime_path.as_posix())});

const engine = new StandaloneEngine();
const binBuf = fs.readFileSync({json.dumps(bin_path.as_posix())});
const meta = JSON.parse(fs.readFileSync({json.dumps(meta_path.as_posix())}, 'utf8'));
const packs = JSON.parse(fs.readFileSync({json.dumps(packs_path.as_posix())}, 'utf8'));
engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

// 1. 空数组与畸形输入容错
const emptyRes = engine.filterBatchStandalone('generic', 0, [], packs);
assert.strictEqual(emptyRes.stats.total, 0);
assert.deepStrictEqual(emptyRes.decisions, []);

const malformed = engine.filterBatchStandalone(
  'generic',
  -2,
  [
    null,
    {{ id: 'm1', text: '这段氛围\\ud800好微妙', video_time_sec: NaN }},
    {{ id: 'm2', text: '哈'.repeat(3000), video_time_sec: -5 }},
    {{ id: 'm3', text: '第8集队长退场', video_time_sec: 10 }},
  ],
  packs,
  false,
  -100,
  true,
  'invalid_mode'
);
assert.strictEqual(malformed.episode, 0);
assert.strictEqual(malformed.decisions.length, 4);

// 2. 码点缓存键不劈裂尾部 emoji 代理对
engine.predictions.clear();
const emojiText = '🎭'.repeat(65) + '剧透';
const p1 = engine.predict(emojiText);
assert(!Number.isNaN(p1.confidence));
for (const key of engine.predictions.keys()) {{
  assert(!/[\\uD800-\\uDBFF](?![\\uDC00-\\uDFFF])/.test(key));
}}

// 3. predict 对 null / undefined 安全且返回有效概率分布
const pNull = engine.predict(null);
assert(Number.isFinite(pNull.confidence) && pNull.confidence >= 0 && pNull.confidence <= 1);

// 4. answerStandalone / recapStandalone 拒绝 NaN / 负数集数，且安全忽略无效 positionMs
assert(engine.answerStandalone('steins_gate', NaN, '冈部是谁', packs).answer.includes('确认已看完的集数'));
assert(engine.answerStandalone('steins_gate', -1, '冈部是谁', packs).answer.includes('确认已看完的集数'));
const qaValid = engine.answerStandalone('steins_gate', 5, '冈部伦太郎', packs, NaN);
assert(!qaValid.answer.includes('NaN'));
assert(engine.recapStandalone('steins_gate', 1, NaN, packs).summary.includes('确认已看完的集数'));
assert(engine.recapStandalone('steins_gate', -2, 3, packs, -50).summary.includes('第 1～3 集'));
assert(!engine.recapStandalone('steins_gate', 1, 3, packs, NaN).summary.includes('NaN'));

console.log('BROWSER_EDGE_OK');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert "BROWSER_EDGE_OK" in proc.stdout

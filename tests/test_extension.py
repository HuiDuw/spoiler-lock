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
    assert scripts["ISOLATED"]["js"] == [
        "semantic_data.js", "semantic.js", "context.js", "textcnn_runtime.js", "hub_core.js",
        "shelf.js", "episode_nav.js", "trial.js", "page_shield.js", "content.js",
    ]
    assert "episode_nav.js" not in scripts["MAIN"]["js"]


def test_standalone_qa_alias_and_recap_order_via_node() -> None:
    node_bin = shutil.which("node")
    assert node_bin is not None, "当前环境缺少 node"

    script = r"""
const fs = require('node:fs');
const assert = require('node:assert/strict');
globalThis.SpoilerSemanticData = require('./extension/semantic_data');
globalThis.SpoilerSemantic = require('./extension/semantic');
globalThis.SpoilerContext = require('./extension/context');
const { StandaloneEngine } = require('./extension/textcnn_runtime');

const sg = JSON.parse(fs.readFileSync('./data/packs/steins_gate.json', 'utf8'));
const bundle = { steins_gate: sg };
const engine = new StandaloneEngine();

// 1. 已解锁别名「助手」提问命中含 kurisu 的线索；未解锁别名「闪光的指压师」严格零泄露且无命中
const ansUnlocked = engine.answerStandalone('steins_gate', 5, '助手有什么表现？', bundle);
assert.ok(ansUnlocked.answer.includes('【已解锁角色档案】'));
assert.ok(ansUnlocked.answer.includes('【对应集数线索】'));

const ansFutureAlias = engine.answerStandalone('steins_gate', 5, '闪光的指压师', bundle);
assert.equal(ansFutureAlias.answer, '当前进度没有匹配的已知事实。');
assert.ok(!ansFutureAlias.answer.includes('桐生萌郁'));

// 2. 纯停用字提问不应因「他/是/谁/啊」误召回无关事件
const ansStop = engine.answerStandalone('steins_gate', 5, '他是谁啊？', bundle);
assert.equal(ansStop.answer, '当前进度没有匹配的已知事实。');

// 3. 前情提要应对跨集/毫秒级事实稳定升序排序
const customPack = {
  pack_id: 'recap_order',
  title: '排序测试',
  total_episodes: 3,
  entities: [],
  facts: [
    { id: 'f_late', revealed_at_ep: 2, revealed_at_ms: 20000, summary: '第二集后段事件', entity_ids: [] },
    { id: 'f_ep1', revealed_at_ep: 1, revealed_at_ms: 15000, summary: '第一集事件', entity_ids: [] },
    { id: 'f_early', revealed_at_ep: 2, revealed_at_ms: 5000, summary: '第二集前段事件', entity_ids: [] },
  ],
  foreshadowings: [],
};
const recap = engine.recapStandalone('recap_order', 1, 2, { recap_order: customPack });
const pos1 = recap.summary.indexOf('第一集事件');
const pos2 = recap.summary.indexOf('第二集前段事件');
const pos3 = recap.summary.indexOf('第二集后段事件');
assert.ok(pos1 > 0 && pos1 < pos2 && pos2 < pos3, '前情提要排序有误:\n' + recap.summary);
console.log('STANDALONE_QA_RECAP_OK');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "STANDALONE_QA_RECAP_OK" in proc.stdout


def test_protobuf_codec_malformed_and_64bit_dmid_via_node() -> None:
    node_bin = shutil.which("node")
    assert node_bin is not None, "当前环境缺少 node"

    codec_path = (EXT_DIR / "protobuf_codec.js").as_posix()
    script = f"""
const assert = require('node:assert/strict');
const codec = require({json.dumps(codec_path)});

// 1. 畸形/越界二进制流必须显式抛错，绝不静默截断
const malformedSamples = [
  Uint8Array.from([0x0a, 0x05, 0x08, 0x01]),                 // 截断的 length-delimited 帧
  Uint8Array.from([0x0a, 0x7f, 0x08, 0x01]),                 // 声明长度越界
  Uint8Array.from([0x15, 0x01, 0x02]),                       // 截断的 fixed32 字段
  Uint8Array.from([0x11, 0x01, 0x02, 0x03, 0x04]),           // 截断的 fixed64 字段
  Uint8Array.from([0x16, 0x00]),                             // 非法 wireType=6
  Uint8Array.from([0x00, 0x01]),                             // 非法 0 号 tag
  Uint8Array.from([0x0a, 0x02, 0x00, 0x01]),                 // 内层 DanmakuElem 非法 0 号 tag
  Uint8Array.from([0x08, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x02]), // 第 10 字节超出 uint64 上限
  Uint8Array.from([0x08, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x81, 0x01]), // 11 字节超长 varint
];
for (const sample of malformedSamples) {{
  assert.throws(() => codec.decodeSegReply(sample), /Unexpected EOF|exceeds buffer bounds|Unsupported wireType|Invalid protobuf tag|varint overflow/);
}}

// 2. 64 位无符号最大值 dmid（10 字节 varint）、带 byteOffset 视图与外层未知扩展字段无损保留
const baseBuf = codec.buildTestSegReply([
  {{ id: '18446744073709551615', progressMs: 12000, content: '保留最大64位ID弹幕' }},
  {{ id: '2002', progressMs: 25000, content: '待过滤弹幕' }},
]);
const extraTail = Uint8Array.from([0x10, 0x05, 0x1a, 0x02, 0xaa, 0xbb]);
const combined = new Uint8Array(baseBuf.length + extraTail.length);
combined.set(baseBuf, 0);
combined.set(extraTail, baseBuf.length);

// 构造带非零 byteOffset 的视图验证切片解码
const padded = new Uint8Array(combined.length + 5);
padded.set(combined, 3);
const offsetView = new Uint8Array(padded.buffer, 3, combined.length);

const decoded = codec.decodeSegReply(offsetView);
assert.equal(decoded.elems.length, 2);
assert.equal(decoded.elems[0].id, '18446744073709551615');
assert.equal(decoded.extraChunks.length, 2);

const filtered = codec.encodeSegReply(decoded, new Set([0]));
const redecoded = codec.decodeSegReply(filtered);
assert.equal(redecoded.elems.length, 1);
assert.equal(redecoded.elems[0].id, '18446744073709551615');
assert.equal(redecoded.elems[0].content, '保留最大64位ID弹幕');
assert.equal(redecoded.extraChunks.length, 2);
assert.deepEqual(Array.from(redecoded.extraChunks[0]), [0x10, 0x05]);
assert.deepEqual(Array.from(redecoded.extraChunks[1]), [0x1a, 0x02, 0xaa, 0xbb]);

// 3. 异常超大 progressMs（> MAX_SAFE_INTEGER）安全降级为 0
const hugeProgInner = Uint8Array.from([
  0x08, 0x01,
  0x10, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x01,
  0x3a, 0x03, 0x61, 0x62, 0x63,
]);
const hugeProgReply = new Uint8Array(2 + hugeProgInner.length);
hugeProgReply[0] = 0x0a;
hugeProgReply[1] = hugeProgInner.length;
hugeProgReply.set(hugeProgInner, 2);
const hugeDecoded = codec.decodeSegReply(hugeProgReply);
assert.equal(hugeDecoded.elems.length, 1);
assert.equal(hugeDecoded.elems[0].progressMs, 0);
assert.equal(hugeDecoded.elems[0].content, 'abc');
console.log('PROTOBUF_HARDENED_OK');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "PROTOBUF_HARDENED_OK" in proc.stdout


def test_inject_main_aborted_xhr_clears_pending_filter_via_node() -> None:
    """验证 inject_main.js 中被 abort() 的 XHR 分片请求会即时清理 pending 定时且不回发 APPLIED。"""
    node_bin = shutil.which("node")
    assert node_bin is not None, "当前环境缺少 node"

    codec_path = (EXT_DIR / "protobuf_codec.js").as_posix()
    inject_path = (EXT_DIR / "inject_main.js").as_posix()
    script = f"""
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const codec = require({json.dumps(codec_path)});
const code = fs.readFileSync({json.dumps(inject_path)}, 'utf8');

const segBuf = codec.buildTestSegReply([
  {{ id: '1', progressMs: 1000, content: '第一条测试弹幕' }},
  {{ id: '2', progressMs: 2000, content: '第二条测试弹幕' }},
]);

const posted = [];
const listeners = new Map();
const activeTimers = new Set();
let nextTimerId = 1;

class FakeEvent {{
  constructor(type) {{ this.type = type; }}
  stopImmediatePropagation() {{}}
}}
class FakeProgressEvent extends FakeEvent {{}}

class FakeXHR {{
  constructor() {{
    this._listeners = new Map();
    this.readyState = 0;
    this.status = 0;
    this._resp = null;
  }}
  addEventListener(type, fn) {{
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }}
  dispatchEvent(ev) {{
    for (const fn of this._listeners.get(ev.type) || []) fn.call(this, ev);
  }}
  open() {{}}
  abort() {{}}
  get response() {{ return this._resp; }}
}}

const sandbox = {{
  ArrayBuffer,
  Uint8Array,
  SpoilerLockCodec: codec,
  location: {{ origin: 'https://www.bilibili.com', href: 'https://www.bilibili.com/bangumi/play/ep1' }},
  crypto: {{ randomUUID: () => 'req-fixed-1' }},
  Headers,
  Response,
  URL,
  Event: FakeEvent,
  ProgressEvent: FakeProgressEvent,
  XMLHttpRequest: FakeXHR,
  fetch: async () => ({{ ok: false }}),
  setTimeout: (fn) => {{ const id = nextTimerId++; activeTimers.add(id); return id; }},
  clearTimeout: (id) => {{ activeTimers.delete(id); }},
  addEventListener: (type, fn) => {{
    if (!listeners.has(type)) listeners.set(type, []);
    listeners.get(type).push(fn);
  }},
  postMessage: (msg) => {{ posted.push(msg); }},
}};
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);

const xhr = new sandbox.XMLHttpRequest();
xhr.open('GET', 'https://api.bilibili.com/x/v2/dm/web/seg.so?segment_index=1');
xhr.readyState = 4;
xhr.status = 200;
xhr._resp = segBuf.buffer.slice(segBuf.byteOffset, segBuf.byteOffset + segBuf.byteLength);
xhr.dispatchEvent(new FakeEvent('readystatechange'));

assert.equal(posted.length, 1);
assert.equal(posted[0].type, 'SPOILER_LOCK_FILTER_REQUEST');
assert.equal(activeTimers.size, 1);

// 在隔离世界响应前主动 abort()：应立即清除定时器，后续不再发出 APPLIED
xhr.abort();
assert.equal(activeTimers.size, 0);
assert.equal(posted.some(m => m.type === 'SPOILER_LOCK_APPLIED'), false);
console.log('INJECT_MAIN_ABORT_CLEAN_OK');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert "INJECT_MAIN_ABORT_CLEAN_OK" in proc.stdout


def test_inject_main_fetch_abort_redirect_and_origin_guard_via_node() -> None:
    """验证 fetch AbortSignal 取消清理、重定向 WBI 路径识别与跨源/畸形消息防护。"""
    node_bin = shutil.which("node")
    assert node_bin is not None, "当前环境缺少 node"

    codec_path = (EXT_DIR / "protobuf_codec.js").as_posix()
    inject_path = (EXT_DIR / "inject_main.js").as_posix()
    script = f"""
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const codec = require({json.dumps(codec_path)});
const code = fs.readFileSync({json.dumps(inject_path)}, 'utf8');

const segBuf = codec.buildTestSegReply([
  {{ id: '1', progressMs: 1000, content: '安全弹幕' }},
  {{ id: '2', progressMs: 2000, content: '剧透弹幕' }},
]);

const posted = [];
const listeners = new Map();
const activeTimers = new Set();
let nextTimerId = 1;
let reqSeq = 0;

function makeResponse(url, buf) {{
  const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  return {{
    ok: true,
    status: 200,
    statusText: 'OK',
    url,
    headers: new Headers({{ 'content-type': 'application/octet-stream' }}),
    clone() {{ return {{ arrayBuffer: async () => ab.slice(0) }}; }},
    arrayBuffer: async () => ab.slice(0),
  }};
}}

const sandbox = {{
  ArrayBuffer,
  Uint8Array,
  DOMException,
  AbortController,
  SpoilerLockCodec: codec,
  location: {{ origin: 'https://www.bilibili.com', href: 'https://www.bilibili.com/bangumi/play/ep1' }},
  crypto: {{ randomUUID: () => 'req-' + (++reqSeq) }},
  Headers,
  Response,
  URL,
  Event: class {{ constructor(t) {{ this.type = t; }} stopImmediatePropagation() {{}} }},
  ProgressEvent: class {{ constructor(t) {{ this.type = t; }} stopImmediatePropagation() {{}} }},
  XMLHttpRequest: class {{}},
  fetch: async (input) => {{
    if (String(input).includes('redirect')) {{
      return makeResponse('https://api.bilibili.com/x/v2/dm/wbi/web/seg.so?segment_index=1', segBuf);
    }}
    return makeResponse(String(input), segBuf);
  }},
  setTimeout: () => {{ const id = nextTimerId++; activeTimers.add(id); return id; }},
  clearTimeout: (id) => {{ activeTimers.delete(id); }},
  addEventListener: (type, fn) => {{
    if (!listeners.has(type)) listeners.set(type, []);
    listeners.get(type).push(fn);
  }},
  postMessage: (msg) => {{ posted.push(msg); }},
}};
sandbox.window = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(code, ctx);
const winProxy = vm.runInContext('window', ctx);

(async () => {{
  const emitMsg = (origin, data) => {{
    for (const fn of listeners.get('message') || []) {{
      fn({{ source: winProxy, origin, data }});
    }}
  }};

  // 1. fetch AbortSignal 取消时立即清理 pending 与定时器，不回发 SPOILER_LOCK_APPLIED
  const ac = new AbortController();
  const pAbort = sandbox.fetch('https://api.bilibili.com/x/v2/dm/web/seg.so?segment_index=1', {{ signal: ac.signal }});
  await new Promise(r => setImmediate(r));
  assert.equal(posted.length, 1);
  assert.equal(posted[0].type, 'SPOILER_LOCK_FILTER_REQUEST');
  assert.equal(activeTimers.size, 1);
  ac.abort();
  await assert.rejects(() => pAbort, (err) => err.name === 'AbortError');
  assert.equal(activeTimers.size, 0);
  assert.equal(posted.some(m => m.type === 'SPOILER_LOCK_APPLIED'), false);

  // 2. 重定向至 wbi/seg.so 同样被拦截；跨源结果被忽略；畸形非数组 safeIds/blockedIds 不抛错
  const pRedir = sandbox.fetch('https://api.bilibili.com/redirect-to-dm');
  await new Promise(r => setImmediate(r));
  const reqId = posted[posted.length - 1].requestId;
  emitMsg('https://evil.example', {{
    type: 'SPOILER_LOCK_FILTER_RESULT', requestId: reqId, disabled: true, done: true,
  }});
  assert.equal(activeTimers.size, 1);
  emitMsg('https://www.bilibili.com', {{
    type: 'SPOILER_LOCK_FILTER_RESULT', requestId: reqId, safeIds: 'bad', blockedIds: ['1'], strict: false, done: true,
  }});
  const resp = await pRedir;
  const outBuf = new Uint8Array(await resp.arrayBuffer());
  const decoded = codec.decodeSegReply(outBuf);
  assert.deepEqual(decoded.elems.map(e => e.content), ['安全弹幕']);
  assert.equal(activeTimers.size, 0);

  // 3. 畸形 safeIds 在 strict 默认 true 下保持 fail-closed（隐藏未决项，绝不放行剧透）
  const pStrict = sandbox.fetch('https://api.bilibili.com/x/v2/dm/web/seg.so?segment_index=2');
  await new Promise(r => setImmediate(r));
  const reqId2 = posted[posted.length - 1].requestId;
  emitMsg('https://www.bilibili.com', {{
    type: 'SPOILER_LOCK_FILTER_RESULT', requestId: reqId2, safeIds: 'bad', blockedIds: ['1'], done: true,
  }});
  const respStrict = await pStrict;
  const decodedStrict = codec.decodeSegReply(new Uint8Array(await respStrict.arrayBuffer()));
  assert.deepEqual(decodedStrict.elems.map(e => e.content), []);
  assert.equal(activeTimers.size, 0);
  console.log('INJECT_MAIN_FETCH_GUARD_OK');
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert "INJECT_MAIN_FETCH_GUARD_OK" in proc.stdout


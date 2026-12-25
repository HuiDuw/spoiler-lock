"""Shared semantic data, selective decisions, time-local context and private viewer output."""
import asyncio
import json
import subprocess

from fastapi.testclient import TestClient

from eval.spoilerbench import evaluate, load
from scripts.build_semantic import OUTPUT, SOURCE, render
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.danmaku.semantic import SemanticGuard, _features, _key
from spoiler_lock.schemas import PlotEvent
from spoiler_lock.server.app import create_app


def test_semantic_assets_and_contrastive_replay(tmp_path):
    assert OUTPUT.read_text(encoding="utf8") == render()
    data = json.loads(SOURCE.read_bytes())
    rows = load(PROJECT_ROOT / "eval/semantic_cases.json")
    assert not {row.text for row in rows} & {text for _, _, text in data["prototypes"]}
    phrases = [s for words in data["concepts"].values() for s in words]
    assert len(phrases) == len(set(phrases))
    for _, _, text in data["prototypes"]:
        assert len(_features(_key(text))) >= 3, text
    before = asyncio.run(evaluate(rows, tmp_path / "off.db", semantic=False))
    after = asyncio.run(evaluate(rows, tmp_path / "on.db"))
    assert not before["mismatch_rows"] and not after["mismatch_rows"]
    for work, results in after["by_work"].items():
        for name, scores in results.items():
            baseline = before["by_work"][work][name]
            assert scores["recall"] == 1 > baseline["recall"]
            assert scores["safe_fpr"] <= baseline["safe_fpr"]
            assert not scores["revealed_fpr"]
            assert set(scores["errors"]) <= ({16, 17} if work == "fixture/语义时间轴" else set())


def test_generic_chatter_replay_all_modes(tmp_path):
    rows = load(PROJECT_ROOT / "eval/chatter_cases.json")
    for mode in ("protect", "balanced", "off"):
        replay = asyncio.run(evaluate(rows, tmp_path / f"{mode}.db", risk_mode=mode))
        assert not replay["mismatch_rows"]
        for engines in replay["by_work"].values():
            for metrics in engines.values():
                assert metrics["errors"] == [], (mode, metrics)


def test_chatter_requires_whole_line_and_respects_packs(tmp_path):
    from spoiler_lock.danmaku.semantic import is_chatter
    from spoiler_lock.danmaku.shield import DanmakuShield
    from spoiler_lock.schemas import DanmakuFilterRequest, SpoilerPack
    from spoiler_lock.store.temporal_store import TemporalStore

    # Guard the fast pass as well as the final verdict. No substring exemptions.
    normal = ["大家能不能别发剧透弹幕呀", "第七话星期几播出", "最后这个镜头萌死了", "这里的BGM叫什么"]
    markers = ["第八集他会死", "准备纸巾", "凶手就是队长"]
    mixed = [s for t in normal for marker in markers for s in [t + marker, marker + t]]
    other = ["最后他死了", "下一集笑死了", "最后的笑容", "不要剧透" + "啊" * 50]
    texts = normal + mixed + other
    expected = [True] * len(normal) + [False] * (len(mixed) + len(other))
    assert [is_chatter(t) for t in texts] == expected

    pack = SpoilerPack(pack_id="sample", title="对照", total_episodes=2,
                       spoiler_lexicon=[dict(term="镜头", revealed_at_ep=2)])
    store = TemporalStore(tmp_path / "lexicon.db")
    store.ingest_pack(pack)
    req = DanmakuFilterRequest(pack_id=pack.pack_id, episode=1, items=[dict(text=normal[2])])
    assert asyncio.run(DanmakuShield(store).filter_batch(req)).decisions[0].blocked
    script = """
      const {isChatter} = require('./extension/semantic');
      const {StandaloneEngine} = require('./extension/textcnn_runtime');
      const {texts,pack,items} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
      const engine = new StandaloneEngine();
      const batch = engine.filterBatchStandalone('sample',1,items,{sample:pack},true);
      console.log(JSON.stringify([texts.map(isChatter), batch.decisions[0].blocked]));
    """
    data = dict(texts=texts, pack=pack.model_dump(), items=[r.model_dump() for r in req.items])
    result = subprocess.check_output(["node", "-e", script], cwd=PROJECT_ROOT, input=json.dumps(data).encode())
    assert json.loads(result) == [expected, True]


def test_semantic_abstains_and_has_no_cross_comment_history():
    guard = SemanticGuard(1, [], [], [])
    for text in ["画重点", "下寄", "再刷", "他会不会下寄就亖", "这人不是窝底", "好好看看" + "啊"*17 + "没几集了"]:
        assert guard.check(text, None) is None
    assert guard.check("好好看看小林吧，没几集了", None)[0] == "MILD_HINT"
    assert guard.check("他下·寄就亖", None)[0] == "HARD_SPOILER"
    assert guard.check("我猜他会倒戈", None)[0] == "SAFE"
    assert guard.check("我猜他会倒戈，主角被杀", None) is None


def test_single_subject_context_is_timed_and_unambiguous_on_both_engines():
    event = dict(id="bye", kind="death", groups=[["阿林"], ["死亡"]], entity_ids=["a"], revealed_at_ep=2)
    one = (1000, "阿林离开", ["a"])
    cases = [
        ([one], 1000, "她会领便当", True),
        ([one], 999, "她会领便当", False),
        ([one], 31000, "这人领盒饭", True),
        ([one], 31001, "她会领便当", False),
        ([one], None, "她会领便当", False),
        ([one], 2000, "她会领便当吗", False),
        ([one], 2000, "我去领盒饭", False),
        ([(1000, "阿林谈到了死亡", ["a"])], 2000, "她就是阿林", False),
        ([one, one], 2000, "她会领便当", False),
        ([(1000, "阿林离开", ["a", "b"])], 2000, "她会领便当", False),
        ([(1000, "阿林离开", ["b"])], 2000, "她会领便当", False),
        ([one, (2000, "阿枫离开", ["b"])], 2500, "她会领便当", False),
        ([], 0, "阿林没能活下来", True),
    ]
    payload = []
    for facts, at, text, expected in cases:
        result = SemanticGuard(1, [], [PlotEvent(**event)], facts).check(text, at)
        assert bool(result) == expected
        timeline = [dict(revealed_at_ep=1, revealed_at_ms=ms, summary=s, entity_ids=ids) for ms, s, ids in facts]
        payload.append([dict(total_episodes=2, events=[event], facts=timeline), at, text])
    script = """
      const {StandaloneEngine} = require('./extension/textcnn_runtime');
      const engine = new StandaloneEngine();
      const rows = JSON.parse(require('fs').readFileSync(0,'utf8'));
      console.log(JSON.stringify(rows.map(([p,ms,text]) => engine.filterBatchStandalone(
        'test',1,[{text}],{test:p},true,ms).decisions.some(d=>d.stage==='L2_SEMANTIC' && d.blocked))));
    """
    out = subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, input=json.dumps(payload),
                         capture_output=True, check=True, text=True)
    assert json.loads(out.stdout) == [expected for *_, expected in cases]


def test_semantic_viewer_privacy_and_future_priority(tmp_path):
    settings = Settings(db_path=str(tmp_path / "semantic.db"))
    with TestClient(create_app(settings)) as client:
        texts = ["那封信就是从那里寄来的", "岚舟下集几点更新呀", "下寄就亖", "这封信灯塔"]
        req = dict(pack_id="tide_letters", episode=1, position_ms=9500, items=[dict(text=t) for t in texts])
        body = client.post("/api/danmaku/filter", json=req).json()
        assert body["stats"]["blocked_count"] == body["stats"]["l2_scored_count"] == len(texts)
        assert body["decisions"][0]["stage"] == "L2_SEMANTIC"
        for decision in body["decisions"]:
            assert not decision["text"] and not decision["matched_terms"]
            assert decision["reason"] == "已隐藏可能的剧透"


def test_semantic_edge_cases_and_codepoint_length_parity():
    """验证双端 semantic 对非字符串、非法时间戳及含代理对字符的长度边界 100% 一致。"""
    from spoiler_lock.danmaku.semantic import is_chatter

    assert is_chatter(None) is False  # type: ignore[arg-type]
    # 构造 49 个码点（超出 48 上限）与合法短语的边界，同时测试含非法时间的 scenes
    guard = SemanticGuard(
        1,
        [],
        [PlotEvent(id="e1", kind="death", groups=[["阿林"], ["死亡"]], entity_ids=["a"], revealed_at_ep=2)],
        [(float("nan"), "脏时间", ["a"]), (-100, "负时间", ["a"]), (1000, "阿林离开", ["a"])],
    )
    assert guard.check(None, 2000) is None  # type: ignore[arg-type]
    assert guard.check("她会领便当", float("nan")) is None
    assert guard.check("她会领便当", -500) is None
    assert guard.check("她会领便当", 2000)[0] == "HARD_SPOILER"

    script = """
      const assert = require('assert');
      const sem = require('./extension/semantic');
      assert.strictEqual(sem.isChatter(null), false);
      assert.strictEqual(sem.isChatter('不要剧透' + '啊'.repeat(44)), true);
      assert.strictEqual(sem.isChatter('不要剧透' + '啊'.repeat(45)), false);
      assert.strictEqual(sem.isChatter('不要剧透' + '😀'.repeat(44)), false);
      const guard = sem.createGuard(
        1,
        [],
        [{rule: {id: 'e1', kind: 'death', groups: [['阿林'], ['死亡']], entity_ids: ['a'], revealed_at_ep: 2}}],
        [
          {revealed_at_ep: 1, revealed_at_ms: NaN, summary: '脏时间', entity_ids: ['a']},
          {revealed_at_ep: 1, revealed_at_ms: -100, summary: '负时间', entity_ids: ['a']},
          {revealed_at_ep: 1, revealed_at_ms: 1000, summary: '阿林离开', entity_ids: ['a']},
        ],
        (rule, ep, ms) => rule.revealed_at_ep < ep
      );
      assert.strictEqual(guard(null, 2000), null);
      assert.strictEqual(guard('她会领便当', NaN), null);
      assert.strictEqual(guard('她会领便当', -500), null);
      assert.strictEqual(guard('她会领便当', 2000)?.label, 'HARD_SPOILER');
      console.log('SEMANTIC_EDGE_OK');
    """
    proc = subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    assert "SEMANTIC_EDGE_OK" in proc.stdout

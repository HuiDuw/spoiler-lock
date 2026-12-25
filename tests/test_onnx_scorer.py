"""ONNX 弹幕分类器加载、隐晦剧透泛化与跨集动态翻转单元测试。"""

import json
from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem, SpoilerTerm
from spoiler_lock.store.temporal_store import TemporalStore


def test_onnx_scorer_loaded_and_generalizes(tmp_path: Path) -> None:
    scorer = OnnxDanmakuScorer()
    assert scorer.available is True

    store = TemporalStore(tmp_path / "onnx_test.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(store=store, l2_scorer=scorer)

    import asyncio

    resp = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=5,
                items=[
                    DanmakuItem(id="u1", text="记住这把伞，后面回来看你会破防的"),
                    DanmakuItem(id="u2", text="看完这集对红莉栖好感度拉满"),
                    DanmakuItem(id="u3", text="打工战士其实就是约翰·提托"),
                ],
            )
        )
    )

    assert resp.decisions[0].stage == "L2_ONNX_MODEL"
    assert resp.decisions[0].blocked is True
    assert resp.decisions[1].blocked is False
    assert resp.decisions[2].blocked is True

    # 验证跨集动态翻转（EP15 后“打工战士其实就是约翰·提托”解锁放行）
    resp15 = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=15,
                items=[DanmakuItem(id="u3", text="打工战士其实就是约翰·提托")],
            )
        )
    )
    assert resp15.decisions[0].blocked is False


def test_danmaku_shield_l3_cache_bounded_lru_and_shared_matcher(tmp_path: Path) -> None:
    from spoiler_lock.danmaku.shield import match_future_terms
    from spoiler_lock.schemas import SpoilerTerm

    store = TemporalStore(tmp_path / "lru_test.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(store=store, l3_cache_max_size=3)

    shield._l3_cache_set("k1", ("SAFE", 0.9, "ok"))
    shield._l3_cache_set("k2", ("MILD_HINT", 0.7, "h"))
    shield._l3_cache_set("k3", ("HARD_SPOILER", 0.95, "s"))
    assert shield._l3_cache_get("k1") is not None
    shield._l3_cache_set("k4", ("SAFE", 0.8, "ok4"))

    assert list(shield._l3_cache.keys()) == ["k3", "k1", "k4"]
    assert shield._l3_cache_get("k2") is None

    terms = [
        SpoilerTerm(term="FB", revealed_at_ep=20, category="identity"),
        SpoilerTerm(term="约翰提托真身", revealed_at_ep=14, category="identity"),
    ]
    # 纯 ASCII 短词遵守边界匹配，不误伤 FBX
    hits_safe, _ = match_future_terms("FBX型号显卡太强了", "fbx型号显卡太强了", terms, base_episode=5)
    assert hits_safe == []

    hits_ascii, ep_ascii = match_future_terms("这就是FB的命令", "这就是fb的命令", terms, base_episode=5)
    assert hits_ascii == ["FB"] and ep_ascii == 20

    # 中点拆字词条在共享匹配器下可被准确捕获
    from spoiler_lock.danmaku.shield import normalize_danmaku_text

    cleaned_obf = normalize_danmaku_text("约·翰·提·托·真·身就是她")
    hits_cjk, ep_cjk = match_future_terms(cleaned_obf, cleaned_obf.lower(), terms, base_episode=5)
    assert hits_cjk == ["约翰提托真身"] and ep_cjk == 14

    # 验证 Shield 边界感知匹配：普通英文子串 "afbc" 在 steins_gate EP05 下不被未来词 "FB" 误拦，而独立 "fb" 仍被严格拦截
    import asyncio

    resp_boundary = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=5,
                items=[
                    DanmakuItem(id="b1", text="afbc"),
                    DanmakuItem(id="b2", text="fb"),
                ],
            )
        )
    )
    assert resp_boundary.decisions[0].blocked is False
    assert resp_boundary.decisions[1].blocked is True

    # 验证自定义未来 ASCII 短词 "AT" 下，包含该子串的短安全词 "CHAT" 准确走 L1_FAST_PASS 放行
    from spoiler_lock.schemas import SpoilerPack

    custom_pack = SpoilerPack(
        pack_id="ascii_boundary_pack",
        title="ASCII 边界测试",
        total_episodes=2,
        spoiler_lexicon=[SpoilerTerm(term="AT", revealed_at_ep=2, category="plot")],
    )
    store.ingest_pack(custom_pack)
    resp_custom = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="ascii_boundary_pack",
                episode=1,
                items=[
                    DanmakuItem(id="c1", text="CHAT"),
                    DanmakuItem(id="c2", text="关于AT的线索"),
                ],
            )
        )
    )
    assert resp_custom.decisions[0].blocked is False
    assert resp_custom.decisions[0].stage == "L1_FAST_PASS"
    assert resp_custom.decisions[1].blocked is True


def test_cross_engine_ascii_and_invisible_obfuscation() -> None:
    """验证 Python 与扩展反混淆对 ASCII 拆字、3 连分隔符和变体选择符的 100% 等价处理。"""
    import subprocess
    from spoiler_lock.danmaku.shield import normalize_danmaku_text

    cases = {
        "F·B": "FB",
        "F.B": "FB",
        "Ｆ·Ｂ": "FB",
        "M*4": "M4",
        "R·o·u·n·d·e·r": "Rounder",
        "真···由···理": "真由理",
        "真\ufe0f由\ufe0f理": "真由理",
        "学\u034f姐\u034f掉\u034f头": "学姐掉头",
        "1.048596": "1.048596",
        "Mr. Braun": "Mr. Braun",
        "v1.0.48": "v1.0.48",
        "学★姐★掉★头": "学姐掉头",
        "真#由#理#遇#害": "真由理遇害",
        "F★B": "FB",
        "笑♥死♥我♥了": "笑死我了",
    }
    for raw, expected in cases.items():
        assert normalize_danmaku_text(raw) == expected

    # Node 端文本规范化结果与 Python 完全一致
    js_script = f"""
    const fs = require('node:fs');
    const vm = require('node:vm');
    const code = fs.readFileSync('extension/textcnn_runtime.js', 'utf-8');
    const context = {{ globalThis: {{}} }};
    context.globalThis = context;
    context.SpoilerContext = require('./extension/context');
    context.SpoilerSemantic = require('./extension/semantic');
    vm.runInNewContext(code, context);
    const fnMatch = code.match(/function normalizeDanmakuText\\(raw\\)\\s*\\{{[\\s\\S]*?\\n  \\}}/);
    const normalizeFn = vm.runInNewContext('(' + fnMatch[0] + ')');
    const pairs = {json.dumps(cases, ensure_ascii=False)};
    for (const [raw, expected] of Object.entries(pairs)) {{
      if (normalizeFn(raw) !== expected) {{
        throw new Error(`Mismatch for ${{raw}}: got ${{normalizeFn(raw)}} vs ${{expected}}`);
      }}
    }}
    """
    subprocess.run(["node", "-e", js_script], cwd=PROJECT_ROOT, check=True)


def test_onnx_scorer_lru_prediction_cache_and_episode_isolation(monkeypatch) -> None:
    """验证 OnnxDanmakuScorer 有界 LRU 预测缓存命中、容量驱逐及跨集时间切片隔离。"""
    scorer = OnnxDanmakuScorer(pred_cache_size=2)
    assert scorer.available

    call_count = 0
    orig_forward = scorer._forward_int8

    def counted_forward(text: str):
        nonlocal call_count
        call_count += 1
        return orig_forward(text)

    monkeypatch.setattr(scorer, "_forward_int8", counted_forward)

    # 1. 相同文本二次评分命中模型缓存，forward 只调用一次；不同大小写复用同一键
    lbl1, conf1, _, _ = scorer.score("今天天气真不错呀啊", 1, [], "generic")
    lbl2, conf2, _, _ = scorer.score("今天天气真不错呀啊", 2, [], "generic")
    assert (lbl1, conf1) == (lbl2, conf2)
    assert call_count == 1

    # 2. 容量为 2 的 LRU 驱逐：再插入 2 条不同文本会驱逐最早一条
    scorer.score("第一条全新短句测试", 1, [], "generic")
    scorer.score("第二条全新短句测试", 1, [], "generic")
    assert call_count == 3
    assert len(scorer._pred_cache) == 2

    scorer.score("今天天气真不错呀啊", 1, [], "generic")
    assert call_count == 4

    # 3. 不同 episode 下的未来词动态翻转不被缓存污染
    future = [SpoilerTerm(term="神秘黑手代号", revealed_at_ep=5, category="plot")]
    blocked_ep2 = scorer.score("神秘黑手代号真可怕", 2, future, "steins_gate")
    assert blocked_ep2[0] == "HARD_SPOILER"
    allowed_ep6 = scorer.score("神秘黑手代号真可怕", 6, [], "steins_gate")
    assert allowed_ep6[0] != "HARD_SPOILER" or "未来剧透词" not in allowed_ep6[2]


def test_danmaku_shield_l3_review_json_parsing_and_no_error_cache_poisoning(tmp_path: Path, monkeypatch) -> None:
    """验证 L3 模型严格解析 JSON label（不被 reason 子串误导）且异常时不污染缓存。"""
    import asyncio
    from spoiler_lock.config import Settings
    from spoiler_lock.danmaku.shield import L2ModelScorer

    class _GrayL2(L2ModelScorer):
        def score(self, text, episode, future_terms, pack_id="generic"):
            return ("SAFE", 0.55, "L2 灰区样本", [])

    store = TemporalStore(tmp_path / "l3_review.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(
        store=store,
        settings=Settings(llm_mode="openai", api_base="http://127.0.0.1:11434/v1", api_key=""),
        l2_scorer=_GrayL2(),
    )

    # 1. 模型返回 SAFE JSON，即使 reason 里出现 "HARD_SPOILER" 字样也不得误判
    async def _fake_safe(*_a, **_kw):
        return '```json\n{"label": "SAFE", "reason": "日常吐槽，并非 HARD_SPOILER"}\n```'

    monkeypatch.setattr(shield.llm, "_call_openai_compatible", _fake_safe)
    resp_ok = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=3,
                use_llm_l3=True,
                items=[DanmakuItem(id="g1", text="这段氛围好微妙啊")],
            )
        )
    )
    assert resp_ok.decisions[0].label == "SAFE"
    assert resp_ok.decisions[0].blocked is False
    assert resp_ok.decisions[0].stage == "L3_LLM_REVIEW"
    assert len(shield._l3_cache) == 1

    # 2. L3 请求抛出异常时，回退 L2 原判且绝不写入 _l3_cache
    async def _fake_fail(*_a, **_kw):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(shield.llm, "_call_openai_compatible", _fake_fail)
    resp_err = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=3,
                use_llm_l3=True,
                items=[DanmakuItem(id="g2", text="另一条灰区测试弹幕")],
            )
        )
    )
    assert resp_err.decisions[0].stage == "L2_LOCAL_SCORER"
    assert resp_err.decisions[0].label == "SAFE"
    assert len(shield._l3_cache) == 1


def test_benchmark_python_int8_bypasses_pred_cache(monkeypatch) -> None:
    """验证基准脚本 _benchmark_python_int8 关闭预测缓存，预热与重复样本均真实执行推理。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "generate_benchmark_summary",
        PROJECT_ROOT / "scripts" / "generate_benchmark_summary.py",
    )
    assert spec is not None and spec.loader is not None
    bench_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench_mod)

    orig_forward = OnnxDanmakuScorer._forward_int8
    calls = 0

    def _counting_forward(self, text: str):
        nonlocal calls
        calls += 1
        return orig_forward(self, text)

    monkeypatch.setattr(OnnxDanmakuScorer, "_forward_int8", _counting_forward)
    sample_texts = [f"这一段剧情伏笔味道好重第{i % 4}句" for i in range(12)]
    res = bench_mod._benchmark_python_int8(sample_texts)

    assert res["python_samples"] == 12
    assert calls == len(sample_texts[:10]) + len(sample_texts)


def test_onnx_gemm_parity_and_malformed_inputs(tmp_path: Path) -> None:
    """验证 BLAS GEMM 与原 einsum 前向误差极小，且超长/孤立代理对/畸形进度/无效 risk_mode 均安全容错。"""
    import asyncio
    import numpy as np

    scorer = OnnxDanmakuScorer(pred_cache_size=0)
    assert scorer.available and scorer._int8_weights is not None

    samples = [
        "",
        "哈哈哈哈",
        "İ" * 20 + "后面的结局太刀了",
        "记住这把伞，后面回来看你会破防的",
        "🎭" * 40 + "后面的真凶就是她",
        "超长测试" * 600,
    ]
    for text in samples:
        # 与旧版 einsum 公式对照验证数值完全等价
        ids = scorer._encode(text)[0]
        emb_table = scorer._int8_weights["embedding.weight"]
        length = min(len(text.lower()), scorer._max_len)
        parts = []
        for idx in range(3):
            w = scorer._int8_weights[f"convs.{idx}.weight"]
            b = scorer._int8_weights[f"convs.{idx}.bias"]
            k = w.shape[2]
            eff_len = min(scorer._max_len, length + k)
            emb = emb_table[ids[:eff_len]]
            windows = np.lib.stride_tricks.sliding_window_view(emb, k, axis=0)
            conv_out = np.einsum("wdk,cdk->wc", windows, w) + b
            parts.append(np.maximum(0.0, conv_out.max(axis=0)))
        feat = np.concatenate(parts)
        ref_logits = scorer._int8_weights["fc.weight"] @ feat + scorer._int8_weights["fc.bias"]
        actual_logits = scorer._forward_int8(text)
        assert np.allclose(actual_logits, ref_logits, rtol=1e-10, atol=1e-10), text

    # 孤立代理对在 L3 缓存键计算与批量过滤中均不得触发 UnicodeEncodeError
    lone = "这段氛围\ud800好微妙"
    key = DanmakuShield._cache_key("steins_gate", 3, lone)
    assert len(key) == 40

    store = TemporalStore(tmp_path / "edge.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(store=store, l2_scorer=scorer)

    # 通过 model_construct 绕过 Pydantic 校验，实测核心引擎对畸形输入的容错
    malformed_req = DanmakuFilterRequest.model_construct(
        pack_id="generic",
        episode=-3,
        position_ms=-100,
        items=[
            DanmakuItem.model_construct(id="e1", text=lone, video_time_sec=float("nan")),
            DanmakuItem.model_construct(id="e2", text="哈" * 3000, video_time_sec=-5.0),
            DanmakuItem.model_construct(id="e3", text="这集真好看", video_time_sec=float("inf")),
        ],
        use_llm_l3=False,
        use_context=True,
        use_history=True,
        risk_mode="invalid_mode",
    )
    resp = asyncio.run(shield.filter_batch(malformed_req))
    assert resp.episode == 0
    assert resp.position_ms is None
    assert len(resp.decisions) == 3

    # 空 items 数组也能安全返回全 0 统计
    empty_req = DanmakuFilterRequest.model_construct(
        pack_id="steins_gate",
        episode=5,
        position_ms=None,
        items=[],
        use_llm_l3=False,
        use_context=True,
        use_history=False,
        risk_mode="protect",
    )
    empty_resp = asyncio.run(shield.filter_batch(empty_req))
    assert empty_resp.stats.total == 0
    assert empty_resp.decisions == []

    # 非字符串 / 孤立代理对 / 土耳其变长小写字符在归一化与评分中不崩溃
    from spoiler_lock.danmaku.shield import normalize_danmaku_text

    assert normalize_danmaku_text(None) == ""  # type: ignore[arg-type]
    assert scorer.score("İ" * 10 + "后面会死", 1, [], "generic")[0] in {"SAFE", "MILD_HINT", "HARD_SPOILER"}




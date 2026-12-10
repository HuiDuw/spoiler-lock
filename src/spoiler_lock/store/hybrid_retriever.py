"""时间预过滤 Hybrid Search（BM25 + 语义向量 + RRF 倒数排名融合）。"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Iterable

import numpy as np

# 跨词语义概念锚点词典：把口语化描述映射到剧情核心概念，解决纯字面 BM25 跨词召回盲区
_SEMANTIC_CONCEPT_CLUSTERS: list[tuple[str, tuple[str, ...]]] = [
    ("concept_moeka_sms", ("发短信", "手机依赖", "短信交流", "抱手机", "低头族", "自由编辑", "桐生萌郁", "萌郁", "找手机", "孤僻女性", "孤僻女子", "手机文字", "手机短信")),
    ("concept_suzuha_bike", ("打工妹", "一楼打工", "山地车", "打工战士", "阿万音铃羽", "铃羽", "显像管工房")),
    ("concept_tennouji_crt", ("暴躁房东", "大叔", "显像管老板", "显像管店长", "天王寺裕吾", "店长", "独生女", "绹", "大显像管工房")),
    ("concept_kurisu_genius", ("天才美少女", "脑科学论文", "科学杂志", "血泊复活", "牧濑红莉栖", "红莉栖", "助手")),
    ("concept_mayuri_maid", ("青梅竹马", "嘟嘟噜", "炸鸡块", "女仆咖啡", "椎名真由理", "真由理", "人质")),
    ("concept_daru_hacker", ("胖宅黑客", "超级黑客", "破译网络", "桥田至", "桶子", "矮个子黑客", "凝胶香蕉", "电话微波炉")),
    ("concept_beatrice_lib", ("双马尾金发", "禁书库", "碧翠丝", "贝蒂", "双子入驻")),
    ("concept_ibn_retro", ("老式电脑", "复古电脑", "破译编程语言", "IBN 5100", "5100", "柳林神社")),
    ("concept_kyubey_pet", ("白色萌宠", "外星生物", "签订契约", "丘比", "QB", "神秘生物")),
    ("concept_homura_transfer", ("黑长直转学生", "神秘转学生", "阻拦签约", "晓美焰", "小焰")),
    ("concept_mami_senior", ("优雅学姐", "爱喝红茶", "三年级前辈", "喝红茶", "巴麻美", "麻美")),
    ("concept_rem_maid", ("蓝发妹妹", "双胞胎女仆", "态度冷漠", "蕾姆", "鬼族", "铁链锤子", "流星锤")),
    ("concept_subaru_return", ("便利店穿越", "普通高中生", "死后重来", "菜月昴", "死亡回归", "486")),
    ("concept_emilia_elf", ("银发半精灵", "大精灵帕克", "王选候选人", "艾米莉亚", "EMT")),
]

_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,3}")


class LocalSemanticEmbedder:
    """轻量零外部模型依赖的中文语义向量编码器（128 维确定性特征投影 + 概念锚点扩展）。"""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim

    def _expand_concepts(self, text: str) -> list[str]:
        lowered = text.lower()
        concepts: list[str] = []
        for cid, triggers in _SEMANTIC_CONCEPT_CLUSTERS:
            if any(t.lower() in lowered for t in triggers):
                concepts.append(cid)
        return concepts

    def embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        cleaned = text.lower()
        tokens = _TOKEN_RE.findall(cleaned)
        # 加入字符 2-gram 与概念锚点
        ngrams: list[str] = list(tokens)
        cjk_only = "".join(re.findall(r"[\u4e00-\u9fff]+", cleaned))
        for i in range(max(0, len(cjk_only) - 1)):
            ngrams.append(cjk_only[i : i + 2])

        concepts = self._expand_concepts(cleaned)
        weighted_items: list[tuple[str, float]] = [(tok, 1.0) for tok in ngrams]
        weighted_items.extend((c, 5.0) for c in concepts)

        for token, weight in weighted_items:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            h1 = int.from_bytes(digest[:4], "little")
            h2 = int.from_bytes(digest[4:], "little")
            idx = h1 % self.dim
            sign = 1.0 if (h2 & 1) == 0 else -1.0
            vec[idx] += sign * weight

        norm = float(np.linalg.norm(vec))
        if norm > 1e-9:
            vec /= norm
        return vec


def reciprocal_rank_fusion(
    ranked_lists: Iterable[list[str]],
    k: int = 60,
) -> dict[str, float]:
    """计算多路召回结果的 RRF（Reciprocal Rank Fusion）融合得分。"""
    scores: Counter[str] = Counter()
    for doc_ids in ranked_lists:
        for rank, doc_id in enumerate(doc_ids, start=1):
            scores[doc_id] += 1.0 / (k + rank)
    return dict(scores)

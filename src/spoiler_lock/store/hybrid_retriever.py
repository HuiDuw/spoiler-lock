"""时间预过滤 Hybrid Search（BM25 + 语义向量 + RRF 倒数排名融合）。"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from typing import Callable, Iterable
from urllib.parse import urlparse

import httpx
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
    # 扩展热门 Knowledge Hub 作品口语化概念锚点
    ("concept_frieren_elf", ("精灵魔法使", "千岁精灵", "白毛精灵", "葬送的芙莉莲", "芙莉莲", "流星雨", "勇者辛美尔", "辛美尔", "菲伦")),
    ("concept_link_click_photo", ("时光照相馆", "拍手进照片", "附身照片", "照片十二小时", "程小时", "陆光", "乔苓", "红眼")),
    ("concept_summertime_shadow", ("日都岛", "影子病", "溺水葬礼", "死亡回溯", "网代慎平", "小舟潮", "影子潮", "南方日鹤")),
    ("concept_oshinoko_idol", ("转生龙凤胎", "妇产科医生转生", "B小町", "侧写女演员", "星野爱", "阿库亚", "露比", "黑川茜")),
    ("concept_bocchi_band", ("社恐吉他手", "纸箱吉他", "粉毛社恐", "结束乐队", "后藤一里", "波奇酱", "伊地知虹夏")),
    ("concept_chainsaw_devil", ("电锯恶魔", "波奇塔", "公安对魔", "电次", "玛奇玛", "早川秋", "帕瓦")),
    ("concept_deathnote_kira", ("黑色笔记本", "写名字就会死", "基拉", "夜神月", "琉克", "死神笔记本")),
    ("concept_jjk_shibuya", ("涩谷事变", "无量空处", "狱门疆", "五条悟", "夏油杰", "虎杖悠仁", "伏黑惠")),
    ("concept_eighty_six", ("先锋战队", "送葬者", "鲜血女王", "黑羊", "无人军团", "齐亚德联邦", "辛", "蕾娜", "86")),
    ("concept_code_geass", ("黑色骑士团", "反叛的鲁路修", "鲁路修", "zero", "geass", "朱雀", "c.c.", "布里塔尼亚")),
]

_CONCEPT_TRIGGER_MAP: dict[str, tuple[str, ...]] = {}
_raw_triggers: dict[str, list[str]] = defaultdict(list)
for _cid, _triggers in _SEMANTIC_CONCEPT_CLUSTERS:
    for _t in _triggers:
        _k = _t.lower()
        if _cid not in _raw_triggers[_k]:
            _raw_triggers[_k].append(_cid)
_CONCEPT_TRIGGER_MAP = {k: tuple(v) for k, v in _raw_triggers.items()}


def _build_concept_pattern(triggers: Iterable[str]) -> re.Pattern[str]:
    """按长度降序编译概念簇触发词单次联合正则，对纯 ASCII 词条施加边界隔离。"""
    parts: list[str] = []
    for term in sorted(triggers, key=len, reverse=True):
        esc = re.escape(term)
        if re.fullmatch(r"[a-z0-9_]+", term):
            esc = rf"(?<![a-z0-9_]){esc}(?![a-z0-9_])"
        parts.append(esc)
    return re.compile("|".join(parts))


_CONCEPT_TRIGGER_RE = _build_concept_pattern(_CONCEPT_TRIGGER_MAP)
_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,3}")


class LocalSemanticEmbedder:
    """轻量零外部模型依赖的中文语义向量编码器（128 维确定性特征投影 + 概念锚点扩展）。"""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim
        self.model_key = f"local_hash_{dim}"

    def _expand_concepts(self, text: str) -> list[str]:
        seen: dict[str, None] = {}
        for m in _CONCEPT_TRIGGER_RE.finditer(text.lower()):
            for cid in _CONCEPT_TRIGGER_MAP[m.group(0)]:
                seen[cid] = None
        return list(seen)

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

    def embed_batch(self, texts: list[str]) -> list[np.ndarray]:
        return [self.embed(t) for t in texts]


class OpenAICompatibleEmbedder:
    """OpenAI `/embeddings` 兼容的真实稠密向量编码器，失败时安全降级本地语义向量。"""

    def __init__(
        self,
        api_base: str,
        api_key: str,
        model: str,
        timeout: float = 15.0,
        fallback: LocalSemanticEmbedder | None = None,
        client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        self.api_base = (api_base or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model
        self.timeout = timeout
        self.fallback = fallback or LocalSemanticEmbedder()
        self._client_factory = client_factory
        self.model_key = f"openai:{model}"
        self.using_fallback = False

    def _post_embeddings(self, texts: list[str]) -> list[np.ndarray]:
        hostname = (urlparse(self.api_base).hostname or "").lower()
        if not self.api_base or (
            not self.api_key.strip()
            and hostname not in {"127.0.0.1", "localhost", "::1"}
        ):
            raise ValueError("Embedding API 未配置")

        url = f"{self.api_base}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key or 'ollama'}",
            "Content-Type": "application/json",
        }
        payload = {"model": self.model, "input": texts}
        client = (
            self._client_factory()
            if self._client_factory is not None
            else httpx.Client(timeout=self.timeout)
        )
        with client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        items = sorted(body["data"], key=lambda x: x["index"])
        if len(items) != len(texts):
            raise ValueError("Embedding 返回数量不匹配")
        vectors: list[np.ndarray] = []
        for item in items:
            vec = np.asarray(item["embedding"], dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            if norm > 1e-9:
                vec = vec / norm
            vectors.append(vec)
        return vectors

    def embed(self, text: str) -> np.ndarray:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        try:
            vecs = self._post_embeddings(texts)
            self.using_fallback = False
            return vecs
        except Exception:
            self.using_fallback = True
            return self.fallback.embed_batch(texts)


def build_embedder(settings=None):
    """根据配置构建本地或兼容 OpenAI `/embeddings` 的语义编码器。"""
    if settings is not None and getattr(settings, "embedding_mode", "local") == "openai":
        base = getattr(settings, "embedding_api_base", "") or getattr(settings, "api_base", "")
        key = getattr(settings, "embedding_api_key", "") or getattr(settings, "api_key", "")
        model = getattr(settings, "embedding_model", "") or "BAAI/bge-m3"
        return OpenAICompatibleEmbedder(api_base=base, api_key=key, model=model)
    return LocalSemanticEmbedder()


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

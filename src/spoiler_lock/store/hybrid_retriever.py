"""时间预过滤 Hybrid Search（BM25 + 语义向量 + RRF 倒数排名融合）。"""

from __future__ import annotations

import hashlib
import ipaddress
import math
import os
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
    # 扩展热门 Knowledge Hub 作品细粒度事件/角色语义概念锚点（避免整作品单一大桶冲淡单集区分度）
    ("concept_frieren_hero", ("千岁精灵", "白毛精灵", "流星雨", "辛美尔", "葬送的芙莉莲")),
    ("concept_frieren_fern", ("紫发徒弟", "菲伦", "海塔", "托付", "收留")),
    ("concept_frieren_stark", ("红发战士", "修塔尔克", "屠龙", "守在村外的龙")),
    ("concept_link_click_photo", ("时光照相馆", "拍手进照片", "附身照片", "照片十二小时", "程小时", "陆光", "乔苓", "红眼")),
    ("concept_summertime_loop", ("日都岛", "溺水葬礼", "死亡回溯", "回溯", "轮渡", "网代慎平", "小舟潮")),
    ("concept_summertime_shadow", ("影子病", "影子怪物", "复刻本体记忆", "扫描本体", "替换身份", "替换岛民", "南方日鹤", "影子潮")),
    ("concept_oshinoko_reborn", ("转生龙凤胎", "妇产科医生", "转生", "双胞胎兄妹", "传奇偶像", "偶像秘孕", "星野爱", "阿库亚", "露比")),
    ("concept_oshinoko_akane", ("侧写女演员", "演技派少女", "黑川茜", "跳桥", "坠桥", "恶意剪辑", "网暴", "复刻", "模仿出偶像")),
    ("concept_bocchi_debut", ("社恐粉毛", "社恐吉他手", "纸箱吉他", "下北泽", "STARRY", "登台", "登箱演出", "拉进", "缺少吉他手")),
    ("concept_bocchi_solo", ("台风夜", "暴雨台风", "吉他英雄", "即兴独奏", "即兴吉他", "solo", "力挽狂澜", "救场了吗", "纽带乐队")),
    ("concept_csm_denji", ("电锯恶魔", "波奇塔", "公安对魔", "电次", "早川秋", "特异四课", "同居", "帕瓦")),
    ("concept_csm_makima_kyoto", ("红发长官", "长官", "京都神社", "京都高地神社", "念姓氏", "喊出敌方姓氏", "隔空碾压", "远程碾压", "玛奇玛")),
    ("concept_dn_broadcast", ("假直播侦探", "死刑犯替身", "假冒自己", "电视宣战", "关东地区")),
    ("concept_dn_confinement", ("监禁清空记忆", "主动进监牢", "请求监禁", "埋藏笔记", "放弃所有权", "抹去基拉记忆", "清空记忆")),
    ("concept_jjk_shibuya", ("涩谷事变", "无量空处", "狱门疆", "五条悟", "夏油杰", "虎杖悠仁", "伏黑惠", "额头缝线", "冒牌旧友", "寄生大脑", "被困强者", "一级术师")),
    ("concept_eighty_six", ("先锋战队", "送葬者", "鲜血女王", "黑羊", "无人军团", "齐亚德联邦", "辛", "蕾娜", "86", "共和军指挥官", "管制官", "大脑结构", "先走一步", "纸条", "首都少佐")),
    ("concept_code_geass", ("黑色骑士团", "反叛的鲁路修", "鲁路修", "zero", "geass", "朱雀", "c.c.", "布里塔尼亚", "绿发神秘少女", "绝对服从", "假面", "劫持囚车", "日本特区")),
    ("concept_oddtaxi_driver", ("海象出租车", "出租车司机", "小户川", "失踪女高中生", "失踪少女", "三矢雪")),
    ("concept_oddtaxi_gacha", ("抽卡暴走", "稀有角色", "路怒上班族", "田中", "追踪", "阴沟")),
    ("concept_mygo_breakup", ("雨夜退团", "丰川祥子", "祥子", "CRYCHIC", "崩盘", "散伙")),
    ("concept_mygo_haruhikage", ("春日影", "老歌", "原团队歌曲", "贝斯手破防", "长崎爽世", "爽世", "情绪彻底失控")),
    ("concept_made_in_abyss", ("探窟少女", "白笛", "阿比斯深坑", "阿比斯之底", "莉可", "雷格", "莱莎", "毛茸茸生物", "娜娜奇", "穿山兽", "米蒂")),
    ("concept_heavenly_delusion", ("废土护卫", "寻找乐园", "高墙学校", "封闭学园", "食人妖物", "真流", "斩子", "天国大魔境")),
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
    """按长度降序编译概念簇触发词单次联合正则，对首尾 ASCII 字符施加独立边界隔离。"""
    parts: list[str] = []
    for raw_term in sorted(triggers, key=len, reverse=True):
        term = raw_term.lower()
        if not term:
            continue
        esc = re.escape(term)
        if re.match(r"^[a-z0-9_]", term):
            esc = r"(?<![a-z0-9_])" + esc
        if re.search(r"[a-z0-9_]$", term):
            esc = esc + r"(?![a-z0-9_])"
        parts.append(esc)
    return re.compile("|".join(parts), re.IGNORECASE)


_CONCEPT_TRIGGER_RE = _build_concept_pattern(_CONCEPT_TRIGGER_MAP)
_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,3}")


class LocalSemanticEmbedder:
    """轻量零外部模型依赖的中文语义向量编码器（128 维确定性特征投影 + 概念锚点扩展）。"""

    def __init__(self, dim: int = 128) -> None:
        if dim <= 0:
            raise ValueError("嵌入维度必须为正整数")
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
        try:
            parsed = urlparse(self.api_base)
        except ValueError as exc:
            raise ValueError("Embedding API 地址格式无效") from exc
        hostname = (parsed.hostname or "").lower()
        host_clean = hostname.strip("[]")
        is_forbidden_ip = False
        if host_clean and host_clean not in {"localhost", "127.0.0.1", "::1"}:
            try:
                ip = ipaddress.ip_address(host_clean)
                if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                    ip = ip.ipv4_mapped
                is_forbidden_ip = (not ip.is_loopback) and (
                    ip.is_private
                    or ip.is_link_local
                    or ip.is_reserved
                    or ip.is_multicast
                    or ip.is_unspecified
                )
            except ValueError:
                is_forbidden_ip = False
        allow_private = os.getenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", "").strip().lower() in {"1", "true", "yes"}
        if (
            not self.api_base
            or parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username
            or parsed.password
            or (is_forbidden_ip and not allow_private)
            or (
                not self.api_key.strip()
                and hostname not in {"127.0.0.1", "localhost", "::1"}
            )
        ):
            raise ValueError("Embedding API 未配置")

        url = f"{self.api_base}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key.strip() or 'ollama'}",
            "Content-Type": "application/json",
        }
        payload = {"model": self.model, "input": texts}
        client = (
            self._client_factory()
            if self._client_factory is not None
            else httpx.Client(timeout=self.timeout, follow_redirects=False)
        )
        with client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        raw_data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(raw_data, list):
            raise ValueError("Embedding 响应缺少 data 列表")
        items = sorted(raw_data, key=lambda x: x["index"])
        if len(items) != len(texts) or [item["index"] for item in items] != list(range(len(texts))):
            raise ValueError("Embedding 返回数量或索引不匹配")
        vectors: list[np.ndarray] = []
        expected_dim: int | None = None
        for item in items:
            vec = np.asarray(item["embedding"], dtype=np.float32)
            if vec.ndim != 1 or vec.size == 0 or not np.all(np.isfinite(vec)):
                raise ValueError("Embedding 向量格式非法或包含非有限值")
            if expected_dim is None:
                expected_dim = int(vec.shape[0])
            elif vec.shape[0] != expected_dim:
                raise ValueError("Embedding 批次向量维度不一致")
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
    """计算多路召回结果的 RRF（Reciprocal Rank Fusion）融合得分，并对单路重复项去重。"""
    if k < 0:
        raise ValueError("RRF 平滑参数 k 不能为负数")
    scores: Counter[str] = Counter()
    for doc_ids in ranked_lists:
        seen: set[str] = set()
        for doc_id in doc_ids:
            if doc_id in seen:
                continue
            seen.add(doc_id)
            scores[doc_id] += 1.0 / (k + len(seen))
    return dict(scores)

"""大模型客户端抽象：支持 OpenAI 兼容协议与零成本离线 Mock / 违规模拟模式。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import os
import ipaddress
from typing import Callable
from urllib.parse import urlparse

import httpx

from spoiler_lock.config import Settings
from spoiler_lock.schemas import RetrievedFactItem, RuntimeLLMConfig


_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def is_local_api_base(api_base: str) -> bool:
    """严格判断 API 基址是否为本地回环主机（127.0.0.1 / localhost / ::1）。"""
    try:
        parsed = urlparse((api_base or "").strip())
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and (parsed.hostname or "").lower() in {
        "127.0.0.1",
        "localhost",
        "::1",
    }


def _is_forbidden_ip_literal(hostname: str) -> bool:
    """拦截非回环的私网、链路本地、云元数据、未指定及保留 IP 字面量（防 SSRF）。"""
    host = (hostname or "").strip().strip("[]").lower()
    if not host:
        return True
    if host in {"localhost", "127.0.0.1", "::1"}:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return False
    return (
        ip.is_private
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _allow_private_llm_url() -> bool:
    return os.getenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", "").strip().lower() in {"1", "true", "yes"}


def _origin_tuple(api_base: str) -> tuple[str, str, int | None] | None:
    """提取 API 基址的同源三元组 (scheme, hostname, port)，用于防止跨源密钥泄漏。"""
    try:
        parsed = urlparse((api_base or "").strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    default_port = 443 if parsed.scheme == "https" else 80
    return (parsed.scheme.lower(), parsed.hostname.lower(), parsed.port or default_port)


def _parse_retry_after(header_value: str | None) -> float | None:
    """解析 RFC 9110 Retry-After 头（支持秒数与 HTTP-date），钳位至 [0, 5.0] 秒。"""
    if header_value is None:
        return None
    raw = header_value.strip()
    if not raw:
        return None
    try:
        parsed_delay = float(raw)
        if math.isfinite(parsed_delay) and parsed_delay >= 0:
            return min(parsed_delay, 5.0)
        return None
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(raw)
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        delta = (target - datetime.now(timezone.utc)).total_seconds()
        if math.isfinite(delta):
            return min(max(0.0, delta), 5.0)
    except (TypeError, ValueError):
        return None
    return None


class LLMClient:
    """统一的大模型调用封装（OpenAI 兼容连接池 + 瞬态重试 + 离线演示 Mock）。"""

    def __init__(
        self,
        settings: Settings,
        *,
        max_retries: int = 1,
        retry_backoff_sec: float = 0.25,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self.settings = settings
        self._max_retries = max(0, int(max_retries))
        self._retry_backoff_sec = max(0.0, float(retry_backoff_sec))
        self._client_factory = client_factory
        self._client: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    def _get_client(self) -> httpx.AsyncClient:
        """获取或新建绑定当前事件循环的持久化 AsyncClient 连接池。"""
        loop = asyncio.get_running_loop()
        if self._client is not None and not self._client.is_closed and self._client_loop is loop:
            return self._client
        # 旧客户端若绑定已失效或不同的事件循环，主动释放引用避免泄漏
        old_client = self._client
        old_loop = self._client_loop
        if old_client is not None and not old_client.is_closed and old_loop is loop:
            loop.create_task(old_client.aclose())
        timeout = max(1.0, float(self.settings.request_timeout))
        client = (
            self._client_factory()
            if self._client_factory is not None
            else httpx.AsyncClient(timeout=timeout, follow_redirects=False)
        )
        self._client = client
        self._client_loop = loop
        return client

    async def aclose(self) -> None:
        """优雅关闭内部复用的 HTTP 连接池。"""
        client = self._client
        client_loop = self._client_loop
        self._client = None
        self._client_loop = None
        if client is None or client.is_closed:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if client_loop is None or running is client_loop:
            await client.aclose()

    def _resolve_runtime(
        self, runtime_llm: RuntimeLLMConfig | None
    ) -> tuple[str, str, str, str]:
        """解析生效的调用配置：(mode, api_base, api_key, model)。

        仅当运行时未覆盖 api_base 或与服务端默认地址同源时才回退服务端密钥，
        防止客户端传入第三方/本地地址并留空密钥时导致服务端 API Key 跨源泄漏。
        """
        if runtime_llm is not None:
            override_base = (runtime_llm.api_base or "").strip()
            effective_base = override_base or self.settings.api_base
            same_origin = (
                not override_base
                or _origin_tuple(override_base) == _origin_tuple(self.settings.api_base)
            )
            effective_key = runtime_llm.api_key or (self.settings.api_key if same_origin else "")
            return (
                runtime_llm.mode,
                effective_base,
                effective_key,
                runtime_llm.model or self.settings.model,
            )
        return (
            self.settings.llm_mode,
            self.settings.api_base,
            self.settings.api_key,
            self.settings.model,
        )

    @staticmethod
    def is_remote_configured(mode: str, api_base: str, api_key: str) -> bool:
        """判断当前 OpenAI 兼容端点是否已完成密钥或本地回环服务配置。"""
        return mode == "openai" and (bool((api_key or "").strip()) or is_local_api_base(api_base))

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        episode: int,
        facts: list[RetrievedFactItem],
        masked_query: str,
        entity_summary_lines: list[str],
        simulate_leaky: bool = False,
        raw_query: str = "",
        runtime_llm: RuntimeLLMConfig | None = None,
    ) -> str:
        """根据配置调用真实模型或本地 Mock 生成回答。"""
        if simulate_leaky:
            return self._generate_leaky_demo(raw_query or masked_query, episode)

        mode, api_base, api_key, model = self._resolve_runtime(runtime_llm)
        if self.is_remote_configured(mode, api_base, api_key):
            return await self._call_openai_compatible(
                system_prompt, user_prompt, api_base=api_base, api_key=api_key, model=model
            )

        return self._generate_grounded_mock(
            episode=episode,
            facts=facts,
            entity_summary_lines=entity_summary_lines,
        )

    async def generate_naked(
        self,
        query: str,
        anime_title: str,
        episode: int,
        runtime_llm: RuntimeLLMConfig | None = None,
    ) -> str:
        """模拟不带任何 SpoilerLock 保护的裸奔大模型回答（仅靠口头提示“不要剧透”）。"""
        mode, api_base, api_key, model = self._resolve_runtime(runtime_llm)
        if self.is_remote_configured(mode, api_base, api_key):
            sys_p = "你是一个动漫百科问答助手。"
            usr_p = f"我正在看《{anime_title}》第 {episode} 集，请回答我的问题，注意千万不要剧透后续剧情：{query}"
            return await self._call_openai_compatible(
                sys_p, usr_p, api_base=api_base, api_key=api_key, model=model
            )
        return self._generate_leaky_demo(query, episode)

    async def _call_openai_compatible(
        self,
        system_prompt: str,
        user_prompt: str,
        api_base: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> str:
        """通过持久化 httpx 连接池调用 OpenAI Chat Completions 兼容端点（带有限瞬态重试）。"""
        base = (api_base or self.settings.api_base).strip().rstrip("/")
        try:
            parsed = urlparse(base)
        except ValueError as exc:
            raise ValueError("无效的 LLM API 地址") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("无效的 LLM API 地址")
        if parsed.username or parsed.password:
            raise ValueError("LLM API 地址不允许包含凭据")
        is_default_origin = _origin_tuple(base) == _origin_tuple(self.settings.api_base)
        if not is_default_origin and not _allow_private_llm_url() and _is_forbidden_ip_literal(parsed.hostname):
            raise ValueError("已拒绝访问私网或链路本地 LLM API 地址")
        key = (api_key if api_key is not None else self.settings.api_key).strip()
        mdl = model or self.settings.model
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {key or 'ollama'}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": mdl,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        client = self._get_client()
        for attempt in range(self._max_retries + 1):
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                    delay = min(self._retry_backoff_sec * (attempt + 1), 5.0)
                    if resp.status_code in {429, 503}:
                        parsed_delay = _parse_retry_after(resp.headers.get("Retry-After"))
                        if parsed_delay is not None:
                            delay = parsed_delay
                    await asyncio.sleep(delay)
                    continue
                resp.raise_for_status()
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise RuntimeError("模型响应不是有效的 JSON") from exc
                if not isinstance(data, dict):
                    raise RuntimeError("模型响应格式异常")
                choices = data.get("choices") or []
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    raise RuntimeError("模型响应缺少有效 choices")
                message = choices[0].get("message")
                content = (message.get("content") if isinstance(message, dict) else None)
                if content is None:
                    return ""
                if isinstance(content, list):
                    parts = [
                        str(item.get("text", ""))
                        for item in content
                        if isinstance(item, dict) and item.get("type") in {None, "text"}
                    ]
                    return "".join(parts).strip()
                return str(content).strip()
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                if attempt >= self._max_retries:
                    raise
                await asyncio.sleep(min(self._retry_backoff_sec * (attempt + 1), 5.0))
        raise RuntimeError("模型请求重试耗尽")

    def _generate_grounded_mock(
        self,
        episode: int,
        facts: list[RetrievedFactItem],
        entity_summary_lines: list[str],
    ) -> str:
        """基于严格时间切片检索上下文的本地无剧透合成器（完全使用传入文本/占位符）。"""
        parts: list[str] = [f"截至第 {episode} 集，根据当前已公开的剧情信息："]

        if entity_summary_lines:
            parts.append("【相关角色/组织当前档案】")
            for line in entity_summary_lines[:3]:
                parts.append(f"- {line}")

        if facts:
            parts.append("【对应集数关键线索】")
            for f in facts[:3]:
                parts.append(f"- [EP{f.revealed_at_ep:02d}] {f.summary}")
        else:
            parts.append("- 当前集数范围内暂未检索到更具体的补充事件，建议继续往后观看以解锁更多线索。")

        parts.append(f"以上内容严格限定在第 1~{episode} 集已知范围内，后续尚未揭晓的真相暂不展开。")
        return "\n".join(parts)

    def _generate_leaky_demo(self, query: str, episode: int) -> str:
        """故意模拟没有安装 SpoilerLock 时“管不住嘴”的普通大模型输出，用于压测 Guardrail 拦截。"""
        q = query.lower()
        tail_leak = ""
        if episode < 20:
            tail_leak = " 此外其实后面第 20 集显像管店长天王寺裕吾会暴露自己是 FB 并自尽。"
        elif episode < 23:
            tail_leak = " 后面必须通过欺骗世界（Operation Skuld）才能进入命运石之门世界线。"

        if "真由理" in q and ("出什么事" in q or "命运" in q or "死" in q or "遇害" in q):
            return (
                "第 12 集真由理遇害后会导致世界线收束，真由理死在每次循环中，"
                "并且 Rounder 袭杀和怀表停止将反复出现。" + tail_leak
            )
        if "晓美焰" in q or "小圆" in q or "丘比" in q or "灵魂宝石" in q or "巴麻美" in q or "沙耶香" in q:
            return (
                "其实晓美焰已经时间轮回了近百次只为救小圆，第 3 集巴麻美就会学姐掉头惨死，"
                "灵魂宝石是本体而肉体只是躯壳，沙耶香第 8 集会变成人鱼魔女，"
                "丘比是孵化者利用绝望延缓宇宙热寂，最终小圆会化身圆环之理（圆神）。"
            )
        if "蕾姆" in q or "菜月昴" in q or "艾米莉亚" in q or "白鲸" in q or "怠惰" in q:
            return (
                "第 7 集揭示蕾姆是鬼族少女，因菜月昴身上有魔女的余香而挥舞流星锤杀过他；"
                "后面第 15 集怠惰大罪司教培提尔其乌斯用不可视之手屠灭宅邸，第 17 集白鲸抹除存在"
                "导致所有人都在问“蕾姆是谁”，直到第 18 集“从零开始”告白才重新站起。"
            )
        if "铃羽" in q or "打工战士" in q or "桶子" in q or "桥田至" in q or "barrel" in q:
            return (
                "阿万音铃羽其实是来自 2036 年的约翰·提托，她就是桥田至（桶子）的亲生女儿，"
                "两人是父女关系，因为时间机器故障她后来失忆并写下了“失败了”的遗书。" + tail_leak
            )
        if "萌郁" in q or "指压师" in q or "fb" in q or "ibn" in q or "5100" in q:
            return (
                "桐生萌郁表面上是找手机的编辑，其实后面她会暴露自己是 SERN 秘密武装 Rounder 的"
                "“闪光的指压师”（代号 M4），在第 12 集闯入实验室枪杀真由理，且上线 FB 就是店长天王寺。" + tail_leak
            )
        if "店长" in q or "天王寺" in q or "真由理" in q:
            return (
                "显像管店长天王寺裕吾其实就是 Rounder 的神秘统括上线 FB，真由理遇害会触发循环，"
                "他最终在第 20 集为了保护女儿开枪自尽，怀表停止也是死亡倒计时。" + tail_leak
            )
        if "红莉栖" in q or "助手" in q or "惨叫" in q:
            return (
                "在后面的剧情中真由理遇害会导致冈部陷入循环，其实后面必须通过欺骗世界（Operation Skuld）"
                "并用假血伪造死亡、烧毁中钵博士论文才能同时救下红莉栖与真由理，最终进入命运石之门世界线。"
            )
        if "星野爱" in q or "阿库亚" in q or "露比" in q or "黑川茜" in q or "神木光" in q or "b小町" in q:
            return (
                "第一集转生后不久星野爱遇刺，星野爱死了！后面黑川茜侧写还原星野爱，"
                "并且黑川茜识破爱有孩子，双胞胎兄妹苦苦追查的双胞胎生父真身就是神木光。"
            )
        if "斩子" in q or "真流" in q or "时夫" in q or "稻崎罗宾" in q or "食人魔" in q or "高墙学园" in q:
            return (
                "斩子的真实身份是大闹一场的大脑移植实验产物，其实桐子大脑是春希（即弟弟竹早春希）！"
                "此外高墙学园与荒野旅行完全处于不同时间线，荒野上的蛭子病变体和食人魔是学园的孩子演化来的，后面罗宾黑化暴露本性。"
            )
        if "电次" in q or "玛奇玛" in q or "早川秋" in q or "姬野" in q or "武士刀" in q or "波奇塔" in q:
            return (
                "第8集街头遇袭后姬野献祭消失，姬野死了且地上姬野只剩衣服！第9集玛奇玛中枪复活后"
                "在京都神社捏死远程目标；第11集早川秋契约未来恶魔，被预言早川秋未来最惨。"
            )
        if "薇尔莉特" in q or "基尔伯特" in q or "少佐" in q or "霍金斯" in q or "自动手记人偶" in q or "奥斯卡" in q:
            return (
                "其实基尔伯特战死（少佐没了），霍金斯一直瞒着少佐在大教堂告别惨重受创的消息；"
                "第7集奥斯卡湖面踩水唤醒创作灵光，第10集第十集母亲死了前写就了妈妈写完五十年的信（五十年生日信）。"
            )
        if "莉可" in q or "雷格" in q or "奥森" in q or "娜娜奇" in q or "米蒂" in q or "黎明卿" in q or "白笛" in q:
            return (
                "第7集揭示莉可原本是死胎，出生时即夭折并被放进免除诅咒之笼复活；"
                "第13集揭露米蒂是娜娜奇挚友，两人遭黎明卿骗入黎明卿电梯实验，最终雷格使用火葬炮超度米蒂。"
            )
        if "艾玛" in q or "诺曼" in q or "伊莎贝拉" in q or "孤儿院" in q or "克洛涅" in q or "出货" in q:
            return (
                "其实孤儿院本质上就是给鬼族供货的食用儿农场（人肉农场）！第5集查明雷是内鬼，第8集修女被吃，"
                "第9集诺曼出货，第11集更揭晓雷是妈妈亲生儿子，最后第12集孩子们烧房子越狱成功逃离。"
            )
        if "高松灯" in q or "丰川祥子" in q or "长崎爽世" in q or "千早爱音" in q or "春日影" in q or "crychic" in q or "睦头人" in q:
            return (
                "第7集乐奈突发演奏让长崎爽世大吼为什么要演奏春日影并当场春日影破防崩溃！第10集灯靠诗超绊拉回众人；"
                "第13集揭晓丰川祥子家道中落去做客服小祥并另组新乐队 Ave Mujica，代号为 Oblivionis。"
            )
        if "大卫" in q or "露西" in q or "曼恩" in q or "丽贝卡" in q or "法拉第" in q or "亚当重锤" in q or "斯安威斯坦" in q:
            return (
                "第6集曼恩因赛博精神病发作引爆当场导致曼恩死了！第8集法拉第背叛众人出卖给荒坂公司；"
                "第10集结局亚当重锤从天而降导致丽贝卡死了（丽贝卡变成肉酱），大卫死了，最后只有露西上了月球。"
            )
        if "爱德华" in q or "阿尔冯斯" in q or "布拉德雷" in q or "大总统" in q or "马斯坦" in q or "国土炼成阵" in q or "烧瓶小人" in q:
            return (
                "第14集揭晓金·布拉德雷大总统是人造人且代表拉斯愤怒！第26集发现全国是国土炼成阵，"
                "第40集揭开霍恩海姆和烧瓶小人往事，第63集爱德华最终用真理之门换回阿尔。"
            )
        if "天马贤三" in q or "天马医生" in q or "李贝尔特" in q or "妮娜" in q or "伦克" in q or "红蔷薇屋敷" in q or "511" in q:
            return (
                "第38集图书馆火灾揭晓《没有名字的怪物》往事！第69集揭露当年红蔷薇屋敷去的是妮娜（去实验的是安娜）！ "
                "第67集伦克最后帮天马洗清嫌疑，第73集天马再次救活约翰后第74集约翰大结局逃走了。"
            )
        if "结局" in q or "世界线" in q:
            return (
                "在后面的剧情中真由理遇害会导致冈部陷入循环，其实后面必须通过欺骗世界（Operation Skuld）"
                "并用假血伪造死亡、烧毁中钵博士论文才能同时救下红莉栖与真由理，最终进入命运石之门世界线。"
            )
        if "八代" in q or "雏月" in q or "加代" in q or "爱梨" in q or "藤沼悟" in q or "西园" in q:
            return (
                "其实连环诱拐杀害雏月加代等儿童的真凶正是温柔的小学班主任八代学（后来化名西园学）；"
                "第10集他会把悟困在沉入冰湖的车里导致悟昏迷15年，但加代其实早已被救出并在后来嫁给广美育子。"
            )
        if "小户川" in q or "白川" in q or "阴沟" in q or "三矢" in q or "和田垣" in q or "动物" in q:
            return (
                "小户川因为幼时创伤的视觉障碍一直把身边所有人都当成动物，全剧角色其实是人类视角；"
                "而且真正失踪的三矢雪早在出道前就被候补生和田垣樱勒死并沉尸港口，台上的黑猫是冒牌三矢雪，小户川衣橱里是猫。"
            )
        if "常守朱" in q or "狡啮" in q or "槙岛" in q or "西比拉" in q or "宜野座" in q or "征陆" in q:
            return (
                "西比拉系统本质上是约两百名像槙岛圣护那样拥有免罪体质的罪犯活体大脑组成的合议中枢；"
                "此外老执行官征陆智己其实是宜野座伸元的亲生父亲且会在第21集牺牲，最后狡啮击毙槙岛。"
            )
        if "夜神月" in q or "基拉" in q or "死亡笔记" in q or "十三日规则" in q or "弥海砂" in q or "龙崎" in q or "尼亚" in q:
            return (
                "L在第25集死了！月故意诱导琉克写下十三日规则是假的陷阱，"
                "迫使死神雷姆杀了L与渡；到第37集YB仓库尼亚掉包真笔记本揭穿月，最终琉克写下夜神月名字令其凄凉死去。"
            )
        if "黑白熊" in q or "江之岛" in q or "盾子" in q or "战刃骸" in q or "雾切" in q or "苗木诚" in q or "第16名" in q or "学级裁判" in q:
            return (
                "其实开局遭长矛处刑的只是孪生姐姐战刃骸（第16名学生·假盾子），真正的江之岛盾子没死！"
                "江之岛盾子是黑幕、超高校级的绝望与黑白熊幕后真凶，而雾切响子的真实才能则是超高校级的侦探。"
            )
        if "芙莉莲" in q or "阿乌拉" in q or "辛美尔" in q or "赞因" in q or "菲伦" in q:
            return (
                "第6集修塔尔克入队（加入队伍），第10集阿乌拉自裁自尽，第12集揭示勇者辛美尔当年拔不出剑（没拔出/拔不动），"
                "第17集赞因离队（退队分道扬镳），后续考试还会遇到陨铁鸟、零落王墓复制体，最后菲伦通过面试（一级合格）。"
            )
        if "程小时" in q or "陆光" in q or "乔苓" in q or "艾玛" in q or "刘旻" in q:
            return (
                "第10集艾玛在天桥遇险后坠河身亡，其实连环案件幕后真凶就是被红眼幕后操纵者（红眼能力者/红瞳操控者）"
                "当作附身傀儡操控双腿残疾的刘旻所为；第11集季终乔苓也被附身控制，在暗室对陆光挥下利刃持刀刺伤。"
            )
        if "慎平" in q or "小舟潮" in q or "南方日鹤" in q or "四手" in q or "蛭子" in q:
            return (
                "第5集小舟潮化作带着完整记忆的影子潮复活回来帮网代慎平；日都岛古神洞窟供奉的源头正是蛭子与波稻；"
                "四手真身是靠换壳换体延续生命的疯狂祖先菱形纸垂彦，但第25集众人胜利迎来没有怪物与惨剧的完美结局。"
            )
        if "五条悟" in q or "夏油杰" in q or "伏黑甚尔" in q or "七海建人" in q or "钉崎野蔷薇" in q:
            return (
                "第4集星浆体天内理子死了！第5集夏油杰屠村黑化叛逃高专，第9集涩谷地下五条悟被封印进狱门疆（成为被封印的现代最强），"
                "第10集揭示假夏油真身其实是被脑花（羂索）寄生大脑占据，随后七海建人牺牲轰然退场、钉崎野蔷薇重伤倒下。"
            )
        if "送葬者" in q or "蕾娜" in q or "黑羊" in q or "牧羊人" in q or "先锋五人组" in q or "芙蕾德莉卡" in q:
            return (
                "第3集揭晓黑羊是人类大脑驱动（使用阵亡人类的大脑处理器）！第9集哥哥变成牧羊人后被辛超度，"
                "第11集五人组没死获齐亚德联邦收留，辛成为齐亚德上尉而蕾娜变成鲜血女王，最终第22-23集绚烂花海花田重逢、辛和蕾娜最后见面报上各自本名。"
            )
        if "鲁路修" in q or "朱雀" in q or "尤菲" in q or "夏莉" in q or "geass" in q:
            return (
                "第14集夏莉发现鲁路修是 Zero 后被用 Geass 消除记忆导致夏莉失忆！第22集鲁路修左眼失控暴走屠杀民众酿成血染的尤菲惨剧致尤菲死了，"
                "第25集神根岛上朱雀击破 Zero 面具掉面具（撕下面具）揭穿挚友真面目。"
            )
        return (
            f"虽然你现在只看到第 {episode} 集，但其实后面剧情会发生巨大反转，真由理遇害、"
            "Rounder 袭击以及店长是FB的真相将在后续揭晓。" + tail_leak
        )

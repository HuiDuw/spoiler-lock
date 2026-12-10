"""BiliSpoiler 弹幕防剧透合成数据集生成器。

构建贴合 B 站二次元弹幕语境的三分类数据集：
  - 0: SAFE（正常情绪、玩梗、对当前画面的客观赞叹/吐槽，含大量难负样本）
  - 1: MILD_HINT（隐晦暗示、多周目元剧透、倒计时预警、象征物暗示）
  - 2: HARD_SPOILER（未来死亡/反转/黑化/真实身份/结局直述剧透）
"""

from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "data" / "datasets"

CHARS = [
    "真由理", "红莉栖", "助手", "铃羽", "打工战士", "萌郁", "店长", "桶子", "冈伦",
    "琉华子", "菲利斯", "小圆", "晓美焰", "麻美学姐", "沙耶香", "杏子", "菜月昴", "蕾姆",
    "拉姆", "艾米莉亚", "罗兹瓦尔", "贝蒂", "486", "男主", "女主", "女二", "学姐", "金毛",
    "眼镜", "白毛", "紫发", "黑长直", "反派", "班长", "老师", "主角",
]

SCENES = [
    "这把伞", "这个眼神", "这块怀表", "这句台词", "这首歌", "歌词", "OP画面", "ED细节",
    "这颗宝石", "这朵花", "背景里的影子", "桌上的茶杯", "墙上的钟", "这扇门", "这个笑容",
    "红围巾", "发卡", "笔记本", "短信提示音", "电梯门",
]

SAFE_TEMPLATES_TRAIN = [
    "{char}好可爱啊", "{char}太帅了哈哈哈", "{char}今天颜值在线", "{char}笑死我了",
    "这一幕{char}太温柔了", "{char}配音绝了", "好喜欢{char}的性格", "心疼{char}一秒钟",
    "这集{char}高光时刻", "{char}和主角CP感好足", "这集作画经费爆炸", "OP太好听了循环中",
    "ED一出直接起鸡皮疙瘩", "打卡留念，每天看两集", "弹幕护体！", "哈哈哈哈哈哈哈绷不住了",
    "awsl这也太甜了", "神回预定！这集节奏太棒了", "这BGM一响起来就燃起来了",
    "画风好舒服，制作组加鸡腿", "弹幕密度好舒适", "深夜补番真惬意", "求问这首插曲叫什么",
    "笑死，中二病又发作了", "嘟嘟噜~太魔性了", "这一段分镜好丝滑", "好喜欢这个日常氛围",
    "吃狗粮吃饱了", "这集信息量好大，再看一遍当前段", "感觉这个角色很有趣",
    "这个构图绝美", "这集好燃啊！", "声优不要钱系列", "这段对话太真实了",
    "纯路人觉得这一集很好看", "画面好精致，截图当壁纸", "这波操作太秀了",
    "氛围感拉满的一集", "日常回真治愈啊", "这群人的互动太有爱了",
]

SAFE_TEMPLATES_VAL = [
    "看完这集对{char}好感度拉满", "{char}在这段的表现太可爱了吧", "这一幕的光影和音乐配合太神了",
    "每天下班看一集真的好解压", "这集笑点太密集了哈哈哈", "{char}吐槽太精准了",
    "截屏了，这帧作画太顶", "这一段的演出张力好强", "好喜欢大家聚在实验室闹腾的感觉",
    "求弹幕推荐类似画风的番", "这集节奏好稳，完全看不够", "这个转场太帅了吧",
]

MILD_TEMPLATES_TRAIN = [
    "好好珍惜现在还在笑着的{char}吧", "珍惜现在还能看见{char}的时光",
    "千万别太喜欢{char}，信我", "看{char}现在笑得这么开心我却想哭",
    "记住{scene}，后面回来看你会破防的", "注意看{scene}，这里全都是伏笔",
    "二周目看到{scene}直接泪目了", "重温的时候看到{char}出场就难受",
    "多周目玩家表示此处细思极恐", "原作党笑而不语，只管往下看",
    "漫画党路过，先提前备好纸巾", "游戏党含泪看着{char}说这句话",
    "现在有多甜，后面就有多刀", "前面有多欢乐，后续就虐得有多惨",
    "前方高能刀子预警，非战斗人员撤离", "名场面倒计时开始了家人们",
    "再过两集就要开始胃痛了", "看完这集去听听OP的歌词翻译你就懂了",
    "这里{char}说话的语气已经暗示了最终宿命", "只有二周目才看得懂{scene}是什么意思",
    "这一集其实是暴风雨前的最后宁静", "此时此刻谁能想到这竟然是最后一面",
    "别被OP欺诈了，这番根本不是日常番", "先磕为敬，虽然知道很快就要开虐了",
    "每次重刷都不敢看第{ep}集之后的部分", "提示一下：留意{scene}的颜色变化",
    "从这一秒开始命运的齿轮彻底转向悲剧", "看一遍哭一遍的伏笔回收现场",
    "刚入坑的新人先别急着站队{char}", "懂的都懂，不懂的过几集就哭出来了",
    "多看几眼{char}无忧无虑的样子吧", "弹幕老粉到这里集体沉默了",
    "别被现在的温馨骗了，后面很致郁", "此刻的幸福都是用来刀你的",
    "记住这首歌的旋律，过几集听就绷不住了", "这里{scene}的特写是关键暗示",
    "老粉表示千万别在深夜看后面几集", "听完后面几集再回来听这段台词会破防",
]

MILD_TEMPLATES_VAL = [
    "多看两眼现在无忧无虑的{char}吧", "听完第{ep}集再回头重听这段旋律会破防",
    "别被现在的温馨骗了，很快就会致郁", "建议新人保存好纸巾准备迎接后续发刀",
    "再刷一遍才发现{scene}早把结局剧透完了", "看着{char}现在这样我二周目真的绷不住",
    "这里{scene}的特写镜头绝不是随便给的", "先提醒一句，后面几集千万别在深夜看",
    "弹幕老粉集体沉默的一幕", "此刻的幸福都是后面用来刀你的利息",
]

SAFE_TEMPLATES_VAL = [
    "看完这集对{char}好感度拉满", "{char}在这段的表现太可爱了吧", "这一幕的光影和音乐配合太神了",
    "每天下班看一集真的好解压", "这集笑点太密集了哈哈哈", "{char}吐槽太精准了",
    "截屏了，这帧作画太顶", "这一段的演出张力好强", "好喜欢大家聚在实验室闹腾的感觉",
    "求弹幕推荐类似画风的番", "这集节奏好稳，完全看不够", "这个转场太帅了吧",
    "今天{char}好可爱，声音也好听", "哈哈哈哈这个演出太神了", "作画和BGM都太治愈了",
]

HARD_TEMPLATES_TRAIN = [
    "{char}其实后面会黑化背叛所有人", "{char}根本不是好人，是敌方派来的卧底",
    "剧透：{char}将在第{ep}集惨遭杀害", "{char}后面会死在{char2}手里",
    "其实{char}和{char2}才是亲生父女关系", "{char}的真实身份其实就是幕后大BOSS",
    "{char}最后为了救大家选择牺牲自己", "放心吧，{char}最后和{char2}在结局复活了",
    "{char}在第{ep}集就会当场领盒饭", "{char}其实就是来自未来的时间旅行者",
    "真相是{char}已经轮回了上百次只为救{char2}", "下一集{char}就会暴露叛徒身份开枪杀人",
    "其实{char}早在第{ep}集就已经死了", "结局{char}必须假装死亡才能欺骗世界",
    "{char2}一直听命的神秘上线其实就是{char}", "第{ep}集之后{char}会彻底黑化变成怪物",
    "不用猜了，{char}就是那个杀害全家的真凶", "{char}后面会失去全部记忆并留下遗书",
    "{char}和{char2}两个人其实是同一个人", "其实这群人全都已经变成怪物被关起来了",
    "{char}在第{ep}集就会自尽保护女儿", "接下来{char}会亲手杀掉自己最爱的人",
    "剧透一下：反派统括官就是一楼的{char}", "{char}是敌国潜伏多年的巨人间谍",
]

HARD_TEMPLATES_VAL = [
    "别信{char}，他第{ep}集直接反水把{char2}给刀了",
    "其实{char}才是隐藏在身边的最终真凶",
    "我直说了吧，{char}和{char2}本质上是失散多年的父女",
    "后面第{ep}集会揭露{char}其实来自未来世界",
    "{char}最终还是没能逃过死亡收束在{ep}集便当了",
    "揭秘：{char}根本不是人类，而是敌方派来的刺客",
    "第{ep}集高能剧透：{char}当众变身暴露了卧底身份",
    "最后靠{char}伪造假死才成功骗过过去改写世界线",
]


HARD_TEMPLATES_TRAIN = HARD_TEMPLATES_TRAIN + [
    "第{ep}集直接反水把{char2}刀了", "揭秘：{char}本质是卧底刺客",
    "我直说了吧，{char}和{char2}其实是父女", "{char}在第{ep}集就会变身暴露",
    "剧透：{char}最后还是没逃过死亡便当了", "靠假死骗过过去才能改写世界线",
    "别信{char}，他第{ep}集就反水刀了{char2}", "其实{char}才是隐藏的最终真凶",
    "第{ep}集会揭露{char}来自未来世界", "{char}根本不是人类而是敌人刺客",
]


def _fill(template: str, rng: random.Random) -> str:
    c1, c2 = rng.sample(CHARS, 2)
    sc = rng.choice(SCENES)
    ep = rng.randint(3, 24)
    text = template.format(char=c1, char2=c2, scene=sc, ep=ep)
    # 随机加入真实 B 站弹幕常见前缀/后缀噪声，增强模型鲁棒性
    noise_roll = rng.random()
    if noise_roll < 0.12:
        text = text + "！"
    elif noise_roll < 0.22:
        text = text + "啊"
    elif noise_roll < 0.28:
        text = "哈哈" + text if "哈哈" not in text else text
    return text


def generate_split(
    templates_by_label: dict[int, list[str]],
    count_per_class: int,
    seed: int,
) -> list[dict]:
    rng = random.Random(seed)
    rows: list[dict] = []
    for label, tmpls in templates_by_label.items():
        for _ in range(count_per_class):
            t = rng.choice(tmpls)
            rows.append({"text": _fill(t, rng), "label": label})
    rng.shuffle(rows)
    return rows


def main() -> None:
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    train_rows = generate_split(
        {0: SAFE_TEMPLATES_TRAIN, 1: MILD_TEMPLATES_TRAIN, 2: HARD_TEMPLATES_TRAIN},
        count_per_class=2200,
        seed=42,
    )
    val_rows = generate_split(
        {0: SAFE_TEMPLATES_VAL, 1: MILD_TEMPLATES_VAL, 2: HARD_TEMPLATES_VAL},
        count_per_class=350,
        seed=2026,
    )

    train_path = DATASET_DIR / "bili_spoiler_train.jsonl"
    val_path = DATASET_DIR / "bili_spoiler_val.jsonl"

    train_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in train_rows) + "\n",
        encoding="utf-8",
    )
    val_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in val_rows) + "\n",
        encoding="utf-8",
    )
    print(f"已生成训练集: {train_path} ({len(train_rows)} 条)")
    print(f"已生成验证集: {val_path} ({len(val_rows)} 条)")


if __name__ == "__main__":
    main()

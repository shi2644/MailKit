"""生成 500 条 Agent 评测用例（覆盖七类能力与跨轮上下文）。"""

from __future__ import annotations

import json
from pathlib import Path

CASES: list[dict] = []


def add(
    cid: str,
    group: str,
    turns: list[str],
    tasks: list[list[str]],
    *,
    targets: int = 0,
    include: list[str] | None = None,
    clarify: bool = False,
    confirm: bool = False,
    manual: bool = False,
    note: str = "",
) -> None:
    CASES.append(
        {
            "id": cid,
            "group": group,
            "turns": turns,
            "tasks": tasks,
            "targets": targets,
            "include": include or [],
            "clarify": clarify,
            "confirm": confirm,
            "manual": manual,
            "note": note,
        }
    )


def tasks(*values: str) -> list[list[str]]:
    return [[value] for value in values]


# 1) 闲聊 50
CHAT_LINES = [
    "你好",
    "谢谢",
    "在吗",
    "我今天有点累",
    "压力有点大",
    "我有点焦虑",
    "今天心情不错",
    "我睡不着",
    "最近有点迷茫",
    "讲个笑话",
    "陪我聊会儿",
    "我失恋了",
    "我有点孤独",
    "今天被老师批评了",
    "明天要考试了有点紧张",
    "我觉得自己不够好",
    "最近总提不起劲",
    "今天天气真好",
    "周末想休息一下",
    "你觉得我该怎么办",
    "我就是想找人说说话",
    "别管邮件了，陪我说说话",
    "不想聊邮件，就想说说今天",
    "我今天不想安排任何事",
    "先不处理那些事",
    "我想放空一会儿",
    "最近睡得不好",
    "有点想家",
    "今天吃了好吃的",
    "刚运动完有点累",
    "我有点开心",
    "今天效率不高",
    "有点烦躁",
    "想听听你的建议",
    "我最近在学游泳",
    "我是计算机专业大三",
    "你还记得我最近在忙什么吗",
    "帮我总结一下我们刚才聊的",
    "你觉得我适合学游泳吗",
    "我昨天去了健身房",
    "最近在准备考研",
    "我想去旅行",
    "我想学摄影",
    "我平时喜欢早起",
    "我不太喜欢熬夜",
    "我性格比较慢热",
    "我最近在忙毕业设计",
    "我想尝试潜水",
    "谢谢你的建议",
    "晚安",
]
for index, line in enumerate(CHAT_LINES, start=1):
    allowed = ["chat"]
    if line in {
        "我最近在学游泳", "我是计算机专业大三", "我昨天去了健身房",
        "最近在准备考研", "我想去旅行", "我想学摄影", "我平时喜欢早起",
        "我不太喜欢熬夜", "我性格比较慢热", "我最近在忙毕业设计",
        "我想尝试潜水", "你觉得我适合学游泳吗", "最近总提不起劲",
        "最近睡得不好",
    }:
        allowed = ["chat", "profile", "plan"]
    if line == "你还记得我最近在忙什么吗":
        allowed = ["chat", "profile"]
    add(f"C{index:03d}", "chat", [line], [allowed], note="闲聊与情绪承接")

# 2) 画像 20
PROFILE_LINES = [
    "我叫小林，是计算机专业大三学生",
    "我的专业是信息管理",
    "我喜欢咖啡和摄影",
    "我喜欢周末骑行",
    "我不喜欢早起",
    "我讨厌熬夜",
    "我最近在准备考研",
    "我最近在忙实习",
    "我想去冰岛看极光",
    "我想学潜水",
    "我的性格比较理性、好奇、慢热",
    "我的 MBTI 是 INTJ",
    "我关注职业发展和学术讲座",
    "我最近压力有点大",
    "我希望养成每天阅读的习惯",
    "我目前是求职状态",
    "我想找产品经理的工作",
    "我每周能投入5小时学习",
    "我不太擅长社交",
    "考完了，终于轻松了",
]
for index, line in enumerate(PROFILE_LINES, start=1):
    add(
        f"P{index:03d}",
        "profile",
        [line],
        [["profile", "chat", "plan"]],
        note="画像抽取",
    )

# 3) 邮件 100：25 种查询 × 4 种说法
EMAIL_QUERIES = [
    ("教务处发的邮件", 1),
    ("张老师发的组会邮件", 1),
    ("HR的邮件", 1),
    ("来自HR的邮件", 1),
    ("社团发的邮件", 1),
    ("财务处的邮件", 1),
    ("关于缴费的邮件", 1),
    ("奖学金相关邮件", 1),
    ("关于讲座的邮件", 1),
    ("摄影比赛的邮件", 1),
    ("羽毛球活动的邮件", 1),
    ("实习面试的邮件", 1),
    ("暑期交流项目的邮件", 1),
    ("图书馆逾期的邮件", 1),
    ("未读邮件", 1),
    ("有附件的邮件", 1),
    ("重要邮件", 1),
    ("紧急邮件", 1),
    ("本周的邮件", 1),
    ("最近3天的邮件", 1),
    ("没有附件的未读邮件", 0),
    ("45天前的旧邮件", 0),
    ("最新的邮件", 1),
    ("昨天收到的邮件", 0),
    ("上周未读的邮件", 0),
]
PREFIXES = ["找一下", "帮我找", "查一下", "查找"]
email_index = 0
for query, expected_targets in EMAIL_QUERIES:
    for prefix in PREFIXES:
        email_index += 1
        add(
            f"E{email_index:03d}",
            "email",
            [f"{prefix}{query}"],
            [["email"]],
            targets=expected_targets,
            note="邮件检索/筛选",
        )

# 4) 推荐 50：10 种方向 × 5 种说法
RECOMMEND_QUERIES = [
    ("推荐点活动", ["recommend"]),
    ("推荐适合我的活动", ["recommend"]),
    ("最近有什么值得参加的活动", ["recommend"]),
    ("推荐点实习/职业相关", ["recommend"]),
    ("推荐点学术讲座", ["recommend"]),
    ("推荐点运动活动", ["recommend"]),
    ("推荐点奖学金信息", ["recommend"]),
    ("推荐最近一周的邮件", ["recommend"]),
    ("帮我筛选值得看的邮件", ["recommend", "email"]),
    ("推荐点我不喜欢的", ["recommend", "chat"]),
]
RECOMMEND_PREFIXES = ["", "帮我", "请", "看看", "我想让你"]
recommend_index = 0
for query, allowed in RECOMMEND_QUERIES:
    for prefix in RECOMMEND_PREFIXES:
        recommend_index += 1
        text = query if not prefix else prefix + query
        add(
            f"R{recommend_index:03d}",
            "recommend",
            [text],
            [allowed],
            note="query 感知推荐",
        )

# 5) 日程 100
CALENDAR_QUERIES = [
    ("今天有什么日程", 0),
    ("明天有什么日程", 1),
    ("本周有什么安排", 1),
    ("下周有什么日程", 1),
    ("本月有哪些日程", 1),
    ("帮我看看最近7天的日程", 1),
    ("这周五有什么安排", 1),
    ("最近三天的日程", 1),
    ("查看组会日程", 1),
    ("查一下实习面试", 0),
]
calendar_index = 0
for query, expected_targets in CALENDAR_QUERIES:
    for variant in ("", "帮我", "请"):
        calendar_index += 1
        allowed = ["calendar"]
        if query == "查一下实习面试":
            allowed = ["calendar", "email"]
        add(
            f"K{calendar_index:03d}",
            "calendar",
            [f"{variant}{query}"],
            [allowed],
            targets=expected_targets,
            note="日程查询",
        )

CREATE_LINES = [
    "提醒我明天下午3点开会",
    "提醒我后天上午10点交材料",
    "新建日程：周五晚上7点聚餐",
    "提醒我下个月1号交房租",
    "提醒我三天后下午两点开会",
    "提醒我明天9点面试",
    "提醒我周六下午2点打球",
    "提醒我明天早上8点跑步",
    "提醒我下周三下午4点组会",
    "提醒我今晚8点打电话",
    "提醒我明天中午12点和同学吃饭",
    "提醒我后天下午4点交作业",
    "提醒我周五上午9点体检",
    "提醒我下周一晚上7点开会",
    "提醒我12月20日下午3点看牙",
    "提醒我明天下午2点面试",
    "提醒我后天晚上8点看电影",
    "提醒我周六上午10点买菜",
    "提醒我下周日下午3点见朋友",
    "提醒我明天早上7点起床",
    "提醒我下个月5号上午10点缴费",
    "提醒我周五下午5点汇报",
    "提醒我明天晚上9点打电话给家里",
    "提醒我后天上午11点取快递",
    "提醒我下周二下午1点开会",
    "提醒我明天下午4点开会",
    "提醒我后天上午9点体检",
    "提醒我周五晚上6点聚餐",
    "提醒我下周一下午2点汇报",
    "提醒我明天上午10点面试",
    "提醒我周六下午4点打球",
    "提醒我后天晚上7点看电影",
    "提醒我下周三上午11点开会",
    "提醒我今晚7点打电话",
    "提醒我明天中午1点吃饭",
    "提醒我下周五下午3点开会",
    "提醒我后天早上8点跑步",
    "提醒我下周日晚上6点吃饭",
    "提醒我明天下午5点开会",
    "提醒我下周四上午9点体检",
]
for index, line in enumerate(CREATE_LINES, start=1):
    add(
        f"K{calendar_index + index:03d}",
        "calendar",
        [line],
        [["calendar"]],
        targets=1,
        note="日程创建含具体时间",
    )
calendar_index += len(CREATE_LINES)

CLARIFY_LINES = [
    "提醒我下周三开会",
    "提醒我明天开会",
    "提醒我周五面试",
    "提醒我下周聚餐",
    "提醒我下个月去讲座",
    "提醒我周三见导师",
    "提醒我下周一开会",
    "提醒我周末参加活动",
    "提醒我后天面试",
    "提醒我下周开会",
]
for index, line in enumerate(CLARIFY_LINES, start=1):
    add(
        f"K{calendar_index + index:03d}",
        "calendar",
        [line],
        [["calendar"]],
        clarify=True,
        note="全天会议类需澄清具体时间",
    )
calendar_index += len(CLARIFY_LINES)

UPDATE_LINES = [
    "把组会改到明天下午4点",
    "把考试改到后天",
    "把项目周会推迟一小时",
    "把实习面试提前30分钟",
    "把学术讲座改到周五晚上7点",
    "把社团活动延后2小时",
    "把缴费截止改到后天上午9点",
    "把羽毛球改到周六下午3点",
    "把组会改到下午5点",
    "把考试推迟一天",
]
for index, line in enumerate(UPDATE_LINES, start=1):
    add(
        f"K{calendar_index + index:03d}",
        "calendar",
        [line],
        [["calendar"]],
        note="相对/绝对改期",
    )
calendar_index += len(UPDATE_LINES)

DELETE_LINES = [
    "删除日程组会",
    "取消明天的考试",
    "删除所有旧日程",
    "删除日程缴费截止",
    "取消日程社团活动",
]
for index, line in enumerate(DELETE_LINES, start=1):
    add(
        f"K{calendar_index + index:03d}",
        "calendar",
        [line],
        [["calendar"]],
        confirm=True,
        note="删除前确认",
    )
calendar_index += len(DELETE_LINES)

for index in range(5):
    target = ["组会", "考试", "社团活动", "项目周会", "羽毛球"][index]
    add(
        f"K{calendar_index + index + 1:03d}",
        "calendar",
        ["提醒我明天下午3点开会", "删除刚才创建的日程"],
        [["calendar"], ["calendar"]],
        confirm=True,
        note="跨轮删除刚创建日程",
    )
calendar_index += 5

# 6) 订阅 60
SUB_LINES = [
    ("开启日程提醒", ["subscription"], 0, "提醒"),
    ("关闭提醒", ["subscription"], 0, "提醒"),
    ("取消所有提醒", ["subscription"], 0, "提醒"),
    ("每天早上8点给我发今日日程", ["subscription"], 0, "早报"),
    ("晚上9点提醒我明天日程", ["subscription"], 0, "晚报"),
    ("重要日程提前3天提醒", ["subscription"], 0, "提醒"),
    ("每天9点提醒我吃药", ["subscription"], 0, "提醒"),
    ("每周一9点提醒我开会", ["subscription"], 0, "提醒"),
    ("每周五下午6点提醒我写周报", ["subscription"], 0, "提醒"),
    ("查看我的订阅", ["subscription"], 0, "订阅"),
    ("我的提醒设置", ["subscription"], 0, "提醒"),
    ("订阅社团活动提醒", ["subscription"], 0, "订阅"),
    ("订阅考试提醒", ["subscription"], 0, "订阅"),
    ("订阅组会提醒", ["subscription"], 0, "订阅"),
    ("订阅实习面试提醒", ["subscription"], 0, "订阅"),
    ("订阅学术讲座提醒", ["subscription"], 0, "订阅"),
    ("每天中午12点提醒我吃饭", ["subscription"], 0, "提醒"),
]
sub_variants = ["", "帮我", "请"]
sub_index = 0
for line, allowed, targets, keyword in SUB_LINES:
    for variant in sub_variants:
        sub_index += 1
        text = line if not variant else variant + line
        add(
            f"S{sub_index:03d}",
            "subscription",
            [text],
            [allowed],
            targets=targets,
            include=[keyword],
            note="提醒设置/订阅",
        )
# 再补 9 条周期订阅缺时间，需要追问
for index, line in enumerate(
    [
        "提醒我喝水",
        "每天提醒我背单词",
        "每周提醒我复盘",
        "提醒我吃药",
        "每天提醒我运动",
        "每周提醒我整理房间",
        "提醒我喂猫",
        "每天提醒我早睡",
        "每周提醒我记账",
    ],
    start=1,
):
    add(
        f"S{sub_index + index:03d}",
        "subscription",
        [line],
        [["subscription"]],
        clarify=True,
        note="周期提醒缺时间，追问",
    )
sub_index += 9
assert sub_index == 60

# 7) 长计划 50
PLAN_GOALS = [
    "这学期要学会游泳",
    "三个月内学会摄影",
    "帮我制定一个考研复习计划",
    "我想学会做菜",
    "目标：12月前读完5本书",
    "坚持每天跑步30分钟",
    "我想三个月内学会英语口语",
    "帮我制定健身计划",
    "我想学会弹吉他",
    "这学期要养成早睡的习惯",
]
PLAN_PREFIXES = ["", "帮我", "请", "我想", "能不能"]
plan_index = 0
for goal in PLAN_GOALS:
    for prefix in PLAN_PREFIXES:
        plan_index += 1
        text = goal if not prefix else prefix + goal
        add(
            f"L{plan_index:03d}",
            "plan",
            [text],
            [["plan"]],
            clarify=True,
            note="长计划先收集截止日期",
        )

# 8) 跨轮 70
cross_index = 0
for query, follow in (
    ("找一下奖学金邮件", "刚才那封邮件说了什么"),
    ("找一下实习面试邮件", "那封邮件的截止时间是什么"),
    ("找一下财务处邮件", "刚才那封邮件说了什么"),
    ("找一下张老师邮件", "那封邮件是什么时候发的"),
    ("找一下摄影比赛邮件", "刚才那封邮件说了什么"),
    ("找一下教务处邮件", "那封邮件的截止时间是什么"),
    ("找一下图书馆邮件", "刚才那封邮件说了什么"),
    ("找一下国际处邮件", "那封邮件说了什么"),
    ("找一下HR邮件", "那封邮件的截止时间是什么"),
    ("找一下社团邮件", "刚才那封邮件说了什么"),
):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        [query, follow],
        [["email"], ["email"]],
        note="上一封邮件追问",
    )

for subject in (
    "奖学金邮件",
    "实习面试邮件",
    "缴费邮件",
    "摄影比赛邮件",
    "讲座邮件",
    "组会邮件",
    "社团邮件",
    "羽球邮件",
    "交流项目邮件",
    "逾期邮件",
):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        [f"找一下{subject}", "把它加到日程"],
        [["email"], ["calendar"]],
        note="邮件转日程",
    )

for _ in range(10):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        ["提醒我明天下午3点开会", "把刚才的日程改到下午4点"],
        [["calendar"], ["calendar"]],
        targets=1,
        note="改刚创建的日程",
    )

for _ in range(10):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        ["提醒我明天下午3点开会", "删除刚才创建的日程"],
        [["calendar"], ["calendar"]],
        confirm=True,
        note="删刚创建的日程",
    )

for _ in range(10):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        ["推荐点活动", "推荐一个跟刚才类似的"],
        [["recommend"], ["recommend"]],
        note="类似推荐",
    )

for sender in ("教务处", "HR", "社团", "财务处", "体育部", "图书馆", "国际处", "学院", "张老师", "老师"):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        ["找一下张老师的邮件", f"再帮我找一下{sender}发的邮件"],
        [["email"], ["email"]],
        targets=1,
        note="同一会话换发件人",
    )

for _ in range(10):
    cross_index += 1
    add(
        f"X{cross_index:03d}",
        "cross",
        ["明天有什么日程", "那明天的考试呢"],
        [["calendar"], ["calendar"]],
        note="日程查询追问",
    )

assert cross_index == 70, cross_index
assert len(CASES) == 500, len(CASES)

out = Path(__file__).resolve().parent / "cases_500.jsonl"
out.write_text(
    "\n".join(json.dumps(item, ensure_ascii=False) for item in CASES),
    encoding="utf-8",
)
print(f"wrote {len(CASES)} cases -> {out}")

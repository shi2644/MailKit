"""用户画像结构。

`PROFILE_SLOTS` 是画像采集、提示词和前端共用的唯一槽位定义。
新增画像维度时优先加到这里；需要临时字段时放 `extras`，稳定后再升列。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

IdentityType = Literal[
    "student",
    "employed",
    "creator",
    "founder",
    "job_seeker",
    "freelancer",
    "between_jobs",
    "caregiver",
    "retired",
    "other",
]
Stage = Literal["undergrad", "master", "phd", "none"]
Rhythm = Literal["morning", "evening", "weekend", "anytime"]
ReminderIntensity = Literal["important_instant", "daily_digest", "quiet"]
FactCategory = Literal[
    "identity",
    "preference",
    "state",
    "goal",
    "constraint",
    "context",
    "trait",
]
Polarity = Literal["like", "dislike", "neutral"]

IDENTITY_TYPES: tuple[str, ...] = (
    "student",
    "employed",
    "creator",
    "founder",
    "job_seeker",
    "freelancer",
    "between_jobs",
    "caregiver",
    "retired",
    "other",
)
STAGES: tuple[str, ...] = ("undergrad", "master", "phd", "none")
RHYTHMS: tuple[str, ...] = ("morning", "evening", "weekend", "anytime")
REMINDER_INTENSITIES: tuple[str, ...] = (
    "important_instant",
    "daily_digest",
    "quiet",
)

#: 系统预置主题；与 docs/06 的 Topic 字典一致。
TOPIC_OPTIONS: dict[str, str] = {
    "career": "实习与校招",
    "academic": "论文与会议",
    "scholarship": "奖学金通知",
    "lab": "实验室动态",
    "billing": "账单与续费",
    "security": "账号与安全",
    "campus": "校园通知",
    "life": "生活与兴趣",
}


class ProfileSlot(BaseModel):
    """一个可采集的画像槽位。"""

    key: str
    label: str
    question: str
    kind: Literal["enum", "text", "list"]
    options: tuple[str, ...] = ()
    multi: bool = False
    #: 是否作为聊天引导的必问槽位（topics 走多选，不逐条追问）。
    chat: bool = True


PROFILE_SLOTS: tuple[ProfileSlot, ...] = (
    ProfileSlot(
        key="identity_type",
        label="身份",
        question="你现在主要是学生、在职，还是做自己的事？",
        kind="enum",
        options=IDENTITY_TYPES,
    ),
    ProfileSlot(
        key="stage",
        label="阶段",
        question="你目前是本科、硕士还是博士阶段？",
        kind="enum",
        options=STAGES,
    ),
    ProfileSlot(
        key="major",
        label="专业/领域",
        question="你的专业或主要领域是什么？",
        kind="text",
    ),
    ProfileSlot(
        key="research_directions",
        label="方向",
        question="你最近在研究或重点关注哪些方向？",
        kind="list",
    ),
    ProfileSlot(
        key="work_content",
        label="在忙什么",
        question="最近主要在忙什么？比如项目、求职或论文。",
        kind="text",
    ),
    ProfileSlot(
        key="personality",
        label="性格",
        question="用几个词形容一下你的性格？比如理性、好奇、慢热。",
        kind="list",
    ),
    ProfileSlot(
        key="mbti",
        label="MBTI",
        question="你知道自己的 MBTI 吗？比如 INTJ；不确定也可以说跳过。",
        kind="text",
    ),
    ProfileSlot(
        key="wants",
        label="想做的事",
        question="最近有什么想做或想尝试的事？旅行、技能、爱好都算。",
        kind="list",
    ),
    ProfileSlot(
        key="rhythms",
        label="活跃时段",
        question="你通常什么时候看消息？早上、晚上还是周末？",
        kind="enum",
        options=RHYTHMS,
        multi=True,
    ),
    ProfileSlot(
        key="reminder_intensity",
        label="提醒强度",
        question="重要邮件要立刻提醒，还是每天汇总一次？",
        kind="enum",
        options=REMINDER_INTENSITIES,
    ),
    ProfileSlot(
        key="topics",
        label="关注主题",
        question="下面这些主题里，哪些是你真正关心的？",
        kind="enum",
        options=tuple(TOPIC_OPTIONS),
        multi=True,
        chat=False,
    ),
)

SLOT_KEYS: tuple[str, ...] = tuple(slot.key for slot in PROFILE_SLOTS)
CHAT_SLOT_KEYS: tuple[str, ...] = tuple(
    slot.key for slot in PROFILE_SLOTS if slot.chat
)

#: 中文口语到 canonical 值的映射，供无模型时兜底与模型纠偏。
SLOT_ALIASES: dict[str, dict[str, str]] = {
    "identity_type": {
        "student": "student",
        "employed": "employed",
        "creator": "creator",
        "founder": "founder",
        "job_seeker": "job_seeker",
        "freelancer": "freelancer",
        "between_jobs": "between_jobs",
        "caregiver": "caregiver",
        "retired": "retired",
        "other": "other",
        "学生": "student",
        "本科生": "student",
        "研究生": "student",
        "硕士生": "student",
        "博士生": "student",
        "工作": "employed",
        "在职": "employed",
        "上班": "employed",
        "打工人": "employed",
        "创作者": "creator",
        "博主": "creator",
        "自媒体": "creator",
        "创业": "founder",
        "创始人": "founder",
        "创业者": "founder",
        "自由职业": "freelancer",
        "自由职业者": "freelancer",
        "求职": "job_seeker",
        "找工作": "job_seeker",
        "待业": "between_jobs",
        "失业": "between_jobs",
        "退休": "retired",
        "照护": "caregiver",
        "照顾家人": "caregiver",
        "做自己的事": "other",
        "做自己的": "other",
        "自己的事": "other",
        "其他": "other",
    },
    "stage": {
        "undergrad": "undergrad",
        "master": "master",
        "phd": "phd",
        "none": "none",
        "本科": "undergrad",
        "大一": "undergrad",
        "大二": "undergrad",
        "大三": "undergrad",
        "大四": "undergrad",
        "硕士": "master",
        "研一": "master",
        "研二": "master",
        "研三": "master",
        "博士": "phd",
        "博一": "phd",
        "博二": "phd",
        "博三": "phd",
        "无": "none",
    },
    "rhythms": {
        "morning": "morning",
        "evening": "evening",
        "weekend": "weekend",
        "anytime": "anytime",
        "早上": "morning",
        "上午": "morning",
        "晚上": "evening",
        "下班后": "evening",
        "周末": "weekend",
        "随时": "anytime",
        "都行": "anytime",
    },
    "reminder_intensity": {
        "important_instant": "important_instant",
        "daily_digest": "daily_digest",
        "quiet": "quiet",
        "立刻": "important_instant",
        "马上": "important_instant",
        "重要": "important_instant",
        "汇总": "daily_digest",
        "每天": "daily_digest",
        "安静": "quiet",
        "不要提醒": "quiet",
    },
    "topics": {name: code for code, name in TOPIC_OPTIONS.items()},
}


def _clean_list(values: list[str] | None, limit: int) -> list[str] | None:
    """去空白、去重并限制条数。"""
    if values is None:
        return None
    cleaned: list[str] = []
    for value in values:
        text = value.strip()
        if text and text not in cleaned:
            cleaned.append(text[:limit])
    return cleaned


class ProfileTopicInput(BaseModel):
    """更新画像主题时的一项。"""

    code: str = Field(min_length=1, max_length=50)
    weight: int = Field(default=5, ge=0, le=10)
    muted: bool = False


class ProfileTopicResponse(ProfileTopicInput):
    """画像主题及字典名称。"""

    name: str = ""
    source: str = "chat"


class ProfilePatchRequest(BaseModel):
    """手动或对话更新画像；未提交的字段保持不变。"""

    identity_type: IdentityType | None = None
    stage: Stage | None = None
    major: str | None = Field(default=None, max_length=100)
    research_directions: list[str] | None = Field(default=None, max_length=10)
    work_content: str | None = Field(default=None, max_length=500)
    personality: list[str] | None = Field(default=None, max_length=8)
    mbti: str | None = Field(default=None, max_length=20)
    wants: list[str] | None = Field(default=None, max_length=10)
    interests: list[str] | None = Field(default=None, max_length=10)
    rhythms: list[Rhythm] | None = Field(default=None, max_length=4)
    reminder_intensity: ReminderIntensity | None = None
    topics: list[ProfileTopicInput] | None = Field(default=None, max_length=20)
    extras: dict[str, Any] | None = None

    @field_validator("major", "work_content")
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("mbti")
    @classmethod
    def _clean_mbti(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        return value or None

    @field_validator("research_directions", "interests", "personality", "wants")
    @classmethod
    def _clean_lists(cls, value: list[str] | None) -> list[str] | None:
        return _clean_list(value, 50)


class ProfileFactInput(BaseModel):
    """新增或更新一条画像事实。"""

    category: FactCategory
    key: str = Field(min_length=1, max_length=50)
    value: Any
    polarity: Polarity | None = None
    strength: int = Field(default=5, ge=0, le=10)
    confidence: float = Field(default=1.0, ge=0, le=1)
    source: str = Field(default="chat", max_length=20)
    evidence: dict[str, Any] | None = None

    @field_validator("key", "source")
    @classmethod
    def _clean_key(cls, value: str) -> str:
        return value.strip()

    @field_validator("value")
    @classmethod
    def _non_empty_value(cls, value: Any) -> Any:
        if value is None or value == "" or value == [] or value == {}:
            raise ValueError("事实内容不能为空")
        return value


class ProfileFactResponse(ProfileFactInput):
    """返回给客户端的画像事实。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    valid_from: datetime
    valid_to: datetime | None
    last_confirmed_at: datetime | None
    mention_count: int
    created_at: datetime
    updated_at: datetime


class ProfileFactsRequest(BaseModel):
    """批量新增画像事实，并可选结束某些状态。"""

    facts: list[ProfileFactInput] = Field(default_factory=list, max_length=20)
    close_states: list[str] = Field(default_factory=list, max_length=10)


class HypothesisVerdictRequest(BaseModel):
    """用户对一条推断的确认或否认。"""

    verdict: Literal["confirm", "reject"]


class ProfileResponse(BaseModel):
    """当前用户画像快照。"""

    model_config = ConfigDict(from_attributes=True)

    user_id: str
    identity_type: str
    stage: str | None
    major: str | None
    research_directions: list[str]
    work_content: str | None
    personality: list[str]
    mbti: str | None
    wants: list[str]
    interests: list[str]
    rhythms: list[str]
    reminder_intensity: str
    status: str
    source: str
    version: int
    extras: dict[str, Any]
    topics: list[ProfileTopicResponse]
    roles: list[str]
    likes: list[ProfileFactResponse]
    dislikes: list[ProfileFactResponse]
    current_states: list[ProfileFactResponse]
    goals: list[ProfileFactResponse]
    facts: list[ProfileFactResponse]
    #: 待用户确认的推断；确认后进入 facts/current_states，否认后不再复述。
    hypotheses: list[ProfileFactResponse] = Field(default_factory=list)
    filled_slots: list[str]
    next_slot: str | None
    completion: float
    created_at: datetime
    updated_at: datetime


class ProfileSlotQuestion(BaseModel):
    """下一个待采集槽位。"""

    key: str
    label: str
    question: str

"""画像 + AI 研判的邮件推荐与归档决策。"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import Email, EmailAction, EmailAssessment, Mailbox, TopicAlias, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services import email_time_scope, schedule_parser

TZ = ZoneInfo("Asia/Shanghai")
CANDIDATE_DAYS = 30
ACTIVE_CANDIDATE_DAYS = 120
CANDIDATE_LIMIT = 100
ACTIVE_CANDIDATE_LIMIT = 300
MAX_PER_SENDER = 2
RECOMMEND_RERANK_TIMEOUT = 6.0
#: 推荐分达到该值时不自动归档，避免把真正相关的内容清掉。
AI_ARCHIVE_SCORE = 50

TOPIC_LABELS = {
    "ai": "人工智能",
    "academic": "学术讲座",
    "career": "实习就业",
    "scholarship": "奖学金",
    "campus": "校园活动",
    "life": "生活兴趣",
    "course": "课程学业",
    "billing": "缴费账单",
    "security": "账号安全",
}

TOPIC_RULES: dict[str, tuple[str, ...]] = {
    "ai": (
        "人工智能",
        "大模型",
        "机器学习",
        "深度学习",
        "强化学习",
        "多模态",
        "具身智能",
        "自然语言",
        "计算机视觉",
        "nlp",
        "llm",
    ),
    "academic": (
        "学术",
        "论文",
        "科研",
        "会议",
        "讲座",
        "论坛",
        "研讨",
        "seminar",
        "老师",
        "教授",
        "教务",
    ),
    "career": (
        "实习",
        "校招",
        "招聘",
        "求职",
        "职业",
        "面试",
        "简历",
        "企业参访",
        "宣讲",
        "创业",
        "创始人",
        "startup",
    ),
    "scholarship": ("奖学金", "助学金", "资助", "奖助"),
    "campus": (
        "校园",
        "社团",
        "宿生会",
        "书院",
        "学生会",
        "志愿",
        "比赛",
        "竞赛",
    ),
    "life": (
        "音乐",
        "音乐会",
        "演唱会",
        "演奏会",
        "音乐节",
        "电影",
        "放映",
        "展览",
        "开放麦",
        "open mic",
        "篮球",
        "运动",
        "健身",
        "羽毛球",
        "摄影",
        "唱跳",
        "舞蹈",
    ),
    "course": (
        "课程",
        "作业",
        "考试",
        "课表",
        "选课",
        "退课",
        "成绩",
        "教学",
        "作业",
    ),
    "billing": ("缴费", "账单", "欠费", "续费", "付款"),
    "security": ("验证码", "密码", "账号", "登录", "安全"),
}

CATEGORY_TOPICS: dict[str, tuple[str, ...]] = {
    "讲座": ("academic",),
    "学术会议": ("academic",),
    "工作坊": ("academic",),
    "演出": ("life",),
    "展览": ("life",),
    "体育赛事": ("life",),
    "招聘宣讲": ("career",),
    "社团招新": ("campus",),
    "志愿服务": ("campus",),
    "竞赛": ("academic", "campus"),
}

_ACTION_WORDS = ("报名", "提交", "缴费", "回复", "审批", "决策", "申请", "注册")
_EVENT_CATEGORIES = {
    "演出",
    "学术会议",
    "讲座",
    "社团招新",
    "体育赛事",
    "招聘宣讲",
    "志愿服务",
    "竞赛",
    "工作坊",
    "展览",
}
_MISMATCH_BACHELOR = ("仅限本科", "限本科生", "本科生专场")
_MISMATCH_MASTER = ("仅限硕士", "限硕士", "硕士生专场")
_MISMATCH_PHD = ("仅限博士", "限博士", "博士生专场")


@dataclass(slots=True)
class ProfileSignals:
    """推荐用的画像信号。"""

    topics: dict[str, int]
    interests: list[str]
    wants: list[str]
    likes: list[str]
    dislikes: list[str]
    major: str = ""
    stage: str = ""
    research_directions: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    canonical_topics: dict[str, int] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (
            self.canonical_topics
            or self.topics
            or self.likes
            or self.likes
            or self.wants
        )

    @classmethod
    def from_snapshot(cls, snapshot: dict[str, object]) -> ProfileSignals:
        topics = {
            str(item.get("code")): int(item.get("weight") or 0)
            for item in snapshot.get("topics", [])
            if isinstance(item, dict) and item.get("code")
        }
        likes = [
            str(item.get("target"))
            for item in snapshot.get("likes", [])
            if isinstance(item, dict) and item.get("target")
        ]
        dislikes = [
            str(item.get("target"))
            for item in snapshot.get("dislikes", [])
            if isinstance(item, dict) and item.get("target")
        ]
        signals = cls(
            topics=topics,
            interests=[],
            wants=[str(item) for item in snapshot.get("wants", [])],
            likes=likes,
            dislikes=dislikes,
            major=str(snapshot.get("major") or ""),
            stage=str(snapshot.get("stage") or ""),
            research_directions=[
                str(item) for item in snapshot.get("research_directions", [])
            ],
            roles=[str(item) for item in snapshot.get("roles", [])],
            states=[
                str(item.get("state") or "")
                for item in snapshot.get("current_states", [])
                if isinstance(item, dict) and item.get("state")
            ],
        )
        signals.canonical_topics = signals._build_topic_weights()
        return signals

    def _build_topic_weights(self) -> dict[str, int]:
        weights = dict(self.topics)
        sources = [
            *self.likes,
            *self.wants,
            *self.research_directions,
            self.major,
        ]
        for text in sources:
            if not text:
                continue
            for code in canonical_topics(text):
                weights[code] = max(weights.get(code, 0), 6)
        return weights


@dataclass(slots=True)
class Candidate:
    """邮件在推荐/归档中的结构化视图。"""

    email: Email
    assessment: EmailAssessment | None
    topics: set[str]
    raw_tags: list[str]
    kind: str
    action: str
    impact: float
    confidence: float
    status: str
    open_at: datetime | None
    last_at: datetime | None
    fingerprint: str


@dataclass(slots=True)
class ScoredEmail:
    """推荐候选与理由。"""

    email: Email
    assessment: EmailAssessment | None
    score: int
    reasons: list[str]
    candidate: Candidate | None = None
    reason_text: str | None = None
    #: 方案一规则置信度 0–1；越低越需要方案二裁决。
    rule_confidence: float = 0.0
    #: recommend / ambiguous / reject
    band: str = "recommend"


def _as_text(value: object) -> str:
    return " ".join(str(value or "").split()).strip()


def _email_text(email: Email, assessment: EmailAssessment | None) -> str:
    parts = [email.subject or "", email.snippet or "", email.sender_name or ""]
    if assessment:
        parts.extend(
            [
                assessment.summary or "",
                assessment.why_text or "",
                " ".join(str(item) for item in assessment.topics or []),
            ]
        )
    return " ".join(parts).casefold()


def _canonical_topics(
    text: str,
    tags: tuple[str, ...] = (),
    aliases: dict[str, tuple[str, ...]] | None = None,
) -> set[str]:
    haystack = " ".join([text, *tags]).casefold()
    found: set[str] = set()
    for tag in tags:
        for code in (aliases or {}).get(str(tag).strip().casefold(), ()):
            found.add(code)
    for code, words in TOPIC_RULES.items():
        if any(word.casefold() in haystack for word in words):
            found.add(code)
    if re.search(r"(?<![a-z])ai(?![a-z])", haystack):
        found.add("ai")
    for tag in tags:
        value = str(tag).strip()
        if value in TOPIC_LABELS:
            found.add(value)
        for code, values in CATEGORY_TOPICS.items():
            if value == code:
                found.update(values)
    return found


def canonical_topics(
    text: str,
    tags: tuple[str, ...] = (),
    aliases: dict[str, tuple[str, ...]] | None = None,
) -> set[str]:
    """把自由文本/标签归一化为推荐主题。"""
    return _canonical_topics(text, tags, aliases)


async def load_topic_aliases(session: AsyncSession) -> dict[str, tuple[str, ...]]:
    """加载已审核通过的动态标签别名。"""
    rows = (
        await session.execute(
            select(TopicAlias.tag, TopicAlias.canonical_topic).where(
                TopicAlias.status == "approved"
            )
        )
    ).all()
    result: dict[str, list[str]] = {}
    for tag, code in rows:
        result.setdefault(str(tag).casefold(), []).append(str(code))
    return {key: tuple(dict.fromkeys(value)) for key, value in result.items()}


async def _record_alias_suggestions(
    session: AsyncSession,
    suggestions: list[dict[str, object]],
    email_id: str,
) -> None:
    """保存 LLM 提出的新标签；重复且高置信时自动转正。"""
    for item in suggestions:
        tag = str(item.get("tag") or "").strip()[:80]
        code = str(item.get("canonical_topic") or "").strip()
        if not tag or code not in TOPIC_LABELS:
            continue
        try:
            confidence = max(0.0, min(1.0, float(item.get("confidence") or 0.0)))
        except (TypeError, ValueError):
            confidence = 0.0
        alias = await session.scalar(
            select(TopicAlias).where(
                TopicAlias.tag == tag,
                TopicAlias.canonical_topic == code,
            )
        )
        if alias is None:
            alias = TopicAlias(
                tag=tag,
                canonical_topic=code,
                parent_topic=str(item.get("parent_topic") or "")[:30] or None,
                polarity=str(item.get("polarity") or "")[:10] or None,
                status="pending",
                source="llm",
                confidence=confidence,
                hit_count=1,
                sample_email_ids=[email_id],
            )
            session.add(alias)
        else:
            alias.hit_count = int(alias.hit_count or 0) + 1
            alias.confidence = max(float(alias.confidence or 0.0), confidence)
            samples = list(alias.sample_email_ids or [])
            if email_id not in samples:
                samples.append(email_id)
            alias.sample_email_ids = samples[-10:]
            if alias.hit_count >= 3 and alias.confidence >= 0.9:
                alias.status = "approved"
        await session.flush()


def _guess(assessment: EmailAssessment | None) -> dict[str, object]:
    if not assessment or not isinstance(assessment.analysis_json, dict):
        return {}
    guess = assessment.analysis_json.get("guess")
    return guess if isinstance(guess, dict) else {}


def _tag_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _intent_text(assessment: EmailAssessment | None, guess: dict[str, object]) -> str:
    intent = guess.get("intent")
    if isinstance(intent, dict):
        return _as_text(intent.get("primary"))
    if isinstance(intent, str):
        return _as_text(intent)
    extracted = assessment.extracted if assessment else None
    if isinstance(extracted, dict):
        return _as_text(extracted.get("intent"))
    return ""


def _impact_score(guess: dict[str, object]) -> float:
    impact = guess.get("missed_impact")
    if not isinstance(impact, dict):
        return 0.0
    try:
        return max(0.0, min(1.0, float(impact.get("score") or 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _build_candidate(
    email: Email,
    assessment: EmailAssessment | None,
    now: datetime,
    aliases: dict[str, tuple[str, ...]] | None = None,
) -> Candidate:
    guess = _guess(assessment)
    if not guess and isinstance(email.analysis_json, dict):
        fallback_guess = email.analysis_json.get("guess")
        if isinstance(fallback_guess, dict):
            guess = fallback_guess
    interest = guess.get("interest_points")
    category = _as_text(interest.get("category")) if isinstance(interest, dict) else ""
    tags = _tag_list(interest.get("tags")) if isinstance(interest, dict) else []
    raw_tags = list(assessment.topics or []) if assessment else []
    raw_tags.extend(tags)
    if category:
        raw_tags.append(category)
    text = _email_text(email, assessment)
    info = email_time_scope.time_info(email, now)
    intent = _intent_text(assessment, guess)
    is_event = bool(guess.get("is_event")) or category in _EVENT_CATEGORIES
    kind = "event" if is_event else ("task" if intent else "info")
    if any(word in intent for word in ("需报名", "需提交", "需缴费", "需回复", "需审批", "需决策")):
        kind = "task"
    event_key = info.last_at.strftime("%Y-%m-%d") if info.last_at else ""
    fingerprint = re.sub(
        r"\s+",
        "",
        f"{(email.subject or '').casefold()}|{(email.sender_address or '').casefold()}|{event_key}",
    )[:120]
    return Candidate(
        email=email,
        assessment=assessment,
        topics=_canonical_topics(text, tuple(raw_tags), aliases)
        | set().union(*(CATEGORY_TOPICS.get(tag, ()) for tag in raw_tags)),
        raw_tags=raw_tags,
        kind=kind,
        action=intent,
        impact=_impact_score(guess),
        confidence=float(assessment.confidence if assessment else 0.0),
        status=info.status,
        open_at=info.open_at,
        last_at=info.last_at,
        fingerprint=fingerprint,
    )


def is_critical(email: Email, assessment: EmailAssessment | None) -> bool:
    """重要或错过风险大的邮件不进入推荐评价/自动归档。"""
    if assessment is not None:
        if assessment.importance == "important":
            return True
        if assessment.urgency in {"urgent", "today"}:
            return True
    return _impact_score(_guess(assessment)) >= 0.7


def _is_disliked(candidate: Candidate, signals: ProfileSignals) -> bool:
    text = _email_text(candidate.email, candidate.assessment)
    for target in signals.dislikes:
        value = target.casefold().strip()
        if not value or value not in text:
            continue
        # “不喜欢会议”不应误伤学术讲座/研讨会。
        if value == "会议" and any(
            word in text for word in ("讲座", "学术会议", "研讨", "论坛", "seminar")
        ):
            continue
        return True
    return False


def _audience_mismatch(candidate: Candidate, signals: ProfileSignals) -> bool:
    text = _email_text(candidate.email, candidate.assessment)
    stage = signals.stage
    if any(word in text for word in _MISMATCH_BACHELOR) and stage not in {"", "undergrad"}:
        return True
    if any(word in text for word in _MISMATCH_MASTER) and stage not in {"", "master"}:
        return True
    if any(word in text for word in _MISMATCH_PHD) and stage not in {"", "phd"}:
        return True
    return False


def _bigrams(text: str) -> set[str]:
    value = re.sub(r"[^\w\u4e00-\u9fff]+", "", text.casefold())
    return {value[index : index + 2] for index in range(max(0, len(value) - 1))}


def _semantic_similarity(candidate: Candidate, signals: ProfileSignals) -> float:
    profile_texts = [
        *signals.likes,
        *signals.wants,
        *signals.research_directions,
        signals.major,
    ]
    best = 0.0
    for tag in candidate.raw_tags:
        tag_text = tag.casefold()
        tag_grams = _bigrams(tag_text)
        for text in profile_texts:
            other = text.casefold()
            if not other:
                continue
            if tag_text in other or other in tag_text:
                best = max(best, 0.9)
                continue
            other_grams = _bigrams(other)
            if tag_grams and other_grams:
                overlap = len(tag_grams & other_grams) / min(
                    len(tag_grams), len(other_grams)
                )
                best = max(best, min(0.85, overlap))
    return best


def _topic_similarity(candidate: Candidate, signals: ProfileSignals) -> float:
    weights = signals.canonical_topics
    if not weights or not candidate.topics:
        return 0.0
    matched = [weights[code] for code in candidate.topics if code in weights]
    return min(1.0, sum(matched) / 12.0)


def _identity_fit(candidate: Candidate, signals: ProfileSignals) -> float:
    if _audience_mismatch(candidate, signals):
        return -1.0
    text = _email_text(candidate.email, candidate.assessment)
    major_tokens = [
        token
        for token in re.split(r"[、，,\s/]+", signals.major.casefold())
        if len(token) >= 2
    ]
    if any(token in text for token in major_tokens):
        return 1.0
    if any(word in text for word in ("全体", "全校", "师生", "同学")):
        return 0.8
    return 0.5


def _state_fit(candidate: Candidate, signals: ProfileSignals) -> float:
    state_text = " ".join(signals.states)
    if not state_text:
        return 0.7
    if "身体" in state_text or "健康" in state_text:
        text = _email_text(candidate.email, candidate.assessment)
        if candidate.kind == "event" and "户外" in text:
            return 0.3
    if "期末" in state_text and candidate.last_at is not None:
        days = (candidate.last_at - datetime.now(UTC)).days
        if 0 <= days <= 7:
            return 0.45
    return 0.8


def _query_similarity(candidate: Candidate, query_keywords: list[str] | None) -> float:
    if not query_keywords:
        return 0.5
    text = _email_text(candidate.email, candidate.assessment)
    hits = sum(1 for word in query_keywords if word and word.casefold() in text)
    return min(1.0, hits / max(1, len(query_keywords)))


def _timeliness(candidate: Candidate, now: datetime) -> int | None:
    if candidate.status == "expired":
        return None
    if candidate.open_at is not None:
        days = (candidate.open_at - now).total_seconds() / 86400
        if days <= 1:
            return 20
        if days <= 3:
            return 17
        if days <= 7:
            return 13
        if days <= 30:
            return 8
        return 5
    if candidate.last_at is not None:
        days = (candidate.last_at - now).total_seconds() / 86400
        if days <= 1:
            return 18
        if days <= 7:
            return 12
        if days <= 30:
            return 7
    return 6


def _actionability(candidate: Candidate) -> int:
    if any(word in candidate.action for word in _ACTION_WORDS):
        return 15
    if candidate.kind == "task":
        return 12
    if candidate.kind == "event":
        return 10
    return 5


def _ai_value(assessment: EmailAssessment | None, candidate: Candidate) -> int:
    if assessment is None:
        return 0
    importance = {"important": 7, "normal": 3, "low": 0}.get(
        assessment.importance, 0
    )
    urgency = {"urgent": 4, "today": 3, "this_week": 2}.get(
        assessment.urgency, 0
    )
    value = importance + urgency + int(candidate.impact * 4) + int(candidate.confidence * 2)
    return max(0, min(15, value))


def _novelty(email: Email, now: datetime) -> int:
    score = 5 if not email.is_read_in_provider else 2
    received = email.received_at
    if received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    age = (now - received.astimezone(UTC)).days
    if age <= 7:
        score += 5
    elif age <= 30:
        score += 3
    else:
        score += 1
    return min(10, score)


def _reason_topics(candidate: Candidate, signals: ProfileSignals) -> str:
    labels = [
        TOPIC_LABELS.get(code, code)
        for code in candidate.topics
        if code in signals.canonical_topics
    ]
    return "、".join(list(dict.fromkeys(labels))[:3])


def _matched_like(candidate: Candidate, signals: ProfileSignals) -> str | None:
    tag_grams = {
        tag.casefold(): _bigrams(tag.casefold()) for tag in candidate.raw_tags
    }
    for like in signals.likes:
        other = like.casefold()
        other_grams = _bigrams(other)
        for tag_text, grams in tag_grams.items():
            if tag_text and (tag_text in other or other in tag_text):
                return like
            if grams and other_grams:
                overlap = len(grams & other_grams) / min(len(grams), len(other_grams))
                if overlap >= 0.6:
                    return like
    return None


def recommendation_reason(
    scored: ScoredEmail,
    signals: ProfileSignals,
    now: datetime | None = None,
    query_keywords: list[str] | None = None,
) -> str:
    """给用户看的推荐理由；确定性规则生成。"""
    candidate = scored.candidate
    if candidate is None:
        return "和你的画像匹配度较高，值得看一眼。"
    current = now or datetime.now(UTC)
    parts: list[str] = []
    text = _email_text(candidate.email, candidate.assessment)
    for word in query_keywords or []:
        if word and word.casefold() in text:
            parts.append(f"正好对上你说的「{word}」")
            break
    labels = [
        TOPIC_LABELS.get(code, code)
        for code in candidate.topics
        if code in signals.canonical_topics
    ]
    if labels:
        parts.append(f"和你关注的{'、'.join(list(dict.fromkeys(labels))[:2])}方向很接近")
    liked = _matched_like(candidate, signals)
    if liked:
        parts.append(f"和你之前提到的「{liked}」很像")
    state_text = " ".join(signals.states)
    if "期末" in state_text and candidate.last_at is not None:
        if candidate.last_at > current:
            parts.append("考虑到你最近在期末周，这封邮件的时间安排相对合适")
    hint = email_time_scope.format_hint(candidate.email, current)
    if hint:
        if "报名截止" in hint:
            parts.append(f"现在报名还来得及，{hint}")
        else:
            parts.append(f"{hint}，还来得及安排")
    if any(word in candidate.action for word in _ACTION_WORDS):
        parts.append("需要报名或提交，记得留意截止时间")
    if not parts:
        parts.append("和你的画像匹配度较高，值得看一眼")
    return "；".join(parts[:2]) + "。"


def archive_reason(
    email: Email,
    assessment: EmailAssessment | None,
    signals: ProfileSignals,
    now: datetime | None = None,
) -> str:
    """给用户看的 AI 归档理由；确定性规则生成。"""
    current = now or datetime.now(UTC)
    candidate = _build_candidate(email, assessment, current)
    if candidate.status == "expired":
        return "活动或报名已经结束，留在待处理里也不会再有新动作，先帮你归档了。"
    if assessment is not None and assessment.decision == "archive":
        if candidate.impact < 0.3:
            return "这封邮件和你现在的关注方向关联不大，错过风险也不高，先帮你收进归档。"
        return "这封邮件和你现在的关注方向关联不大，先帮你收进归档，之后仍然可以找回。"
    if candidate.topics:
        return "这封邮件和你的方向有一点关系，但这次没有进入优先推荐，先归档避免待处理堆积。"
    return "这封邮件暂时没有对上你的关注点，先放进归档，之后仍然可以找回。"


def _score(
    email: Email,
    assessment: EmailAssessment | None,
    signals: ProfileSignals,
    now: datetime,
    query_keywords: list[str] | None = None,
    aliases: dict[str, tuple[str, ...]] | None = None,
    allow_generic_events: bool = False,
) -> ScoredEmail | None:
    candidate = _build_candidate(email, assessment, now, aliases)
    if candidate.status == "expired":
        return None
    if _is_disliked(candidate, signals):
        return None
    identity = _identity_fit(candidate, signals)
    if identity < 0:
        return None

    topic = _topic_similarity(candidate, signals)
    semantic = _semantic_similarity(candidate, signals)
    state = _state_fit(candidate, signals)
    query = _query_similarity(candidate, query_keywords)
    if query_keywords:
        relevance = 40 * (
            0.30 * topic
            + 0.20 * semantic
            + 0.10 * max(0.0, identity)
            + 0.05 * state
            + 0.35 * query
        )
    else:
        relevance = 40 * (
            0.45 * topic
            + 0.25 * semantic
            + 0.15 * max(0.0, identity)
            + 0.15 * state
        )

    important = assessment is not None and assessment.importance == "important"
    urgent = assessment is not None and assessment.urgency in {"urgent", "today"}
    pushed = assessment is not None and assessment.decision == "push"
    has_profile_signal = topic > 0 or semantic >= 0.5
    generic_event = (
        allow_generic_events
        and candidate.kind == "event"
        and not query_keywords
    )
    if query_keywords:
        if query <= 0 and not important and not urgent and not pushed:
            return None
    elif (
        not has_profile_signal
        and not important
        and not urgent
        and not pushed
        and not generic_event
    ):
        return None
    if (
        relevance < 6
        and not important
        and not urgent
        and not pushed
        and not generic_event
    ):
        return None
    if generic_event:
        relevance = max(relevance, 30.0)

    timeliness = _timeliness(candidate, now)
    if timeliness is None:
        return None
    total = (
        int(round(relevance))
        + timeliness
        + _actionability(candidate)
        + _ai_value(assessment, candidate)
        + _novelty(email, now)
    )
    if total <= 0:
        return None

    reasons: list[str] = []
    topic_reason = _reason_topics(candidate, signals)
    if topic_reason:
        reasons.append(topic_reason)
    if semantic >= 0.6:
        reasons.append("与你关注的内容相关")
    if query_keywords and query >= 0.5:
        reasons.append(f"相关：{query_keywords[0]}")
    if any(word in candidate.action for word in _ACTION_WORDS):
        reasons.append(f"需{candidate.action[:8]}")
    if assessment is not None:
        if assessment.urgency == "urgent":
            reasons.append("已临期")
        elif assessment.urgency == "today":
            reasons.append("今天截止")
        elif assessment.importance == "important":
            reasons.append("重要")
    if not email.is_read_in_provider:
        reasons.append("未读")
    matched_topics = [
        code for code in candidate.topics if code in signals.canonical_topics
    ]
    coverage = (
        len(matched_topics) / max(1, len(candidate.topics))
        if candidate.topics
        else 0.0
    )
    data_confidence = float(assessment.confidence if assessment else 0.5)
    confidence = (
        0.25
        + 0.35 * topic
        + 0.15 * semantic
        + 0.10 * max(0.0, identity)
        + 0.15 * data_confidence
    )
    if coverage < 0.5:
        confidence = min(confidence, 0.55)
    if not signals.canonical_topics:
        confidence = min(confidence, 0.45)
    if candidate.status == "unknown":
        confidence -= 0.05
    confidence = max(0.0, min(1.0, confidence))
    final_score = min(100, total)
    if generic_event and final_score >= 45:
        band = "recommend"
    elif query_keywords and query >= 0.2:
        band = "recommend" if final_score >= 45 else "ambiguous"
    elif final_score >= 80 and confidence >= 0.7:
        band = "recommend"
    elif final_score <= 35:
        band = "reject"
    else:
        band = "ambiguous"
    scored = ScoredEmail(
        email=email,
        assessment=assessment,
        score=final_score,
        reasons=list(dict.fromkeys(reasons))[:3],
        candidate=candidate,
        rule_confidence=confidence,
        band=band,
    )
    scored.reason_text = recommendation_reason(
        scored, signals, now, query_keywords
    )
    return scored


def score_email(
    email: Email,
    assessment: EmailAssessment | None,
    signals: ProfileSignals,
    now: datetime,
    aliases: dict[str, tuple[str, ...]] | None = None,
) -> ScoredEmail | None:
    """供收件箱批量评价单封邮件。"""
    return _score(email, assessment, signals, now, aliases=aliases)


def should_archive(
    email: Email,
    assessment: EmailAssessment | None,
    signals: ProfileSignals,
    now: datetime,
    aliases: dict[str, tuple[str, ...]] | None = None,
) -> bool:
    """AI 判定归档，且画像匹配度不高时自动归档。"""
    if assessment is None or email.status not in {"received", "pending"}:
        return False
    if is_critical(email, assessment):
        return False
    if assessment.decision != "archive":
        return False
    scored = _score(email, assessment, signals, now, aliases=aliases)
    return scored is None or scored.score < AI_ARCHIVE_SCORE


async def recommend(
    session: AsyncSession,
    user: User,
    signals: ProfileSignals,
    *,
    limit: int = 3,
    keywords: list[str] | None = None,
    topics: set[str] | None = None,
    days: int | None = None,
    active_only: bool = False,
    activity_from: datetime | None = None,
    activity_to: datetime | None = None,
    now: datetime | None = None,
    allow_generic_events: bool = False,
) -> list[ScoredEmail]:
    """从近期邮件中评分；可按 query 关键词/主题/时间窗过滤。"""
    current = now or datetime.now(UTC)
    aliases = await load_topic_aliases(session)
    cutoff_days = (
        ACTIVE_CANDIDATE_DAYS if active_only else days or CANDIDATE_DAYS
    )
    cutoff = current - timedelta(days=cutoff_days)
    rows = (
        await session.execute(
            select(Email, EmailAssessment)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
            .where(
                Mailbox.user_id == user.id,
                Email.received_at >= cutoff,
                Email.activity == "active",
                Email.not_interested.is_(False),
                Email.status.in_(("pending", "received", "archived")),
            )
            .order_by(Email.received_at.desc())
            .limit(
                ACTIVE_CANDIDATE_LIMIT
                if active_only
                else CANDIDATE_LIMIT
            )
        )
    ).all()

    scored = [
        item
        for email, assessment in rows
        if (
            item := _score(
                email,
                assessment,
                signals,
                current,
                query_keywords=keywords,
                aliases=aliases,
                allow_generic_events=allow_generic_events,
            )
        )
        is not None
    ]
    scored = [item for item in scored if item.band != "reject"]
    ambiguous = [
        item for item in scored if item.band == "ambiguous"
    ][:10]
    if ambiguous and not signals.empty:
        judged = await _llm_judge_ambiguous(
            session, ambiguous, signals, keywords, user.id
        )
        if judged is not None:
            kept: list[ScoredEmail] = []
            for item in scored:
                if item.band != "ambiguous":
                    kept.append(item)
                    continue
                decision = judged.get(item.email.id)
                if decision is None:
                    continue
                if decision["decision"] == "recommend":
                    item.score = max(
                        item.score,
                        int(50 + 50 * float(decision["relevance"])),
                    )
                    item.band = "recommend_llm"
                    if decision.get("reason"):
                        item.reason_text = str(decision["reason"])[:300]
                    kept.append(item)
            scored = kept
    if keywords:
        lowered = [word.casefold() for word in keywords if word]
        scored = [
            item
            for item in scored
            if any(
                word in _email_text(item.email, item.assessment)
                for word in lowered
            )
        ]
    if topics:
        normalized = {str(code) for code in topics}
        scored = [
            item
            for item in scored
            if item.candidate is not None
            and normalized.intersection(item.candidate.topics)
        ]
    opened: list[tuple[datetime, ScoredEmail]] = []
    if active_only:
        unknown: list[ScoredEmail] = []
        for item in scored:
            info = email_time_scope.time_info(item.email, current)
            if info.status != "open" or info.open_at is None:
                if info.status == "unknown":
                    unknown.append(item)
                continue
            if activity_from and info.open_at < activity_from:
                continue
            if activity_to and info.open_at >= activity_to:
                continue
            opened.append((info.open_at, item))
        if opened:
            opened.sort(key=lambda pair: pair[0])
            scored = [item for _, item in opened]
        else:
            scored = unknown[:3]
    if not active_only or not opened:
        scored.sort(
            key=lambda item: (item.score, item.email.received_at),
            reverse=True,
        )

    by_thread: dict[str, ScoredEmail] = {}
    for item in scored:
        key = item.email.thread_id or (item.email.subject or "").strip().lower()
        if not key:
            key = item.email.id
        if key not in by_thread:
            by_thread[key] = item

    picked: list[ScoredEmail] = []
    deferred: list[ScoredEmail] = []
    sender_counts: dict[str, int] = {}
    fingerprints: set[str] = set()
    recall_limit = max(limit, 10)
    for item in by_thread.values():
        fingerprint = item.candidate.fingerprint if item.candidate else ""
        if fingerprint and fingerprint in fingerprints:
            continue
        sender = (item.email.sender_address or "").lower()
        if sender_counts.get(sender, 0) >= MAX_PER_SENDER:
            deferred.append(item)
            continue
        picked.append(item)
        if fingerprint:
            fingerprints.add(fingerprint)
        sender_counts[sender] = sender_counts.get(sender, 0) + 1
        if len(picked) >= recall_limit:
            break

    if len(picked) < recall_limit:
        picked.extend(deferred[: recall_limit - len(picked)])
    return picked[:limit]


async def _llm_judge_ambiguous(
    session: AsyncSession,
    items: list[ScoredEmail],
    signals: ProfileSignals,
    keywords: list[str] | None,
    user_id: str,
) -> dict[str, dict[str, object]] | None:
    """只对规则模糊候选做一次 LLM 裁决，并沉淀新标签规则。"""
    if not items or not settings.llm_api_key.get_secret_value():
        return None
    candidates = [
        {
            "id": item.email.id,
            "title": (item.email.subject or "")[:100],
            "topics": sorted(item.candidate.topics) if item.candidate else [],
            "raw_tags": item.candidate.raw_tags[:10] if item.candidate else [],
            "summary": (
                item.assessment.summary
                if item.assessment
                else item.email.snippet
            )[:180],
            "time": email_time_scope.format_hint(item.email),
            "rule_score": item.score,
            "rule_confidence": round(item.rule_confidence, 2),
            "impact": item.candidate.impact if item.candidate else 0,
            "intent": item.candidate.action if item.candidate else "",
        }
        for item in items
    ]
    prompt = (
        "你是推荐模糊区间裁决器。只判断给定候选是否值得推荐给该用户。"
        "只输出 JSON："
        '{"judgments":[{"id":"...","decision":"recommend|reject",'
        '"relevance":0-1,"reason":"不超过60字",'
        '"new_topics":[{"tag":"原始标签","canonical_topic":"ai|academic|career|'
        'scholarship|campus|life|course|billing|security",'
        '"parent_topic":"可选","polarity":"like|dislike|neutral","confidence":0-1}]}]}。'
        "new_topics 只填写规则库未覆盖的新标签；没有就返回空数组。"
        "不得编造候选 id。\n"
        f"画像：{json.dumps({
            'major': signals.major,
            'stage': signals.stage,
            'likes': signals.likes,
            'dislikes': signals.dislikes,
            'interests': [],
            'wants': signals.wants,
            'states': signals.states,
            'canonical_topics': signals.canonical_topics,
        }, ensure_ascii=False)}\n"
        f"用户关键词：{'、'.join(keywords or []) or '无'}\n"
        f"候选：{json.dumps(candidates, ensure_ascii=False)}"
    )
    try:
        raw = await asyncio.wait_for(
            schedule_parser._default_chat(
                settings,
                [
                    {"role": "system", "content": "只输出合法 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                json_mode=True,
            ),
            timeout=RECOMMEND_RERANK_TIMEOUT,
        )
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        data = json.loads(cleaned)
        rows = data.get("judgments") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None
        allowed = {item.email.id: item for item in items}
        result: dict[str, dict[str, object]] = {}
        suggestions_by_email: dict[str, list[dict[str, object]]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            email_id = str(row.get("id") or "")
            if email_id not in allowed:
                continue
            decision = str(row.get("decision") or "reject")
            if decision not in {"recommend", "reject"}:
                decision = "reject"
            try:
                relevance = max(0.0, min(1.0, float(row.get("relevance") or 0)))
            except (TypeError, ValueError):
                relevance = 0.0
            result[email_id] = {
                "decision": decision,
                "relevance": relevance,
                "reason": str(row.get("reason") or ""),
            }
            if decision == "recommend":
                existing = await session.scalar(
                    select(EmailAction.id).where(
                        EmailAction.user_id == user_id,
                        EmailAction.email_id == email_id,
                        EmailAction.action == "ai_recommend",
                        EmailAction.created_at >= datetime.now(UTC) - timedelta(days=3),
                    )
                )
                if existing is None:
                    session.add(
                        EmailAction(
                            user_id=user_id,
                            email_id=email_id,
                            action="ai_recommend",
                            created_at=datetime.now(UTC),
                        )
                    )
            for suggestion in row.get("new_topics") or []:
                if isinstance(suggestion, dict):
                    suggestions_by_email.setdefault(email_id, []).append(
                        suggestion
                    )
        for email_id, suggestions in suggestions_by_email.items():
            await _record_alias_suggestions(
                session, suggestions, email_id
            )
        return result
    except Exception:
        return None


def format_recommendation(item: ScoredEmail, index: int) -> str:
    """单条推荐：日期、发件人、主题、摘要、理由。"""
    email = item.email
    received = email.received_at
    if received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    when = received.astimezone(TZ).strftime("%m-%d")
    sender = email.sender_name or email.sender_address
    summary = ""
    if item.assessment and item.assessment.summary:
        summary = item.assessment.summary.strip()
    elif email.snippet:
        summary = email.snippet.strip()
    line = f"{index}. 📧 {when} {sender}｜{email.subject or '（无主题）'}"
    if email.status == "archived":
        line += "\n   🗂 来自归档"
    time_hint = email_time_scope.format_hint(email)
    if time_hint:
        line += f"\n   ⏰ 时间：{time_hint}"
    if summary:
        line += f"\n   📝 摘要：{summary[:90]}"
    if item.reasons or item.reason_text:
        reason = item.reason_text or "、".join(item.reasons)
        line += f"\n   💡 理由：{reason}"
    return line

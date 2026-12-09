"""用户画像与隐式偏好。

`UserProfile` 保存全局身份与偏好；`ProfileTopic` 保存关注主题权重。
聊天采集用 `extras.answered_slots / skipped_slots` 记录槽位进度，
不新增表也能续接对话。隐式画像仍从行为信号聚合，不干扰显式回答。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.db.models import (
    EmailAction,
    EmailAssessment,
    EmailFeedback,
    ProfileChange,
    ProfileEvidence,
    ProfileFact,
    ProfileTopic,
    Topic,
    User,
    UserProfile,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.schemas.profile import (
    CHAT_SLOT_KEYS,
    PROFILE_SLOTS,
    SLOT_ALIASES,
    TOPIC_OPTIONS,
    ProfileFactInput,
    ProfileFactResponse,
    ProfileFactsRequest,
    ProfilePatchRequest,
    ProfileResponse,
    ProfileTopicResponse,
)

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 30
#: 行为自动生成关注主题已停用；新方案使用画像事实 + 动态主题别名。
IMPLICIT_TOPIC_LEARNING_ENABLED = False
DEFAULT_WEIGHT = 5
MAX_WEIGHT = 10
MIN_WEIGHT = 0

SLOT_BY_KEY = {slot.key: slot for slot in PROFILE_SLOTS}
CHAT_SLOTS = tuple(SLOT_BY_KEY[key] for key in CHAT_SLOT_KEYS)

#: 各类行为对主题权重的增量。
SIGNAL_DELTAS = {
    "important": 1,
    "todo": 1,
    "not_important": -1,
    "archive": -1,
}

ROLE_LABELS = {
    "student": "学生",
    "employed": "在职",
    "creator": "创作者",
    "founder": "创业者",
    "job_seeker": "求职者",
    "freelancer": "自由职业",
    "between_jobs": "待业",
    "caregiver": "照护者",
    "retired": "退休",
    "other": "其他",
}

STAGE_LABELS = {
    "undergrad": "本科",
    "master": "硕士",
    "phd": "博士",
    "none": "无",
}


def _extras(profile: UserProfile) -> dict[str, Any]:
    """读取可扩展字段；兼容旧数据的 None。"""
    return dict(profile.extras or {})


def _slot_set(profile: UserProfile, key: str) -> set[str]:
    """读取 extras 中的字符串列表。"""
    raw = _extras(profile).get(key)
    if not isinstance(raw, list):
        return set()
    return {item for item in raw if isinstance(item, str)}


def slot_value(profile: UserProfile, key: str) -> Any:
    """读取槽位当前值；topics 走关联表，不在 profile 上。"""
    if key == "topics":
        return None
    value = getattr(profile, key, None)
    return list(value) if isinstance(value, list) else value


def is_slot_answered(profile: UserProfile, key: str) -> bool:
    """用户明确回答过，或已有非默认值。"""
    if key in _slot_set(profile, "answered_slots"):
        return True
    value = slot_value(profile, key)
    if key == "identity_type":
        return value not in (None, "", "other")
    if key == "reminder_intensity":
        return value not in (None, "", "important_instant")
    return value not in (None, "", [])


def _applicable_chat_keys(profile: UserProfile) -> list[str]:
    """当前身份下需要采集的槽位；非学生不追问阶段。"""
    keys: list[str] = []
    for key in CHAT_SLOT_KEYS:
        if key == "stage" and profile.identity_type != "student":
            continue
        keys.append(key)
    return keys


def next_slot(profile: UserProfile) -> str | None:
    """下一个待采集槽位；已答或跳过的跳过。"""
    skipped = _slot_set(profile, "skipped_slots")
    for key in _applicable_chat_keys(profile):
        if key in skipped or is_slot_answered(profile, key):
            continue
        return key
    return None


def completion(profile: UserProfile) -> float:
    """已解决槽位占比，用于前端进度条。"""
    keys = _applicable_chat_keys(profile)
    if not keys:
        return 1.0
    skipped = _slot_set(profile, "skipped_slots")
    resolved = sum(
        1 for key in keys if key in skipped or is_slot_answered(profile, key)
    )
    return round(resolved / len(keys), 2)


def filled_slots(profile: UserProfile) -> list[str]:
    """返回用户实际回答过的槽位。"""
    return [key for key in CHAT_SLOT_KEYS if is_slot_answered(profile, key)]


async def get_or_create(session: AsyncSession, user: User) -> UserProfile:
    """读取或创建当前用户的画像。"""
    profile = await session.get(UserProfile, user.id)
    if profile is None:
        profile = UserProfile(
            user_id=user.id,
            identity_type="other",
            status="empty",
            source="chat",
            version=1,
            extras={},
        )
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
    return profile


async def _topic_items(
    session: AsyncSession, user_id: str
) -> list[ProfileTopicResponse]:
    """读取主题及字典名称，按权重降序。"""
    rows = await session.execute(
        select(ProfileTopic, Topic)
        .join(Topic, Topic.code == ProfileTopic.topic_code)
        .where(ProfileTopic.user_id == user_id)
        .order_by(ProfileTopic.weight.desc(), ProfileTopic.created_at.asc())
    )
    return [
        ProfileTopicResponse(
            code=link.topic_code,
            name=topic.name,
            weight=link.weight,
            muted=link.muted,
            source=link.source,
        )
        for link, topic in rows.all()
    ]




def _preference_key(value: str) -> str:
    """把同一件事的不同说法归到一起，用于喜欢/不喜欢冲突消除。"""
    text = re.sub(r"\s+", "", value or "").casefold()
    if text in {"唱歌", "跳舞", "唱歌跳舞", "唱跳"}:
        return "唱跳"
    if text in {"音乐", "听音乐"}:
        return "音乐"
    return text

def _json_key(value: Any) -> str:
    """把事实值归一成可比较的键。"""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except TypeError:
        return str(value)


def _fact_text(value: Any) -> str:
    """从字符串/对象/数组中取可展示文本。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("label", "target", "name", "text"):
            item = value.get(key)
            if isinstance(item, str) and item.strip():
                return item.strip()
    if isinstance(value, list):
        return "、".join(item for item in (_fact_text(v) for v in value) if item)
    return str(value)


def _fact_response(fact: ProfileFact) -> ProfileFactResponse:
    """ORM → 接口事实。"""
    return ProfileFactResponse.model_validate(fact)


def display_text(value: Any) -> str:
    """把事实值转成可展示的一句话。"""
    return _fact_text(value)


async def _hypotheses(
    session: AsyncSession, user_id: str
) -> list[ProfileFact]:
    """读取待用户确认的推断，按创建时间升序。"""
    return list(
        await session.scalars(
            select(ProfileFact)
            .where(
                ProfileFact.user_id == user_id,
                ProfileFact.status == "hypothesis",
            )
            .order_by(ProfileFact.created_at.asc())
        )
    )


async def list_hypotheses_for_prompt(
    session: AsyncSession, user: User
) -> list[dict[str, str]]:
    """给路由/对话用的待确认推断：只含 id 与提示句。"""
    return [
        {"id": fact.id, "text": _fact_text(fact.value)}
        for fact in await _hypotheses(session, user.id)
        if _fact_text(fact.value)
    ]



async def _reconcile_preference_conflicts(
    session: AsyncSession,
    user: User,
) -> bool:
    """同一件事同时有喜欢/不喜欢时，保留最近一次表态。"""
    facts = await _active_facts(session, user.id)
    groups: dict[str, list[ProfileFact]] = {}
    for fact in facts:
        if fact.category != "preference" or not fact.polarity:
            continue
        key = _preference_key(_fact_text(fact.value))
        if key:
            groups.setdefault(key, []).append(fact)
    changed = False
    now = datetime.now(UTC)
    for group in groups.values():
        polarities = {fact.polarity for fact in group}
        if len(polarities) < 2:
            continue
        winner = max(
            group,
            key=lambda fact: fact.last_confirmed_at
            or fact.updated_at
            or fact.created_at,
        )
        for fact in group:
            if fact is winner:
                continue
            fact.status = "superseded"
            fact.valid_to = now
            changed = True
    if changed:
        await session.commit()
    return changed


async def _active_facts(
    session: AsyncSession, user_id: str
) -> list[ProfileFact]:
    """读取仍生效的事实，按创建时间升序。"""
    return list(
        await session.scalars(
            select(ProfileFact)
            .where(
                ProfileFact.user_id == user_id,
                ProfileFact.status == "active",
            )
            .order_by(ProfileFact.created_at.asc())
        )
    )


def _group_facts(
    facts: list[ProfileFact],
) -> tuple[list[str], list[ProfileFact], list[ProfileFact], list[ProfileFact], list[ProfileFact]]:
    """按角色、喜欢、不喜欢、当前状态、目标分组，并按展示文本去重。"""
    roles: list[str] = []
    for fact in facts:
        if fact.category != "identity" or fact.key != "role":
            continue
        text = _fact_text(fact.value)
        if not text:
            continue
        canonical = _identity_fact_value(text)
        role = canonical if canonical else text
        if role not in roles:
            roles.append(role)

    def unique(items: list[ProfileFact]) -> list[ProfileFact]:
        """同展示文本只保留最早一条，避免历史脏数据重复展示。"""
        seen: set[str] = set()
        result: list[ProfileFact] = []
        for fact in items:
            text = _fact_text(fact.value).strip().casefold()
            if not text or text in seen:
                continue
            seen.add(text)
            result.append(fact)
        return result

    likes = unique(
        [
            fact
            for fact in facts
            if fact.category == "preference" and fact.polarity == "like"
        ]
    )
    dislikes = unique(
        [
            fact
            for fact in facts
            if fact.category == "preference" and fact.polarity == "dislike"
        ]
    )
    states = unique([fact for fact in facts if fact.category == "state"])
    goals = unique([fact for fact in facts if fact.category == "goal"])
    return roles, likes, dislikes, states, goals


#: 代词/泛指不能作为稳定偏好保存，避免“我不喜欢这些计划”被记成画像。
_NOISE_PREFERENCE_VALUES = {
    "这些",
    "那些",
    "这个",
    "那个",
    "这些计划",
    "那些计划",
    "这个计划",
    "那个计划",
    "它",
    "它们",
}


def _clean_fact_value(value: Any) -> Any:
    """递归去掉事实值里的首尾空白。"""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, dict):
        return {key: _clean_fact_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [
            item
            for item in (_clean_fact_value(item) for item in value)
            if item not in (None, "", [], {})
        ]
    return value


def _identity_fact_value(text: str) -> str | None:
    """事实里的身份值；显式“其他”保留，无法识别的具体角色不覆盖身份。"""
    normalized = _normalize_value("identity_type", text)
    if normalized:
        return normalized
    canonical = _identity_from_value(text)
    return canonical if canonical and canonical != "other" else None


def _canonical_fact_value(category: str, key: str, value: Any) -> Any:
    """把同一语义的事实收敛到同一个值，减少 role/MBTI 等重复。"""
    cleaned = _clean_fact_value(value)
    if category == "identity" and key == "role":
        text = _fact_text(cleaned)
        canonical = _identity_fact_value(text)
        return canonical if canonical else text
    if category == "trait" and key == "mbti":
        return str(cleaned or "").strip().upper()
    if category == "preference":
        text = _fact_text(cleaned)
        if text.casefold() in _NOISE_PREFERENCE_VALUES:
            raise ValueError("偏好内容过于泛指")
        return cleaned
    return cleaned


def _stage_from_identity_text(text: str) -> str | None:
    """从“硕士生/本科生/博士生”这类身份表述里补出阶段。"""
    for alias in ("本科", "硕士", "博士"):
        if alias in text:
            return _normalize_value("stage", alias)
    return None


def _fact_slot_updates(fact: ProfileFact) -> tuple[str, Any] | None:
    """把一条事实映射到固定槽位；没有对应槽位时返回 None。"""
    text = _fact_text(fact.value)
    if not text:
        return None
    if fact.category == "identity" and fact.key == "role":
        identity = _identity_fact_value(text)
        if identity:
            return "identity_type", identity
        return None
    if fact.category == "identity" and fact.key == "major":
        return "major", text
    if fact.category in {"context", "trait"} and fact.key == "stage":
        value = _normalize_value("stage", text)
        return ("stage", value) if value else None
    if fact.category == "trait" and fact.key == "mbti":
        value = _normalize_value("mbti", text)
        return ("mbti", value) if value else None
    if fact.category == "context" and fact.key == "current_work":
        return "work_content", text
    if fact.category == "trait" and fact.key == "personality":
        values = _fact_list(fact.value)
        return ("personality", values) if values else None
    if fact.category == "trait" and fact.key == "rhythm":
        values = _normalize_value("rhythms", _fact_list(fact.value))
        return ("rhythms", values) if values else None
    if fact.category == "trait" and fact.key == "research_directions":
        values = _fact_list(fact.value)
        return ("research_directions", values) if values else None
    if fact.category == "trait" and fact.key == "reminder_intensity":
        value = _normalize_value("reminder_intensity", text)
        return ("reminder_intensity", value) if value else None
    return None


def _fact_list(value: Any) -> list[str]:
    """把事实值收敛成字符串列表。"""
    if isinstance(value, list):
        return [
            item.strip()[:50]
            for item in (_fact_text(part) for part in value)
            if item and item.strip()
        ]
    text = _fact_text(value)
    if not text:
        return []
    return [
        item.strip()[:50]
        for item in re.split(r"[、，,]", text)
        if item and item.strip()
    ]


async def _sync_profile_slots_from_facts(
    session: AsyncSession,
    user: User,
    profile: UserProfile,
) -> dict[str, Any]:
    """把 facts 回填到固定槽位，并推进 answered_slots。

    事实是丰富画像的原始记录，固定槽位是对话采集进度和基础展示；
    两者必须同步，否则会出现「已经说过专业/阶段/MBTI 但助手还在问」。
    """
    facts = await _active_facts(session, user.id)
    extras = _extras(profile)
    answered = _slot_set(profile, "answered_slots")
    skipped = _slot_set(profile, "skipped_slots")
    diff: dict[str, Any] = {}
    list_values: dict[str, list[str]] = {
        "personality": [],
        "rhythms": [],
        "research_directions": [],
    }

    for fact in facts:
        mapped = _fact_slot_updates(fact)
        if mapped is not None:
            key, value = mapped
            if key in list_values and isinstance(value, list):
                list_values[key].extend(value)
            else:
                old = slot_value(profile, key)
                if old != value:
                    setattr(profile, key, value)
                    diff[key] = {"from": old, "to": value}
            answered.add(key)
            skipped.discard(key)
        if fact.category == "identity" and fact.key == "role":
            stage = _stage_from_identity_text(_fact_text(fact.value))
            if stage:
                old = slot_value(profile, "stage")
                if old != stage:
                    profile.stage = stage
                    diff["stage"] = {"from": old, "to": stage}
                answered.add("stage")
                skipped.discard("stage")
        if fact.category == "goal":
            answered.add("wants")

    for key, values in list_values.items():
        unique = list(dict.fromkeys(value for value in values if value))
        if not unique:
            continue
        old = list(slot_value(profile, key) or [])
        merged = list(dict.fromkeys([*old, *unique]))
        if old != merged:
            setattr(profile, key, merged)
            diff[key] = {"from": old, "to": merged}

    extras["answered_slots"] = sorted(answered)
    extras["skipped_slots"] = sorted(skipped)
    profile.extras = extras
    if profile.status in {"empty", "draft"}:
        profile.status = "active" if next_slot(profile) is None else "draft"
    return diff


async def _upsert_fact_data(
    session: AsyncSession,
    user: User,
    data: dict[str, Any] | ProfileFactInput,
    *,
    default_source: str = "chat",
) -> tuple[ProfileFact, bool]:
    """写入一条事实；同值去重，偏好极性变化时关闭旧记录。"""
    if hasattr(data, "model_dump"):
        data = data.model_dump()
    category = str(data.get("category") or "").strip()
    key = str(data.get("key") or "").strip()
    value = data.get("value")
    if not category or not key or value in (None, "", [], {}):
        raise ValueError("事实内容不完整")
    value = _canonical_fact_value(category, key, value)
    polarity = data.get("polarity")
    if category == "preference" and key in {"like", "dislike"}:
        polarity = key
        key = "preference"
    strength = max(0, min(10, _to_int(data.get("strength"), DEFAULT_WEIGHT)))
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence") or 1.0)))
    except (TypeError, ValueError):
        confidence = 1.0
    source = str(data.get("source") or default_source)[:20]
    evidence = data.get("evidence") if isinstance(data.get("evidence"), dict) else None
    now = datetime.now(UTC)

    active = list(
        await session.scalars(
            select(ProfileFact).where(
                ProfileFact.user_id == user.id,
                ProfileFact.category == category,
                ProfileFact.key == key,
                ProfileFact.status == "active",
            )
        )
    )
    target = _json_key(value)
    match = next(
        (fact for fact in active if _json_key(fact.value) == target), None
    )
    if category == "preference" and polarity:
        wanted = _preference_key(_fact_text(value))
        for other in active:
            if not other.polarity or other.polarity == polarity:
                continue
            if _preference_key(_fact_text(other.value)) != wanted:
                continue
            other.status = "superseded"
            other.valid_to = now
            other.last_confirmed_at = now
            if match is other:
                match = None
    if match is not None:
        if (
            category == "preference"
            and polarity
            and match.polarity
            and polarity != match.polarity
        ):
            match.status = "superseded"
            match.valid_to = now
            match.last_confirmed_at = now
        else:
            match.strength = strength
            match.confidence = max(match.confidence, confidence)
            match.mention_count += 1
            match.last_confirmed_at = now
            match.source = source
            if polarity:
                match.polarity = polarity
            if evidence:
                match.evidence = evidence
            return match, False

    fact = ProfileFact(
        user_id=user.id,
        category=category,
        key=key,
        value=value,
        polarity=polarity,
        strength=strength,
        confidence=confidence,
        source=source,
        status="active",
        valid_from=now,
        last_confirmed_at=now,
        mention_count=1,
        evidence=evidence,
    )
    session.add(fact)
    await session.flush()
    return fact, True


async def _close_states(
    session: AsyncSession, user: User, labels: list[str]
) -> int:
    """结束匹配的当前状态；历史记录保留。"""
    targets = [label.strip() for label in labels if label and label.strip()]
    if not targets:
        return 0
    now = datetime.now(UTC)
    closed = 0
    for fact in await _active_facts(session, user.id):
        if fact.category != "state":
            continue
        text = _fact_text(fact.value)
        if any(target in text or text in target for target in targets):
            fact.status = "ended"
            fact.valid_to = now
            fact.last_confirmed_at = now
            closed += 1
    return closed


async def ensure_legacy_facts(session: AsyncSession, user: User) -> UserProfile:
    """把旧固定字段一次性迁移成事实；用 extras 标记避免重复。"""
    profile = await get_or_create(session, user)
    extras = _extras(profile)
    if extras.get("facts_migrated"):
        return profile
    count = await session.scalar(
        select(func.count())
        .select_from(ProfileFact)
        .where(ProfileFact.user_id == user.id)
    )
    if count:
        extras["facts_migrated"] = True
        profile.extras = extras
        await session.commit()
        await session.refresh(profile)
        return profile

    items: list[dict[str, Any]] = []
    if profile.identity_type not in (None, "", "other"):
        items.append(
            {
                "category": "identity",
                "key": "role",
                "value": profile.identity_type,
                "source": "onboarding",
            }
        )
    if profile.stage:
        items.append(
            {
                "category": "trait",
                "key": "stage",
                "value": profile.stage,
                "source": "onboarding",
            }
        )
    if profile.major:
        items.append(
            {
                "category": "identity",
                "key": "major",
                "value": profile.major,
                "source": "onboarding",
            }
        )
    if profile.research_directions:
        items.append(
            {
                "category": "trait",
                "key": "research_directions",
                "value": list(profile.research_directions),
                "source": "onboarding",
            }
        )
    if profile.work_content:
        items.append(
            {
                "category": "context",
                "key": "current_work",
                "value": profile.work_content,
                "source": "onboarding",
            }
        )
    for interest in profile.interests or []:
        items.append(
            {
                "category": "preference",
                "key": "preference",
                "value": interest,
                "polarity": "like",
                "strength": DEFAULT_WEIGHT,
                "source": "onboarding",
            }
        )
    if profile.rhythms:
        items.append(
            {
                "category": "trait",
                "key": "rhythm",
                "value": list(profile.rhythms),
                "source": "onboarding",
            }
        )
    if profile.reminder_intensity != "important_instant" or (
        "reminder_intensity" in _slot_set(profile, "answered_slots")
    ):
        items.append(
            {
                "category": "trait",
                "key": "reminder_intensity",
                "value": profile.reminder_intensity,
                "source": "onboarding",
            }
        )

    for item in items:
        await _upsert_fact_data(session, user, item, default_source="onboarding")
    extras["facts_migrated"] = True
    profile.extras = extras
    await session.commit()
    await session.refresh(profile)
    return profile


async def serialize(session: AsyncSession, user: User) -> ProfileResponse:
    """把 ORM 画像收敛为接口结构。"""
    await ensure_legacy_facts(session, user)
    await _reconcile_preference_conflicts(session, user)
    profile = await get_or_create(session, user)
    topics = await _topic_items(session, user.id)
    facts = await _active_facts(session, user.id)
    hypotheses = await _hypotheses(session, user.id)
    roles, likes, dislikes, states, goals = _group_facts(facts)
    return ProfileResponse(
        user_id=profile.user_id,
        identity_type=profile.identity_type,
        stage=profile.stage,
        major=profile.major,
        research_directions=list(profile.research_directions or []),
        work_content=profile.work_content,
        personality=list(profile.personality or []),
        mbti=profile.mbti,
        wants=list(profile.wants or []),
        interests=list(profile.interests or []),
        rhythms=list(profile.rhythms or []),
        reminder_intensity=profile.reminder_intensity,
        status=profile.status,
        source=profile.source,
        version=profile.version,
        extras=_extras(profile),
        topics=topics,
        roles=roles,
        likes=[_fact_response(fact) for fact in likes],
        dislikes=[_fact_response(fact) for fact in dislikes],
        current_states=[_fact_response(fact) for fact in states],
        goals=[_fact_response(fact) for fact in goals],
        facts=[_fact_response(fact) for fact in facts],
        hypotheses=[_fact_response(fact) for fact in hypotheses],
        filled_slots=filled_slots(profile),
        next_slot=next_slot(profile),
        completion=completion(profile),
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def _identity_from_value(value: Any) -> str | None:
    """把身份事实收敛到 identity_type；无法识别时标记为 other。"""
    normalized = _normalize_value("identity_type", value)
    if normalized:
        return normalized
    text = str(value or "").strip()
    if not text:
        return None
    if any(word in text for word in ("学生", "本科", "硕士", "研究生", "博士")):
        return "student"
    if any(word in text for word in ("在职", "工作", "上班", "打工")):
        return "employed"
    if any(word in text for word in ("创业", "创始人")):
        return "founder"
    if any(word in text for word in ("自由职业", "自由撰稿")):
        return "freelancer"
    if any(word in text for word in ("求职", "找工作")):
        return "job_seeker"
    return "other"


def _normalize_value(key: str, value: Any) -> Any:
    """把模型/口语输出收敛到模型字段可接受的值；无法识别返回 None。"""
    if value is None:
        return None
    slot = SLOT_BY_KEY.get(key)
    if slot is None:
        return None
    aliases = SLOT_ALIASES.get(key, {})

    if slot.kind == "enum":
        if isinstance(value, str):
            text = value.strip()
            value = aliases.get(text, text)
        if slot.multi:
            if isinstance(value, str):
                value = [value]
            if not isinstance(value, list):
                return None
            items = [
                aliases.get(str(item).strip(), str(item).strip())
                for item in value
                if str(item).strip()
            ]
            allowed = set(slot.options)
            return [item for item in dict.fromkeys(items) if item in allowed] or None
        if isinstance(value, list) and value:
            value = value[0]
        if not isinstance(value, str):
            return None
        text = aliases.get(value.strip(), value.strip())
        if text not in slot.options:
            return None
        return text

    if slot.kind == "list":
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return None
        items = [str(item).strip()[:50] for item in value if str(item).strip()]
        return list(dict.fromkeys(items)) or None

    text = str(value).strip()
    if key == "mbti":
        text = text.upper()
        if not re.fullmatch(r"[EI][NS][TF][JP](?:-[AT])?", text):
            return None
        return text
    return text[:200] or None


def _to_int(value: Any, default: int) -> int:
    """把模型输出的字符串/数字收敛为整数。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


async def _upsert_topics(
    session: AsyncSession,
    profile: UserProfile,
    topics: list[Any],
    source: str,
) -> list[str]:
    """整体替换画像主题，返回新的 code 列表。"""
    existing = {
        link.topic_code: link
        for link in await session.scalars(
            select(ProfileTopic).where(ProfileTopic.user_id == profile.user_id)
        )
    }
    wanted: dict[str, tuple[int, bool]] = {}
    for item in topics:
        if isinstance(item, str):
            code, weight, muted = item.strip(), DEFAULT_WEIGHT, False
        elif isinstance(item, dict):
            code = str(item.get("code") or "").strip()
            weight = _to_int(item.get("weight"), DEFAULT_WEIGHT)
            muted = bool(item.get("muted", False))
        else:
            code = str(getattr(item, "code", "") or "").strip()
            weight = _to_int(getattr(item, "weight", DEFAULT_WEIGHT), DEFAULT_WEIGHT)
            muted = bool(getattr(item, "muted", False))
        if code:
            wanted[code] = (max(MIN_WEIGHT, min(MAX_WEIGHT, weight)), muted)

    for code in list(existing):
        if code not in wanted:
            await session.delete(existing[code])

    for code, (weight, muted) in wanted.items():
        if await session.get(Topic, code) is None:
            session.add(
                Topic(
                    code=code,
                    name=TOPIC_OPTIONS.get(code, code),
                    category="custom" if code not in TOPIC_OPTIONS else "system",
                    is_system=code in TOPIC_OPTIONS,
                )
            )
        link = existing.get(code)
        if link is None:
            session.add(
                ProfileTopic(
                    user_id=profile.user_id,
                    topic_code=code,
                    weight=weight,
                    muted=muted,
                    source=source,
                )
            )
        else:
            link.weight = weight
            link.muted = muted
            link.source = source
    return list(wanted)


async def _apply_updates(
    session: AsyncSession,
    user: User,
    updates: dict[str, Any],
    *,
    source: str,
) -> tuple[ProfileResponse, list[str]]:
    """应用一次画像更新；返回快照与被忽略的字段。"""
    profile = await get_or_create(session, user)
    extras = _extras(profile)
    answered = _slot_set(profile, "answered_slots")
    skipped = _slot_set(profile, "skipped_slots")
    ignored: list[str] = []
    diff: dict[str, Any] = {}

    for key, raw_value in updates.items():
        if key == "extras":
            if isinstance(raw_value, dict):
                extras.update(raw_value)
            continue
        if key == "topics":
            if raw_value is None:
                continue
            before = sorted(extras.get("topic_codes", []))
            after = await _upsert_topics(session, profile, list(raw_value), source)
            if before != sorted(after):
                diff["topics"] = {"from": before, "to": sorted(after)}
            extras["topic_codes"] = sorted(after)
            continue
        if key not in SLOT_BY_KEY:
            ignored.append(key)
            continue
        value = _normalize_value(key, raw_value)
        if value is None:
            if raw_value is not None:
                ignored.append(key)
            continue
        old = slot_value(profile, key)
        if old != value:
            setattr(profile, key, value)
            diff[key] = {"from": old, "to": value}
        answered.add(key)
        skipped.discard(key)

    extras["answered_slots"] = sorted(answered)
    extras["skipped_slots"] = sorted(skipped)
    profile.extras = extras

    if diff:
        old_version = profile.version
        profile.version = old_version + 1
        profile.source = source
        status = "active" if next_slot(profile) is None else "draft"
        profile.status = status
        session.add(
            ProfileChange(
                user_id=profile.user_id,
                version_from=old_version,
                version_to=profile.version,
                diff=diff,
                source=source,
                confirmed_at=datetime.now(UTC) if status == "active" else None,
            )
        )
    elif profile.status == "empty" and answered:
        profile.status = "draft"
        profile.source = source

    await session.commit()
    await session.refresh(profile)
    return await serialize(session, user), ignored


async def apply_patch(
    session: AsyncSession,
    user: User,
    payload: ProfilePatchRequest,
    *,
    source: str = "manual",
) -> ProfileResponse:
    """手动更新画像；Pydantic 已做枚举与长度校验。"""
    updates = payload.model_dump(exclude_unset=True)
    profile, _ = await _apply_updates(session, user, updates, source=source)
    return profile


async def apply_chat_updates(
    session: AsyncSession,
    user: User,
    updates: dict[str, Any],
) -> tuple[ProfileResponse, list[str]]:
    """对话抽取结果入画像；返回快照与被忽略字段。"""
    return await _apply_updates(session, user, updates, source="chat")


async def apply_fact_updates(
    session: AsyncSession,
    user: User,
    payload: ProfileFactsRequest,
    *,
    source: str = "chat",
) -> ProfileResponse:
    """批量写入事实并结束状态；版本 +1，保留 ProfileChange 审计。"""
    profile = await get_or_create(session, user)
    applied: list[dict[str, Any]] = []
    for item in payload.facts:
        try:
            _fact, created = await _upsert_fact_data(
                session, user, item, default_source=source
            )
            if created:
                applied.append(item.model_dump())
            if item.category == "identity" and item.key == "role":
                stage = _stage_from_identity_text(_fact_text(item.value))
                if stage:
                    stage_exists = await session.scalar(
                        select(ProfileFact.id).where(
                            ProfileFact.user_id == user.id,
                            ProfileFact.category.in_(["context", "trait"]),
                            ProfileFact.key == "stage",
                            ProfileFact.status == "active",
                        )
                    )
                    if stage_exists is None:
                        _stage_fact, stage_created = await _upsert_fact_data(
                            session,
                            user,
                            {
                                "category": "context",
                                "key": "stage",
                                "value": stage,
                                "strength": item.strength,
                                "confidence": item.confidence,
                                "source": source,
                            },
                            default_source=source,
                        )
                        if stage_created:
                            applied.append(
                                {
                                    "category": "context",
                                    "key": "stage",
                                    "value": stage,
                                    "source": source,
                                }
                            )
        except (TypeError, ValueError):
            continue
    closed = await _close_states(session, user, payload.close_states)
    slot_diff = await _sync_profile_slots_from_facts(session, user, profile)
    if applied or closed or slot_diff:
        old_version = profile.version
        profile.version = old_version + 1
        profile.source = source
        if profile.status == "empty":
            profile.status = "draft"
        diff: dict[str, Any] = {
            "facts": applied,
            "closed_states": payload.close_states,
            "slots": slot_diff,
        }
        session.add(
            ProfileChange(
                user_id=profile.user_id,
                version_from=old_version,
                version_to=profile.version,
                diff=diff,
                source=source,
                confirmed_at=(
                    datetime.now(UTC) if next_slot(profile) is None else None
                ),
            )
        )
    await session.commit()
    await session.refresh(profile)
    return await serialize(session, user)


async def apply_chat_facts(
    session: AsyncSession,
    user: User,
    facts: list[Any],
    close_states: list[str] | None = None,
) -> tuple[ProfileResponse, list[str]]:
    """对话抽取的事实入画像；非法事实跳过并返回键名。"""
    parsed: list[ProfileFactInput] = []
    ignored: list[str] = []
    for raw in facts:
        try:
            parsed.append(ProfileFactInput.model_validate(raw))
        except Exception:  # noqa: BLE001 - 单条非法不影响其他事实
            if isinstance(raw, dict):
                ignored.append(str(raw.get("key") or raw.get("category") or "unknown"))
    response = await apply_fact_updates(
        session,
        user,
        ProfileFactsRequest(facts=parsed, close_states=close_states or []),
    )
    return response, ignored


async def record_hypothesis(
    session: AsyncSession,
    user: User,
    *,
    category: str,
    key: str,
    value: Any,
    confidence: float,
    basis: str,
    evidence_refs: list[tuple[str, str]],
) -> ProfileFact | None:
    """记录一条待确认推断；同键推断已存在或近期被否认时不重复。

    Args:
        session: 数据库会话。
        user: 当前用户。
        category: 事实分类，例如 state / trait。
        key: 事实语义键，用于去重。
        value: 推断内容，一般是 {"label": "...", "basis": "..."}。
        confidence: 推断置信度，封顶 0.7，确认后才提高。
        basis: 依据说明，供画像页展示。
        evidence_refs: [(ref_type, ref_id)]，只存引用不存正文。

    Returns:
        新建的推断事实；跳过去重时返回 None。
    """
    existing = await session.scalar(
        select(ProfileFact).where(
            ProfileFact.user_id == user.id,
            ProfileFact.category == category,
            ProfileFact.key == key,
            ProfileFact.status.in_(["hypothesis", "active"]),
        )
    )
    if existing is not None:
        return None
    rejected = await session.scalar(
        select(ProfileFact).where(
            ProfileFact.user_id == user.id,
            ProfileFact.category == category,
            ProfileFact.key == key,
            ProfileFact.status == "rejected",
            ProfileFact.created_at >= datetime.now(UTC) - timedelta(days=60),
        )
    )
    if rejected is not None:
        return None

    now = datetime.now(UTC)
    fact = ProfileFact(
        user_id=user.id,
        category=category,
        key=key,
        value=value,
        strength=DEFAULT_WEIGHT,
        confidence=max(0.0, min(0.7, confidence)),
        source="inference",
        status="hypothesis",
        valid_from=now,
        mention_count=1,
        evidence={
            "basis": basis,
            "refs": [ref_id for _, ref_id in evidence_refs[:10]],
        },
    )
    session.add(fact)
    await session.flush()
    for ref_type, ref_id in evidence_refs[:5]:
        session.add(
            ProfileEvidence(
                user_id=user.id,
                fact_id=fact.id,
                kind="email_action",
                ref_type=ref_type,
                ref_id=ref_id,
                signal="negative",
                weight=0.3,
                note=basis[:200],
                observed_at=now,
            )
        )
    return fact


async def resolve_hypothesis(
    session: AsyncSession,
    user: User,
    fact_id: str,
    verdict: str,
) -> ProfileResponse:
    """确认或否认一条推断；确认后转为正式事实，否认后不再重复。

    Args:
        session: 数据库会话。
        user: 当前用户。
        fact_id: 待确认推断的 ID。
        verdict: confirm 或 reject。

    Returns:
        更新后的画像快照。

    Raises:
        NotFoundError: 推断不存在、已处理或不属于当前用户。
    """
    fact = await session.scalar(
        select(ProfileFact).where(
            ProfileFact.id == fact_id,
            ProfileFact.user_id == user.id,
            ProfileFact.status == "hypothesis",
        )
    )
    if fact is None:
        raise NotFoundError("推断不存在或已处理")

    now = datetime.now(UTC)
    confirmed = verdict == "confirm"
    if confirmed:
        fact.status = "active"
        fact.source = "confirmed"
        fact.confidence = max(fact.confidence, 0.9)
        fact.last_confirmed_at = now
    else:
        fact.status = "rejected"
        fact.valid_to = now
        fact.last_confirmed_at = now
    session.add(
        ProfileEvidence(
            user_id=user.id,
            fact_id=fact.id,
            kind="user_verdict",
            ref_type="profile",
            ref_id=fact.id,
            signal="positive" if confirmed else "negative",
            weight=1.0,
            note="用户确认" if confirmed else "用户否认",
            observed_at=now,
        )
    )

    profile = await get_or_create(session, user)
    old_version = profile.version
    profile.version = old_version + 1
    profile.source = "confirmed" if confirmed else "chat"
    session.add(
        ProfileChange(
            user_id=user.id,
            version_from=old_version,
            version_to=profile.version,
            diff={"hypothesis": {"id": fact.id, "verdict": verdict}},
            source="chat",
            confirmed_at=now if confirmed else None,
        )
    )
    await session.commit()
    # updated_at 由数据库 onupdate 生成，提交后已过期；刷新后再序列化。
    await session.refresh(profile)
    return await serialize(session, user)


async def mark_skipped(
    session: AsyncSession, user: User, key: str
) -> ProfileResponse:
    """把槽位标记为跳过，后续不再追问。"""
    profile = await get_or_create(session, user)
    if key not in SLOT_BY_KEY:
        return await serialize(session, user)
    extras = _extras(profile)
    skipped = _slot_set(profile, "skipped_slots")
    answered = _slot_set(profile, "answered_slots")
    skipped.add(key)
    answered.discard(key)
    extras["skipped_slots"] = sorted(skipped)
    extras["answered_slots"] = sorted(answered)
    profile.extras = extras
    if profile.status == "empty":
        profile.status = "draft"
        profile.source = "chat"
    await session.commit()
    await session.refresh(profile)
    return await serialize(session, user)


def next_question(slot_key: str | None) -> str | None:
    """返回槽位对应的引导问句。"""
    if not slot_key:
        return None
    slot = SLOT_BY_KEY.get(slot_key)
    return slot.question if slot else None


async def summary_for_prompt(
    session: AsyncSession, user: User
) -> dict[str, Any]:
    """给聊天/推荐用的紧凑画像快照，不含任何邮件正文。"""
    await ensure_legacy_facts(session, user)
    await _reconcile_preference_conflicts(session, user)
    profile = await get_or_create(session, user)
    topics = [
        item for item in await _topic_items(session, user.id) if not item.muted
    ]
    facts = await _active_facts(session, user.id)
    roles, likes, dislikes, states, goals = _group_facts(facts)
    return {
        "identity_type": profile.identity_type,
        "stage": profile.stage,
        "major": profile.major,
        "research_directions": list(profile.research_directions or []),
        "work_content": profile.work_content,
        "personality": list(profile.personality or []),
        "mbti": profile.mbti,
        "wants": list(profile.wants or []),
        "interests": list(profile.interests or []),
        "rhythms": list(profile.rhythms or []),
        "reminder_intensity": profile.reminder_intensity,
        "roles": list(
            dict.fromkeys(ROLE_LABELS.get(role, role) for role in roles)
        ),
        "likes": [
            {"target": _fact_text(fact.value), "strength": fact.strength}
            for fact in likes
        ],
        "dislikes": [
            {"target": _fact_text(fact.value), "strength": fact.strength}
            for fact in dislikes
        ],
        "current_states": [
            {
                "state": _fact_text(fact.value),
                "strength": fact.strength,
                "since": fact.valid_from.isoformat()
                if fact.valid_from
                else None,
            }
            for fact in states
        ],
        "goals": [_fact_text(fact.value) for fact in goals],
        "constraints": [
            _fact_text(fact.value)
            for fact in facts
            if fact.category == "constraint"
        ],
        "topics": [{"code": item.code, "weight": item.weight} for item in topics],
        "completion": completion(profile),
        "next_slot": next_slot(profile),
    }


def _display_items(values: list[str], limit: int) -> list[str]:
    cleaned = [value.strip() for value in values if value and value.strip()]
    return list(dict.fromkeys(cleaned))[:limit]


def render_summary(profile: ProfileResponse) -> str:
    """把画像渲染成有结构的中文卡片，避免把所有弱信号堆成一句话。"""
    lines: list[str] = []
    roles = list(
        dict.fromkeys(ROLE_LABELS.get(role, role) for role in profile.roles)
    )
    if not roles and profile.identity_type != "other":
        roles = [ROLE_LABELS.get(profile.identity_type, profile.identity_type)]
    if roles:
        lines.append(f"👤 角色：{'、'.join(roles)}")
    education = [
        STAGE_LABELS.get(profile.stage or "", profile.stage or ""),
        profile.major or "",
    ]
    education = [item for item in education if item]
    if education:
        lines.append(f"🎓 学业：{' · '.join(education)}")
    if profile.research_directions:
        lines.append(
            f"🧭 方向：{'、'.join(_display_items(profile.research_directions, 4))}"
        )
    if profile.work_content:
        lines.append(f"💼 在忙：{profile.work_content}")
    traits = _display_items(profile.personality, 6)
    if profile.mbti:
        traits.append(profile.mbti)
    if traits:
        lines.append(f"🧠 性格：{'、'.join(traits)}")
    if profile.wants:
        lines.append(f"🎯 想做：{'、'.join(_display_items(profile.wants, 5))}")

    likes = [
        (_fact_text(item.value), item.strength)
        for item in profile.likes
        if _fact_text(item.value)
    ]
    likes.sort(key=lambda pair: pair[1], reverse=True)
    if likes:
        values = _display_items([value for value, _ in likes], 8)
        lines.append(f"❤️ 喜欢：{'、'.join(values)}")
    dislikes = [
        (_fact_text(item.value), item.strength)
        for item in profile.dislikes
        if _fact_text(item.value)
    ]
    dislikes.sort(key=lambda pair: pair[1], reverse=True)
    if dislikes:
        values = _display_items([value for value, _ in dislikes], 6)
        lines.append(f"🚫 不喜欢：{'、'.join(values)}")

    states = _display_items(
        [_fact_text(item.value) for item in profile.current_states], 4
    )
    if states:
        lines.append(f"🌤 当前：{'、'.join(states)}")
    goals = _display_items(
        [_fact_text(item.value) for item in profile.goals], 4
    )
    if goals:
        lines.append(f"🏁 目标：{'、'.join(goals)}")

    topics = [
        item
        for item in profile.topics
        if not item.muted and item.weight >= 6
    ]
    topics.sort(key=lambda item: item.weight, reverse=True)
    if topics:
        names = [
            item.name or TOPIC_OPTIONS.get(item.code, item.code)
            for item in topics[:8]
        ]
        lines.append(f"📬 关注：{'、'.join(names)}")
    return "\n".join(lines)



def _normalize_item(value: str) -> str:
    return re.sub(r"\s+", "", value or "").casefold()


def _item_matches(value: str, item: str) -> bool:
    """用户点名的项目是事实值的子串时移除；避免反向误删短词。"""
    left = _normalize_item(value)
    right = _normalize_item(item)
    return bool(left and right and (left == right or right in left))


async def remove_profile_items(
    session: AsyncSession,
    user: User,
    items: list[str],
) -> list[str]:
    """从画像中移除用户点名的偏好/主题；返回实际移除的展示文本。"""
    cleaned = [item.strip() for item in items if item and item.strip()]
    if not cleaned:
        return []
    now = datetime.now(UTC)
    removed: list[str] = []
    facts = await _active_facts(session, user.id)
    for fact in facts:
        text = _fact_text(fact.value)
        if not text or not any(_item_matches(text, item) for item in cleaned):
            continue
        fact.status = "archived"
        fact.valid_to = now
        removed.append(text)

    rows = await session.execute(
        select(ProfileTopic, Topic)
        .join(Topic, Topic.code == ProfileTopic.topic_code)
        .where(ProfileTopic.user_id == user.id)
    )
    for link, topic in rows.all():
        name = topic.name or link.topic_code
        if not any(_item_matches(name, item) for item in cleaned):
            continue
        if not link.muted:
            link.muted = True
            removed.append(name)

    profile = await get_or_create(session, user)
    changed = False
    for key in ("interests", "wants", "research_directions"):
        values = list(getattr(profile, key, None) or [])
        kept = [
            value
            for value in values
            if not any(_item_matches(str(value), item) for item in cleaned)
        ]
        if len(kept) != len(values):
            setattr(profile, key, kept)
            removed.extend(
                str(value) for value in values if str(value) not in kept
            )
            changed = True
    if changed:
        profile.version += 1
    if not removed:
        await session.rollback()
        return []
    await session.commit()
    return list(dict.fromkeys(removed))


async def infer_implicit_profile(
    session: AsyncSession, user: User
) -> dict[str, int]:
    """聚合近 30 天行为信号；当前已停用自动关注主题。"""
    if not IMPLICIT_TOPIC_LEARNING_ENABLED:
        return {}
    cutoff = datetime.now(UTC) - timedelta(days=LOOKBACK_DAYS)

    signal_by_topic: dict[str, int] = {}
    for feedback_type, delta in SIGNAL_DELTAS.items():
        if feedback_type in ("important", "not_important"):
            rows = await session.execute(
                select(EmailAssessment.topics)
                .join(EmailFeedback, EmailFeedback.email_id == EmailAssessment.email_id)
                .where(
                    EmailFeedback.user_id == user.id,
                    EmailFeedback.feedback_type == feedback_type,
                    EmailFeedback.created_at >= cutoff,
                )
            )
            topics = [
                item
                for (value,) in rows
                if isinstance(value, list)
                for item in value
                if isinstance(item, str)
            ]
        else:
            rows = await session.execute(
                select(EmailAssessment.topics)
                .join(EmailAction, EmailAction.email_id == EmailAssessment.email_id)
                .where(
                    EmailAction.user_id == user.id,
                    EmailAction.action == feedback_type,
                    EmailAction.created_at >= cutoff,
                )
            )
            topics = [
                item
                for (value,) in rows
                if isinstance(value, list)
                for item in value
                if isinstance(item, str)
            ]
        for topic in topics:
            signal_by_topic[topic] = signal_by_topic.get(topic, 0) + delta

    if not signal_by_topic:
        return {}

    existing = {
        item.topic_code: item
        for item in await session.scalars(
            select(ProfileTopic).where(ProfileTopic.user_id == user.id)
        )
    }
    snapshot: dict[str, int] = {}
    for code, delta in signal_by_topic.items():
        topic = await session.get(Topic, code)
        if topic is None:
            session.add(
                Topic(code=code, name=code, category="custom", is_system=False)
            )
        profile_topic = existing.get(code)
        if profile_topic is None:
            profile_topic = ProfileTopic(
                user_id=user.id,
                topic_code=code,
                weight=DEFAULT_WEIGHT,
                source="behavior",
            )
            session.add(profile_topic)
            existing[code] = profile_topic
        new_weight = max(MIN_WEIGHT, min(MAX_WEIGHT, profile_topic.weight + delta))
        profile_topic.weight = new_weight
        profile_topic.source = "behavior"
        snapshot[code] = new_weight

    await session.commit()
    logger.info(
        "implicit_profile_updated",
        extra={"user_id": user.id, "topics": len(snapshot)},
    )
    return snapshot

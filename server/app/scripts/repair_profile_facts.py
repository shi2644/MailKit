"""修复画像事实流与固定槽位的不一致。

用于修复早期版本产生的数据：
- role 的语义重复（学生/student/计算机专业学生/硕士生）；
- 同一偏好的大小写/空白重复；
- 代词型偏好（“这些计划”）；
- facts 已有 stage/major/MBTI 但 user_profiles 未回填、answered_slots 未推进。

用法（API 容器内）：
    python -m app.scripts.repair_profile_facts --email test@example.com
    python -m app.scripts.repair_profile_facts --all
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
from typing import Any

from shared.db.models import ProfileChange, ProfileFact, User, UserProfile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_factory
from app.services import profile_service

_NOISE_PREFERENCES = {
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


def _later(left: datetime | None, right: datetime | None) -> datetime | None:
    """取较晚时间；兼容 SQLite 的无时区值。"""
    values = [value for value in (left, right) if value is not None]
    if not values:
        return None
    return max(values, key=lambda value: _aware(value))


def _aware(value: datetime) -> datetime:
    """把数据库时间统一成 UTC。"""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _merge_fact(keeper: ProfileFact, others: list[ProfileFact], value: Any) -> None:
    """把重复事实合并到 keeper，历史记录保留为 superseded。"""
    now = datetime.now(UTC)
    keeper.value = value
    keeper.mention_count = sum(fact.mention_count for fact in [keeper, *others])
    keeper.confidence = max(fact.confidence for fact in [keeper, *others])
    confirmed = _later(
        keeper.last_confirmed_at,
        max(
            (fact.last_confirmed_at for fact in others if fact.last_confirmed_at),
            default=None,
        ),
    )
    keeper.last_confirmed_at = confirmed
    for fact in others:
        fact.status = "superseded"
        fact.valid_to = now


async def _repair_user(session: AsyncSession, user: User) -> dict[str, int]:
    """修复单个用户；返回处理计数。"""
    profile = await session.get(UserProfile, user.id)
    if profile is None:
        return {"roles": 0, "preferences": 0, "noise": 0, "slots": 0}

    facts = list(
        await session.scalars(
            select(ProfileFact)
            .where(
                ProfileFact.user_id == user.id,
                ProfileFact.status == "active",
            )
            .order_by(ProfileFact.created_at.asc())
        )
    )
    roles = [fact for fact in facts if fact.category == "identity" and fact.key == "role"]
    preferences = [
        fact for fact in facts if fact.category == "preference"
    ]

    role_groups: dict[str, list[ProfileFact]] = {}
    for fact in roles:
        canonical = profile_service._canonical_fact_value(  # noqa: SLF001
            "identity", "role", fact.value
        )
        role_groups.setdefault(str(canonical), []).append(fact)
    merged_roles = 0
    for value, group in role_groups.items():
        if len(group) <= 1:
            continue
        keeper = max(
            group,
            key=lambda fact: (
                fact.mention_count,
                -_aware(fact.created_at).timestamp(),
            ),
        )
        others = [fact for fact in group if fact.id != keeper.id]
        _merge_fact(keeper, others, value)
        merged_roles += len(others)

    preference_groups: dict[str, list[ProfileFact]] = {}
    noise_archived = 0
    for fact in preferences:
        text = profile_service._fact_text(fact.value).strip()  # noqa: SLF001
        if text.casefold() in _NOISE_PREFERENCES:
            fact.status = "archived"
            fact.valid_to = datetime.now(UTC)
            noise_archived += 1
            continue
        key = text.casefold()
        preference_groups.setdefault(key, []).append(fact)
    merged_preferences = 0
    for group in preference_groups.values():
        if len(group) <= 1:
            continue
        keeper = max(group, key=lambda fact: _aware(fact.created_at))
        others = [fact for fact in group if fact.id != keeper.id]
        _merge_fact(keeper, others, keeper.value)
        merged_preferences += len(others)

    slot_diff = await profile_service._sync_profile_slots_from_facts(  # noqa: SLF001
        session, user, profile
    )
    changed = merged_roles or merged_preferences or noise_archived or slot_diff
    if changed:
        old_version = profile.version
        profile.version = old_version + 1
        profile.source = "repair"
        session.add(
            ProfileChange(
                user_id=user.id,
                version_from=old_version,
                version_to=profile.version,
                diff={
                    "repair": {
                        "roles_merged": merged_roles,
                        "preferences_merged": merged_preferences,
                        "noise_archived": noise_archived,
                        "slots": slot_diff,
                    }
                },
                source="repair",
                confirmed_at=(
                    datetime.now(UTC)
                    if profile_service.next_slot(profile) is None
                    else None
                ),
            )
        )
    await session.commit()
    await session.refresh(profile)
    return {
        "roles": merged_roles,
        "preferences": merged_preferences,
        "noise": noise_archived,
        "slots": len(slot_diff),
    }


async def run(email: str | None, all_users: bool) -> int:
    """执行修复；返回处理的用户数。"""
    factory = get_session_factory()
    async with factory() as session:
        if all_users:
            users = list(await session.scalars(select(User)))
        elif email:
            user = await session.scalar(select(User).where(User.login_email == email))
            users = [user] if user is not None else []
        else:
            users = []
        for user in users:
            result = await _repair_user(session, user)
            print(
                f"{user.login_email or user.id}: roles={result['roles']} "
                f"preferences={result['preferences']} noise={result['noise']} "
                f"slots={result['slots']}"
            )
        return len(users)


def main() -> None:
    parser = argparse.ArgumentParser(description="修复画像事实与固定槽位")
    parser.add_argument("--email", default="", help="只修复指定登录邮箱")
    parser.add_argument("--all", action="store_true", help="修复所有用户")
    args = parser.parse_args()
    count = asyncio.run(run(args.email.strip() or None, args.all))
    print(f"users={count}")


if __name__ == "__main__":
    main()

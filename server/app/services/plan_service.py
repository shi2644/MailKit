"""长计划：把确认后的里程碑/周任务落成日程和计划项。"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import Plan, PlanItem, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.schedule import ScheduleCreate
from app.services import schedule_service

TZ = ZoneInfo("Asia/Shanghai")
MAX_SCHEDULES = 20


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str) or len(value.strip()) < 10:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _local_start(day: date, hour: int = 20) -> datetime:
    return datetime.combine(day, time(hour, 0), tzinfo=TZ)


async def create_plan(
    session: AsyncSession,
    user: User,
    state: dict[str, object],
) -> tuple[Plan, list]:
    """根据确认的草稿创建计划、计划项和日程。"""
    plan_data = state.get("plan")
    data = plan_data if isinstance(plan_data, dict) else {}
    title = str(data.get("title") or state.get("goal") or "我的计划").strip()[:200]
    goal = str(state.get("goal") or "").strip()
    today = datetime.now(TZ).date()
    end_date = _parse_date(state.get("end_date")) or today + timedelta(days=90)
    if end_date < today:
        end_date = today + timedelta(days=7)

    plan = Plan(
        user_id=user.id,
        title=title or "我的计划",
        goal=goal,
        status="active",
        start_date=today,
        end_date=end_date,
        meta={
            "current_level": state.get("current_level"),
            "weekly_hours": state.get("weekly_hours"),
            "constraints": state.get("constraints"),
        },
    )
    session.add(plan)
    await session.flush()

    schedule_payloads: list[ScheduleCreate] = []
    item_specs: list[tuple[str, str, date, str]] = []

    milestones = data.get("milestones")
    if isinstance(milestones, list):
        for item in milestones[:8]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("title") or "").strip()[:200]
            target = _parse_date(item.get("target_date"))
            if not name or target is None or target < today or target > end_date:
                continue
            schedule_payloads.append(
                ScheduleCreate(
                    title=f"里程碑：{name}",
                    start=int(_local_start(target, 9).timestamp()),
                    end=int(_local_start(target, 9).timestamp() + 86400),
                    all_day=True,
                    notes=str(item.get("description") or "")[:1000],
                    urgency="week",
                    kind="notice",
                    source="manual",
                )
            )
            item_specs.append(
                (
                    f"里程碑：{name}",
                    "milestone",
                    target,
                    str(item.get("description") or ""),
                )
            )

    weekly = data.get("weekly_tasks")
    if isinstance(weekly, list):
        for item in weekly:
            if len(schedule_payloads) >= MAX_SCHEDULES:
                break
            if not isinstance(item, dict):
                continue
            name = str(item.get("title") or "").strip()[:200]
            try:
                week = max(1, int(item.get("week") or 1))
            except (TypeError, ValueError):
                week = 1
            start_day = today + timedelta(days=(week - 1) * 7)
            if start_day > end_date:
                continue
            try:
                duration = max(15, min(240, int(item.get("duration_minutes") or 60)))
            except (TypeError, ValueError):
                duration = 60
            if not name:
                continue
            start = _local_start(start_day, 20)
            schedule_payloads.append(
                ScheduleCreate(
                    title=f"计划：{name}",
                    start=int(start.timestamp()),
                    end=int((start + timedelta(minutes=duration)).timestamp()),
                    notes=str(item.get("description") or "")[:1000],
                    urgency="week",
                    kind="notice",
                    source="manual",
                )
            )
            item_specs.append(
                (
                    f"计划：{name}",
                    "weekly",
                    start_day,
                    str(item.get("description") or ""),
                )
            )

    events = []
    if schedule_payloads:
        events = await schedule_service.create_schedules(
            session, user, schedule_payloads
        )

    for index, (name, kind, _day, description) in enumerate(item_specs):
        event = events[index] if index < len(events) else None
        session.add(
            PlanItem(
                plan_id=plan.id,
                title=name,
                description=description[:1000] or None,
                kind=kind,
                scheduled_at=event.start_at if event else None,
                duration_minutes=(
                    int((event.end_at - event.start_at).total_seconds() // 60)
                    if event
                    else 60
                ),
                status="pending",
                sort_order=index,
                calendar_event_id=event.id if event else None,
            )
        )
    await session.commit()
    await session.refresh(plan)
    return plan, events


async def list_plans(session: AsyncSession, user: User) -> list[Plan]:
    return list(
        await session.scalars(
            select(Plan)
            .where(Plan.user_id == user.id, Plan.status == "active")
            .order_by(Plan.created_at.desc())
        )
    )



async def get_plan_detail(
    session: AsyncSession,
    user: User,
    plan_id: str | None = None,
) -> tuple[Plan, list[PlanItem]] | None:
    """读取最近一个进行中的计划及其全部里程碑/周任务。"""
    statement = (
        select(Plan)
        .where(Plan.user_id == user.id, Plan.status == "active")
        .order_by(Plan.created_at.desc())
    )
    if plan_id:
        statement = statement.where(Plan.id == plan_id)
    plan = await session.scalar(statement)
    if plan is None:
        return None
    items = list(
        await session.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id)
            .order_by(PlanItem.sort_order.asc(), PlanItem.created_at.asc())
        )
    )
    return plan, items


async def delete_plan(
    session: AsyncSession,
    user: User,
    plan_id: str,
) -> tuple[Plan, int] | None:
    """删除计划及其关联日程；返回计划和删除的日程数。"""
    detail = await get_plan_detail(session, user, plan_id)
    if detail is None:
        return None
    plan, items = detail
    deleted = 0
    for item in items:
        if not item.calendar_event_id:
            continue
        try:
            await schedule_service.delete_schedule(
                session, user, item.calendar_event_id
            )
            deleted += 1
        except Exception:  # noqa: BLE001 - 日程可能已被用户单独删除
            continue
    await session.delete(plan)
    await session.commit()
    return plan, deleted


def plan_event_start(start_at: datetime) -> datetime:
    """统一成 UTC，供计划项写入。"""
    if start_at.tzinfo is None:
        return start_at.replace(tzinfo=UTC)
    return start_at.astimezone(UTC)

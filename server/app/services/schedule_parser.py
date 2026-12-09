"""自然语言日程解析：加载 `schedule-json-extract` skill 并调用大模型。

只做「文本 → 日程 JSON」的解析，不直接写库；小程序确认后再调用
`POST /schedules` 创建。模型不返回可解析 JSON 或结构不合法时统一抛出
`ServiceUnavailableError`，不把用户文本或模型输出写入日志。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.core.config import Settings, settings
from app.core.errors import ServiceUnavailableError
from app.schemas.schedule import ParsedScheduleEvent, ScheduleParseResponse
from app.services import llm_trace

logger = logging.getLogger(__name__)

INSTRUCTION = (
    "你是日程 JSON 抽取器。严格按给定规则把用户文本转成日程 JSON，"
    "只输出一个 JSON 对象，不要 markdown 代码块，不要解释。"
)
SKILL_NAME = "schedule-json-extract"
DEFAULT_TIMEZONE = "Asia/Shanghai"
MAX_EVENTS = 20
_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

ChatCall = Callable[[Settings, list[dict[str, str]]], Awaitable[str]]


def _skill_path() -> Path:
    """定位随镜像分发的日程 skill。"""
    file_path = Path(__file__).resolve()
    candidates = (
        # 容器：文件在 /app/app/services，skill 在 /app/skill。
        file_path.parents[2] / "skill" / SKILL_NAME / "SKILL.md",
        # 本地：文件在 <repo>/server/app/services。
        file_path.parents[3] / "skill" / SKILL_NAME / "SKILL.md",
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise ServiceUnavailableError("日程解析规则缺失")


@lru_cache(maxsize=1)
def load_skill() -> str:
    """读取日程 skill 规则。"""
    return _skill_path().read_text(encoding="utf-8")


async def _default_chat(
    settings: Settings,
    messages: list[dict[str, str]],
    *,
    json_mode: bool = True,
) -> str:
    """调用 OpenAI 兼容的 chat/completions 接口。"""
    api_key = settings.llm_api_key.get_secret_value()
    if not api_key:
        raise ServiceUnavailableError("日程解析服务未配置")

    payload: dict[str, object] = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": 0.6 if not json_mode else 0.1,
        "max_tokens": 1500,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"

    started = time.perf_counter()
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(
                timeout=settings.llm_timeout_seconds
            ) as client:
                response = await client.post(url, headers=headers, json=payload)
            if response.status_code == 429 or response.status_code >= 500:
                raise RuntimeError(f"HTTP {response.status_code}")
            response.raise_for_status()
            data = response.json()
            content = str(data["choices"][0]["message"]["content"])
            llm_trace.record(
                messages=messages,
                response=content,
                latency_ms=int((time.perf_counter() - started) * 1000),
                model=settings.llm_model,
            )
            return content
        except (httpx.HTTPError, KeyError, IndexError, ValueError, RuntimeError) as exc:
            last_error = exc
            if attempt < 2:
                await asyncio.sleep(min(2 ** (attempt + 1), 8))

    llm_trace.record(
        messages=messages,
        response=None,
        latency_ms=int((time.perf_counter() - started) * 1000),
        model=settings.llm_model,
        error="模型调用失败",
    )
    logger.warning(
        "schedule_parse_failed",
        extra={"error_type": type(last_error).__name__},
    )
    raise ServiceUnavailableError("日程解析服务暂时不可用") from last_error


def _parse_json(content: str) -> dict[str, Any]:
    """去掉可能的代码块围栏并解析 JSON 对象。"""
    cleaned = _CODE_FENCE.sub("", content.strip())
    try:
        data = json.loads(cleaned)
    except ValueError as exc:
        raise ServiceUnavailableError("日程解析结果不是有效 JSON") from exc
    if not isinstance(data, dict):
        raise ServiceUnavailableError("日程解析结果不是 JSON 对象")
    return data


def _parse_datetime(value: Any, tz: ZoneInfo) -> datetime | None:
    """解析 skill 输出的 ISO8601 时间；无时区按 Asia/Shanghai 处理。"""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz)


def _parse_date(value: Any) -> date | None:
    """解析全天事件的 YYYY-MM-DD。"""
    if not isinstance(value, str) or len(value.strip()) < 10:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _clean_text(value: Any, limit: int) -> str | None:
    """截断可选文本字段。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text[:limit] or None


def _normalize_events(
    raw_events: list[Any], now: datetime
) -> tuple[list[ParsedScheduleEvent], list[str]]:
    """把模型输出收敛到可展示/可创建的结构，并过滤过期事件。"""
    tz = ZoneInfo(DEFAULT_TIMEZONE)
    normalized: list[tuple[datetime, ParsedScheduleEvent]] = []
    skipped: list[str] = []

    for item in raw_events[:MAX_EVENTS]:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"), 50)
        if not title:
            continue
        all_day = bool(item.get("all_day"))
        timezone = _clean_text(item.get("timezone"), 50) or DEFAULT_TIMEZONE

        if all_day:
            day = _parse_date(item.get("start"))
            if day is None:
                skipped.append(f"「{title}」日期格式不正确，未导入")
                continue
            if day < now.date():
                skipped.append(f"「{title}」已过期，未导入")
                continue
            start_text = day.isoformat()
            end_text = None
            sort_key = datetime(day.year, day.month, day.day, tzinfo=tz)
        else:
            start_at = _parse_datetime(item.get("start"), tz)
            if start_at is None:
                skipped.append(f"「{title}」时间格式不正确，未导入")
                continue
            if start_at < now:
                skipped.append(f"「{title}」已过期，未导入")
                continue
            end_at = _parse_datetime(item.get("end"), tz)
            if end_at is not None and end_at <= start_at:
                end_at = None
            start_text = start_at.isoformat(timespec="seconds")
            end_text = end_at.isoformat(timespec="seconds") if end_at else None
            sort_key = start_at

        normalized.append(
            (
                sort_key,
                ParsedScheduleEvent(
                    title=title,
                    start=start_text,
                    end=end_text,
                    all_day=all_day,
                    location=_clean_text(item.get("location"), 200),
                    description=_clean_text(item.get("description"), 200),
                    timezone=timezone,
                ),
            )
        )

    normalized.sort(key=lambda entry: entry[0])
    return [event for _, event in normalized], skipped


async def parse_schedule_text(
    text: str,
    *,
    chat: ChatCall | None = None,
    now: datetime | None = None,
) -> ScheduleParseResponse:
    """把一段自然语言解析成日程列表。

    Args:
        text: 用户输入，例如「下周三下午 3 点和导师开会」。
        chat: 可注入的模型调用函数，测试时使用。
        now: 当前时间，默认取 Asia/Shanghai 当前时间。

    Returns:
        解析出的日程与无法生成的原因。

    Raises:
        ServiceUnavailableError: 模型未配置、调用失败或输出非法。
    """
    tz = ZoneInfo(DEFAULT_TIMEZONE)
    current = now or datetime.now(tz)
    call = chat or _default_chat
    messages = [
        {
            "role": "system",
            "content": f"{INSTRUCTION}\n\n<规则>\n{load_skill()}\n</规则>",
        },
        {
            "role": "user",
            "content": (
                f"当前日期：{current:%Y-%m-%d %H:%M}（{DEFAULT_TIMEZONE}）\n"
                f"文本：\n{text.strip()}"
            ),
        },
    ]

    content = await call(settings, messages)
    data = _parse_json(content)
    raw_events = data.get("events")
    if not isinstance(raw_events, list):
        raise ServiceUnavailableError("日程解析结果格式不正确")

    events, skipped = _normalize_events(raw_events, current)

    reason_parts: list[str] = []
    model_reason = data.get("reason")
    if isinstance(model_reason, str) and model_reason.strip():
        reason_parts.append(model_reason.strip())
    reason_parts.extend(skipped)

    return ScheduleParseResponse(
        events=events,
        reason="；".join(reason_parts) or None,
    )

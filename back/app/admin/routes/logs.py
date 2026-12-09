"""管理后台日志查询路由：实时日志与按天归档。"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from back.app.admin.auth import require_admin
from back.app.admin.log_archive import LogArchiveStore, get_archive_store
from back.app.admin.logs import (
    DEFAULT_TAIL,
    LEVEL_FILTERS,
    LOG_COMPONENTS,
    LOG_COMPONENTS_BY_KEY,
    TAIL_CHOICES,
    LogSource,
    get_log_source,
)
from back.app.admin.templates import CST, templates

router = APIRouter()

#: Docker 日志行在开启 timestamps 后的 UTC 时间前缀。
_DOCKER_TS = re.compile(
    r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)Z\s?"
)
#: Python logging 的默认格式：日期 时间、级别、logger、消息。
_PY_LOG = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})\s+"
    r"(?P<level>[A-Z]+)\s+(?P<logger>\S+)\s+(?P<message>.*)$"
)
_LEVEL_ANY = re.compile(r"\b(CRITICAL|FATAL|ERROR|WARNING)\b")


def _parse_entries(lines: list[str]) -> list[dict[str, str]]:
    """把日志行拆成「时间 / 级别 / 来源 / 内容」，供逐条展示。

    兼容 Docker 时间戳前缀与 Python logging 格式；其他格式（如
    PostgreSQL、Redis 输出）整行作为内容，只提取其中的告警级别。

    Args:
        lines: 原始日志行。

    Returns:
        每条日志一个字典：`time`、`level`、`logger`、`message`。
    """
    entries: list[dict[str, str]] = []
    for line in lines:
        rest = line
        time_label = ""
        match = _DOCKER_TS.match(line)
        if match is not None:
            rest = line[match.end():]
            try:
                moment = datetime.fromisoformat(match.group(1) + "+00:00")
                time_label = moment.astimezone(CST).strftime("%m-%d %H:%M:%S")
            except ValueError:
                time_label = match.group(1)[11:19]

        py_match = _PY_LOG.match(rest)
        if py_match is not None:
            entries.append(
                {
                    "time": time_label or py_match.group("ts")[5:],
                    "level": py_match.group("level").lower(),
                    "logger": py_match.group("logger"),
                    "message": py_match.group("message"),
                }
            )
            continue

        level_match = _LEVEL_ANY.search(rest)
        entries.append(
            {
                "time": time_label,
                "level": level_match.group(1).lower() if level_match else "",
                "logger": "",
                "message": rest,
            }
        )
    return entries


@router.get("/logs", response_class=HTMLResponse)
async def logs_overview(
    request: Request,
    admin_email: str = Depends(require_admin),
) -> HTMLResponse:
    """渲染组件日志入口页。"""
    return templates.TemplateResponse(
        request,
        "logs.html",
        {
            "admin_email": admin_email,
            "active": "logs",
            "components": LOG_COMPONENTS,
        },
    )


@router.get("/logs/{component_key}", response_class=HTMLResponse)
async def log_detail(
    request: Request,
    component_key: str,
    level: str = "all",
    tail: int = DEFAULT_TAIL,
    auto: int = 0,
    date: str = "",
    admin_email: str = Depends(require_admin),
    source: LogSource = Depends(get_log_source),
    store: LogArchiveStore = Depends(get_archive_store),
) -> HTMLResponse:
    """渲染单个组件的日志页：默认显示实时日志，`date` 指定时显示归档。"""
    component = LOG_COMPONENTS_BY_KEY.get(component_key)
    if component is None:
        raise HTTPException(status_code=404, detail="未知组件")

    archive_days = await asyncio.to_thread(store.list_days, component.service)
    archive_day = date.strip()
    archive_compressed = False
    error: str | None = None

    if archive_day:
        text, archive_compressed = await asyncio.to_thread(
            store.read_day, component.service, archive_day
        )
        if text is None:
            raise HTTPException(status_code=404, detail="该日期没有归档日志")
        entries = _parse_entries(text.splitlines())
    else:
        level = level if level in LEVEL_FILTERS else "all"
        tail = tail if tail in TAIL_CHOICES else DEFAULT_TAIL
        lines, error = await asyncio.to_thread(
            source.fetch, component.service, tail=tail, level=level
        )
        entries = _parse_entries(lines)

    return templates.TemplateResponse(
        request,
        "log_detail.html",
        {
            "admin_email": admin_email,
            "active": "logs",
            "component": component,
            "entries": entries,
            "error": error,
            "level": level,
            "tail": tail,
            "auto": bool(auto) and not archive_day,
            "level_filters": LEVEL_FILTERS,
            "tail_choices": TAIL_CHOICES,
            "archive_days": archive_days,
            "archive_day": archive_day,
            "archive_compressed": archive_compressed,
        },
    )

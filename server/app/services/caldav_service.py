"""CalDAV 自动同步：每用户账户、htpasswd 与日程集合写入。

手机系统日历添加一次 CalDAV 账户后，由系统定时拉取；小程序/服务端
只负责把日程写进 Radicale 集合，全程不再弹系统确认框。
日志只记录用户标识与错误类型，不记录密码或日程内容。
"""

from __future__ import annotations

import logging
import os
import re
import secrets
from pathlib import Path
from urllib.parse import quote, unquote

import bcrypt
import httpx
from shared.db.models import CalendarCaldavAccount, CalendarEvent, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import get_token_cipher
from app.core.errors import ServiceUnavailableError
from app.services.calendar_feed_service import build_event_ics

logger = logging.getLogger(__name__)

COLLECTION = "calendar.ics"
WEBDAV_TIMEOUT_SECONDS = 15
#: 不在手机日历中展示的日程状态。
HIDDEN_STATUSES = ("done", "cancelled")
_HREF_RE = re.compile(r"<[^>]*href[^>]*>([^<]+)</[^>]*>", re.IGNORECASE)


def _internal_base() -> str:
    """Radicale 内部地址（容器网络）。"""
    return settings.caldav_internal_url.rstrip("/")


def public_base() -> str:
    """手机端使用的公开地址。"""
    return (settings.caldav_public_url or settings.caldav_internal_url).rstrip("/")


def _htpasswd_path() -> Path:
    """htpasswd 文件路径（与 Radicale 共享卷）。"""
    return Path(settings.caldav_htpasswd_path)


def _write_htpasswd(username: str, password: str) -> None:
    """把用户密码写入 htpasswd（bcrypt），保留其他用户。"""
    path = _htpasswd_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = f"{username}:"
    lines: list[str] = []
    if path.exists():
        lines = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith(prefix)
        ]
    digest = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode()
    lines.append(f"{username}:{digest}")
    temp = path.with_name(f"{path.name}.tmp")
    temp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    # Radicale 以容器内其他用户读取，只含哈希，开放读权限。
    os.chmod(temp, 0o644)
    temp.replace(path)
    os.chmod(path, 0o644)


def _has_htpasswd_entry(username: str) -> bool:
    """htpasswd 中是否已有该用户。"""
    path = _htpasswd_path()
    if not path.exists():
        return False
    prefix = f"{username}:"
    return any(
        line.startswith(prefix)
        for line in path.read_text(encoding="utf-8").splitlines()
    )


def _username_for(user_id: str) -> str:
    """由用户 ID 生成稳定的 CalDAV 用户名。"""
    return f"mc{user_id.replace('-', '')[:30]}"


async def get_or_create_account(
    session: AsyncSession,
    user: User,
) -> tuple[CalendarCaldavAccount, str]:
    """读取或创建用户的 CalDAV 账户。

    Args:
        session: 数据库会话。
        user: 当前用户。

    Returns:
        `(账户, 明文密码)`；密码来自解密存储。
    """
    cipher = get_token_cipher()
    account = await session.scalar(
        select(CalendarCaldavAccount).where(
            CalendarCaldavAccount.user_id == user.id
        )
    )
    if account is None:
        username = _username_for(user.id)
        existing = await session.scalar(
            select(CalendarCaldavAccount).where(
                CalendarCaldavAccount.username == username
            )
        )
        if existing is not None:
            username = f"{username}{secrets.token_hex(2)}"
        password = secrets.token_urlsafe(24)
        account = CalendarCaldavAccount(
            user_id=user.id,
            username=username,
            password_encrypted=cipher.encrypt(password),
        )
        session.add(account)
        await session.commit()
        await session.refresh(account)
    else:
        password = cipher.decrypt(account.password_encrypted)

    if not _has_htpasswd_entry(account.username):
        _write_htpasswd(account.username, password)
    return account, password


async def reset_password(
    session: AsyncSession,
    user: User,
) -> tuple[CalendarCaldavAccount, str]:
    """重置 CalDAV 密码并同步 htpasswd。"""
    account, _ = await get_or_create_account(session, user)
    password = secrets.token_urlsafe(24)
    account.password_encrypted = get_token_cipher().encrypt(password)
    await session.commit()
    await session.refresh(account)
    _write_htpasswd(account.username, password)
    return account, password


def calendar_url(username: str) -> str:
    """集合的公开 URL。"""
    return f"{public_base()}/{quote(username)}/{COLLECTION}/"


async def _ensure_collection(username: str, password: str) -> None:
    """确保用户的日历集合存在（MKCALENDAR 幂等）。"""
    url = f"{_internal_base()}/{quote(username)}/{COLLECTION}/"
    async with httpx.AsyncClient(
        auth=(username, password), timeout=WEBDAV_TIMEOUT_SECONDS
    ) as client:
        response = await client.request("MKCALENDAR", url)
        # 409/405 表示已存在；其他错误交给调用方记录。
        if response.status_code in (200, 201, 204, 409, 405):
            return
        response.raise_for_status()


async def _list_item_names(client: httpx.AsyncClient, url: str) -> list[str]:
    """列出集合内的 .ics 资源名。"""
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop>'
        "</d:propfind>"
    )
    response = await client.request(
        "PROPFIND",
        url,
        content=body,
        headers={"Depth": "1", "Content-Type": "application/xml"},
    )
    if response.status_code == 404:
        return []
    response.raise_for_status()
    names: list[str] = []
    for href in _HREF_RE.findall(response.text):
        path = unquote(href).rstrip("/")
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".ics"):
            names.append(name)
    return names


async def _rebuild_collection(
    username: str,
    password: str,
    events: list[CalendarEvent],
) -> int:
    """把集合重写为当前日程集合：删除过期项，覆盖写入当前项。"""
    url = f"{_internal_base()}/{quote(username)}/{COLLECTION}/"
    async with httpx.AsyncClient(
        auth=(username, password), timeout=WEBDAV_TIMEOUT_SECONDS
    ) as client:
        existing = set(await _list_item_names(client, url))
        desired = {f"{event.id}.ics": event for event in events}

        for name in existing - desired.keys():
            response = await client.delete(f"{url}{quote(name)}")
            if response.status_code not in (200, 204, 404):
                response.raise_for_status()

        for name, event in desired.items():
            response = await client.put(
                f"{url}{quote(name)}",
                content=build_event_ics(event),
                headers={"Content-Type": "text/calendar; charset=utf-8"},
            )
            if response.status_code not in (200, 201, 204):
                response.raise_for_status()
    return len(events)


async def _visible_events(
    session: AsyncSession,
    user: User,
) -> list[CalendarEvent]:
    """读取需要同步到手机日历的日程（不含已完成/已取消）。"""
    events = await session.scalars(
        select(CalendarEvent)
        .where(
            CalendarEvent.user_id == user.id,
            CalendarEvent.status.not_in(HIDDEN_STATUSES),
        )
        .order_by(CalendarEvent.start_at.asc())
    )
    return list(events)


async def sync_user_calendar(session: AsyncSession, user: User) -> int:
    """把用户当前的日程写入 CalDAV 集合。

    Args:
        session: 数据库会话。
        user: 当前用户。

    Returns:
        同步的日程条数；用户没有 CalDAV 账户时返回 0。

    Raises:
        ServiceUnavailableError: CalDAV 服务不可达或写入失败。
    """
    account = await session.scalar(
        select(CalendarCaldavAccount).where(
            CalendarCaldavAccount.user_id == user.id
        )
    )
    if account is None:
        return 0
    password = get_token_cipher().decrypt(account.password_encrypted)
    events = await _visible_events(session, user)
    try:
        await _ensure_collection(account.username, password)
        return await _rebuild_collection(account.username, password, events)
    except httpx.HTTPError as exc:
        logger.warning(
            "caldav_sync_failed",
            extra={"user_id": user.id, "error_type": type(exc).__name__},
        )
        raise ServiceUnavailableError("系统日历同步失败，请稍后重试") from exc


async def sync_safely(session: AsyncSession, user: User) -> None:
    """日程变更后的尽力同步；失败只记日志，不影响业务。"""
    try:
        await sync_user_calendar(session, user)
    except Exception:  # noqa: BLE001 - 同步失败不能阻断日程操作
        logger.warning(
            "caldav_sync_skipped",
            extra={"user_id": user.id},
            exc_info=False,
        )

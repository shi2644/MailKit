"""用户数据库读写。"""

from __future__ import annotations

from shared.db.models import User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def get_user_by_id(session: AsyncSession, user_id: str) -> User | None:
    """按 ID 查询用户。"""
    return await session.get(User, user_id)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    """按登录邮箱查询用户。"""
    return await session.scalar(select(User).where(User.login_email == email))


async def get_user_by_unionid(
    session: AsyncSession, unionid: str
) -> User | None:
    """按微信开放平台 UnionID 查询用户。"""
    return await session.scalar(
        select(User).where(User.wechat_unionid == unionid)
    )


async def get_user_by_mini_openid(
    session: AsyncSession, openid: str
) -> User | None:
    """按小程序 openid 查询用户。"""
    return await session.scalar(select(User).where(User.wechat_openid == openid))


async def get_user_by_mp_openid(
    session: AsyncSession, openid: str
) -> User | None:
    """按服务号 openid 查询用户。"""
    return await session.scalar(
        select(User).where(User.wechat_mp_openid == openid)
    )


async def create_user(
    session: AsyncSession,
    email: str,
    display_name: str | None,
) -> User:
    """创建用户并刷新出主键。

    Args:
        session: 数据库会话。
        email: 已归一化的登录邮箱。
        display_name: 昵称，可空。
    """
    user = User(login_email=email, display_name=display_name)
    session.add(user)
    await session.flush()
    return user


async def find_wechat_user(
    session: AsyncSession,
    *,
    unionid: str | None = None,
    mini_openid: str | None = None,
    mp_openid: str | None = None,
) -> User | None:
    """按 UnionID / 小程序 openid / 服务号 openid 依次查找，不创建。"""
    if unionid:
        user = await get_user_by_unionid(session, unionid)
        if user is not None:
            return user
    if mini_openid:
        user = await get_user_by_mini_openid(session, mini_openid)
        if user is not None:
            return user
    if mp_openid:
        return await get_user_by_mp_openid(session, mp_openid)
    return None


async def get_or_create_mp_guest(
    session: AsyncSession,
    *,
    mp_openid: str,
) -> tuple[User, bool]:
    """服务号未绑定用户：按服务号 openid 创建或复用访客账号。"""
    user = await get_user_by_mp_openid(session, mp_openid)
    if user is not None:
        return user, False
    user = User(
        login_email=None,
        display_name="微信访客",
        wechat_mp_openid=mp_openid,
        onboarding_state="guest",
    )
    session.add(user)
    await session.flush()
    return user, True


async def ensure_mini_user(
    session: AsyncSession,
    *,
    openid: str,
    unionid: str | None = None,
) -> User:
    """小程序微信登录：按 UnionID/小程序 openid 找，找不到就建。"""
    user = await find_wechat_user(
        session,
        unionid=unionid,
        mini_openid=openid,
    )
    if user is None:
        user = User(
            login_email=None,
            display_name="微信用户",
            wechat_openid=openid,
            wechat_unionid=unionid,
        )
        session.add(user)
        await session.flush()
        return user

    if unionid and not user.wechat_unionid:
        user.wechat_unionid = unionid
    if not user.wechat_openid:
        user.wechat_openid = openid
    await session.flush()
    return user


async def get_or_create_wechat_user(
    session: AsyncSession,
    *,
    unionid: str,
    mini_openid: str | None = None,
    mp_openid: str | None = None,
) -> tuple[User, bool]:
    """按 UnionID 找微信用户；没有则创建，并补齐两端的 openid。

    Returns:
        (用户, 是否新建)
    """
    user = await get_user_by_unionid(session, unionid)
    if user is None and mini_openid:
        user = await get_user_by_mini_openid(session, mini_openid)
    if user is None and mp_openid:
        user = await get_user_by_mp_openid(session, mp_openid)

    if user is None:
        user = User(
            login_email=None,
            display_name="微信用户",
            wechat_unionid=unionid,
            wechat_openid=mini_openid,
            wechat_mp_openid=mp_openid,
        )
        session.add(user)
        await session.flush()
        return user, True

    if not user.wechat_unionid:
        user.wechat_unionid = unionid
    if mini_openid and not user.wechat_openid:
        user.wechat_openid = mini_openid
    if mp_openid and not user.wechat_mp_openid:
        user.wechat_mp_openid = mp_openid
    await session.flush()
    return user, False

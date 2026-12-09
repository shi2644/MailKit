"""中心邮箱 UID 游标存储。

单实例 worker 使用 Redis 保存 `last_uid`；后续多实例时应改为数据库租约。
"""

from __future__ import annotations

from redis.asyncio import Redis


class RedisCursor:
    """基于 Redis 的 UID 游标。"""

    def __init__(
        self,
        redis_url: str,
        key: str = "cove:ingest:qq:last_uid",
    ) -> None:
        """初始化游标存储。

        Args:
            redis_url: Redis 连接地址。
            key: 游标 key。
        """
        self._redis = Redis.from_url(redis_url, decode_responses=True)
        self._key = key

    async def get(self) -> int:
        """读取当前最大 UID；不存在时返回 0。"""
        value = await self._redis.get(self._key)
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    async def set(self, uid: int) -> None:
        """写入当前最大 UID。

        Args:
            uid: 已处理的最大 UID。
        """
        await self._redis.set(self._key, str(max(0, uid)))

    async def close(self) -> None:
        """关闭 Redis 连接。"""
        await self._redis.aclose()

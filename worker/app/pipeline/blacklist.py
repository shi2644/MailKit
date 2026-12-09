"""未绑定地址的 Redis 计数与黑名单。

同一地址在窗口期内第 3 次出现时加入黑名单集合；窗口从第一次出现开始计时。
黑名单集合不过期，需要人工或后续管理接口移除。
"""

from __future__ import annotations

from redis.asyncio import Redis

BLACKLIST_KEY = "cove:mail:blacklist"
UNBOUND_KEY_PREFIX = "cove:mail:unbound"
DEFAULT_THRESHOLD = 3
DEFAULT_WINDOW_SECONDS = 6 * 60 * 60


class UnboundAddressGuard:
    """未绑定地址计数器与黑名单。"""

    def __init__(
        self,
        redis_url: str,
        threshold: int = DEFAULT_THRESHOLD,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        client: Redis | None = None,
    ) -> None:
        """初始化。

        Args:
            redis_url: Redis 连接地址。
            threshold: 窗口内触发黑名单的次数。
            window_seconds: 计数窗口（秒）。
            client: 可注入的 Redis 客户端，测试时使用。
        """
        self._redis = client or Redis.from_url(redis_url, decode_responses=True)
        self._threshold = threshold
        self._window_seconds = window_seconds

    async def is_blacklisted(self, address: str) -> bool:
        """判断地址是否已在黑名单中。

        Args:
            address: 已归一化（小写）的邮箱地址。

        Returns:
            是否在黑名单集合中。
        """
        return bool(await self._redis.sismember(BLACKLIST_KEY, address))

    async def register(self, address: str) -> tuple[int, bool]:
        """记录一次未绑定命中。

        Args:
            address: 已归一化（小写）的邮箱地址。

        Returns:
            `(窗口内命中次数, 是否本次触发黑名单)`。
        """
        key = f"{UNBOUND_KEY_PREFIX}:{address}"
        pipe = self._redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, self._window_seconds, nx=True)
        count, _ = await pipe.execute()

        if count < self._threshold:
            return int(count), False

        added = await self._redis.sadd(BLACKLIST_KEY, address)
        return int(count), bool(added)

    async def close(self) -> None:
        """关闭 Redis 连接。"""
        await self._redis.aclose()

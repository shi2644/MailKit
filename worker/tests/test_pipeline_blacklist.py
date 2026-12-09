"""未绑定地址 Redis 计数测试；使用内存假客户端，不连接 Redis。"""

from __future__ import annotations

import asyncio

from worker.app.pipeline.blacklist import UnboundAddressGuard


class FakePipeline:
    """只实现 incr + expire 的假管道。"""

    def __init__(self, client: FakeRedis) -> None:
        self._client = client
        self._ops: list[tuple[object, ...]] = []

    def incr(self, key: str) -> FakePipeline:
        self._ops.append(("incr", key))
        return self

    def expire(self, key: str, seconds: int, nx: bool = False) -> FakePipeline:
        self._ops.append(("expire", key, seconds, nx))
        return self

    async def execute(self) -> list[object]:
        results: list[object] = []
        for op in self._ops:
            if op[0] == "incr":
                key = str(op[1])
                value = self._client.counters.get(key, 0) + 1
                self._client.counters[key] = value
                results.append(value)
            else:
                results.append(True)
        return results


class FakeRedis:
    """只实现守卫用到的 Redis 命令。"""

    def __init__(self) -> None:
        self.counters: dict[str, int] = {}
        self.blacklist: set[str] = set()

    async def sismember(self, key: str, value: str) -> bool:
        return value in self.blacklist

    async def sadd(self, key: str, value: str) -> int:
        if value in self.blacklist:
            return 0
        self.blacklist.add(value)
        return 1

    def pipeline(self) -> FakePipeline:
        return FakePipeline(self)


def test_guard_blacklists_on_third_hit() -> None:
    """同一地址第 3 次命中时才进入黑名单。"""

    async def run() -> None:
        guard = UnboundAddressGuard("redis://unused", client=FakeRedis())

        assert await guard.register("unknown@example.com") == (1, False)
        assert await guard.register("unknown@example.com") == (2, False)
        assert await guard.register("unknown@example.com") == (3, True)
        assert await guard.is_blacklisted("unknown@example.com") is True

    asyncio.run(run())


def test_guard_keeps_addresses_separate() -> None:
    """不同地址独立计数。"""

    async def run() -> None:
        guard = UnboundAddressGuard("redis://unused", client=FakeRedis())

        assert await guard.register("a@example.com") == (1, False)
        assert await guard.register("b@example.com") == (1, False)
        assert await guard.is_blacklisted("a@example.com") is False

    asyncio.run(run())

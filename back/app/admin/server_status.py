"""服务器状态采集：CPU、内存、磁盘与网络压力（宿主机视角）。

后台容器通过只读挂载读取宿主机数据：
- `HOST_PROC_DIR`（默认 `/host/proc`）：CPU 时间、内存、负载、网卡计数；
- `HOST_ROOT_DIR`（默认 `/host/root`）：根分区磁盘使用。

CPU 使用率与网速需要两次采样，展示的是「自上次刷新以来」的瞬时值；
首次打开页面时这两项显示采样中。宿主机目录未挂载时返回
`available=False`，页面给出说明，不影响告警功能。
"""

from __future__ import annotations

import asyncio
import os
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime

DEFAULT_HOST_PROC_DIR = "/host/proc"
DEFAULT_HOST_ROOT_DIR = "/host/root"

# 两次采样间隔过短时，CPU / 网速的差值没有参考意义。
MIN_SAMPLE_GAP_SECONDS = 3.0

_sample_lock = threading.Lock()
_last_sample: dict[str, object] | None = None


@dataclass(frozen=True)
class ServerStatus:
    """一次服务器状态采样的结果；未知项为 None。"""

    available: bool
    error: str | None
    cpu_count: int | None = None
    cpu_percent: float | None = None
    load_1: float | None = None
    load_5: float | None = None
    load_15: float | None = None
    mem_total: int | None = None
    mem_available: int | None = None
    swap_total: int | None = None
    swap_free: int | None = None
    disk_total: int | None = None
    disk_used: int | None = None
    disk_free: int | None = None
    net_rx_rate: float | None = None
    net_tx_rate: float | None = None
    sampled_at: datetime | None = None

    @property
    def mem_used(self) -> int | None:
        """已用内存（字节）。"""
        if self.mem_total is None or self.mem_available is None:
            return None
        return self.mem_total - self.mem_available

    @property
    def mem_percent(self) -> float | None:
        """内存使用率（0-100）。"""
        if not self.mem_total or self.mem_used is None:
            return None
        return self.mem_used / self.mem_total * 100

    @property
    def swap_used(self) -> int | None:
        """已用 Swap（字节）。"""
        if self.swap_total is None or self.swap_free is None:
            return None
        return max(0, self.swap_total - self.swap_free)

    @property
    def disk_percent(self) -> float | None:
        """根分区使用率（0-100）。"""
        if not self.disk_total or self.disk_used is None:
            return None
        return self.disk_used / self.disk_total * 100


def parse_meminfo(text: str) -> dict[str, int]:
    """解析 `/proc/meminfo`，返回字节数（原文件单位是 kB）。

    Args:
        text: meminfo 文件内容。

    Returns:
        形如 `{"MemTotal": ..., "MemAvailable": ...}` 的字节数映射。
    """
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if not parts or not parts[0].isdigit():
            continue
        values[key.strip()] = int(parts[0]) * 1024
    return values


def parse_cpu_totals(text: str) -> tuple[int, int] | None:
    """解析 `/proc/stat` 的首行，返回 `(总 jiffies, 空闲 jiffies)`。

    Args:
        text: proc stat 文件内容。

    Returns:
        CPU 总时间与空闲时间；找不到 cpu 行时返回 None。
    """
    for line in text.splitlines():
        if not line.startswith("cpu "):
            continue
        fields = [int(value) for value in line.split()[1:] if value.isdigit()]
        if len(fields) < 5:
            return None
        total = sum(fields)
        idle = fields[3] + fields[4]  # idle + iowait
        return total, idle
    return None


def parse_loadavg(text: str) -> tuple[float, float, float] | None:
    """解析 `/proc/loadavg` 的前三个负载值。"""
    parts = text.split()
    if len(parts) < 3:
        return None
    try:
        return float(parts[0]), float(parts[1]), float(parts[2])
    except ValueError:
        return None


def parse_net_bytes(text: str) -> tuple[int, int]:
    """解析 `/proc/net/dev`，汇总全部网卡的收发字节数。

    Args:
        text: net/dev 文件内容。

    Returns:
        `(接收字节总数, 发送字节总数)`。
    """
    rx_total = 0
    tx_total = 0
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        if not rest:
            continue
        fields = rest.split()
        if len(fields) < 9:
            continue
        try:
            rx_total += int(fields[0])
            tx_total += int(fields[8])
        except ValueError:
            continue
    return rx_total, tx_total


def _read_text(path: str) -> str | None:
    """读取文本文件；不存在或不可读时返回 None。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def collect_server_status(
    proc_dir: str | None = None,
    root_dir: str | None = None,
) -> ServerStatus:
    """采集一次宿主机状态。

    CPU 使用率与网速基于上一次采样计算；间隔不足或首次采集时为 None。

    Args:
        proc_dir: 宿主机 /proc 的挂载目录，默认取环境变量或 `/host/proc`。
        root_dir: 宿主机根目录的挂载目录，默认取环境变量或 `/host/root`。

    Returns:
        状态快照；关键文件不可读时 `available=False`。
    """
    proc_dir = proc_dir or os.environ.get(
        "HOST_PROC_DIR", DEFAULT_HOST_PROC_DIR
    )
    root_dir = root_dir or os.environ.get(
        "HOST_ROOT_DIR", DEFAULT_HOST_ROOT_DIR
    )

    meminfo_text = _read_text(os.path.join(proc_dir, "meminfo"))
    stat_text = _read_text(os.path.join(proc_dir, "stat"))
    if meminfo_text is None or stat_text is None:
        return ServerStatus(
            available=False,
            error="无法读取宿主机状态（/host/proc 未挂载或不可读）。",
        )

    meminfo = parse_meminfo(meminfo_text)
    cpu_totals = parse_cpu_totals(stat_text)
    loadavg_text = _read_text(os.path.join(proc_dir, "loadavg"))
    net_text = _read_text(os.path.join(proc_dir, "net", "dev"))

    cpu_count = os.cpu_count()
    cpu_percent = None
    net_rx_rate = None
    net_tx_rate = None
    if cpu_totals is not None:
        now = time.monotonic()
        net_bytes = parse_net_bytes(net_text) if net_text else None
        cpu_percent, net_rx_rate, net_tx_rate = _diff_sample(
            now, cpu_totals, net_bytes
        )
        _store_sample(now, cpu_totals, net_bytes)

    loadavg = parse_loadavg(loadavg_text) if loadavg_text else None
    disk_total = disk_used = disk_free = None
    try:
        usage = shutil.disk_usage(root_dir)
    except OSError:
        usage = None
    if usage is not None:
        disk_total, disk_used, disk_free = (
            usage.total,
            usage.used,
            usage.free,
        )

    return ServerStatus(
        available=True,
        error=None,
        cpu_count=cpu_count,
        cpu_percent=cpu_percent,
        load_1=loadavg[0] if loadavg else None,
        load_5=loadavg[1] if loadavg else None,
        load_15=loadavg[2] if loadavg else None,
        mem_total=meminfo.get("MemTotal"),
        mem_available=meminfo.get("MemAvailable"),
        swap_total=meminfo.get("SwapTotal"),
        swap_free=meminfo.get("SwapFree"),
        disk_total=disk_total,
        disk_used=disk_used,
        disk_free=disk_free,
        net_rx_rate=net_rx_rate,
        net_tx_rate=net_tx_rate,
        sampled_at=datetime.now(UTC),
    )


def _diff_sample(
    now: float,
    cpu_totals: tuple[int, int],
    net_bytes: tuple[int, int] | None,
) -> tuple[float | None, float | None, float | None]:
    """与上一次采样做差，得到 CPU 使用率与网速（字节/秒）。"""
    global _last_sample

    with _sample_lock:
        previous = _last_sample
        previous_cpu = previous.get("cpu") if previous else None
        previous_net = previous.get("net") if previous else None
        previous_at = previous.get("at") if previous else None

    if (
        not isinstance(previous_cpu, tuple)
        or not isinstance(previous_at, (int, float))
    ):
        return None, None, None
    elapsed = now - float(previous_at)
    if elapsed < MIN_SAMPLE_GAP_SECONDS:
        return None, None, None

    total_delta = cpu_totals[0] - previous_cpu[0]
    idle_delta = cpu_totals[1] - previous_cpu[1]
    cpu_percent = None
    if total_delta > 0:
        cpu_percent = round(
            max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)), 1
        )

    rx_rate = tx_rate = None
    if isinstance(previous_net, tuple) and net_bytes is not None:
        rx_rate = max(0.0, (net_bytes[0] - previous_net[0]) / elapsed)
        tx_rate = max(0.0, (net_bytes[1] - previous_net[1]) / elapsed)
    return cpu_percent, rx_rate, tx_rate


def _store_sample(
    now: float,
    cpu_totals: tuple[int, int],
    net_bytes: tuple[int, int] | None,
) -> None:
    """保存本次采样，供下一次计算差值。"""
    global _last_sample

    with _sample_lock:
        _last_sample = {"at": now, "cpu": cpu_totals, "net": net_bytes}


def reset_samples() -> None:
    """清空采样历史；测试用。"""
    global _last_sample

    with _sample_lock:
        _last_sample = None


async def get_server_status() -> ServerStatus:
    """FastAPI 依赖：在线程中采集服务器状态，避免阻塞事件循环。"""
    return await asyncio.to_thread(collect_server_status)

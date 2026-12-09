"""服务器状态采集测试；使用临时目录模拟宿主机 /proc。"""

from __future__ import annotations

import shutil
import time

import back.app.admin.server_status as server_status_module
from back.app.admin.server_status import (
    collect_server_status,
    parse_cpu_totals,
    parse_loadavg,
    parse_meminfo,
    parse_net_bytes,
    reset_samples,
)

MEMINFO = """MemTotal:       2048000 kB
MemFree:         512000 kB
MemAvailable:   1024000 kB
SwapTotal:      1000000 kB
SwapFree:        800000 kB
"""

STAT = """cpu  1000 0 600 7000 400 0 0 0 0 0
cpu0 500 0 300 3500 200 0 0 0 0 0
intr 12345
"""

LOADAVG = "0.50 0.40 0.30 1/100 1234\n"

NETDEV = (
    "Inter-|   Receive |  Transmit\n"
    " face |bytes packets errs drop fifo frame compressed multicast"
    "|bytes packets errs drop fifo colls carrier compressed\n"
    "    lo: 100 1 0 0 0 0 0 0 100 1 0 0 0 0 0 0\n"
    "  eth0: 1000 1 0 0 0 0 0 0 2000 1 0 0 0 0 0 0\n"
)


def _write_proc(tmp_path, stat: str = STAT, netdev: str = NETDEV):
    """在临时目录写一套假的 /proc 与根目录。"""
    proc = tmp_path / "proc"
    (proc / "net").mkdir(parents=True, exist_ok=True)
    (proc / "meminfo").write_text(MEMINFO, encoding="utf-8")
    (proc / "stat").write_text(stat, encoding="utf-8")
    (proc / "loadavg").write_text(LOADAVG, encoding="utf-8")
    (proc / "net" / "dev").write_text(netdev, encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir(exist_ok=True)
    return proc, root


def test_parse_meminfo_returns_bytes() -> None:
    """meminfo 的 kB 值应换算为字节。"""
    values = parse_meminfo(MEMINFO)

    assert values["MemTotal"] == 2048000 * 1024
    assert values["MemAvailable"] == 1024000 * 1024


def test_parse_cpu_totals_sums_jiffies() -> None:
    """CPU 总量为各项之和，空闲包含 idle + iowait。"""
    assert parse_cpu_totals(STAT) == (9000, 7400)


def test_parse_loadavg_and_net_bytes() -> None:
    """负载取前三值，网速汇总全部网卡。"""
    assert parse_loadavg(LOADAVG) == (0.5, 0.4, 0.3)
    assert parse_net_bytes(NETDEV) == (1100, 2100)


def test_collect_first_sample_has_no_rates(tmp_path) -> None:
    """首次采样应读出静态指标，CPU 与网速等待下一次采样。"""
    reset_samples()
    proc, root = _write_proc(tmp_path)

    status = collect_server_status(str(proc), str(root))

    assert status.available is True
    assert status.mem_total == 2048000 * 1024
    assert status.mem_used == (2048000 - 1024000) * 1024
    assert status.swap_used == 200000 * 1024
    assert status.load_1 == 0.5
    assert status.disk_total == shutil.disk_usage(root).total
    assert status.cpu_percent is None
    assert status.net_rx_rate is None


def test_collect_computes_rates_between_samples(tmp_path) -> None:
    """两次采样之间应算出 CPU 使用率与网速。"""
    proc, root = _write_proc(tmp_path)
    server_status_module._last_sample = {
        "at": time.monotonic() - 10,
        "cpu": (9000, 7400),
        "net": (1000, 2000),
    }
    # 总时间 +150、空闲 +50 → 使用率 66.7%；网卡 +100 字节。
    _write_proc(tmp_path, stat="cpu  1100 0 600 7050 400 0 0 0 0 0\n")

    status = collect_server_status(str(proc), str(root))

    assert status.cpu_percent is not None
    assert abs(status.cpu_percent - 66.7) < 0.2
    assert status.net_rx_rate is not None
    assert 1 < status.net_rx_rate < 30
    assert status.net_tx_rate is not None
    assert 1 < status.net_tx_rate < 30


def test_collect_reports_unavailable_when_proc_missing(tmp_path) -> None:
    """宿主机 /proc 未挂载时应标记不可用。"""
    status = collect_server_status(
        str(tmp_path / "missing"), str(tmp_path)
    )

    assert status.available is False
    assert status.error is not None
    assert "未挂载" in status.error

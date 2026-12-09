"""检查服务号 access_token / UnionID 配置是否可用。

用法：
    docker exec wechat-demo python -m app.check_wechat
    docker exec wechat-demo python -m app.check_wechat --openid OPENID
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request

from .config import get_settings
from .wechat_api import (
    WEIXIN_API,
    get_access_token,
    get_unionid,
)


def scan_followers(settings, limit: int = 20) -> int:
    """抽查关注者是否带 UnionID；不输出 openid/昵称。"""
    token = get_access_token(settings)
    url = f"{WEIXIN_API}/cgi-bin/user/get?" + urllib.parse.urlencode(
        {"access_token": token, "next_openid": ""}
    )
    with urllib.request.urlopen(url, timeout=10) as response:
        data = json.load(response)
    if data.get("errcode"):
        print("user/get failed", data.get("errcode"), data.get("errmsg"))
        return 1

    openids = (data.get("data") or {}).get("openid") or []
    checked = 0
    with_unionid = 0
    for openid in openids[:limit]:
        checked += 1
        try:
            unionid = get_unionid(settings, openid)
        except Exception as exc:  # noqa: BLE001 - CLI 只做诊断
            print("unionid failed", type(exc).__name__, str(exc))
            return 1
        if unionid:
            with_unionid += 1

    print(
        "followers",
        "total=", data.get("total"),
        "checked=", checked,
        "with_unionid=", with_unionid,
    )
    return 0 if with_unionid else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--openid", default="", help="可选：服务号 openid，用于检查 UnionID")
    parser.add_argument(
        "--scan-followers",
        action="store_true",
        help="抽查关注者是否带 UnionID（不输出 openid/昵称）",
    )
    args = parser.parse_args()

    settings = get_settings()
    print("agent_enabled", settings.agent_enabled)
    try:
        get_access_token(settings)
    except Exception as exc:  # noqa: BLE001 - CLI 只做诊断
        print("access_token failed", type(exc).__name__, str(exc))
        return 1
    print("access_token ok")

    if args.openid:
        try:
            unionid = get_unionid(settings, args.openid)
        except Exception as exc:  # noqa: BLE001 - CLI 只做诊断
            print("unionid failed", type(exc).__name__, str(exc))
            return 1
        print("unionid", "ok" if unionid else "missing")

    if args.scan_followers:
        return scan_followers(settings)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

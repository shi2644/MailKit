"""生成管理员密码哈希。

用法（交互式输入，避免密码进入 shell 历史）：
    python -m back.scripts.hash_password
"""

from __future__ import annotations

import getpass
import sys

from back.app.core.security import hash_password


def main() -> int:
    """读取密码并输出 bcrypt 哈希。"""
    password = getpass.getpass("Admin password: ")
    if len(password) < 8:
        print("密码至少需要 8 个字符", file=sys.stderr)
        return 1

    print(hash_password(password))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

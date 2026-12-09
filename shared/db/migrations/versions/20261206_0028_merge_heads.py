"""merge wechat and profile evidence heads

Revision ID: 20261206_0028
Revises: 20261205_0027, 20261206_0026
Create Date: 2026-12-06

两条分支分别来自微信绑定与服务号（20261205_0026 → 2027）和画像证据
（20261206_0026）；合并后保持线性历史，`upgrade head` 一次应用两条链。
"""

from __future__ import annotations

revision: str = "20261206_0028"
down_revision: tuple[str, ...] | None = ("20261205_0027", "20261206_0026")
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """合并迁移无结构变更。"""


def downgrade() -> None:
    """合并迁移无结构变更。"""

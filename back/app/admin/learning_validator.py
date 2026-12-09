"""校验后台录入的金标准 JSON 是否符合当前 skill schema。"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA_PATH = (
    Path(__file__).resolve().parents[3]
    / "skill"
    / "email-analysis"
    / "assets"
    / "output.schema.json"
)


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    """加载并缓存输出 schema。"""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def validate_label_json(text: str) -> tuple[dict[str, object] | None, str | None]:
    """解析并校验金标准 JSON。

    Args:
        text: 管理员提交的 JSON 文本。

    Returns:
        `(数据, 错误)`；校验通过时错误为 None。
    """
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None, "JSON 格式不正确，请检查括号、引号和逗号。"
    if not isinstance(data, dict):
        return None, "金标准必须是一个 JSON 对象。"
    errors = sorted(_validator().iter_errors(data), key=lambda item: list(item.path))
    if errors:
        first = errors[0]
        path = "/".join(str(part) for part in first.path) or "$"
        return None, f"不符合当前 schema：{path}（{first.validator}）"
    return data, None

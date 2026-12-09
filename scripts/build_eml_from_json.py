"""用已导出的 emails.jsonl 重建标准 .eml 文件（RFC 822/MIME）。

用法：
    python scripts/build_eml_from_json.py

输出：
    数据/outlook_eml/mails/00001.eml ...
    数据/outlook_eml/index.csv
"""

from __future__ import annotations

import csv
import json
import mimetypes
import sys
from datetime import datetime
from email.message import EmailMessage
from email.policy import default
from email.utils import format_datetime, formataddr
from pathlib import Path

BASE = Path("数据/outlook_inbox")
OUT = Path("数据/outlook_eml")
MAILS = OUT / "mails"
MSG_MANIFEST = Path("数据/outlook_msg/manifest.jsonl")


def clean_addresses(value: str) -> str:
    """Outlook 用分号分隔多个地址，RFC 822 用逗号。"""
    return ", ".join(part.strip() for part in (value or "").split(";") if part.strip())


def load_msg_files() -> dict[str, str]:
    mapping: dict[str, str] = {}
    if not MSG_MANIFEST.exists():
        return mapping
    for line in MSG_MANIFEST.open(encoding="utf-8"):
        try:
            record = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        mapping[record.get("entry_id", "")] = record.get("file", "")
    return mapping


def build_eml(record: dict, msg_file: str) -> EmailMessage:
    eml = EmailMessage()
    sender_name = record.get("sender_name") or ""
    sender_email = record.get("sender_email") or ""
    try:
        eml["From"] = formataddr((sender_name, sender_email))
    except Exception:  # noqa: BLE001
        eml["From"] = sender_email

    if record.get("to"):
        eml["To"] = clean_addresses(record["to"])
    if record.get("cc"):
        eml["Cc"] = clean_addresses(record["cc"])
    eml["Subject"] = record.get("subject") or ""

    try:
        received = datetime.fromisoformat(record.get("received_at", ""))
        eml["Date"] = format_datetime(received)
    except Exception:  # noqa: BLE001
        pass

    if record.get("internet_message_id"):
        eml["Message-ID"] = record["internet_message_id"]
    if record.get("conversation_id"):
        eml["X-Outlook-Conversation-ID"] = record["conversation_id"]
    if msg_file:
        eml["X-Outlook-Msg-File"] = msg_file

    body_text = record.get("body_text") or ""
    body_html = record.get("body_html") or ""
    if body_text and body_html:
        eml.set_content(body_text)
        eml.add_alternative(body_html, subtype="html")
    elif body_html:
        eml.set_content(body_html, subtype="html")
    else:
        eml.set_content(body_text)

    names = record.get("attachment_names") or []
    files = record.get("attachment_files") or []
    for name, relative in zip(names, files):
        if not relative or relative.startswith("<"):
            continue
        path = BASE / relative
        if not path.exists():
            continue
        content_type, _ = mimetypes.guess_type(name)
        maintype, subtype = (content_type or "application/octet-stream").split("/", 1)
        eml.add_attachment(
            path.read_bytes(),
            maintype=maintype,
            subtype=subtype,
            filename=name,
        )
    return eml


def main() -> int:
    jsonl = BASE / "emails.jsonl"
    if not jsonl.exists():
        raise SystemExit(f"未找到 {jsonl}，请先运行 extract_outlook_inbox.py")

    MAILS.mkdir(parents=True, exist_ok=True)
    msg_files = load_msg_files()
    records = [json.loads(line) for line in jsonl.open(encoding="utf-8")]

    rows = []
    errors = 0
    for seq, record in enumerate(records, start=1):
        target = MAILS / f"{seq:05d}.eml"
        msg_file = msg_files.get(record.get("entry_id", ""), "")
        try:
            if target.exists() and target.stat().st_size > 0:
                pass
            else:
                target.write_bytes(build_eml(record, msg_file).as_bytes(policy=default))
        except Exception as exc:  # noqa: BLE001
            errors += 1
            print(f"  [失败] 第 {seq} 封：{exc}")
        rows.append(
            [
                seq,
                record.get("received_at", ""),
                record.get("sender_name", ""),
                record.get("sender_email", ""),
                record.get("subject", ""),
                len(record.get("attachment_names") or []),
                f"mails/{seq:05d}.eml",
                msg_file,
            ]
        )
        if seq % 200 == 0:
            print(f"  已处理 {seq}/{len(records)} 封……")

    csv_path = OUT / "index.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            ["序号", "收件时间", "发件人", "发件人邮箱", "主题", "附件数", "eml 文件", "msg 文件"]
        )
        writer.writerows(rows)

    print(f"完成：{len(records)} 封，失败 {errors} 封。\n输出：{OUT}")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

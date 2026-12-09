"""把经典 Outlook 收件箱全部邮件另存为 .msg（含附件与全部属性）。

用法：
    python scripts/export_outlook_msg.py
    python scripts/export_outlook_msg.py --out 数据/outlook_msg

输出：
    <out>/mails/00001.msg ...   每封邮件的 Outlook 原生副本
    <out>/manifest.jsonl        导出清单（支持断点续跑）
    <out>/index.csv             可读索引
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

import win32com.client

OL_FOLDER_INBOX = 6
OL_MAIL_CLASS = 43
OL_MSG_UNICODE = 9
OL_MSG = 3
LOCAL_TZ = datetime.now().astimezone().tzinfo


def connect_outlook():
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        namespace = outlook.GetNamespace("MAPI")
        inbox = namespace.GetDefaultFolder(OL_FOLDER_INBOX)
        _ = inbox.Items.Count
        return namespace, inbox
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(
            "无法连接经典 Outlook 的收件箱，请先打开并登录 Outlook (classic)。\n"
            f"原始错误：{exc}"
        ) from exc


def to_text(value) -> str:
    if value is None:
        return ""
    try:
        return str(value)
    except Exception:  # noqa: BLE001
        return ""


def to_local_iso(value) -> str:
    if not value:
        return ""
    try:
        naive = value.replace(tzinfo=None)
        return naive.replace(tzinfo=LOCAL_TZ).isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return to_text(value)


def load_manifest(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records = []
    for line in path.open(encoding="utf-8"):
        try:
            records.append(json.loads(line))
        except Exception:  # noqa: BLE001
            continue
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="导出经典 Outlook 收件箱全部 .msg")
    parser.add_argument("--out", default="数据/outlook_msg", help="输出目录")
    args = parser.parse_args()

    out_dir = Path(args.out).expanduser().resolve()
    mails_dir = out_dir / "mails"
    mails_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.jsonl"
    records = load_manifest(manifest_path)
    done = {record["entry_id"] for record in records}
    next_seq = max((record["seq"] for record in records), default=0) + 1

    namespace, inbox = connect_outlook()
    try:
        account = namespace.CurrentUser.Name
    except Exception:  # noqa: BLE001
        account = ""
    print(f"收件箱：{inbox.Name}（{inbox.Items.Count} 封），账户：{account}")
    print(f"输出目录：{out_dir}")

    items = inbox.Items
    try:
        items.Sort("[ReceivedTime]", True)
    except Exception:  # noqa: BLE001
        pass

    exported = 0
    skipped = 0
    errors = 0
    scanned = 0
    item = items.GetFirst()
    with manifest_path.open("a", encoding="utf-8") as fh:
        while item is not None:
            scanned += 1
            try:
                if getattr(item, "Class", 0) == OL_MAIL_CLASS:
                    entry_id = to_text(item.EntryID)
                    if entry_id in done:
                        skipped += 1
                    else:
                        target = mails_dir / f"{next_seq:05d}.msg"
                        try:
                            item.SaveAs(str(target), OL_MSG_UNICODE)
                        except Exception:  # noqa: BLE001
                            item.SaveAs(str(target), OL_MSG)
                        record = {
                            "seq": next_seq,
                            "entry_id": entry_id,
                            "internet_message_id": to_text(
                                getattr(item, "InternetMessageID", "")
                            ),
                            "subject": to_text(item.Subject),
                            "sender_name": to_text(item.SenderName),
                            "sender_email": to_text(item.SenderEmailAddress),
                            "received_at": to_local_iso(item.ReceivedTime),
                            "attachments": item.Attachments.Count,
                            "file": f"mails/{next_seq:05d}.msg",
                        }
                        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                        fh.flush()
                        records.append(record)
                        done.add(entry_id)
                        next_seq += 1
                        exported += 1
                else:
                    skipped += 1
            except Exception as exc:  # noqa: BLE001
                errors += 1
                print(f"  [跳过] 第 {scanned} 封处理失败：{exc}")

            if scanned % 200 == 0:
                print(f"  已扫描 {scanned} 封，本次导出 {exported} 封……")
            item = items.GetNext()

    csv_path = out_dir / "index.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            ["序号", "收件时间", "发件人", "发件人邮箱", "主题", "附件数", "文件"]
        )
        for record in sorted(records, key=lambda r: r["seq"]):
            writer.writerow(
                [
                    record["seq"],
                    record.get("received_at", ""),
                    record.get("sender_name", ""),
                    record.get("sender_email", ""),
                    record.get("subject", ""),
                    record.get("attachments", 0),
                    record.get("file", ""),
                ]
            )

    print(
        f"完成：本次导出 {exported} 封，跳过 {skipped} 封，失败 {errors} 封，"
        f"总计 {len(records)} 封。\n输出：{out_dir}"
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

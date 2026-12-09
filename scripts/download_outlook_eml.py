"""通过 Microsoft Graph 下载收件箱全部邮件的原始 MIME（.eml）。

使用前：
1. 在 Graph Explorer 登录并授权 Mail.Read；
2. 复制 Access token 到 数据/graph_token.txt（一行，不要提交到 Git）。

运行：
    python scripts/download_outlook_eml.py
"""

from __future__ import annotations

import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_FILE = Path("数据/graph_token.txt")
OUT_DIR = Path("数据/outlook_eml")
MAILS_DIR = OUT_DIR / "mails"
INDEX_JSONL = OUT_DIR / "index.jsonl"
INDEX_CSV = OUT_DIR / "index.csv"
WORKERS = 5


def load_token() -> str:
    if not TOKEN_FILE.exists():
        raise SystemExit(f"未找到令牌文件：{TOKEN_FILE.resolve()}")
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit("令牌文件为空，请重新复制 Access token。")
    return token


def api_get(url: str, token: str, **kwargs) -> requests.Response:
    headers = {"Authorization": f"Bearer {token}"}
    for attempt in range(6):
        response = requests.get(url, headers=headers, timeout=60, **kwargs)
        if response.status_code == 429:
            wait = int(response.headers.get("Retry-After", "5"))
            print(f"  触发限流，等待 {wait}s 后重试……")
            time.sleep(wait)
            continue
        if response.status_code == 401:
            raise SystemExit("访问令牌已过期，请重新从 Graph Explorer 复制 token 到 数据/graph_token.txt。")
        if response.status_code >= 500 and attempt < 5:
            time.sleep(2 * (attempt + 1))
            continue
        response.raise_for_status()
        return response
    raise RuntimeError(f"请求失败：{url}")


def list_messages(token: str) -> list[dict]:
    url = (
        f"{GRAPH}/me/mailFolders/inbox/messages"
        "?$top=100&$orderby=receivedDateTime desc"
        "&$select=id,internetMessageId,subject,from,receivedDateTime,hasAttachments"
    )
    messages: list[dict] = []
    while url:
        data = api_get(url, token).json()
        batch = data.get("value", [])
        messages.extend(batch)
        print(f"  已获取邮件列表 {len(messages)} 封……")
        url = data.get("@odata.nextLink")
    return messages


def save_mime(seq: int, message: dict, token: str) -> tuple[int, str]:
    target = MAILS_DIR / f"{seq:05d}.eml"
    if target.exists() and target.stat().st_size > 0:
        return seq, "skip"
    response = api_get(f"{GRAPH}/me/messages/{message['id']}/$value", token)
    target.write_bytes(response.content)
    return seq, f"{len(response.content)}"


def main() -> int:
    token = load_token()
    me = api_get(f"{GRAPH}/me?$select=userPrincipalName,mail", token).json()
    print(f"已认证：{me.get('userPrincipalName') or me.get('mail')}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MAILS_DIR.mkdir(parents=True, exist_ok=True)

    print("正在拉取收件箱邮件列表……")
    messages = list_messages(token)
    print(f"共 {len(messages)} 封邮件。")

    with INDEX_JSONL.open("w", encoding="utf-8") as fh:
        for seq, message in enumerate(messages, start=1):
            sender = (message.get("from") or {}).get("emailAddress") or {}
            record = {
                "seq": seq,
                "id": message["id"],
                "internet_message_id": message.get("internetMessageId", ""),
                "subject": message.get("subject", ""),
                "sender_name": sender.get("name", ""),
                "sender_email": sender.get("address", ""),
                "received_at": message.get("receivedDateTime", ""),
                "has_attachments": message.get("hasAttachments", False),
                "file": f"mails/{seq:05d}.eml",
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    done = 0
    errors = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {
            pool.submit(save_mime, seq, message, token): seq
            for seq, message in enumerate(messages, start=1)
        }
        for future in as_completed(futures):
            seq = futures[future]
            try:
                future.result()
                done += 1
            except Exception as exc:  # noqa: BLE001
                errors += 1
                print(f"  [失败] 第 {seq} 封：{exc}")
            if done % 50 == 0:
                print(f"  已处理 {done}/{len(messages)} 封……")

    with INDEX_CSV.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["序号", "收件时间", "发件人", "发件人邮箱", "主题", "附件", "文件"])
        for seq, message in enumerate(messages, start=1):
            sender = (message.get("from") or {}).get("emailAddress") or {}
            writer.writerow(
                [
                    seq,
                    message.get("receivedDateTime", ""),
                    sender.get("name", ""),
                    sender.get("address", ""),
                    message.get("subject", ""),
                    "有" if message.get("hasAttachments") else "",
                    f"mails/{seq:05d}.eml",
                ]
            )

    print(
        f"完成：处理 {done} 封，失败 {errors} 封。\n"
        f"原始邮件：{MAILS_DIR}\n索引：{INDEX_CSV}"
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

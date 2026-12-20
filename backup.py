"""每日資料庫備份：複製一份 fitness.db 到 instance/backups/，只保留最近 14 份。

PythonAnywhere「Tasks」分頁設定每天跑一次：
    python3.13 /home/<帳號>/fitness-journal/backup.py
本機手動備份：python backup.py（或 python -m flask --app app backup）
"""
import os
import re
import sqlite3
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KEEP = 14
NAME_RE = re.compile(r"^fitness-\d{4}-\d{2}-\d{2}\.db$")


def backup(db_path=None, dest_dir=None, keep=KEEP, tz=None):
    """用 sqlite 內建的備份功能複製（寫入中也安全），回傳 (新檔路徑, 刪掉的舊檔清單)。"""
    db_path = db_path or os.environ.get("FJ_DATABASE") or os.path.join(BASE_DIR, "instance", "fitness.db")
    dest_dir = dest_dir or os.path.join(os.path.dirname(db_path), "backups")
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"找不到資料庫：{db_path}")
    os.makedirs(dest_dir, exist_ok=True)
    tz = tz or ZoneInfo(os.environ.get("FJ_TIMEZONE", "Asia/Taipei"))
    target = os.path.join(dest_dir, f"fitness-{datetime.now(tz).date().isoformat()}.db")

    tmp = target + ".tmp"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.replace(tmp, target)  # 同一天跑兩次就覆蓋成較新的那份

    # 只動自己產生的檔名，資料夾裡其他檔案不碰
    files = sorted(f for f in os.listdir(dest_dir) if NAME_RE.match(f))
    removed = []
    for old in files[:-keep] if keep > 0 else []:
        os.remove(os.path.join(dest_dir, old))
        removed.append(old)
    return target, removed


if __name__ == "__main__":
    try:
        path, removed = backup()
    except Exception as exc:  # 讓排程的紀錄看得到錯誤
        print(f"備份失敗：{exc}", file=sys.stderr)
        sys.exit(1)
    print(f"已備份到 {path}" + (f"；刪除舊備份 {len(removed)} 份" if removed else ""))

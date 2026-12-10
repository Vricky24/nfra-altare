#!/usr/bin/env python3
"""NFRA 处罚/许可数据库 · Altare 版入口。

- 网页服务：复用 web.py 的查询页（监听 Altare 注入的 SERVER_PORT/PORT）。
- 调度线程：首次启动（库为空）自动回填 2026-01-01 以来的全部数据；
  之后每天北京时间 02:00 跑一次增量（回看 7 天，防漏迟发文）。
"""
import datetime
import os
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import web  # noqa: E402

CST = datetime.timezone(datetime.timedelta(hours=8))
HERE = os.path.dirname(os.path.abspath(__file__))
_lock = threading.Lock()


def db_doc_count():
    try:
        con = sqlite3.connect(web.DB)
        n = con.execute("SELECT count(*) FROM docs").fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


def run_scraper(since):
    if not _lock.acquire(blocking=False):
        print(f"[scheduler] scraper already running, skip --since {since}", flush=True)
        return
    try:
        print(f"[scheduler] scraper --since {since} start", flush=True)
        r = subprocess.run(
            [sys.executable, os.path.join(HERE, "scraper.py"), "--since", since],
            capture_output=True, text=True, timeout=6 * 3600,
        )
        print(f"[scheduler] scraper done rc={r.returncode}: {r.stdout.strip()[-300:]}", flush=True)
        if r.returncode != 0:
            print(f"[scheduler] stderr tail: {r.stderr.strip()[-500:]}", flush=True)
    except Exception as e:
        print(f"[scheduler] scraper error: {e}", flush=True)
    finally:
        _lock.release()


def scheduler():
    # 首次启动：库为空则回填 2026 年以来全部数据（后台跑，网页先开）
    if db_doc_count() == 0:
        run_scraper("2026-01-01")
    while True:
        now = datetime.datetime.now(CST)
        nxt = now.replace(hour=2, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += datetime.timedelta(days=1)
        time.sleep(max(60, (nxt - now).total_seconds()))
        since = (datetime.datetime.now(CST) - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
        run_scraper(since)


if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    port = int(os.environ.get("SERVER_PORT") or os.environ.get("PORT") or "8080")
    print(f"[server] listening on {port}, db={web.DB}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), web.H).serve_forever()

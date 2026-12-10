#!/usr/bin/env python3
"""NFRA (国家金融监督管理总局) 行政处罚 + 行政许可 scraper -> SQLite.
Usage: python3 scraper.py [--since 2026-10-01]
Incremental: skips docs already stored.
"""
import json, os, re, sqlite3, sys, time, urllib.request, datetime
import lxml.html as L

DB = os.path.join(os.environ.get("DATA_DIR", "/app/data"), "nfra.db")
BASE = "https://www.nfra.gov.cn/cbircweb/DocInfo/"
CATS = {
    4113: ("penalty", "总局机关"), 4114: ("penalty", "监管局本级"), 4115: ("penalty", "监管分局本级"),
    4110: ("license", "总局机关"), 4111: ("license", "监管局本级"), 4112: ("license", "监管分局本级"),
}
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

def get(url, tries=6):
    waits = [5, 15, 30, 60, 120, 240]
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            if i == tries - 1:
                raise
            print("retry", i, e, file=sys.stderr, flush=True)
            time.sleep(waits[i])

def init(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS docs(
      doc_id INTEGER PRIMARY KEY, category TEXT, level TEXT, item_id INTEGER,
      title TEXT, publish_date TEXT, fetched_at TEXT, detail_done INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS penalties(
      id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id INTEGER, seq TEXT, party TEXT,
      violation TEXT, punishment TEXT, authority TEXT, fine_wan REAL,
      inst_fine_wan REAL, person_count INTEGER, UNIQUE(doc_id, seq));
    CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, new_docs INTEGER, new_penalty_rows INTEGER, note TEXT);
    CREATE INDEX IF NOT EXISTS ix_docs_date ON docs(publish_date);
    """)

AMT = re.compile(r"(?:罚款|罚没|没收违法所得|并处)[^，。；,;]*?([\d.]+)\s*(亿|万)?元")

def fines(text):
    total = 0.0
    for m in re.finditer(r"([\d]+(?:\.\d+)?)\s*(亿|万)?元", text or ""):
        v = float(m.group(1)); u = m.group(2)
        v = v * 10000 if u == "亿" else (v if u == "万" else v / 10000)
        total += v
    return round(total, 4)

def inst_fine(text):
    # first sentence normally targets the institution
    first = re.split(r"[。；;]", text or "")[0]
    return fines(first) if "对" in first and not re.search(r"对[\u4e00-\u9fa5]{2,3}(?:警告|罚款)", first) else 0.0

def _norm(x): return " ".join(x.split())

def _rec(con, doc_id, seq, party, viol, pun, auth):
    persons = len(set(re.findall(r"对([\u4e00-\u9fa5]{2,4})(?:、|，|,|警告|罚款|给予|禁止|取消|撤销|分别|予以)", pun or "")))
    con.execute("INSERT OR IGNORE INTO penalties(doc_id,seq,party,violation,punishment,authority,fine_wan,inst_fine_wan,person_count) VALUES(?,?,?,?,?,?,?,?,?)",
                (doc_id, str(seq), party, viol, pun, auth, fines(pun), inst_fine(pun), persons))

def parse_detail(con, doc_id):
    d = get(BASE + f"SelectByDocId?docId={doc_id}")["data"]
    html = d.get("docClob") or ""
    n = 0
    if html.strip():
        t = L.fromstring(html)
        rows = [[_norm(td.text_content()) for td in tr.xpath("./td|./th")] for tr in t.xpath("//tr")]
        rows = [r for r in rows if any(r)]
        hdr_i = next((i for i, r in enumerate(rows) if len(r) >= 4 and any("当事人" in c or "名称" in c for c in r)), None)
        if hdr_i is not None:
            h = rows[hdr_i]
            def col(*keys, avoid=()):
                for i, c in enumerate(h):
                    if any(k in c for k in keys) and not any(a in c for a in avoid):
                        return i
                return None
            ip = col("当事人", "名称"); iv = col("违法", "违规", "案由", "事实")
            iu = col("处罚内容", "处罚决定", "行政处罚", "处罚", avoid=("依据", "机关", "日期", "时间", "文号"))
            ia = col("机关"); last_auth = ""
            for r in rows[hdr_i + 1:]:
                if len(r) < len(h) - 1:
                    continue
                off = 0 if (len(r) < len(h) and re.fullmatch(r"\d+", r[0] or "")) else len(r) - len(h)
                g = lambda i: (r[i + off] if i is not None and 0 <= i + off < len(r) else "")
                if not g(ip) and not g(iu):
                    continue
                auth = g(ia) or last_auth; last_auth = auth
                _rec(con, doc_id, n + 1, g(ip), g(iv), g(iu), auth); n += 1
        else:
            kv = {}
            for r in rows:
                if len(r) >= 2:
                    kv[r[-2]] = r[-1]
            def find(*keys, avoid=()):
                for k, v in kv.items():
                    if any(x in k for x in keys) and not any(a in k for a in avoid):
                        return v
                return ""
            pun = find("处罚内容", "处罚决定", "行政处罚", avoid=("依据", "机关", "日期", "书文号"))
            if pun:
                party = find("姓名", "名称", "单位", avoid=("机关",))
                _rec(con, doc_id, 1, party, find("违法", "违规", "案由", "事实"), pun, find("机关")); n = 1
    con.execute("UPDATE docs SET detail_done=1 WHERE doc_id=?", (doc_id,))
    return n

def main():
    if "--reparse" in sys.argv:
        con0 = sqlite3.connect(DB); con0.execute("DELETE FROM penalties"); con0.execute("UPDATE docs SET detail_done=0 WHERE category='penalty'"); con0.commit(); con0.close()
    since = "2026-10-01"
    if "--since" in sys.argv:
        since = sys.argv[sys.argv.index("--since") + 1]
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB); init(con)
    started = datetime.datetime.now().isoformat(timespec="seconds")
    new_docs = 0
    for item, (cat, level) in ([] if "--details-only" in sys.argv else CATS.items()):
        page = 1
        while True:
            rows = get(BASE + f"SelectDocByItemIdAndChild?itemId={item}&pageSize=100&pageIndex={page}")["data"]["rows"]
            if not rows:
                break
            stop = False
            for r in rows:
                if r["publishDate"][:10] < since:
                    stop = True; continue
                cur = con.execute("INSERT OR IGNORE INTO docs(doc_id,category,level,item_id,title,publish_date,fetched_at) VALUES(?,?,?,?,?,?,?)",
                                  (r["docId"], cat, level, item, r["docSubtitle"] or r["docTitle"], r["publishDate"], started))
                new_docs += cur.rowcount
            con.commit()
            if stop:
                break
            page += 1
            time.sleep(1.0)
    new_rows = 0
    todo = [x[0] for x in con.execute("SELECT doc_id FROM docs WHERE category='penalty' AND detail_done=0")]
    for i, did in enumerate(todo):
        try:
            new_rows += parse_detail(con, did)
        except Exception as e:
            print("detail fail", did, e, file=sys.stderr)
        if i % 20 == 0:
            con.commit()
        time.sleep(0.8)
    con.commit()
    con.execute("INSERT INTO runs(started,finished,new_docs,new_penalty_rows) VALUES(?,?,?,?)",
                (started, datetime.datetime.now().isoformat(timespec="seconds"), new_docs, new_rows))
    con.commit()
    print(json.dumps({"new_docs": new_docs, "new_penalty_rows": new_rows,
                      "total_docs": con.execute("SELECT count(*) FROM docs").fetchone()[0]}, ensure_ascii=False))

if __name__ == "__main__":
    main()

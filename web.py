#!/usr/bin/env python3
"""NFRA 处罚/许可查询网页. stdlib only. python3 web.py  -> :8080"""
import json, os, sqlite3, re
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
DB = os.path.join(os.environ.get("DATA_DIR", "/app/data"), "nfra.db")
DETAIL = "https://www.nfra.gov.cn/cn/view/pages/ItemDetail.html?docId={d}&itemId={i}"

def q(sql, args=()):
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()

def api_penalty(p):
    w, a = ["d.category='penalty'"], []
    if p.get("kw"):
        for k in p["kw"].split():
            w.append("(pe.party LIKE ? OR pe.violation LIKE ? OR pe.punishment LIKE ? OR pe.authority LIKE ?)"); a += [f"%{k}%"] * 4
    if p.get("from"): w.append("d.publish_date >= ?"); a.append(p["from"])
    if p.get("to"): w.append("d.publish_date < date(?, '+1 day')"); a.append(p["to"])
    if p.get("min"):
        try: w.append("pe.fine_wan >= ?"); a.append(float(p["min"]))
        except ValueError: pass
    if p.get("level"): w.append("d.level = ?"); a.append(p["level"])
    order = {"amount": "pe.fine_wan DESC", "date": "d.publish_date DESC"}.get(p.get("sort"), "d.publish_date DESC")
    where = " AND ".join(w)
    rows = q(f"""SELECT substr(d.publish_date,1,10) date, pe.party, pe.violation, pe.punishment, pe.authority,
                 pe.fine_wan, d.doc_id, d.item_id FROM penalties pe JOIN docs d ON d.doc_id=pe.doc_id
                 WHERE {where} ORDER BY {order} LIMIT 500""", a)
    s = q(f"SELECT count(*) n, round(coalesce(sum(pe.fine_wan),0),2) total FROM penalties pe JOIN docs d ON d.doc_id=pe.doc_id WHERE {where}", a)[0]
    for r in rows: r["url"] = DETAIL.format(d=r.pop("doc_id"), i=r.pop("item_id"))
    return {"summary": s, "rows": rows}

def api_license(p):
    w, a = ["category='license'"], []
    if p.get("kw"):
        for k in p["kw"].split():
            w.append("title LIKE ?"); a.append(f"%{k}%")
    if p.get("from"): w.append("publish_date >= ?"); a.append(p["from"])
    if p.get("to"): w.append("publish_date < date(?, '+1 day')"); a.append(p["to"])
    if p.get("level"): w.append("level = ?"); a.append(p["level"])
    where = " AND ".join(w)
    rows = q(f"SELECT substr(publish_date,1,10) date, title, level, doc_id, item_id FROM docs WHERE {where} ORDER BY publish_date DESC LIMIT 500", a)
    n = q(f"SELECT count(*) n FROM docs WHERE {where}", a)[0]["n"]
    for r in rows: r["url"] = DETAIL.format(d=r.pop("doc_id"), i=r.pop("item_id"))
    return {"summary": {"n": n}, "rows": rows}

def api_meta():
    m = q("SELECT max(publish_date) latest, count(*) docs FROM docs")[0]
    m["penalties"] = q("SELECT count(*) n FROM penalties")[0]["n"]
    return m

def PAGE():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_index.html"), encoding="utf-8") as f:
        return f.read()

class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        b = body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlparse(self.path); p = {k: v[0].strip() for k, v in parse_qs(u.query).items() if v and v[0].strip()}
        try:
            if u.path == "/": return self._send(200, PAGE(), "text/html; charset=utf-8")
            fn = {"/api/penalty": lambda: api_penalty(p), "/api/license": lambda: api_license(p), "/api/meta": api_meta}.get(u.path)
            if not fn: return self._send(404, "not found", "text/plain")
            self._send(200, json.dumps(fn(), ensure_ascii=False), "application/json; charset=utf-8")
        except Exception as e:
            self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
    def log_message(self, *a): pass

if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT") or os.environ.get("PORT") or "8080")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()

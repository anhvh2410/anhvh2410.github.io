#!/usr/bin/env python3
"""Zenflorix dynamic site server (stdlib only, SQLite).

Serves the static site plus: lead form API, blog (posts), site settings and an
authenticated Agent API so an AI agent can manage content and leads.

Env: PORT (8080), HOST (127.0.0.1), DATA_DIR (./data), AGENT_TOKEN (required for agent API),
     SITE_URL (https://io.zenflorix.com), NOTIFY_WEBHOOK (optional, POST JSON on new lead).
"""
import hmac, html, json, os, re, sqlite3, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data"))
SITE = os.environ.get("SITE_URL", "https://io.zenflorix.com").rstrip("/")
TOKEN = os.environ.get("AGENT_TOKEN", "")
WEBHOOK = os.environ.get("NOTIFY_WEBHOOK", "")
DATA.mkdir(parents=True, exist_ok=True)
_db_lock = threading.Lock()
DB = sqlite3.connect(DATA / "site.db", check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.executescript("""
CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
  summary TEXT DEFAULT '', body TEXT DEFAULT '', status TEXT DEFAULT 'draft', created TEXT, updated TEXT, published TEXT);
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, created TEXT, name TEXT, phone TEXT, kind TEXT,
  budget TEXT, message TEXT, ip TEXT, status TEXT DEFAULT 'new', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT, action TEXT, detail TEXT);
""")
for _col in ("cover", "cover_alt"):
    try: DB.execute(f"ALTER TABLE posts ADD COLUMN {_col} TEXT DEFAULT ''")
    except sqlite3.OperationalError: pass
DB.commit()
UPLOADS = DATA / "uploads"; UPLOADS.mkdir(exist_ok=True)
IMG_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}
IMG_MAGIC = {".png": b"\x89PNG", ".jpg": b"\xff\xd8\xff", ".webp": b"RIFF", ".gif": b"GIF8"}
IMG_URL = re.compile(r"^(/uploads/[A-Za-z0-9._-]+|https://[^\s\"'<>]+)$")

STATIC_EXT = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp",
  ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8", ".woff2": "font/woff2"}
STATIC_PAGES = ["/", "/dich-vu/", "/he-thong-fnb/", "/quy-trinh/", "/hoi-dap/", "/lien-he/", "/blog/", "/chinh-sach-quyen-rieng-tu/", "/dieu-khoan-dich-vu/", "/xoa-du-lieu/"]
LEAD_STATUS = {"new", "contacted", "quoted", "won", "lost", "spam"}
SETTING_KEYS = {"banner", "banner_link", "phone", "email"}  # whitelist the agent may edit
_rate = {}

def now(): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
def q(sql, args=(), one=False):
    with _db_lock:
        cur = DB.execute(sql, args); rows = cur.fetchall(); DB.commit()
    return (rows[0] if rows else None) if one else rows
def setting(k, d=""):
    r = q("SELECT value FROM settings WHERE key=?", (k,), True); return r["value"] if r else d
def audit(action, detail=""): q("INSERT INTO audit(ts,action,detail) VALUES(?,?,?)", (now(), action, str(detail)[:500]))

def slugify(s):
    s = s.lower()
    for a, b in {"đ": "d"}.items(): s = s.replace(a, b)
    import unicodedata
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:80] or "bai-viet"

def inline(t):
    t = html.escape(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)", r'<a href="\2">\1</a>', t)
    return t

def md(text):
    """Minimal safe markdown: ##/### headings, - lists, paragraphs, **bold**, [t](url)."""
    out, lst = [], False
    def close():
        nonlocal lst
        if lst: out.append("</ul>"); lst = False
    for line in text.replace("\r", "").split("\n"):
        s = line.strip()
        if not s: close(); continue
        im = re.fullmatch(r'!\[([^\]]*)\]\((/uploads/[A-Za-z0-9._-]+|https://[^\s)"]+)(?:\s+"([^"]*)")?\)', s)
        if im:
            close(); alt, src, cap = im.group(1), im.group(2), im.group(3)
            fc = f"<figcaption>{html.escape(cap)}</figcaption>" if cap else ""
            out.append(f'<figure class="post-fig"><img src="{html.escape(src)}" alt="{html.escape(alt)}" loading="lazy">{fc}</figure>'); continue
        m = re.match(r"(#{2,3})\s+(.*)", s)
        if m: close(); n = len(m.group(1)); out.append(f"<h{n}>{inline(m.group(2))}</h{n}>"); continue
        if s.startswith(("- ", "* ")):
            if not lst: out.append("<ul>"); lst = True
            out.append(f"<li>{inline(s[2:])}</li>"); continue
        close(); out.append(f"<p>{inline(s)}</p>")
    close(); return "\n".join(out)

HEAD = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<script async src="https://www.googletagmanager.com/gtm.js?id=GTM-M54KKRQC"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());</script>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{title}</title><meta name="description" content="{desc}"><meta name="robots" content="index, follow, max-image-preview:large">
<meta name="theme-color" content="#1F6FEB"><link rel="canonical" href="{url}">
<meta property="og:type" content="{ogtype}"><meta property="og:locale" content="vi_VN"><meta property="og:site_name" content="Zenflorix">
<meta property="og:title" content="{title}"><meta property="og:description" content="{desc}"><meta property="og:url" content="{url}">
<meta property="og:image" content="{image}"><meta name="twitter:card" content="summary">
{ld}
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700;800&family=League+Spartan:wght@800&display=swap">
<link rel="stylesheet" href="/style.css?v={cssv}"></head><body>
<header class="top"><div class="wrap"><a class="logo" href="/" aria-label="Zenflorix, về trang chủ">Zenflorix<span class="dot">.</span></a>
<nav class="links" aria-label="Điều hướng chính"><a href="/">Trang chủ</a><a href="/dich-vu/">Dịch vụ</a><a href="/quy-trinh/">Quy trình</a><a href="/blog/" class="active">Blog</a><a href="/hoi-dap/">Hỏi đáp</a></nav>
<a class="btn btn-brand btn-sm" href="/lien-he/">NHẬN BÁO GIÁ</a></div></header><main id="top">"""
FOOT = """</main><footer><div class="wrap"><span class="logo">Zenflorix<span class="dot">.</span></span>
<span>© 2026 Zenflorix · <a href="/dich-vu/">Dịch vụ</a> · <a href="/quy-trinh/">Quy trình</a> · <a href="/blog/">Blog</a> · <a href="/hoi-dap/">Hỏi đáp</a> · <a href="/lien-he/">Liên hệ</a> · <a href="/chinh-sach-quyen-rieng-tu/">Quyền riêng tư</a> · <a href="/dieu-khoan-dich-vu/">Điều khoản</a> · <a href="/xoa-du-lieu/">Xóa dữ liệu</a></span></div></footer></body></html>"""

def css_version():
    try: return str(int((ROOT / "style.css").stat().st_mtime))
    except OSError: return "0"

def page(title, desc, path, inner, ld="", ogtype="website", image=""):
    e = html.escape
    h = HEAD
    for k, v in {"title": e(title), "desc": e(desc), "url": SITE + path, "site": SITE, "ld": ld, "ogtype": ogtype, "image": image or SITE + "/zenflorix-logo.png", "cssv": css_version()}.items():
        h = h.replace("{" + k + "}", v)
    return h + inner + FOOT

def banner_html():
    b = setting("banner")
    if not b: return ""
    link = setting("banner_link"); txt = html.escape(b)
    if link.startswith(("/", "https://")): txt = f'<a href="{html.escape(link)}" style="color:inherit;text-decoration:underline">{txt}</a>'
    return f'<div class="site-banner" style="background:#1F6FEB;color:#fff;text-align:center;padding:10px 16px;font-size:.95rem">{txt}</div>'

def blog_index():
    rows = q("SELECT slug,title,summary,published,cover,cover_alt FROM posts WHERE status='published' ORDER BY published DESC")
    def card(r):
        img = f'<img src="{html.escape(r["cover"])}" alt="{html.escape(r["cover_alt"] or r["title"])}" loading="lazy" onerror="this.remove()">' if r["cover"] else ""
        return (f'<a class="post-card" href="/blog/{r["slug"]}/">{img}<div class="pc-body"><h2>{html.escape(r["title"])}</h2>'
                f'<p>{html.escape(r["summary"])}</p><span class="muted">{html.escape(r["published"][:10])}</span></div></a>')
    items = "".join(card(r) for r in rows) or "<p>Chưa có bài viết.</p>"
    inner = f'<section class="legal"><div class="wrap"><div class="blog-head"><span class="kicker">Blog</span><h1>Kiến thức chuyển đổi số</h1></div><div class="post-grid">{items}</div></div></section>'
    return page("Blog | Zenflorix", "Bài viết về công cụ nội bộ, tự động hóa và AI cho doanh nghiệp nhỏ.", "/blog/", inner)

def blog_post(slug):
    r = q("SELECT * FROM posts WHERE slug=? AND status='published'", (slug,), True)
    if not r: return None
    ld = '<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@type": "Article", "headline": r["title"],
        "datePublished": r["published"], "dateModified": r["updated"], "description": r["summary"],
        "author": {"@type": "Organization", "name": "Zenflorix"}, "mainEntityOfPage": f"{SITE}/blog/{slug}/", **({"image": (r["cover"] if r["cover"].startswith("https://") else SITE + r["cover"])} if r["cover"] else {})}, ensure_ascii=False) + "</script>"
    cover = ""
    if r["cover"]:
        cover = f'<figure class="post-cover"><img src="{html.escape(r["cover"])}" alt="{html.escape(r["cover_alt"] or r["title"])}" onerror="this.parentNode.remove()"></figure>'
    inner = (f'<section class="legal"><div class="wrap"><article class="legal-doc"><span class="kicker">Blog</span><h1>{html.escape(r["title"])}</h1>'
             f'<p class="muted updated">{html.escape(r["published"][:10])}</p>{cover}{md(r["body"])}</article></div></section>')
    img = (r["cover"] if r["cover"].startswith("https://") else SITE + r["cover"]) if r["cover"] else ""
    return page(r["title"] + " | Zenflorix", r["summary"] or r["title"], f"/blog/{slug}/", inner, ld, "article", img)

def sitemap():
    u = [SITE + p for p in STATIC_PAGES]
    for r in q("SELECT slug,updated FROM posts WHERE status='published'"): u.append(f'{SITE}/blog/{r["slug"]}/')
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"<url><loc>{x}</loc></url>\n" for x in u) + "</urlset>\n"

AGENT_HELP = """Zenflorix Agent API. Auth: header 'Authorization: Bearer <AGENT_TOKEN>'. JSON in/out.
GET    /api/agent/posts?status=draft|published      list posts
POST   /api/agent/images     upload image: raw bytes with Content-Type image/png|jpeg|webp|gif (max 5MB), or JSON {content_type, data_base64}. Returns {url:"/uploads/..."}
GET    /api/agent/images     list uploaded image urls
POST   /api/agent/posts      {title, summary, body(markdown: ##, ###, - list, **bold**, [t](url), image line: ![alt](/uploads/x.jpg "caption")), cover?(/uploads/... or https://), cover_alt?, status?, slug?}
GET    /api/agent/posts/<id>
PUT    /api/agent/posts/<id> {title?, summary?, body?, cover?, cover_alt?, status?, slug?}   (status: draft|published)
DELETE /api/agent/posts/<id>
GET    /api/agent/leads?status=new                  list leads (new|contacted|quoted|won|lost|spam)
PATCH  /api/agent/leads/<id> {status?, note?}
GET    /api/agent/settings    PUT /api/agent/settings {banner, banner_link, phone, email}  (empty banner = hide)
GET    /api/agent/audit       recent agent actions
Rules: publish only reviewed content; never put prices on the site (policy: customers contact for quotes); mark spam leads 'spam'."""

class H(BaseHTTPRequestHandler):
    server_version = "zenflorix"
    def log_message(self, f, *a): pass
    def send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        b = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(b)
    def json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200_000: raise ValueError("too large")
        d = json.loads(self.rfile.read(n) or b"{}")
        if not isinstance(d, dict): raise ValueError("object expected")
        return d
    def authed(self):
        a = self.headers.get("Authorization", "")
        ok = bool(TOKEN) and a.startswith("Bearer ") and hmac.compare_digest(a[7:], TOKEN)
        if not ok: self.send(401, {"error": "unauthorized"})
        return ok
    def ip(self): return (self.headers.get("X-Real-IP") or self.client_address[0])

    def do_HEAD(self): self.do_GET()
    def do_GET(self):
        p = urlparse(self.path); path = p.path
        try:
            if path == "/healthz": return self.send(200, {"ok": True})
            if path == "/api/posts":
                lim = min(max(int((parse_qs(p.query).get("limit") or ["10"])[0]), 1), 50)
                rows = q("SELECT slug,title,summary,published,cover,cover_alt FROM posts WHERE status='published' ORDER BY published DESC LIMIT ?", (lim,))
                return self.send(200, [dict(r) for r in rows], extra={"Cache-Control": "public, max-age=60"})
            if path == "/sitemap.xml": return self.send(200, sitemap(), "application/xml; charset=utf-8")
            if path in ("/blog", "/blog/"): return self.send(200, blog_index(), "text/html; charset=utf-8")
            m = re.fullmatch(r"/blog/([a-z0-9-]+)/?", path)
            if m:
                h = blog_post(m.group(1))
                return self.send(200, h, "text/html; charset=utf-8") if h else self.not_found()
            if path.startswith("/api/agent/"): return self.agent("GET", path, p)
            if path.startswith("/uploads/"): return self.upload_file(path)
            return self.static(path)
        except Exception as e: self.send(500, {"error": "server error"}); print("ERR", e)
    def do_POST(self): self.mutate("POST")
    def do_PUT(self): self.mutate("PUT")
    def do_PATCH(self): self.mutate("PATCH")
    def do_DELETE(self): self.mutate("DELETE")
    def mutate(self, method):
        path = urlparse(self.path).path
        try:
            if path == "/api/lead" and method == "POST": return self.lead()
            if path.startswith("/api/agent/"): return self.agent(method, path, urlparse(self.path))
            self.send(404, {"error": "not found"})
        except (ValueError, json.JSONDecodeError) as e: self.send(400, {"error": str(e)})
        except Exception as e: self.send(500, {"error": "server error"}); print("ERR", e)

    def not_found(self):
        f = ROOT / "404.html"
        self.send(404, f.read_bytes() if f.exists() else "<h1>404</h1><p><a href=\"/\">Về trang chủ</a></p>", "text/html; charset=utf-8")
    def static(self, path):
        rel = path.lstrip("/")
        if rel == "" or rel.endswith("/"): rel += "index.html"
        parts = Path(rel).parts
        if any(x.startswith(".") or x in ("server", "data") for x in parts): return self.not_found()
        f = (ROOT / rel).resolve()
        if ROOT not in f.parents or not f.is_file():
            if (ROOT / rel).is_dir(): return self.send(301, "", extra={"Location": path + "/"})
            return self.not_found()
        ct = STATIC_EXT.get(f.suffix.lower())
        if not ct: return self.not_found()
        data = f.read_bytes()
        if f.suffix == ".html":
            b = banner_html()
            if b: data = re.sub(rb"(<body[^>]*>)", lambda m: m.group(1) + b.encode(), data, count=1)
        import hashlib
        etag = '"' + hashlib.sha1(data).hexdigest()[:16] + '"'
        if f.suffix != ".html" and self.headers.get("If-None-Match") == etag:
            return self.send(304, b"", ct, {"ETag": etag, "Cache-Control": "no-cache"})
        # html/css/js luôn kiểm tra lại (ETag), tránh trình duyệt giữ CSS cũ sau khi deploy
        cache = "no-cache" if f.suffix in (".html", ".css", ".js") else "public, max-age=3600"
        self.send(200, data, ct, {"Cache-Control": cache, "ETag": etag})

    def upload_file(self, path):
        name = path[len("/uploads/"):]
        f = UPLOADS / name
        if not re.fullmatch(r"[A-Za-z0-9]{8,64}\.(png|jpg|webp|gif)", name) or not f.is_file(): return self.not_found()
        ct = {v: k for k, v in IMG_TYPES.items()}[f.suffix]
        self.send(200, f.read_bytes(), ct, {"Cache-Control": "public, max-age=2592000, immutable"})
    def raw_image(self):
        import base64, hashlib
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 6_000_000: raise ValueError("image must be 1 byte to 5MB")
        raw = self.rfile.read(n)
        if ctype == "application/json":
            d = json.loads(raw); ctype = str(d.get("content_type", "")).lower(); raw = base64.b64decode(d.get("data_base64", ""), validate=True)
        ext = IMG_TYPES.get(ctype)
        if not ext: raise ValueError("content type must be one of " + ", ".join(IMG_TYPES))
        if len(raw) > 5_000_000: raise ValueError("image over 5MB")
        if not raw.startswith(IMG_MAGIC[ext]) : raise ValueError("file content does not match its type")
        name = hashlib.sha256(raw).hexdigest()[:20] + ext
        (UPLOADS / name).write_bytes(raw)
        audit("image.upload", name)
        return {"url": "/uploads/" + name, "bytes": len(raw)}
    def lead(self):
        d = self.json_body()
        if d.get("website"): return self.send(200, {"ok": True})  # honeypot
        ip = self.ip(); t = time.time()
        hist = [x for x in _rate.get(ip, []) if t - x < 3600]
        if len(hist) >= 5: return self.send(429, {"error": "Bạn gửi quá nhiều, vui lòng thử lại sau."})
        _rate[ip] = hist + [t]
        name = str(d.get("name", "")).strip()[:120]; phone = str(d.get("phone", "")).strip()[:40]
        if not name or not re.search(r"\d{8,}", re.sub(r"[\s.\-+()]", "", phone)):
            return self.send(400, {"error": "Vui lòng điền tên và số Zalo hợp lệ."})
        rec = (now(), name, phone, str(d.get("kind", ""))[:80], str(d.get("budget", ""))[:80], str(d.get("message", ""))[:3000], ip)
        q("INSERT INTO leads(created,name,phone,kind,budget,message,ip) VALUES(?,?,?,?,?,?,?)", rec)
        if WEBHOOK:
            def hook():
                try:
                    req = urllib.request.Request(WEBHOOK, json.dumps({"event": "lead", "name": name, "phone": phone, "kind": rec[3], "budget": rec[4], "message": rec[5]}).encode(), {"Content-Type": "application/json"})
                    urllib.request.urlopen(req, timeout=5)
                except Exception: pass
            threading.Thread(target=hook, daemon=True).start()
        self.send(200, {"ok": True})

    def agent(self, method, path, p):
        if not self.authed(): return
        qs = parse_qs(p.query); parts = path.strip("/").split("/")[2:]  # after api/agent
        res = parts[0] if parts else ""; rid = parts[1] if len(parts) > 1 else None
        if res == "help" and method == "GET": return self.send(200, AGENT_HELP, "text/plain; charset=utf-8")
        if res == "audit" and method == "GET": return self.send(200, [dict(r) for r in q("SELECT * FROM audit ORDER BY id DESC LIMIT 100")])
        if res == "images":
            if method == "POST": return self.send(201, self.raw_image())
            if method == "GET": return self.send(200, ["/uploads/" + x.name for x in sorted(UPLOADS.iterdir())])
        if res == "settings":
            if method == "GET": return self.send(200, {k: setting(k) for k in SETTING_KEYS})
            if method == "PUT":
                d = self.json_body()
                for k, v in d.items():
                    if k in SETTING_KEYS: q("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)[:300]))
                audit("settings", list(d)); return self.send(200, {k: setting(k) for k in SETTING_KEYS})
        if res == "leads":
            if method == "GET":
                st = qs.get("status", [None])[0]
                rows = q("SELECT * FROM leads WHERE status=? ORDER BY id DESC LIMIT 200", (st,)) if st else q("SELECT * FROM leads ORDER BY id DESC LIMIT 200")
                return self.send(200, [dict(r) for r in rows])
            if method == "PATCH" and rid and rid.isdigit():
                d = self.json_body()
                if "status" in d and d["status"] not in LEAD_STATUS: return self.send(400, {"error": f"status must be one of {sorted(LEAD_STATUS)}"})
                r = q("SELECT * FROM leads WHERE id=?", (rid,), True)
                if not r: return self.send(404, {"error": "not found"})
                q("UPDATE leads SET status=?, note=? WHERE id=?", (d.get("status", r["status"]), str(d.get("note", r["note"]))[:1000], rid))
                audit("lead.update", f"{rid} {d}"); return self.send(200, dict(q("SELECT * FROM leads WHERE id=?", (rid,), True)))
        if res == "posts":
            if method == "GET" and not rid:
                st = qs.get("status", [None])[0]
                rows = q("SELECT id,slug,title,summary,status,updated,published,cover FROM posts WHERE status=? ORDER BY id DESC", (st,)) if st else q("SELECT id,slug,title,summary,status,updated,published,cover FROM posts ORDER BY id DESC")
                return self.send(200, [dict(r) for r in rows])
            if method == "GET" and rid and rid.isdigit():
                r = q("SELECT * FROM posts WHERE id=?", (rid,), True)
                return self.send(200, dict(r)) if r else self.send(404, {"error": "not found"})
            if method == "POST" and not rid:
                d = self.json_body(); title = str(d.get("title", "")).strip()[:200]
                if not title: return self.send(400, {"error": "title required"})
                slug = slugify(d.get("slug") or title); status = d.get("status", "draft")
                if status not in ("draft", "published"): return self.send(400, {"error": "status draft|published"})
                if q("SELECT 1 FROM posts WHERE slug=?", (slug,), True): return self.send(409, {"error": "slug exists"})
                cover = str(d.get("cover", "")).strip()
                if cover and not IMG_URL.match(cover): return self.send(400, {"error": "cover must be /uploads/... or https:// url"})
                n = now(); q("INSERT INTO posts(slug,title,summary,body,status,created,updated,published,cover,cover_alt) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (slug, title, str(d.get("summary", ""))[:300], str(d.get("body", ""))[:100000], status, n, n, n if status == "published" else None, cover, str(d.get("cover_alt", ""))[:200]))
                audit("post.create", slug); return self.send(201, dict(q("SELECT * FROM posts WHERE slug=?", (slug,), True)))
            if method in ("PUT", "DELETE") and rid and rid.isdigit():
                r = q("SELECT * FROM posts WHERE id=?", (rid,), True)
                if not r: return self.send(404, {"error": "not found"})
                if method == "DELETE": q("DELETE FROM posts WHERE id=?", (rid,)); audit("post.delete", r["slug"]); return self.send(200, {"ok": True})
                d = self.json_body(); status = d.get("status", r["status"])
                if status not in ("draft", "published"): return self.send(400, {"error": "status draft|published"})
                slug = slugify(d["slug"]) if d.get("slug") else r["slug"]
                if slug != r["slug"] and q("SELECT 1 FROM posts WHERE slug=?", (slug,), True): return self.send(409, {"error": "slug exists"})
                pub = r["published"] or (now() if status == "published" else None)
                cover = str(d.get("cover", r["cover"] or "")).strip()
                if cover and not IMG_URL.match(cover): return self.send(400, {"error": "cover must be /uploads/... or https:// url"})
                q("UPDATE posts SET slug=?,title=?,summary=?,body=?,status=?,updated=?,published=?,cover=?,cover_alt=? WHERE id=?",
                  (slug, str(d.get("title", r["title"]))[:200], str(d.get("summary", r["summary"]))[:300], str(d.get("body", r["body"]))[:100000], status, now(), pub, cover, str(d.get("cover_alt", r["cover_alt"] or ""))[:200], rid))
                audit("post.update", f"{slug} {status}"); return self.send(200, dict(q("SELECT * FROM posts WHERE id=?", (rid,), True)))
        self.send(404, {"error": "not found", "help": "GET /api/agent/help"})

if __name__ == "__main__":
    if not TOKEN: print("WARNING: AGENT_TOKEN not set, agent API disabled (401).")
    port = int(os.environ.get("PORT", "8080"))
    ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), port), H).serve_forever()

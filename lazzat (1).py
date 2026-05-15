"""
Lazzat Restoran - To'liq Boshqaruv Tizimi
FastAPI + aiosqlite + chiroyli UI (bitta fayl)
"""

import asyncio
import hashlib
import json
import os
import secrets
from datetime import datetime
from typing import Optional

import aiosqlite
from fastapi import Cookie, FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

# ─── Sozlamalar ───────────────────────────────────────────────────────────────
DB_PATH = os.environ.get("DB_PATH", "/data/lazzat.db")
if not os.path.exists(os.path.dirname(DB_PATH)):
    DB_PATH = "lazzat.db"

app = FastAPI(title="Lazzat Restoran")
SESSIONS: dict[str, str] = {}  # token → username


# ─── Yordamchi funksiyalar ────────────────────────────────────────────────────
def hash_password(pwd: str) -> str:
    return hashlib.sha256(pwd.encode()).hexdigest()


def make_token() -> str:
    return secrets.token_hex(32)


async def get_db():
    return await aiosqlite.connect(DB_PATH)


async def current_user(session: Optional[str] = Cookie(None)) -> Optional[str]:
    if session and session in SESSIONS:
        return SESSIONS[session]
    return None


# ─── Ma'lumotlar bazasi ───────────────────────────────────────────────────────
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT DEFAULT 'admin'
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                icon TEXT DEFAULT '🍽️',
                sort_order INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS menu_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                price REAL NOT NULL,
                image_url TEXT DEFAULT '',
                available INTEGER DEFAULT 1,
                FOREIGN KEY (category_id) REFERENCES categories(id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_num TEXT DEFAULT '',
                items TEXT NOT NULL,
                total REAL NOT NULL,
                status TEXT DEFAULT 'new',
                note TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now','localtime'))
            )
        """)
        # Default admin
        await db.execute(
            "INSERT OR IGNORE INTO users (username, password) VALUES (?, ?)",
            ("admin", hash_password("admin123"))
        )
        # Default kategoriyalar
        cats = [
            ("Salatlar", "🥗", 1), ("Sho'rvalar", "🍲", 2),
            ("Asosiy taomlar", "🍖", 3), ("Ichimliklar", "🥤", 4),
            ("Desertlar", "🍮", 5),
        ]
        for name, icon, order in cats:
            await db.execute(
                "INSERT OR IGNORE INTO categories (name, icon, sort_order) VALUES (?, ?, ?)",
                (name, icon, order)
            )
        # Namuna taomlar
        sample_items = [
            (1, "Achichuk salat", "Pomidor, bodring, piyoz, ziravorlar", 15000, 1),
            (1, "Toshkent salat", "Mol go'shti, tuxum, sabzavotlar", 28000, 1),
            (2, "Mastava", "Guruch, sabzavot, go'sht bilan", 22000, 1),
            (2, "Shurva", "Qo'y go'shti, kartoshka, sabzi", 25000, 1),
            (3, "Plov", "O'zbek milliy taomi, qo'y go'shtli", 35000, 1),
            (3, "Kabob", "Tandirda pishirilgan mol kabob", 45000, 1),
            (3, "Lag'mon", "Qo'lda tayyorlangan, go'shtli", 30000, 1),
            (4, "Choy", "Ko'k yoki qora", 5000, 1),
            (4, "Limonад", "Tabiiy limon", 12000, 1),
            (5, "Halva", "An'anaviy o'zbek halvasi", 18000, 1),
        ]
        for cat_id, name, desc, price, avail in sample_items:
            await db.execute(
                "INSERT OR IGNORE INTO menu_items (category_id, name, description, price, available) VALUES (?, ?, ?, ?, ?)",
                (cat_id, name, desc, price, avail)
            )
        await db.commit()


@app.on_event("startup")
async def startup():
    await init_db()


# ─── HTML SAHIFALAR ───────────────────────────────────────────────────────────
HTML_BASE = """<!DOCTYPE html>
<html lang="uz">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Lazzat Restoran</title>
<link href="https://fonts.googleapis.com/css2?family=Playfair+Display:wght@400;700;900&family=DM+Sans:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #0f0d0a;
    --bg2: #1a1710;
    --bg3: #242018;
    --accent: #c8973a;
    --accent2: #e8b95a;
    --text: #f0ead8;
    --text2: #a09070;
    --danger: #d94f3d;
    --success: #4caf7d;
    --border: rgba(200,151,58,0.2);
    --card: #1e1b14;
    --radius: 14px;
    --shadow: 0 8px 32px rgba(0,0,0,0.5);
  }
  * { margin:0; padding:0; box-sizing:border-box; }
  body {
    font-family: 'DM Sans', sans-serif;
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
  }

  /* ── NAV ── */
  nav {
    position: sticky; top:0; z-index:1000;
    background: rgba(15,13,10,0.95);
    backdrop-filter: blur(20px);
    border-bottom: 1px solid var(--border);
    padding: 0 24px;
    display: flex; align-items:center; justify-content:space-between;
    height: 64px;
  }
  .nav-brand {
    font-family: 'Playfair Display', serif;
    font-size: 1.5rem;
    font-weight: 900;
    color: var(--accent);
    text-decoration: none;
    letter-spacing: 0.5px;
  }
  .nav-brand span { color: var(--text); }
  .nav-links { display:flex; gap:8px; align-items:center; }
  .nav-links a {
    color: var(--text2);
    text-decoration:none;
    padding: 8px 14px;
    border-radius: 8px;
    font-size: 0.9rem;
    font-weight: 500;
    transition: all 0.2s;
  }
  .nav-links a:hover, .nav-links a.active {
    color: var(--accent);
    background: rgba(200,151,58,0.1);
  }
  .burger {
    display:none;
    flex-direction:column;
    gap:5px;
    cursor:pointer;
    padding:8px;
    border-radius:8px;
    background:none; border:none;
    transition: background 0.2s;
  }
  .burger:hover { background: rgba(200,151,58,0.1); }
  .burger span {
    width:24px; height:2px;
    background: var(--accent);
    border-radius:2px;
    transition: all 0.3s;
    display:block;
  }
  .burger.open span:nth-child(1) { transform: rotate(45deg) translate(5px, 5px); }
  .burger.open span:nth-child(2) { opacity:0; transform:scaleX(0); }
  .burger.open span:nth-child(3) { transform: rotate(-45deg) translate(5px, -5px); }

  /* Mobile menu */
  .mobile-menu {
    display:none;
    position:fixed; top:64px; left:0; right:0; bottom:0;
    background: rgba(10,8,5,0.98);
    backdrop-filter: blur(20px);
    z-index:999;
    flex-direction:column;
    padding: 32px 24px;
    gap:8px;
    overflow-y:auto;
  }
  .mobile-menu.open { display:flex; }
  .mobile-menu a {
    color: var(--text);
    text-decoration:none;
    padding: 16px 20px;
    border-radius: 12px;
    font-size: 1.1rem;
    font-weight: 500;
    border: 1px solid var(--border);
    transition: all 0.2s;
    display:flex; align-items:center; gap:12px;
  }
  .mobile-menu a:hover, .mobile-menu a.active {
    color: var(--accent);
    background: rgba(200,151,58,0.1);
    border-color: var(--accent);
  }
  .mobile-menu .divider {
    height:1px; background: var(--border);
    margin: 8px 0;
  }

  /* ── MAIN ── */
  main { max-width:1200px; margin:0 auto; padding:32px 20px; }

  /* ── CARDS ── */
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 24px;
    box-shadow: var(--shadow);
  }

  /* ── GRID ── */
  .grid-2 { display:grid; grid-template-columns:1fr 1fr; gap:20px; }
  .grid-3 { display:grid; grid-template-columns:repeat(3,1fr); gap:20px; }
  .grid-4 { display:grid; grid-template-columns:repeat(4,1fr); gap:16px; }

  /* ── HEADINGS ── */
  h1, h2, h3 { font-family:'Playfair Display', serif; }
  h1 { font-size:2.2rem; font-weight:900; margin-bottom:8px; }
  h2 { font-size:1.6rem; font-weight:700; margin-bottom:16px; }
  h3 { font-size:1.2rem; font-weight:700; }
  .page-title {
    display:flex; align-items:center; justify-content:space-between;
    margin-bottom:28px; flex-wrap:wrap; gap:12px;
  }
  .subtitle { color: var(--text2); font-size:0.95rem; margin-top:4px; }

  /* ── BUTTONS ── */
  .btn {
    display:inline-flex; align-items:center; gap:8px;
    padding: 10px 20px;
    border-radius: 10px;
    border:none; cursor:pointer;
    font-family:'DM Sans', sans-serif;
    font-size:0.9rem; font-weight:600;
    transition: all 0.2s;
    text-decoration:none;
    white-space:nowrap;
  }
  .btn-primary {
    background: linear-gradient(135deg, var(--accent), var(--accent2));
    color: #0f0d0a;
  }
  .btn-primary:hover { transform:translateY(-1px); box-shadow:0 6px 20px rgba(200,151,58,0.35); }
  .btn-ghost {
    background: rgba(200,151,58,0.08);
    color: var(--accent);
    border: 1px solid var(--border);
  }
  .btn-ghost:hover { background: rgba(200,151,58,0.15); }
  .btn-danger {
    background: rgba(217,79,61,0.15);
    color: var(--danger);
    border: 1px solid rgba(217,79,61,0.25);
  }
  .btn-danger:hover { background: rgba(217,79,61,0.25); }
  .btn-success {
    background: rgba(76,175,125,0.15);
    color: var(--success);
    border: 1px solid rgba(76,175,125,0.25);
  }
  .btn-success:hover { background: rgba(76,175,125,0.25); }
  .btn-sm { padding: 6px 14px; font-size:0.82rem; }
  .btn-lg { padding: 14px 28px; font-size:1rem; }
  .btn-block { width:100%; justify-content:center; }

  /* ── FORMS ── */
  .form-group { margin-bottom:18px; }
  label { display:block; color:var(--text2); font-size:0.85rem; font-weight:500; margin-bottom:6px; text-transform:uppercase; letter-spacing:0.5px; }
  input, select, textarea {
    width:100%;
    background: var(--bg2);
    border: 1px solid var(--border);
    border-radius: 10px;
    color: var(--text);
    padding: 12px 16px;
    font-family:'DM Sans', sans-serif;
    font-size:0.95rem;
    transition: border-color 0.2s, box-shadow 0.2s;
    outline:none;
  }
  input:focus, select:focus, textarea:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px rgba(200,151,58,0.12);
  }
  select option { background: var(--bg2); }
  textarea { resize:vertical; min-height:90px; }

  /* ── BADGE ── */
  .badge {
    display:inline-flex; align-items:center; gap:4px;
    padding: 3px 10px; border-radius:20px;
    font-size:0.78rem; font-weight:600;
  }
  .badge-new { background:rgba(200,151,58,0.15); color:var(--accent); }
  .badge-cooking { background:rgba(255,170,0,0.15); color:#ffa500; }
  .badge-ready { background:rgba(76,175,125,0.15); color:var(--success); }
  .badge-done { background:rgba(100,100,100,0.15); color:var(--text2); }
  .badge-available { background:rgba(76,175,125,0.12); color:var(--success); }
  .badge-unavailable { background:rgba(217,79,61,0.12); color:var(--danger); }

  /* ── TABLE ── */
  .table-wrap { overflow-x:auto; }
  table { width:100%; border-collapse:collapse; }
  th {
    text-align:left; padding:12px 16px;
    color:var(--text2); font-size:0.8rem;
    font-weight:600; text-transform:uppercase; letter-spacing:0.5px;
    border-bottom: 1px solid var(--border);
  }
  td { padding:14px 16px; border-bottom:1px solid rgba(200,151,58,0.08); font-size:0.92rem; }
  tr:last-child td { border-bottom:none; }
  tr:hover td { background: rgba(200,151,58,0.04); }

  /* ── STAT CARDS ── */
  .stat-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 20px 24px;
    position:relative; overflow:hidden;
  }
  .stat-card::before {
    content:''; position:absolute; top:0; left:0; right:0; height:3px;
    background: linear-gradient(90deg, var(--accent), var(--accent2));
  }
  .stat-value { font-family:'Playfair Display',serif; font-size:2rem; font-weight:900; color:var(--accent); }
  .stat-label { color:var(--text2); font-size:0.85rem; margin-top:4px; }
  .stat-icon { font-size:2rem; position:absolute; right:20px; top:20px; opacity:0.3; }

  /* ── MENU CARDS ── */
  .menu-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow:hidden;
    transition: transform 0.2s, box-shadow 0.2s;
  }
  .menu-card:hover { transform:translateY(-3px); box-shadow: 0 12px 40px rgba(0,0,0,0.4); }
  .menu-card-img {
    width:100%; height:160px;
    background: linear-gradient(135deg, var(--bg3), var(--bg2));
    display:flex; align-items:center; justify-content:center;
    font-size:3rem;
  }
  .menu-card-body { padding:16px; }
  .menu-card-name { font-family:'Playfair Display',serif; font-size:1.05rem; font-weight:700; margin-bottom:6px; }
  .menu-card-desc { color:var(--text2); font-size:0.82rem; margin-bottom:12px; line-height:1.5; }
  .menu-card-footer { display:flex; align-items:center; justify-content:space-between; }
  .menu-price { font-weight:700; color:var(--accent); font-size:1.05rem; }

  /* ── ORDER CARD ── */
  .order-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding:20px;
    transition: all 0.2s;
  }
  .order-card:hover { border-color: rgba(200,151,58,0.4); }
  .order-header { display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:12px; flex-wrap:wrap; gap:8px; }
  .order-items { color:var(--text2); font-size:0.88rem; margin:8px 0; }
  .order-footer { display:flex; justify-content:space-between; align-items:center; margin-top:14px; flex-wrap:wrap; gap:8px; }

  /* ── ALERT ── */
  .alert {
    padding:14px 18px; border-radius:10px;
    margin-bottom:20px; font-size:0.9rem;
    display:flex; align-items:center; gap:10px;
  }
  .alert-error { background:rgba(217,79,61,0.12); border:1px solid rgba(217,79,61,0.25); color:#f08070; }
  .alert-success { background:rgba(76,175,125,0.12); border:1px solid rgba(76,175,125,0.25); color:#70c090; }

  /* ── TABS ── */
  .tabs { display:flex; gap:6px; margin-bottom:24px; flex-wrap:wrap; }
  .tab {
    padding:8px 18px; border-radius:8px;
    border:1px solid var(--border);
    background:transparent; color:var(--text2);
    cursor:pointer; font-family:'DM Sans',sans-serif;
    font-size:0.88rem; font-weight:500;
    transition:all 0.2s;
  }
  .tab:hover { color:var(--accent); background:rgba(200,151,58,0.08); }
  .tab.active { background:linear-gradient(135deg,var(--accent),var(--accent2)); color:#0f0d0a; border-color:transparent; }

  /* ── MODAL ── */
  .modal-overlay {
    display:none; position:fixed; inset:0;
    background:rgba(0,0,0,0.8); backdrop-filter:blur(6px);
    z-index:2000; align-items:center; justify-content:center; padding:16px;
  }
  .modal-overlay.open { display:flex; }
  .modal {
    background: var(--card);
    border:1px solid var(--border);
    border-radius: 18px;
    width:100%; max-width:500px;
    max-height:90vh; overflow-y:auto;
    box-shadow: 0 24px 80px rgba(0,0,0,0.7);
    animation: modalIn 0.25s ease;
  }
  @keyframes modalIn {
    from { opacity:0; transform:scale(0.94) translateY(20px); }
    to   { opacity:1; transform:scale(1) translateY(0); }
  }
  .modal-header {
    padding:24px 24px 0;
    display:flex; justify-content:space-between; align-items:center;
  }
  .modal-body { padding:24px; }
  .modal-close {
    background:none; border:none; color:var(--text2);
    font-size:1.4rem; cursor:pointer; padding:4px;
    border-radius:6px; transition:color 0.2s;
  }
  .modal-close:hover { color:var(--text); }

  /* ── LOGIN PAGE ── */
  .login-wrap {
    min-height:100vh; display:flex; align-items:center;
    justify-content:center; padding:20px;
    background: radial-gradient(ellipse at 30% 20%, rgba(200,151,58,0.08) 0%, transparent 60%),
                radial-gradient(ellipse at 70% 80%, rgba(200,151,58,0.05) 0%, transparent 60%),
                var(--bg);
  }
  .login-box {
    width:100%; max-width:400px;
    background:var(--card); border:1px solid var(--border);
    border-radius:20px; padding:40px 36px;
    box-shadow: 0 24px 80px rgba(0,0,0,0.6);
  }
  .login-logo { text-align:center; margin-bottom:32px; }
  .login-logo h1 { font-size:2.4rem; color:var(--accent); }
  .login-logo p { color:var(--text2); font-size:0.9rem; margin-top:6px; }

  /* ── EMPTY STATE ── */
  .empty { text-align:center; padding:60px 20px; color:var(--text2); }
  .empty-icon { font-size:3.5rem; margin-bottom:16px; }
  .empty h3 { color:var(--text); margin-bottom:8px; }

  /* ── DIVIDER ── */
  .divider { height:1px; background:var(--border); margin:24px 0; }

  /* ── RESPONSIVE ── */
  @media (max-width:768px) {
    .nav-links { display:none; }
    .burger { display:flex; }
    .grid-2, .grid-3, .grid-4 { grid-template-columns:1fr; }
    main { padding:20px 16px; }
    h1 { font-size:1.7rem; }
    h2 { font-size:1.3rem; }
    .stat-value { font-size:1.6rem; }
    .grid-4 { grid-template-columns:1fr 1fr; }
  }
  @media (max-width:480px) {
    .grid-4 { grid-template-columns:1fr; }
    .login-box { padding:28px 20px; }
  }

  /* ── SCROLLBAR ── */
  ::-webkit-scrollbar { width:6px; height:6px; }
  ::-webkit-scrollbar-track { background:var(--bg); }
  ::-webkit-scrollbar-thumb { background:var(--border); border-radius:3px; }

  /* ── SPINNER ── */
  .spinner {
    width:20px; height:20px;
    border:2px solid rgba(200,151,58,0.2);
    border-top-color: var(--accent);
    border-radius:50%;
    animation: spin 0.7s linear infinite;
    display:inline-block;
  }
  @keyframes spin { to { transform:rotate(360deg); } }

  /* Availability toggle */
  .toggle { display:flex; align-items:center; gap:10px; cursor:pointer; }
  .toggle input { width:auto; cursor:pointer; }

  .price-input { position:relative; }
  .price-input input { padding-left:44px; }
  .price-input::before { content:"so'm"; position:absolute; left:14px; top:50%; transform:translateY(-50%); color:var(--text2); font-size:0.8rem; pointer-events:none; }
</style>
</head>
<body>
"""

HTML_NAV = """
<nav>
  <a href="/" class="nav-brand">Lazzat <span>Restoran</span></a>
  <div class="nav-links">
    <a href="/" class="{active_home}">🏠 Bosh sahifa</a>
    <a href="/menu" class="{active_menu}">🍽️ Menyu</a>
    <a href="/orders" class="{active_orders}">📋 Buyurtmalar</a>
    <a href="/settings" class="{active_settings}">⚙️ Sozlamalar</a>
    <a href="/logout" class="btn btn-ghost btn-sm" style="margin-left:8px;">Chiqish</a>
  </div>
  <button class="burger" id="burgerBtn" onclick="toggleMenu()">
    <span></span><span></span><span></span>
  </button>
</nav>
<div class="mobile-menu" id="mobileMenu">
  <a href="/" class="{active_home}" onclick="closeMobileMenu()">🏠 Bosh sahifa</a>
  <a href="/menu" class="{active_menu}" onclick="closeMobileMenu()">🍽️ Menyu</a>
  <a href="/orders" class="{active_orders}" onclick="closeMobileMenu()">📋 Buyurtmalar</a>
  <a href="/settings" class="{active_settings}" onclick="closeMobileMenu()">⚙️ Sozlamalar</a>
  <div class="divider"></div>
  <a href="/logout" onclick="closeMobileMenu()">🚪 Chiqish</a>
</div>
<script>
function toggleMenu() {
  const btn = document.getElementById('burgerBtn');
  const menu = document.getElementById('mobileMenu');
  btn.classList.toggle('open');
  menu.classList.toggle('open');
  document.body.style.overflow = menu.classList.contains('open') ? 'hidden' : '';
}
function closeMobileMenu() {
  const btn = document.getElementById('burgerBtn');
  const menu = document.getElementById('mobileMenu');
  btn.classList.remove('open');
  menu.classList.remove('open');
  document.body.style.overflow = '';
}
// Close on outside click
document.addEventListener('click', function(e) {
  const menu = document.getElementById('mobileMenu');
  const btn = document.getElementById('burgerBtn');
  if (menu && menu.classList.contains('open') && !menu.contains(e.target) && !btn.contains(e.target)) {
    closeMobileMenu();
  }
});
</script>
"""

HTML_FOOTER = """
<script>
// Global modal functions
function openModal(id) {
  document.getElementById(id).classList.add('open');
  document.body.style.overflow = 'hidden';
}
function closeModal(id) {
  document.getElementById(id).classList.remove('open');
  document.body.style.overflow = '';
}
// Close modal on overlay click
document.querySelectorAll('.modal-overlay').forEach(function(overlay) {
  overlay.addEventListener('click', function(e) {
    if (e.target === overlay) closeModal(overlay.id);
  });
});
// Escape key
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') {
    document.querySelectorAll('.modal-overlay.open').forEach(function(m) {
      closeModal(m.id);
    });
    closeMobileMenu && closeMobileMenu();
  }
});
</script>
</body></html>
"""


def nav(page=""):
    return HTML_NAV.format(
        active_home="active" if page == "home" else "",
        active_menu="active" if page == "menu" else "",
        active_orders="active" if page == "orders" else "",
        active_settings="active" if page == "settings" else "",
    )


def format_price(p):
    return f"{int(p):,} so'm".replace(",", " ")


# ─── AUTH ──────────────────────────────────────────────────────────────────────
@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    user = await current_user(request.cookies.get("session"))
    if user:
        return RedirectResponse("/")
    err_html = f'<div class="alert alert-error">⚠️ {error}</div>' if error else ""
    html = HTML_BASE + f"""
<div class="login-wrap">
  <div class="login-box">
    <div class="login-logo">
      <h1>🍽️ Lazzat</h1>
      <p>Restoran boshqaruv tizimi</p>
    </div>
    {err_html}
    <form method="post" action="/login">
      <div class="form-group">
        <label>Foydalanuvchi nomi</label>
        <input type="text" name="username" placeholder="admin" required autofocus>
      </div>
      <div class="form-group">
        <label>Parol</label>
        <input type="password" name="password" placeholder="••••••••" required>
      </div>
      <button type="submit" class="btn btn-primary btn-block btn-lg" style="margin-top:8px;">
        Kirish →
      </button>
    </form>
    <p style="text-align:center; color:var(--text2); font-size:0.82rem; margin-top:24px;">
      Default: admin / admin123
    </p>
  </div>
</div>
""" + HTML_FOOTER
    return HTMLResponse(html)


@app.post("/login")
async def login_post(response: Response, username: str = Form(...), password: str = Form(...)):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT username FROM users WHERE username=? AND password=?",
            (username, hash_password(password))
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return RedirectResponse("/login?error=Noto'g'ri login yoki parol", status_code=302)
    token = make_token()
    SESSIONS[token] = username
    resp = RedirectResponse("/", status_code=302)
    resp.set_cookie("session", token, httponly=True, max_age=86400 * 7)
    return resp


@app.get("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("session")
    if token:
        SESSIONS.pop(token, None)
    resp = RedirectResponse("/login", status_code=302)
    resp.delete_cookie("session")
    return resp


def require_auth(request: Request):
    token = request.cookies.get("session")
    if not token or token not in SESSIONS:
        raise HTTPException(status_code=302, headers={"Location": "/login"})
    return SESSIONS[token]


# ─── BOŠ SAHIFA ───────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    try:
        user = require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM orders WHERE status='new'") as c:
            new_orders = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM orders WHERE status='cooking'") as c:
            cooking = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM menu_items WHERE available=1") as c:
            menu_count = (await c.fetchone())[0]
        async with db.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE DATE(created_at)=DATE('now','localtime')") as c:
            today_income = (await c.fetchone())[0]
        async with db.execute("""
            SELECT id, table_num, items, total, status, created_at
            FROM orders WHERE status IN ('new','cooking')
            ORDER BY id DESC LIMIT 10
        """) as c:
            active_orders = await c.fetchall()

    orders_html = ""
    for o in active_orders:
        oid, table, items_json, total, status, created = o
        try:
            items = json.loads(items_json)
            items_str = ", ".join([f"{i['name']} x{i['qty']}" for i in items])
        except Exception:
            items_str = items_json
        badge = f'<span class="badge badge-{status}">{"🆕 Yangi" if status=="new" else "👨‍🍳 Tayyorlanmoqda"}</span>'
        orders_html += f"""
        <div class="order-card">
          <div class="order-header">
            <div>
              <h3>#{oid} — Stol {table or "–"}</h3>
              <div class="order-items">{items_str}</div>
            </div>
            {badge}
          </div>
          <div class="order-footer">
            <strong style="color:var(--accent);">{format_price(total)}</strong>
            <div style="display:flex; gap:8px; flex-wrap:wrap;">
              {"<a href='/orders/"+str(oid)+"/cooking' class='btn btn-sm btn-ghost'>👨‍🍳 Tayyorlanmoqda</a>" if status=="new" else ""}
              {"<a href='/orders/"+str(oid)+"/ready' class='btn btn-sm btn-success'>✅ Tayyor</a>" if status=="cooking" else ""}
            </div>
          </div>
        </div>"""

    if not orders_html:
        orders_html = '<div class="empty"><div class="empty-icon">✅</div><p>Hozircha faol buyurtma yo\'q</p></div>'

    html = HTML_BASE + nav("home") + f"""
<main>
  <div class="page-title">
    <div>
      <h1>Bosh sahifa</h1>
      <p class="subtitle">Salom, {user}! Restoran holati</p>
    </div>
    <a href="/orders/new" class="btn btn-primary">➕ Yangi buyurtma</a>
  </div>

  <div class="grid-4" style="margin-bottom:32px;">
    <div class="stat-card">
      <div class="stat-icon">🆕</div>
      <div class="stat-value">{new_orders}</div>
      <div class="stat-label">Yangi buyurtmalar</div>
    </div>
    <div class="stat-card">
      <div class="stat-icon">👨‍🍳</div>
      <div class="stat-value">{cooking}</div>
      <div class="stat-label">Tayyorlanmoqda</div>
    </div>
    <div class="stat-card">
      <div class="stat-icon">🍽️</div>
      <div class="stat-value">{menu_count}</div>
      <div class="stat-label">Menyu taomlar</div>
    </div>
    <div class="stat-card">
      <div class="stat-icon">💰</div>
      <div class="stat-value" style="font-size:1.3rem;">{format_price(today_income)}</div>
      <div class="stat-label">Bugungi daromad</div>
    </div>
  </div>

  <h2>Faol buyurtmalar</h2>
  <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(320px,1fr)); gap:16px;">
    {orders_html}
  </div>
</main>
""" + HTML_FOOTER
    return HTMLResponse(html)


# ─── MENYU ────────────────────────────────────────────────────────────────────
@app.get("/menu", response_class=HTMLResponse)
async def menu_page(request: Request, cat: int = 0, msg: str = ""):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, name, icon FROM categories ORDER BY sort_order, id") as c:
            categories = await c.fetchall()

        if cat and cat > 0:
            async with db.execute(
                "SELECT id, category_id, name, description, price, available FROM menu_items WHERE category_id=? ORDER BY name",
                (cat,)
            ) as c:
                items = await c.fetchall()
        else:
            async with db.execute(
                "SELECT id, category_id, name, description, price, available FROM menu_items ORDER BY category_id, name"
            ) as c:
                items = await c.fetchall()

    # Category tabs
    tabs_html = f'<button class="tab {"active" if cat==0 else ""}" onclick="filterCat(0)">Barchasi</button>'
    for cid, cname, cicon in categories:
        tabs_html += f'<button class="tab {"active" if cat==cid else ""}" onclick="filterCat({cid})">{cicon} {cname}</button>'

    # Category map
    cat_map = {cid: (cname, cicon) for cid, cname, cicon in categories}

    # Items grid
    cat_options = "".join([f'<option value="{cid}">{cicon} {cname}</option>' for cid, cname, cicon in categories])

    items_html = ""
    for item in items:
        iid, cat_id, name, desc, price, avail = item
        cname, cicon = cat_map.get(cat_id, ("–", "🍽️"))
        avail_badge = f'<span class="badge badge-{"available" if avail else "unavailable"}">{"✅ Mavjud" if avail else "❌ Mavjud emas"}</span>'
        toggle_url = f"/menu/item/{iid}/toggle"
        items_html += f"""
        <div class="menu-card">
          <div class="menu-card-img">{cicon}</div>
          <div class="menu-card-body">
            <div class="menu-card-name">{name}</div>
            <div class="menu-card-desc">{desc or "Tavsif yo'q"}</div>
            <div style="font-size:0.78rem; color:var(--text2); margin-bottom:10px;">{cicon} {cname}</div>
            <div class="menu-card-footer">
              <span class="menu-price">{format_price(price)}</span>
              {avail_badge}
            </div>
            <div style="display:flex; gap:8px; margin-top:12px; flex-wrap:wrap;">
              <button class="btn btn-ghost btn-sm" onclick="editItem({iid}, '{name}', {cat_id}, '{desc}', {price}, {avail})">✏️ Tahrirlash</button>
              <a href="{toggle_url}" class="btn btn-sm {"btn-danger" if avail else "btn-success"}">{"⏸ O'chirish" if avail else "▶ Yoqish"}</a>
              <a href="/menu/item/{iid}/delete" class="btn btn-danger btn-sm" onclick="return confirm('Rostdan ham o\\'chirmoqchimisiz?')">🗑</a>
            </div>
          </div>
        </div>"""

    if not items_html:
        items_html = '<div class="empty" style="grid-column:1/-1;"><div class="empty-icon">🍽️</div><h3>Taomlar yo\'q</h3><p>Yangi taom qo\'shing</p></div>'

    msg_html = ""
    if msg:
        color = "success" if "muvaffaqiyat" in msg.lower() or "qo'shildi" in msg.lower() or "saqlandi" in msg.lower() or "o'chirildi" in msg.lower() else "error"
        msg_html = f'<div class="alert alert-{color}">{msg}</div>'

    html = HTML_BASE + nav("menu") + f"""
<main>
  <div class="page-title">
    <div>
      <h1>Menyu boshqaruvi</h1>
      <p class="subtitle">Taomlar va kategoriyalar</p>
    </div>
    <div style="display:flex; gap:10px; flex-wrap:wrap;">
      <button class="btn btn-ghost" onclick="openModal('catModal')">📁 Kategoriya qo'shish</button>
      <button class="btn btn-primary" onclick="openModal('addItemModal')">➕ Taom qo'shish</button>
    </div>
  </div>

  {msg_html}

  <div class="tabs" id="catTabs">
    {tabs_html}
  </div>

  <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(260px,1fr)); gap:20px;" id="menuGrid">
    {items_html}
  </div>
</main>

<!-- Taom qo'shish modali -->
<div class="modal-overlay" id="addItemModal">
  <div class="modal">
    <div class="modal-header">
      <h2>➕ Yangi taom qo'shish</h2>
      <button class="modal-close" onclick="closeModal('addItemModal')">✕</button>
    </div>
    <div class="modal-body">
      <form method="post" action="/menu/item/add" id="addItemForm">
        <div class="form-group">
          <label>Taom nomi *</label>
          <input type="text" name="name" placeholder="Masalan: Plov" required>
        </div>
        <div class="form-group">
          <label>Kategoriya *</label>
          <select name="category_id" required>
            <option value="">— Tanlang —</option>
            {cat_options}
          </select>
        </div>
        <div class="form-group">
          <label>Narxi (so'm) *</label>
          <input type="number" name="price" placeholder="35000" min="0" required>
        </div>
        <div class="form-group">
          <label>Tavsif</label>
          <textarea name="description" placeholder="Taom haqida qisqacha ma'lumot..."></textarea>
        </div>
        <div style="display:flex; gap:10px; justify-content:flex-end; margin-top:8px;">
          <button type="button" class="btn btn-ghost" onclick="closeModal('addItemModal')">Bekor qilish</button>
          <button type="submit" class="btn btn-primary">Qo'shish ✓</button>
        </div>
      </form>
    </div>
  </div>
</div>

<!-- Tahrirlash modali -->
<div class="modal-overlay" id="editItemModal">
  <div class="modal">
    <div class="modal-header">
      <h2>✏️ Taomni tahrirlash</h2>
      <button class="modal-close" onclick="closeModal('editItemModal')">✕</button>
    </div>
    <div class="modal-body">
      <form method="post" action="/menu/item/edit" id="editItemForm">
        <input type="hidden" name="item_id" id="editItemId">
        <div class="form-group">
          <label>Taom nomi *</label>
          <input type="text" name="name" id="editItemName" required>
        </div>
        <div class="form-group">
          <label>Kategoriya *</label>
          <select name="category_id" id="editItemCat" required>
            {cat_options}
          </select>
        </div>
        <div class="form-group">
          <label>Narxi (so'm) *</label>
          <input type="number" name="price" id="editItemPrice" min="0" required>
        </div>
        <div class="form-group">
          <label>Tavsif</label>
          <textarea name="description" id="editItemDesc"></textarea>
        </div>
        <div class="form-group">
          <label>
            <div class="toggle">
              <input type="checkbox" name="available" id="editItemAvail" value="1">
              Mavjud (buyurtma qabul qilinadi)
            </div>
          </label>
        </div>
        <div style="display:flex; gap:10px; justify-content:flex-end; margin-top:8px;">
          <button type="button" class="btn btn-ghost" onclick="closeModal('editItemModal')">Bekor qilish</button>
          <button type="submit" class="btn btn-primary">Saqlash ✓</button>
        </div>
      </form>
    </div>
  </div>
</div>

<!-- Kategoriya qo'shish modali -->
<div class="modal-overlay" id="catModal">
  <div class="modal">
    <div class="modal-header">
      <h2>📁 Yangi kategoriya</h2>
      <button class="modal-close" onclick="closeModal('catModal')">✕</button>
    </div>
    <div class="modal-body">
      <form method="post" action="/menu/category/add">
        <div class="form-group">
          <label>Kategoriya nomi *</label>
          <input type="text" name="name" placeholder="Masalan: Grilllar" required>
        </div>
        <div class="form-group">
          <label>Icon (emoji)</label>
          <input type="text" name="icon" placeholder="🥩" maxlength="4">
        </div>
        <div style="display:flex; gap:10px; justify-content:flex-end; margin-top:8px;">
          <button type="button" class="btn btn-ghost" onclick="closeModal('catModal')">Bekor qilish</button>
          <button type="submit" class="btn btn-primary">Qo'shish ✓</button>
        </div>
      </form>
    </div>
  </div>
</div>

<script>
function filterCat(catId) {{
  window.location.href = '/menu' + (catId ? '?cat=' + catId : '');
}}
function editItem(id, name, catId, desc, price, avail) {{
  document.getElementById('editItemId').value = id;
  document.getElementById('editItemName').value = name;
  document.getElementById('editItemCat').value = catId;
  document.getElementById('editItemDesc').value = desc;
  document.getElementById('editItemPrice').value = price;
  document.getElementById('editItemAvail').checked = avail == 1;
  openModal('editItemModal');
}}
</script>
""" + HTML_FOOTER
    return HTMLResponse(html)


@app.post("/menu/item/add")
async def add_item(
    request: Request,
    name: str = Form(...),
    category_id: int = Form(...),
    price: float = Form(...),
    description: str = Form(""),
):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO menu_items (category_id, name, description, price) VALUES (?, ?, ?, ?)",
            (category_id, name.strip(), description.strip(), price)
        )
        await db.commit()
    return RedirectResponse(f"/menu?msg={name} muvaffaqiyatli qo'shildi", status_code=302)


@app.post("/menu/item/edit")
async def edit_item(
    request: Request,
    item_id: int = Form(...),
    name: str = Form(...),
    category_id: int = Form(...),
    price: float = Form(...),
    description: str = Form(""),
    available: str = Form("0"),
):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    avail = 1 if available == "1" else 0
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE menu_items SET name=?, category_id=?, price=?, description=?, available=? WHERE id=?",
            (name.strip(), category_id, price, description.strip(), avail, item_id)
        )
        await db.commit()
    return RedirectResponse("/menu?msg=Taom muvaffaqiyatli saqlandi", status_code=302)


@app.get("/menu/item/{item_id}/toggle")
async def toggle_item(request: Request, item_id: int):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE menu_items SET available = CASE WHEN available=1 THEN 0 ELSE 1 END WHERE id=?",
            (item_id,)
        )
        await db.commit()
    return RedirectResponse("/menu", status_code=302)


@app.get("/menu/item/{item_id}/delete")
async def delete_item(request: Request, item_id: int):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM menu_items WHERE id=?", (item_id,))
        await db.commit()
    return RedirectResponse("/menu?msg=Taom o'chirildi", status_code=302)


@app.post("/menu/category/add")
async def add_category(request: Request, name: str = Form(...), icon: str = Form("🍽️")):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO categories (name, icon) VALUES (?, ?)",
            (name.strip(), icon.strip() or "🍽️")
        )
        await db.commit()
    return RedirectResponse(f"/menu?msg={name} kategoriyasi qo'shildi", status_code=302)


# ─── BUYURTMALAR ─────────────────────────────────────────────────────────────
@app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request, status: str = "all"):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")

    async with aiosqlite.connect(DB_PATH) as db:
        if status == "all":
            async with db.execute(
                "SELECT id, table_num, items, total, status, note, created_at FROM orders ORDER BY id DESC LIMIT 100"
            ) as c:
                orders = await c.fetchall()
        else:
            async with db.execute(
                "SELECT id, table_num, items, total, status, note, created_at FROM orders WHERE status=? ORDER BY id DESC LIMIT 100",
                (status,)
            ) as c:
                orders = await c.fetchall()

    tabs_html = ""
    for s, label in [("all", "Barchasi"), ("new", "🆕 Yangi"), ("cooking", "👨‍🍳 Tayyorlanmoqda"), ("ready", "✅ Tayyor"), ("done", "💳 Yopilgan")]:
        tabs_html += f'<button class="tab {"active" if status==s else ""}" onclick="window.location.href=\'/orders?status={s}\'">{label}</button>'

    orders_html = ""
    for o in orders:
        oid, table, items_json, total, ostatus, note, created = o
        try:
            items = json.loads(items_json)
            items_str = "<br>".join([f"• {i['name']} × {i['qty']} — {format_price(i['price']*i['qty'])}" for i in items])
        except Exception:
            items_str = items_json

        badge_map = {
            "new": '<span class="badge badge-new">🆕 Yangi</span>',
            "cooking": '<span class="badge badge-cooking">👨‍🍳 Tayyorlanmoqda</span>',
            "ready": '<span class="badge badge-ready">✅ Tayyor</span>',
            "done": '<span class="badge badge-done">💳 Yopilgan</span>',
        }
        badge = badge_map.get(ostatus, ostatus)

        action_btns = ""
        if ostatus == "new":
            action_btns += f'<a href="/orders/{oid}/cooking" class="btn btn-ghost btn-sm">👨‍🍳 Tayyorlanmoqda</a>'
        if ostatus == "cooking":
            action_btns += f'<a href="/orders/{oid}/ready" class="btn btn-success btn-sm">✅ Tayyor</a>'
        if ostatus == "ready":
            action_btns += f'<a href="/orders/{oid}/done" class="btn btn-sm btn-primary">💳 Yopish</a>'

        orders_html += f"""
        <div class="order-card">
          <div class="order-header">
            <div>
              <h3>#{oid} — Stol: {table or '–'}</h3>
              <div style="color:var(--text2); font-size:0.82rem; margin-top:2px;">{created}</div>
            </div>
            {badge}
          </div>
          <div style="font-size:0.88rem; color:var(--text2); margin:10px 0; line-height:1.8;">{items_str}</div>
          {f'<div style="font-size:0.85rem; color:var(--text2); font-style:italic;">📝 {note}</div>' if note else ''}
          <div class="order-footer">
            <strong style="color:var(--accent); font-size:1.05rem;">{format_price(total)}</strong>
            <div style="display:flex; gap:8px; flex-wrap:wrap;">{action_btns}</div>
          </div>
        </div>"""

    if not orders_html:
        orders_html = '<div class="empty" style="grid-column:1/-1;"><div class="empty-icon">📋</div><h3>Buyurtmalar yo\'q</h3></div>'

    html = HTML_BASE + nav("orders") + f"""
<main>
  <div class="page-title">
    <div>
      <h1>Buyurtmalar</h1>
      <p class="subtitle">Barcha buyurtmalarni kuzating</p>
    </div>
    <a href="/orders/new" class="btn btn-primary">➕ Yangi buyurtma</a>
  </div>
  <div class="tabs">{tabs_html}</div>
  <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(320px,1fr)); gap:16px;">
    {orders_html}
  </div>
</main>
""" + HTML_FOOTER
    return HTMLResponse(html)


@app.get("/orders/new", response_class=HTMLResponse)
async def new_order_page(request: Request):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT m.id, m.name, m.price, c.name, c.icon
            FROM menu_items m
            LEFT JOIN categories c ON m.category_id = c.id
            WHERE m.available=1
            ORDER BY c.sort_order, m.name
        """) as cur:
            items = await cur.fetchall()

    items_json = json.dumps([
        {"id": i[0], "name": i[1], "price": i[2], "cat": i[3], "icon": i[4]}
        for i in items
    ], ensure_ascii=False)

    # Group by category for display
    cats_seen = {}
    menu_rows = ""
    for iid, iname, iprice, cname, cicon in items:
        if cname not in cats_seen:
            menu_rows += f'<tr><td colspan="4" style="padding:16px 16px 8px; color:var(--accent); font-weight:700; font-size:0.85rem; text-transform:uppercase;">{cicon or "🍽️"} {cname}</td></tr>'
            cats_seen[cname] = True
        menu_rows += f"""
        <tr>
          <td style="font-weight:500;">{iname}</td>
          <td style="color:var(--text2);">{format_price(iprice)}</td>
          <td>
            <div style="display:flex; align-items:center; gap:8px;">
              <button type="button" class="btn btn-ghost btn-sm" onclick="changeQty({iid}, -1)" style="padding:4px 10px;">−</button>
              <span id="qty_{iid}" style="min-width:24px; text-align:center;">0</span>
              <button type="button" class="btn btn-primary btn-sm" onclick="changeQty({iid}, 1)" style="padding:4px 10px;">+</button>
            </div>
          </td>
          <td id="subtotal_{iid}" style="color:var(--accent); font-weight:600;"></td>
        </tr>"""

    html = HTML_BASE + nav("orders") + f"""
<main>
  <div class="page-title">
    <div>
      <h1>Yangi buyurtma</h1>
      <p class="subtitle">Taomlarni tanlang va buyurtma bering</p>
    </div>
    <a href="/orders" class="btn btn-ghost">← Orqaga</a>
  </div>

  <div class="grid-2" style="gap:24px; align-items:start;">
    <div class="card" style="padding:0; overflow:hidden;">
      <div style="padding:20px 24px; border-bottom:1px solid var(--border);">
        <h3>🍽️ Menyu</h3>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Taom</th>
              <th>Narx</th>
              <th>Miqdor</th>
              <th>Summa</th>
            </tr>
          </thead>
          <tbody>{menu_rows}</tbody>
        </table>
      </div>
    </div>

    <div style="position:sticky; top:80px;">
      <div class="card">
        <h3 style="margin-bottom:20px;">🧾 Buyurtma</h3>
        <div class="form-group">
          <label>Stol raqami</label>
          <input type="text" id="tableNum" placeholder="1, 2, 3...">
        </div>
        <div class="form-group">
          <label>Izoh (ixtiyoriy)</label>
          <textarea id="orderNote" placeholder="Maxsus xohish..."></textarea>
        </div>
        <div class="divider"></div>
        <div id="orderSummary" style="margin-bottom:16px; min-height:60px; color:var(--text2); font-size:0.9rem;">
          <p>Hali taom tanlanmagan</p>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:20px;">
          <strong style="font-size:1rem;">Jami:</strong>
          <strong id="totalDisplay" style="color:var(--accent); font-size:1.3rem; font-family:'Playfair Display',serif;">0 so'm</strong>
        </div>
        <button class="btn btn-primary btn-block btn-lg" onclick="submitOrder()">
          📤 Buyurtma berish
        </button>
      </div>
    </div>
  </div>
</main>

<script>
const ITEMS = {items_json};
const qtys = {{}};

function changeQty(id, delta) {{
  qtys[id] = Math.max(0, (qtys[id] || 0) + delta);
  const item = ITEMS.find(i => i.id === id);
  document.getElementById('qty_' + id).textContent = qtys[id];
  const sub = document.getElementById('subtotal_' + id);
  sub.textContent = qtys[id] > 0 ? formatPrice(item.price * qtys[id]) : '';
  updateSummary();
}}

function formatPrice(p) {{
  return new Intl.NumberFormat('uz-UZ').format(Math.round(p)) + ' so\\'m';
}}

function updateSummary() {{
  let total = 0;
  let lines = [];
  for (const [id, qty] of Object.entries(qtys)) {{
    if (qty > 0) {{
      const item = ITEMS.find(i => i.id === parseInt(id));
      if (item) {{
        total += item.price * qty;
        lines.push('<div style="display:flex;justify-content:space-between;margin-bottom:6px;"><span>' + item.name + ' × ' + qty + '</span><span style="color:var(--accent);">' + formatPrice(item.price*qty) + '</span></div>');
      }}
    }}
  }}
  document.getElementById('orderSummary').innerHTML = lines.length ? lines.join('') : '<p>Hali taom tanlanmagan</p>';
  document.getElementById('totalDisplay').textContent = formatPrice(total);
}}

async function submitOrder() {{
  const selected = [];
  for (const [id, qty] of Object.entries(qtys)) {{
    if (qty > 0) {{
      const item = ITEMS.find(i => i.id === parseInt(id));
      if (item) selected.push({{id: item.id, name: item.name, price: item.price, qty: qty}});
    }}
  }}
  if (!selected.length) {{
    alert('Kamida bitta taom tanlang!');
    return;
  }}
  const table = document.getElementById('tableNum').value.trim();
  const note = document.getElementById('orderNote').value.trim();
  const total = selected.reduce((s, i) => s + i.price * i.qty, 0);

  const form = document.createElement('form');
  form.method = 'POST';
  form.action = '/orders/create';
  const addField = (n, v) => {{
    const f = document.createElement('input');
    f.type = 'hidden'; f.name = n; f.value = v;
    form.appendChild(f);
  }};
  addField('table_num', table);
  addField('note', note);
  addField('items', JSON.stringify(selected));
  addField('total', total);
  document.body.appendChild(form);
  form.submit();
}}
</script>
""" + HTML_FOOTER
    return HTMLResponse(html)


@app.post("/orders/create")
async def create_order(
    request: Request,
    table_num: str = Form(""),
    note: str = Form(""),
    items: str = Form(...),
    total: float = Form(...),
):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO orders (table_num, items, total, note) VALUES (?, ?, ?, ?)",
            (table_num, items, total, note)
        )
        await db.commit()
    return RedirectResponse("/orders?status=new", status_code=302)


@app.get("/orders/{order_id}/{action}")
async def update_order_status(request: Request, order_id: int, action: str):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")
    status_map = {"cooking": "cooking", "ready": "ready", "done": "done"}
    new_status = status_map.get(action)
    if new_status:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE orders SET status=? WHERE id=?", (new_status, order_id))
            await db.commit()
    return RedirectResponse("/orders", status_code=302)


# ─── SOZLAMALAR ───────────────────────────────────────────────────────────────
@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, msg: str = "", error: str = ""):
    try:
        user = require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")

    msg_html = ""
    if msg:
        msg_html = f'<div class="alert alert-success">✅ {msg}</div>'
    if error:
        msg_html += f'<div class="alert alert-error">⚠️ {error}</div>'

    html = HTML_BASE + nav("settings") + f"""
<main>
  <div class="page-title">
    <div>
      <h1>Sozlamalar</h1>
      <p class="subtitle">Tizim sozlamalari va foydalanuvchi</p>
    </div>
  </div>

  {msg_html}

  <div class="grid-2" style="align-items:start; gap:24px;">
    <!-- Parol o'zgartirish -->
    <div class="card">
      <h2 style="margin-bottom:6px;">🔐 Parolni o'zgartirish</h2>
      <p class="subtitle" style="margin-bottom:20px;">Hozirgi foydalanuvchi: <strong style="color:var(--accent);">{user}</strong></p>
      <form method="post" action="/settings/change-password">
        <div class="form-group">
          <label>Hozirgi parol</label>
          <input type="password" name="current_password" placeholder="••••••••" required>
        </div>
        <div class="form-group">
          <label>Yangi parol</label>
          <input type="password" name="new_password" placeholder="••••••••" required minlength="6">
        </div>
        <div class="form-group">
          <label>Yangi parolni tasdiqlang</label>
          <input type="password" name="confirm_password" placeholder="••••••••" required minlength="6">
        </div>
        <button type="submit" class="btn btn-primary">🔐 Parolni o'zgartirish</button>
      </form>
    </div>

    <!-- Tizim ma'lumotlari -->
    <div style="display:flex; flex-direction:column; gap:20px;">
      <div class="card">
        <h2 style="margin-bottom:20px;">ℹ️ Tizim haqida</h2>
        <table>
          <tr><td style="color:var(--text2); width:140px;">Dastur</td><td><strong>Lazzat Restoran</strong></td></tr>
          <tr><td style="color:var(--text2);">Versiya</td><td><span class="badge badge-available">v2.0</span></td></tr>
          <tr><td style="color:var(--text2);">Foydalanuvchi</td><td><strong style="color:var(--accent);">{user}</strong></td></tr>
          <tr><td style="color:var(--text2);">Ma'lumotlar bazasi</td><td style="font-size:0.82rem; word-break:break-all;">{DB_PATH}</td></tr>
        </table>
      </div>

      <div class="card">
        <h2 style="margin-bottom:16px;">🚪 Chiqish</h2>
        <p style="color:var(--text2); font-size:0.9rem; margin-bottom:16px;">
          Tizimdan chiqish uchun quyidagi tugmani bosing.
        </p>
        <a href="/logout" class="btn btn-danger">🚪 Tizimdan chiqish</a>
      </div>
    </div>
  </div>
</main>
""" + HTML_FOOTER
    return HTMLResponse(html)


@app.post("/settings/change-password")
async def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
):
    try:
        user = require_auth(request)
    except HTTPException:
        return RedirectResponse("/login")

    if new_password != confirm_password:
        return RedirectResponse("/settings?error=Yangi parollar mos kelmadi", status_code=302)

    if len(new_password) < 6:
        return RedirectResponse("/settings?error=Parol kamida 6 ta belgidan iborat bo'lishi kerak", status_code=302)

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id FROM users WHERE username=? AND password=?",
            (user, hash_password(current_password))
        ) as cur:
            row = await cur.fetchone()

        if not row:
            return RedirectResponse("/settings?error=Hozirgi parol noto'g'ri", status_code=302)

        await db.execute(
            "UPDATE users SET password=? WHERE username=?",
            (hash_password(new_password), user)
        )
        await db.commit()

    return RedirectResponse("/settings?msg=Parol muvaffaqiyatli o'zgartirildi", status_code=302)


# ─── API endpointlar ─────────────────────────────────────────────────────────
@app.get("/api/stats")
async def api_stats(request: Request):
    try:
        require_auth(request)
    except HTTPException:
        raise HTTPException(status_code=401)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM orders WHERE status='new'") as c:
            new_orders = (await c.fetchone())[0]
        async with db.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE DATE(created_at)=DATE('now','localtime')") as c:
            today = (await c.fetchone())[0]
    return {"new_orders": new_orders, "today_income": today}


# ─── Ishga tushirish ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("lazzat:app", host="0.0.0.0", port=8000, reload=True)

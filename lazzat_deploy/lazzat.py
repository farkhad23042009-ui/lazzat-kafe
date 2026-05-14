#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════╗
║   LAZZAT RESTORAN — To'liq boshqaruv tizimi         ║
║   Ishga tushirish:  python lazzat.py                 ║
║   Brauzer:          http://localhost:8000             ║
║   Default login:    admin / admin123                 ║
╚══════════════════════════════════════════════════════╝

O'rnatish (bir marta):
    pip install fastapi uvicorn aiosqlite python-jose passlib[bcrypt]
"""

import sys, secrets, hashlib, hmac
from pathlib import Path
from contextlib import asynccontextmanager
from typing import List, Optional
from datetime import datetime, timedelta

try:
    import aiosqlite
    from fastapi import FastAPI, Depends, HTTPException, Request, Response, Cookie
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
    from pydantic import BaseModel, Field
    import uvicorn
except ImportError:
    print("\n⚠️  Kerakli paketlar yo'q:\n")
    print("    pip install fastapi uvicorn aiosqlite\n")
    sys.exit(1)


# ═══════════════════════════════════════════════════════════════
#  CONFIG
# ═══════════════════════════════════════════════════════════════
import os
# Render.com da /data papkasi persistent disk, lokalda fayl yonida
_data_dir = Path("/data") if Path("/data").exists() else Path(__file__).parent
DB_PATH   = _data_dir / "lazzat.db"
SECRET_KEY = "lazzat-secret-key-2024-change-in-production"
SESSION_HOURS = 24


# ═══════════════════════════════════════════════════════════════
#  PASSWORD UTILS  (no bcrypt dependency — sha256 + salt)
# ═══════════════════════════════════════════════════════════════
def hash_password(password: str, salt: str = None) -> tuple[str, str]:
    if salt is None:
        salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260000)
    return h.hex(), salt

def verify_password(password: str, hashed: str, salt: str) -> bool:
    h, _ = hash_password(password, salt)
    return hmac.compare_digest(h, hashed)

def make_token(username: str) -> str:
    payload = f"{username}:{datetime.utcnow().isoformat()}"
    sig = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"

def verify_token(token: str) -> Optional[str]:
    try:
        parts = token.rsplit(":", 1)
        if len(parts) != 2:
            return None
        payload, sig = parts
        expected = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        username, ts = payload.split(":", 1)
        if datetime.utcnow() - datetime.fromisoformat(ts) > timedelta(hours=SESSION_HOURS):
            return None
        return username
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════
#  DATABASE
# ═══════════════════════════════════════════════════════════════
async def get_db():
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    try:
        yield db
    finally:
        await db.close()


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;

            CREATE TABLE IF NOT EXISTS users (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                username   TEXT    NOT NULL UNIQUE,
                password   TEXT    NOT NULL,
                salt       TEXT    NOT NULL,
                full_name  TEXT    DEFAULT '',
                role       TEXT    DEFAULT 'admin',
                created_at TEXT    DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS foods (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT    NOT NULL,
                cat         TEXT    NOT NULL DEFAULT 'asosiy',
                sell_price  REAL    NOT NULL DEFAULT 0,
                cost_price  REAL    NOT NULL DEFAULT 0,
                description TEXT    DEFAULT '',
                created_at  TEXT    DEFAULT (datetime('now','localtime')),
                updated_at  TEXT    DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS ingredients (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                food_id        INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
                name           TEXT    NOT NULL,
                amount         REAL    NOT NULL DEFAULT 0,
                unit           TEXT    NOT NULL DEFAULT 'gr',
                price_per_unit REAL    NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS inventory (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                name           TEXT    NOT NULL,
                amount         REAL    NOT NULL DEFAULT 0,
                unit           TEXT    NOT NULL DEFAULT 'kg',
                price_per_unit REAL    NOT NULL DEFAULT 0,
                min_amount     REAL    NOT NULL DEFAULT 0,
                created_at     TEXT    DEFAULT (datetime('now','localtime')),
                updated_at     TEXT    DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS inventory_history (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                inventory_id INTEGER NOT NULL REFERENCES inventory(id) ON DELETE CASCADE,
                type         TEXT    NOT NULL,
                amount       REAL    NOT NULL,
                note         TEXT    DEFAULT '',
                created_at   TEXT    DEFAULT (datetime('now','localtime'))
            );
        """)
        await db.commit()

        # Default admin user
        cur = await db.execute("SELECT COUNT(*) FROM users")
        if (await cur.fetchone())[0] == 0:
            h, s = hash_password("admin123")
            await db.execute(
                "INSERT INTO users (username,password,salt,full_name,role) VALUES (?,?,?,?,?)",
                ("admin", h, s, "Administrator", "admin"))

        # Default settings
        defaults = [
            ("restaurant_name", "Lazzat Restoran"),
            ("restaurant_address", "Toshkent sh., Chilonzor tumani"),
            ("restaurant_phone", "+998 71 123-45-67"),
            ("currency", "so'm"),
            ("low_stock_notify", "1"),
        ]
        for k, v in defaults:
            await db.execute("INSERT OR IGNORE INTO settings (key,value) VALUES (?,?)", (k, v))

        # Seed foods if empty
        cur2 = await db.execute("SELECT COUNT(*) FROM foods")
        if (await cur2.fetchone())[0] == 0:
            await _seed(db)

        await db.commit()


async def _seed(db):
    foods = [
        ("Osh (Plov)",  "asosiy",  25000, 10500, "An'anaviy o'zbek plovi"),
        ("Lag'mon",     "asosiy",  20000,  7800, "Qo'lda tortilgan lag'mon"),
        ("Shashlik",    "asosiy",  35000, 16000, "Ko'mirda pishirilgan mol go'shti"),
        ("Choy (ko'k)", "ichimlik",  5000,   800, "Issiq ko'k choy, choynak bilan"),
        ("Coca-Cola",   "ichimlik",  8000,  4500, "0.5 litr shisha"),
        ("Halva",       "desert",  12000,  4200, "Uy halvasi, qovoq bilan"),
    ]
    fids = []
    for f in foods:
        c = await db.execute(
            "INSERT INTO foods (name,cat,sell_price,cost_price,description) VALUES (?,?,?,?,?)", f)
        fids.append(c.lastrowid)

    ings = {
        fids[0]: [("Guruch",200,"gr",4),("Go'sht",150,"gr",25),("Sabzi",100,"gr",2),
                  ("Piyoz",80,"gr",1.5),("O'simlik yog'i",50,"ml",8),("Ziravorlar",10,"gr",15),
                  ("Tuz",5,"gr",1),("Gaz",1,"dona",2000),("Suv / mehnat",1,"dona",3075)],
        fids[1]: [("Un",150,"gr",3.5),("Go'sht",100,"gr",25),("Sabzavotlar",150,"gr",3),
                  ("O'simlik yog'i",30,"ml",8),("Ziravorlar",8,"gr",15),("Boshqa",1,"dona",3965)],
        fids[2]: [("Mol go'shti",250,"gr",40),("Piyoz",80,"gr",1.5),
                  ("Ziravorlar",15,"gr",15),("Ko'mir",1,"dona",2000),("Boshqa",1,"dona",3655)],
        fids[3]: [("Ko'k choy",5,"gr",60),("Suv",500,"ml",0.5),("Boshqa",1,"dona",250)],
        fids[4]: [("Coca-Cola 0.5l",1,"dona",4000),("Muz",50,"gr",2),("Servis",1,"dona",400)],
        fids[5]: [("Un",100,"gr",3.5),("Yog'",80,"gr",20),("Shakar",60,"gr",5),("Boshqa",1,"dona",1950)],
    }
    for fid, items in ings.items():
        for i in items:
            await db.execute(
                "INSERT INTO ingredients (food_id,name,amount,unit,price_per_unit) VALUES (?,?,?,?,?)",
                (fid, *i))

    inv = [
        ("Guruch",25,"kg",4000,5),("Go'sht (mol)",8,"kg",40000,3),
        ("Un",15,"kg",3500,5),("Sabzi",12,"kg",2000,3),("Piyoz",18,"kg",1500,4),
        ("O'simlik yog'i",5,"litr",8000,2),("Ko'k choy",0.5,"kg",60000,0.5),
        ("Shakar",6,"kg",5000,2),("Tuz",3,"kg",1000,1),("Ziravorlar",0.3,"kg",15000,0.2),
        ("Coca-Cola 0.5l",24,"dona",4000,10),("Ko'mir",15,"kg",2000,5),
    ]
    for i in inv:
        await db.execute(
            "INSERT INTO inventory (name,amount,unit,price_per_unit,min_amount) VALUES (?,?,?,?,?)", i)
    await db.commit()


# ═══════════════════════════════════════════════════════════════
#  PYDANTIC MODELS
# ═══════════════════════════════════════════════════════════════
class LoginIn(BaseModel):
    username: str
    password: str

class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6)

class SettingsIn(BaseModel):
    restaurant_name: str = ""
    restaurant_address: str = ""
    restaurant_phone: str = ""
    currency: str = "so'm"
    low_stock_notify: str = "1"

class IngredientIn(BaseModel):
    name: str
    amount: float = 0
    unit: str = "gr"
    price_per_unit: float = 0

class FoodIn(BaseModel):
    name: str
    cat: str = "asosiy"
    sell_price: float = Field(gt=0)
    cost_price: float = 0
    description: str = ""
    ingredients: List[IngredientIn] = []

class InventoryIn(BaseModel):
    name: str
    amount: float = 0
    unit: str = "kg"
    price_per_unit: float = 0
    min_amount: float = 0

class AdjustIn(BaseModel):
    type: str
    amount: float = Field(gt=0)
    note: str = ""


# ═══════════════════════════════════════════════════════════════
#  AUTH HELPERS
# ═══════════════════════════════════════════════════════════════
async def get_current_user(
    request: Request,
    session: Optional[str] = Cookie(default=None),
    db=Depends(get_db)
):
    username = verify_token(session) if session else None
    if not username:
        raise HTTPException(401, "Kirish talab etiladi")
    cur = await db.execute("SELECT * FROM users WHERE username=?", (username,))
    row = await cur.fetchone()
    if not row:
        raise HTTPException(401, "Foydalanuvchi topilmadi")
    return dict(row)

async def _food(db, fid):
    cur = await db.execute("SELECT * FROM foods WHERE id=?", (fid,))
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Taom topilmadi")
    f = dict(row)
    c2 = await db.execute("SELECT * FROM ingredients WHERE food_id=? ORDER BY id", (fid,))
    f["ingredients"] = [dict(r) for r in await c2.fetchall()]
    return f

async def _inv(db, iid):
    cur = await db.execute("SELECT * FROM inventory WHERE id=?", (iid,))
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Mahsulot topilmadi")
    item = dict(row)
    c2 = await db.execute(
        "SELECT type,amount,note,created_at FROM inventory_history "
        "WHERE inventory_id=? ORDER BY id DESC LIMIT 20", (iid,))
    item["history"] = [dict(r) for r in await c2.fetchall()]
    return item


# ═══════════════════════════════════════════════════════════════
#  APP
# ═══════════════════════════════════════════════════════════════
@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield

app = FastAPI(title="Lazzat Restoran", version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ── Auth routes ────────────────────────────────────────────────
@app.post("/api/auth/login")
async def login(body: LoginIn, response: Response, db=Depends(get_db)):
    cur = await db.execute("SELECT * FROM users WHERE username=?", (body.username,))
    row = await cur.fetchone()
    if not row:
        raise HTTPException(401, "Login yoki parol noto'g'ri")
    user = dict(row)
    if not verify_password(body.password, user["password"], user["salt"]):
        raise HTTPException(401, "Login yoki parol noto'g'ri")
    token = make_token(user["username"])
    response.set_cookie(
        key="session", value=token,
        max_age=SESSION_HOURS * 3600,
        httponly=True, samesite="lax"
    )
    return {"ok": True, "username": user["username"], "full_name": user["full_name"], "role": user["role"]}

@app.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie("session")
    return {"ok": True}

@app.get("/api/auth/me")
async def me(user=Depends(get_current_user)):
    return {"username": user["username"], "full_name": user["full_name"], "role": user["role"]}

@app.post("/api/auth/change-password")
async def change_password(body: ChangePasswordIn, user=Depends(get_current_user), db=Depends(get_db)):
    if not verify_password(body.current_password, user["password"], user["salt"]):
        raise HTTPException(400, "Joriy parol noto'g'ri")
    if len(body.new_password) < 6:
        raise HTTPException(400, "Yangi parol kamida 6 ta belgidan iborat bo'lishi kerak")
    h, s = hash_password(body.new_password)
    await db.execute("UPDATE users SET password=?,salt=? WHERE id=?", (h, s, user["id"]))
    await db.commit()
    return {"ok": True}

@app.put("/api/auth/profile")
async def update_profile(body: dict, user=Depends(get_current_user), db=Depends(get_db)):
    full_name = body.get("full_name", user["full_name"])
    await db.execute("UPDATE users SET full_name=? WHERE id=?", (full_name, user["id"]))
    await db.commit()
    return {"ok": True}


# ── Settings routes ────────────────────────────────────────────
@app.get("/api/settings")
async def get_settings(user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute("SELECT key,value FROM settings")
    rows = await cur.fetchall()
    return {r["key"]: r["value"] for r in rows}

@app.put("/api/settings")
async def save_settings(body: SettingsIn, user=Depends(get_current_user), db=Depends(get_db)):
    data = body.model_dump()
    for k, v in data.items():
        await db.execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (k, str(v)))
    await db.commit()
    return {"ok": True}


# ── Foods ──────────────────────────────────────────────────────
@app.get("/api/foods")
async def list_foods(user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute("SELECT * FROM foods ORDER BY id")
    out = []
    for row in await cur.fetchall():
        f = dict(row)
        c2 = await db.execute("SELECT * FROM ingredients WHERE food_id=? ORDER BY id", (f["id"],))
        f["ingredients"] = [dict(r) for r in await c2.fetchall()]
        out.append(f)
    return out

@app.post("/api/foods", status_code=201)
async def create_food(body: FoodIn, user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute(
        "INSERT INTO foods (name,cat,sell_price,cost_price,description) VALUES (?,?,?,?,?)",
        (body.name, body.cat, body.sell_price, body.cost_price, body.description))
    fid = cur.lastrowid
    for ig in body.ingredients:
        await db.execute(
            "INSERT INTO ingredients (food_id,name,amount,unit,price_per_unit) VALUES (?,?,?,?,?)",
            (fid, ig.name, ig.amount, ig.unit, ig.price_per_unit))
    await db.commit()
    return await _food(db, fid)

@app.put("/api/foods/{fid}")
async def update_food(fid: int, body: FoodIn, user=Depends(get_current_user), db=Depends(get_db)):
    await _food(db, fid)
    await db.execute(
        "UPDATE foods SET name=?,cat=?,sell_price=?,cost_price=?,description=?,"
        "updated_at=datetime('now','localtime') WHERE id=?",
        (body.name, body.cat, body.sell_price, body.cost_price, body.description, fid))
    await db.execute("DELETE FROM ingredients WHERE food_id=?", (fid,))
    for ig in body.ingredients:
        await db.execute(
            "INSERT INTO ingredients (food_id,name,amount,unit,price_per_unit) VALUES (?,?,?,?,?)",
            (fid, ig.name, ig.amount, ig.unit, ig.price_per_unit))
    await db.commit()
    return await _food(db, fid)

@app.delete("/api/foods/{fid}", status_code=204)
async def delete_food(fid: int, user=Depends(get_current_user), db=Depends(get_db)):
    await _food(db, fid)
    await db.execute("DELETE FROM foods WHERE id=?", (fid,))
    await db.commit()


# ── Inventory ──────────────────────────────────────────────────
@app.get("/api/inventory")
async def list_inventory(user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute("SELECT * FROM inventory ORDER BY id")
    out = []
    for row in await cur.fetchall():
        item = dict(row)
        c2 = await db.execute(
            "SELECT type,amount,note,created_at FROM inventory_history "
            "WHERE inventory_id=? ORDER BY id DESC LIMIT 20", (item["id"],))
        item["history"] = [dict(r) for r in await c2.fetchall()]
        out.append(item)
    return out

@app.post("/api/inventory", status_code=201)
async def create_inventory(body: InventoryIn, user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute(
        "INSERT INTO inventory (name,amount,unit,price_per_unit,min_amount) VALUES (?,?,?,?,?)",
        (body.name, body.amount, body.unit, body.price_per_unit, body.min_amount))
    await db.commit()
    return await _inv(db, cur.lastrowid)

@app.put("/api/inventory/{iid}")
async def update_inventory(iid: int, body: InventoryIn, user=Depends(get_current_user), db=Depends(get_db)):
    await _inv(db, iid)
    await db.execute(
        "UPDATE inventory SET name=?,amount=?,unit=?,price_per_unit=?,min_amount=?,"
        "updated_at=datetime('now','localtime') WHERE id=?",
        (body.name, body.amount, body.unit, body.price_per_unit, body.min_amount, iid))
    await db.commit()
    return await _inv(db, iid)

@app.patch("/api/inventory/{iid}/adjust")
async def adjust_inventory(iid: int, body: AdjustIn, user=Depends(get_current_user), db=Depends(get_db)):
    item = await _inv(db, iid)
    if body.type == "take":
        if body.amount > item["amount"]:
            raise HTTPException(400, f"Yetarli emas! Faqat {item['amount']} {item['unit']} bor")
        new_amt = round(item["amount"] - body.amount, 4)
    elif body.type == "add":
        new_amt = round(item["amount"] + body.amount, 4)
    else:
        raise HTTPException(400, "type: 'take' yoki 'add'")
    await db.execute(
        "UPDATE inventory SET amount=?,updated_at=datetime('now','localtime') WHERE id=?", (new_amt, iid))
    await db.execute(
        "INSERT INTO inventory_history (inventory_id,type,amount,note) VALUES (?,?,?,?)",
        (iid, body.type, body.amount, body.note))
    await db.commit()
    return await _inv(db, iid)

@app.delete("/api/inventory/{iid}", status_code=204)
async def delete_inventory(iid: int, user=Depends(get_current_user), db=Depends(get_db)):
    await _inv(db, iid)
    await db.execute("DELETE FROM inventory WHERE id=?", (iid,))
    await db.commit()


# ── Stats ──────────────────────────────────────────────────────
@app.get("/api/stats/report")
async def report_stats(user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute("SELECT SUM(sell_price) as rev, SUM(cost_price) as cost FROM foods")
    row = dict(await cur.fetchone())
    rev, cost = row["rev"] or 0, row["cost"] or 0
    profit = rev - cost
    avg_margin = round((profit / rev * 100), 1) if rev else 0
    cur2 = await db.execute("SELECT COUNT(*) as n FROM inventory WHERE amount <= min_amount")
    low = (await cur2.fetchone())["n"]
    cur3 = await db.execute("SELECT SUM(amount * price_per_unit) as val FROM inventory")
    inv_val = (await cur3.fetchone())["val"] or 0
    return {"total_revenue": rev, "total_cost": cost, "total_profit": profit,
            "avg_margin": avg_margin, "low_stock_count": low, "total_inventory_value": inv_val}

@app.get("/api/stats/top-foods")
async def top_foods(user=Depends(get_current_user), db=Depends(get_db)):
    cur = await db.execute(
        "SELECT id,name,sell_price,cost_price,"
        "(sell_price-cost_price) as profit,"
        "ROUND((sell_price-cost_price)*100.0/NULLIF(sell_price,0),1) as margin_pct "
        "FROM foods ORDER BY profit DESC")
    return [dict(r) for r in await cur.fetchall()]


# ═══════════════════════════════════════════════════════════════
#  FRONTEND HTML
# ═══════════════════════════════════════════════════════════════
HTML = r"""<!doctype html>
<html lang="uz">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>Lazzat Restoran</title>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;600;700&family=Outfit:wght@300;400;500;600;700&display=swap" rel="stylesheet"/>
<style>
:root{
  --bg:#080604;--surface:#100d08;--card:#181209;--card2:#1e1710;
  --gold:#c9a84c;--gold-light:#e8c96a;--gold-dim:#7a5f28;--gold-glow:rgba(201,168,76,0.12);
  --cream:#f0e8d0;--text:#d8cdb0;--muted:#6a5e48;
  --green:#4caf7d;--red:#e05252;--blue:#5b8dee;--purple:#a07cd4;
  --border:rgba(201,168,76,0.12);--border-hover:rgba(201,168,76,0.3);
  --sidebar-w:240px;--header-h:64px;--radius:14px;--radius-sm:8px;--tr:0.22s ease;
}
*{margin:0;padding:0;box-sizing:border-box;}
html{scroll-behavior:smooth;}
body{background:var(--bg);color:var(--text);font-family:'Outfit',sans-serif;min-height:100vh;overflow-x:hidden;}
body::before{content:'';position:fixed;inset:0;background-image:url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.04'/%3E%3C/svg%3E");pointer-events:none;z-index:0;opacity:0.4;}
body::after{content:'';position:fixed;inset:0;background:radial-gradient(ellipse 70% 50% at 15% -10%,rgba(201,168,76,.07) 0%,transparent 60%),radial-gradient(ellipse 50% 40% at 85% 110%,rgba(201,168,76,.05) 0%,transparent 60%);pointer-events:none;z-index:0;}

/* ── LOADER ── */
#gloader{position:fixed;top:0;left:0;right:0;height:2px;z-index:9999;background:linear-gradient(90deg,var(--gold),var(--gold-light),var(--gold));background-size:200%;animation:lda 1s linear infinite;opacity:0;transition:opacity .3s;}
#gloader.on{opacity:1;}
@keyframes lda{0%{background-position:0%}100%{background-position:200%}}

/* ══════════════════════════════════════
   LOGIN PAGE
══════════════════════════════════════ */
#loginPage{
  display:none;position:fixed;inset:0;z-index:800;
  background:var(--bg);
  align-items:center;justify-content:center;
  padding:1rem;
}
#loginPage.show{display:flex;}
.login-box{
  width:min(420px,100%);
  background:var(--surface);
  border:1px solid rgba(201,168,76,.2);
  border-radius:24px;
  padding:2.5rem 2rem;
  box-shadow:0 24px 80px rgba(0,0,0,.8);
  position:relative;z-index:1;
  animation:modalIn .35s cubic-bezier(.34,1.56,.64,1);
}
.login-logo{
  font-family:'Cormorant Garamond',serif;
  font-size:2.2rem;font-weight:700;
  color:var(--gold);letter-spacing:2px;
  text-align:center;margin-bottom:.3rem;
}
.login-logo em{color:var(--cream);font-style:normal;}
.login-sub{text-align:center;font-size:.82rem;color:var(--muted);margin-bottom:2rem;}
.login-field{display:flex;flex-direction:column;gap:.45rem;margin-bottom:1rem;}
.login-field label{font-size:.72rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.7px;}
.login-field input{
  background:var(--card2);border:1px solid var(--border);
  border-radius:var(--radius-sm);color:var(--cream);
  font-family:'Outfit',sans-serif;font-size:.95rem;
  padding:.75rem 1rem;outline:none;
  transition:border-color var(--tr),box-shadow var(--tr);
}
.login-field input:focus{border-color:var(--gold-dim);box-shadow:0 0 0 3px rgba(201,168,76,.1);}
.login-btn{
  width:100%;margin-top:1.25rem;
  background:var(--gold);color:#0a0804;
  border:none;border-radius:var(--radius-sm);
  padding:.85rem;font-family:'Outfit',sans-serif;
  font-size:1rem;font-weight:700;cursor:pointer;
  transition:all var(--tr);
}
.login-btn:hover{background:var(--gold-light);transform:translateY(-1px);box-shadow:0 4px 20px rgba(201,168,76,.3);}
.login-err{
  background:rgba(224,82,82,.1);border:1px solid rgba(224,82,82,.25);
  color:var(--red);border-radius:var(--radius-sm);
  padding:.6rem .9rem;font-size:.83rem;
  margin-top:.75rem;display:none;text-align:center;
}
.login-err.show{display:block;}
.login-version{text-align:center;font-size:.7rem;color:var(--muted);margin-top:1.5rem;opacity:.5;}

/* ══════════════════════════════════════
   MAIN APP (header + sidebar + main)
══════════════════════════════════════ */
#app{display:none;flex-direction:column;min-height:100vh;}
#app.show{display:flex;}

/* HEADER */
header{position:fixed;top:0;left:0;right:0;height:var(--header-h);z-index:200;background:rgba(8,6,4,.88);backdrop-filter:blur(20px);border-bottom:1px solid var(--border);display:flex;align-items:center;padding:0 1.5rem;gap:1rem;}
.hamburger{display:none;background:none;border:none;color:var(--gold);cursor:pointer;padding:.4rem;border-radius:6px;flex-direction:column;gap:4px;transition:background var(--tr);}
.hamburger:hover{background:var(--gold-glow);}
.hamburger span{display:block;width:20px;height:2px;background:currentColor;border-radius:2px;transition:transform var(--tr),opacity var(--tr);}
.hamburger.open span:nth-child(1){transform:translateY(6px) rotate(45deg);}
.hamburger.open span:nth-child(2){opacity:0;}
.hamburger.open span:nth-child(3){transform:translateY(-6px) rotate(-45deg);}
.logo{font-family:'Cormorant Garamond',serif;font-size:1.55rem;font-weight:700;color:var(--gold);letter-spacing:1.5px;white-space:nowrap;margin-right:auto;}
.logo em{color:var(--cream);font-style:normal;}
.header-right{display:flex;align-items:center;gap:.8rem;}
.date-badge{font-size:.75rem;color:var(--muted);border:1px solid var(--border);padding:.3rem .9rem;border-radius:20px;background:rgba(201,168,76,.04);white-space:nowrap;}
.user-chip{display:flex;align-items:center;gap:.5rem;background:var(--card);border:1px solid var(--border);border-radius:20px;padding:.3rem .85rem .3rem .5rem;cursor:pointer;transition:border-color var(--tr);}
.user-chip:hover{border-color:var(--gold-dim);}
.user-avatar{width:26px;height:26px;border-radius:50%;background:linear-gradient(135deg,var(--gold-dim),var(--gold));display:flex;align-items:center;justify-content:center;font-size:.72rem;font-weight:700;color:#0a0804;}
.user-name{font-size:.78rem;color:var(--cream);font-weight:500;}
.notif-btn{position:relative;background:none;border:1px solid var(--border);color:var(--muted);cursor:pointer;border-radius:8px;padding:.4rem .65rem;font-size:1rem;transition:all var(--tr);}
.notif-btn:hover{border-color:var(--gold-dim);color:var(--gold);}
.notif-dot{position:absolute;top:4px;right:4px;width:7px;height:7px;background:var(--red);border-radius:50%;border:1.5px solid var(--bg);}

/* SIDEBAR */
.sidebar{position:fixed;top:var(--header-h);left:0;bottom:0;width:var(--sidebar-w);background:var(--surface);border-right:1px solid var(--border);z-index:150;display:flex;flex-direction:column;padding:1.5rem .75rem 1rem;gap:.3rem;transition:transform var(--tr);overflow-y:auto;}
.sidebar-overlay{display:none;position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:140;backdrop-filter:blur(2px);}
.nav-label{font-size:.65rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:1.5px;padding:.4rem .75rem;margin-top:.8rem;}
.nav-label:first-child{margin-top:0;}
.tab-btn{display:flex;align-items:center;gap:.75rem;background:none;border:none;color:var(--muted);font-family:'Outfit',sans-serif;font-size:.9rem;font-weight:500;padding:.7rem .9rem;border-radius:10px;cursor:pointer;transition:all var(--tr);text-align:left;width:100%;}
.tab-btn .nav-icon{font-size:1.05rem;width:22px;text-align:center;flex-shrink:0;}
.tab-btn .nav-badge{margin-left:auto;font-size:.68rem;font-weight:700;background:var(--red);color:#fff;padding:.1rem .45rem;border-radius:10px;min-width:18px;text-align:center;}
.tab-btn:hover{background:var(--gold-glow);color:var(--cream);}
.tab-btn.active{background:linear-gradient(135deg,rgba(201,168,76,.15),rgba(201,168,76,.06));color:var(--gold);border:1px solid rgba(201,168,76,.2);}
.sidebar-footer{margin-top:auto;padding-top:1rem;border-top:1px solid var(--border);}
.logout-btn{display:flex;align-items:center;gap:.6rem;width:100%;background:none;border:1px solid rgba(224,82,82,.2);color:var(--red);font-family:'Outfit',sans-serif;font-size:.85rem;font-weight:500;padding:.6rem .9rem;border-radius:10px;cursor:pointer;transition:all var(--tr);}
.logout-btn:hover{background:rgba(224,82,82,.08);border-color:var(--red);}

/* LAYOUT */
.app-body{display:flex;margin-top:var(--header-h);flex:1;position:relative;z-index:1;}
main{flex:1;margin-left:var(--sidebar-w);padding:2rem;min-height:calc(100vh - var(--header-h));max-width:100%;}
.tab-content{display:none;}
.tab-content.active{display:block;animation:fadeUp .3s ease;}
@keyframes fadeUp{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
@keyframes modalIn{from{opacity:0;transform:scale(.92) translateY(20px)}to{opacity:1;transform:none}}

/* PAGE HEADER */
.page-header{display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:2rem;gap:1rem;flex-wrap:wrap;}
.page-title{font-family:'Cormorant Garamond',serif;font-size:2rem;font-weight:700;color:var(--cream);line-height:1.1;}
.page-title span{color:var(--gold);}
.page-subtitle{font-size:.82rem;color:var(--muted);margin-top:.3rem;}
.page-actions{display:flex;gap:.7rem;flex-wrap:wrap;}

/* TOOLBAR */
.toolbar{display:flex;align-items:center;gap:.8rem;margin-bottom:1.5rem;flex-wrap:wrap;}
.search-box{position:relative;flex:1;min-width:180px;max-width:320px;}
.search-box input{width:100%;padding:.6rem .9rem .6rem 2.4rem;background:var(--card);border:1px solid var(--border);border-radius:var(--radius-sm);color:var(--cream);font-family:'Outfit',sans-serif;font-size:.88rem;outline:none;transition:border-color var(--tr);}
.search-box input:focus{border-color:var(--gold-dim);}
.search-icon{position:absolute;left:.75rem;top:50%;transform:translateY(-50%);color:var(--muted);font-size:.9rem;pointer-events:none;}
.filter-chips{display:flex;gap:.4rem;flex-wrap:wrap;}
.chip{background:var(--card);border:1px solid var(--border);color:var(--muted);font-family:'Outfit',sans-serif;font-size:.78rem;font-weight:500;padding:.3rem .8rem;border-radius:20px;cursor:pointer;transition:all var(--tr);white-space:nowrap;}
.chip:hover,.chip.active{background:rgba(201,168,76,.12);border-color:var(--gold-dim);color:var(--gold);}

/* STAT CARDS */
.stats-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:1rem;margin-bottom:2rem;}
.stat-card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:1.25rem 1.5rem;position:relative;overflow:hidden;transition:border-color var(--tr),transform var(--tr),box-shadow var(--tr);}
.stat-card:hover{border-color:var(--border-hover);transform:translateY(-2px);box-shadow:0 8px 30px rgba(0,0,0,.5);}
.stat-card::before{content:'';position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,transparent,var(--gold),transparent);opacity:.4;}
.stat-icon{font-size:1.3rem;margin-bottom:.6rem;opacity:.8;}
.stat-label{font-size:.72rem;color:var(--muted);text-transform:uppercase;letter-spacing:1.2px;margin-bottom:.4rem;}
.stat-value{font-family:'Cormorant Garamond',serif;font-size:1.85rem;font-weight:700;color:var(--gold);line-height:1;}
.stat-sub{font-size:.74rem;color:var(--muted);margin-top:.3rem;}

/* BUTTONS */
.btn{display:inline-flex;align-items:center;gap:.45rem;background:var(--gold);color:#0a0804;border:none;border-radius:var(--radius-sm);padding:.65rem 1.3rem;font-family:'Outfit',sans-serif;font-size:.87rem;font-weight:600;cursor:pointer;transition:all var(--tr);white-space:nowrap;}
.btn:hover{background:var(--gold-light);transform:translateY(-1px);box-shadow:0 4px 20px rgba(201,168,76,.3);}
.btn:active{transform:translateY(0);}
.btn-outline{background:transparent;color:var(--gold);border:1px solid var(--gold-dim);}
.btn-outline:hover{background:var(--gold-glow);box-shadow:none;}
.btn-ghost{background:transparent;color:var(--muted);border:1px solid var(--border);}
.btn-ghost:hover{color:var(--cream);border-color:var(--border-hover);box-shadow:none;}
.btn-danger{background:var(--red);color:#fff;}
.btn-danger:hover{background:#c84444;box-shadow:0 4px 16px rgba(224,82,82,.3);}
.btn-sm{padding:.35rem .7rem;font-size:.78rem;gap:.3rem;}
.btn-icon{padding:.4rem;border-radius:6px;}
.btn-full{width:100%;justify-content:center;}

/* TABLE */
.table-wrap{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);overflow:hidden;overflow-x:auto;}
table{width:100%;border-collapse:collapse;min-width:600px;}
thead{background:rgba(201,168,76,.05);}
th{text-align:left;padding:.9rem 1.2rem;font-size:.71rem;font-weight:600;color:var(--gold);text-transform:uppercase;letter-spacing:1px;border-bottom:1px solid var(--border);white-space:nowrap;}
td{padding:.9rem 1.2rem;font-size:.88rem;border-bottom:1px solid rgba(201,168,76,.05);vertical-align:middle;}
tr:last-child td{border-bottom:none;}
tbody tr{transition:background var(--tr);}
tbody tr:hover td{background:rgba(201,168,76,.03);}
.food-name{font-weight:600;color:var(--cream);}
.food-desc{font-size:.74rem;color:var(--muted);margin-top:2px;}
.cat-badge{display:inline-block;font-size:.69rem;font-weight:700;padding:.2rem .6rem;border-radius:20px;text-transform:uppercase;letter-spacing:.5px;white-space:nowrap;}
.cat-asosiy{background:rgba(201,168,76,.13);color:var(--gold);}
.cat-ichimlik{background:rgba(76,175,125,.13);color:var(--green);}
.cat-taom{background:rgba(91,141,238,.13);color:var(--blue);}
.cat-desert{background:rgba(160,124,212,.13);color:var(--purple);}
.price{font-weight:600;color:var(--cream);}
.price-cost{color:var(--red);}
.price-sell{color:var(--gold-light);}
.profit-badge{display:inline-block;padding:.2rem .65rem;border-radius:20px;font-size:.75rem;font-weight:700;}
.profit-high{background:rgba(76,175,125,.15);color:var(--green);}
.profit-mid{background:rgba(201,168,76,.15);color:var(--gold);}
.profit-low{background:rgba(224,82,82,.15);color:var(--red);}

/* MODAL */
.modal-overlay{display:none;position:fixed;inset:0;z-index:500;background:rgba(0,0,0,.8);backdrop-filter:blur(8px);align-items:center;justify-content:center;padding:1rem;}
.modal-overlay.open{display:flex;}
.modal{background:var(--surface);border:1px solid rgba(201,168,76,.2);border-radius:20px;padding:2rem;width:min(580px,100%);box-shadow:0 20px 80px rgba(0,0,0,.8);animation:modalIn .28s cubic-bezier(.34,1.56,.64,1);max-height:90vh;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--border) transparent;}
.modal-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:1.75rem;}
.modal-title{font-family:'Cormorant Garamond',serif;font-size:1.5rem;font-weight:700;color:var(--gold);}
.modal-close{background:none;border:1px solid var(--border);color:var(--muted);cursor:pointer;border-radius:8px;padding:.35rem .6rem;font-size:1rem;transition:all var(--tr);}
.modal-close:hover{color:var(--red);border-color:var(--red);}
.form-grid{display:grid;grid-template-columns:1fr 1fr;gap:1rem;}
.form-group{display:flex;flex-direction:column;gap:.4rem;}
.form-group.full{grid-column:1/-1;}
label{font-size:.72rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.7px;}
input,select,textarea{background:var(--card2);border:1px solid var(--border);border-radius:var(--radius-sm);color:var(--cream);font-family:'Outfit',sans-serif;font-size:.9rem;padding:.65rem .9rem;outline:none;transition:border-color var(--tr),box-shadow var(--tr);width:100%;}
input:focus,select:focus,textarea:focus{border-color:var(--gold-dim);box-shadow:0 0 0 3px rgba(201,168,76,.08);}
input[readonly]{opacity:.6;cursor:not-allowed;}
select option{background:var(--card);}
.form-actions{display:flex;gap:.75rem;justify-content:flex-end;margin-top:1.75rem;padding-top:1.25rem;border-top:1px solid var(--border);}

/* INGREDIENTS */
.ing-header{display:grid;grid-template-columns:1fr 80px 90px 80px 28px;gap:.5rem;font-size:.68rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.7px;padding:0 .2rem;margin-bottom:.35rem;}
.ingredient-row{display:grid;grid-template-columns:1fr 80px 90px 80px 28px;gap:.5rem;align-items:center;margin-bottom:.5rem;animation:fadeUp .2s ease;}
.ingredient-row input,.ingredient-row select{padding:.45rem .6rem;font-size:.82rem;}
.remove-ing{background:none;border:none;color:var(--muted);cursor:pointer;font-size:1rem;border-radius:6px;padding:.2rem;transition:color var(--tr),background var(--tr);}
.remove-ing:hover{color:var(--red);background:rgba(224,82,82,.1);}
.add-ing-btn{background:none;border:1px dashed rgba(201,168,76,.25);color:var(--muted);border-radius:var(--radius-sm);padding:.45rem;font-size:.82rem;cursor:pointer;width:100%;margin-top:.3rem;font-family:'Outfit',sans-serif;transition:all var(--tr);display:flex;align-items:center;justify-content:center;gap:.4rem;}
.add-ing-btn:hover{border-color:var(--gold-dim);color:var(--gold);background:var(--gold-glow);}
.ing-cost-total{font-size:.78rem;color:var(--muted);margin-top:.4rem;text-align:right;}
.ing-cost-total span{color:var(--gold-light);font-weight:600;}

/* INVENTORY */
.inv-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:1rem;}
.inv-card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:1.25rem;transition:border-color var(--tr),transform var(--tr),box-shadow var(--tr);}
.inv-card:hover{border-color:var(--border-hover);transform:translateY(-2px);box-shadow:0 8px 24px rgba(0,0,0,.4);}
.inv-card-top{display:flex;justify-content:space-between;align-items:start;margin-bottom:.8rem;}
.inv-name{font-weight:600;color:var(--cream);font-size:.95rem;}
.inv-unit{font-size:.74rem;color:var(--muted);margin-top:2px;}
.inv-actions{display:flex;gap:4px;flex-shrink:0;}
.inv-amount{font-family:'Cormorant Garamond',serif;font-size:1.8rem;color:var(--gold);font-weight:700;line-height:1;margin:.3rem 0;transition:color .4s;}
.inv-amount-unit{font-size:.9rem;color:var(--muted);font-family:'Outfit',sans-serif;font-weight:400;}
.inv-price{font-size:.78rem;color:var(--muted);margin-bottom:.8rem;}
.inv-progress{margin-top:.6rem;}
.inv-progress-bar{height:4px;background:rgba(255,255,255,.06);border-radius:10px;overflow:hidden;}
.inv-progress-fill{height:100%;border-radius:10px;transition:width .5s ease;}
.fill-ok{background:linear-gradient(90deg,var(--green),#6ee7a7);}
.fill-mid{background:linear-gradient(90deg,var(--gold-dim),var(--gold));}
.fill-low{background:linear-gradient(90deg,#a03030,var(--red));}
.inv-progress-labels{display:flex;justify-content:space-between;align-items:center;margin-top:.4rem;}
.inv-status{font-size:.72rem;font-weight:700;padding:.18rem .55rem;border-radius:10px;display:inline-block;}
.status-ok{background:rgba(76,175,125,.13);color:var(--green);}
.status-low{background:rgba(224,82,82,.13);color:var(--red);}
.status-mid{background:rgba(201,168,76,.13);color:var(--gold);}
.inv-total-val{font-size:.74rem;color:var(--muted);}
.adj-tabs{display:flex;gap:.4rem;margin-top:.75rem;}
.adj-tab{flex:1;background:rgba(255,255,255,.03);border:1px solid var(--border);color:var(--muted);font-family:'Outfit',sans-serif;font-size:.74rem;font-weight:600;padding:.3rem;border-radius:6px;cursor:pointer;transition:all var(--tr);text-align:center;}
.adj-tab.active-take{background:rgba(224,82,82,.12);color:var(--red);border-color:rgba(224,82,82,.3);}
.adj-tab.active-add{background:rgba(76,175,125,.12);color:var(--green);border-color:rgba(76,175,125,.3);}
.inv-adjust{display:flex;align-items:center;margin-top:.85rem;background:rgba(255,255,255,.03);border:1px solid var(--border);border-radius:10px;overflow:hidden;}
.adj-btn{background:none;border:none;color:var(--muted);cursor:pointer;font-size:1.2rem;font-weight:700;padding:.42rem .75rem;transition:all var(--tr);flex-shrink:0;line-height:1;}
.adj-btn.minus:hover{background:rgba(224,82,82,.1);color:var(--red);}
.adj-btn.plus:hover{background:rgba(76,175,125,.1);color:var(--green);}
.adj-input{flex:1;background:transparent;border:none;border-left:1px solid var(--border);border-right:1px solid var(--border);color:var(--cream);font-family:'Outfit',sans-serif;font-size:.88rem;font-weight:600;text-align:center;padding:.42rem .3rem;outline:none;min-width:0;}
.adj-unit-label{font-size:.72rem;color:var(--muted);padding:0 .5rem;flex-shrink:0;}
.adj-confirm{border:none;cursor:pointer;font-family:'Outfit',sans-serif;font-size:.75rem;font-weight:700;padding:.42rem .7rem;transition:background var(--tr);flex-shrink:0;white-space:nowrap;}
.adj-confirm.take{background:var(--red);color:#fff;}
.adj-confirm.take:hover{background:#c84444;}
.adj-confirm.add{background:var(--green);color:#fff;}
.adj-confirm.add:hover{background:#3a9466;}
.inv-history{margin-top:.6rem;font-size:.72rem;color:var(--muted);max-height:56px;overflow-y:auto;}
.hist-row{display:flex;justify-content:space-between;align-items:center;padding:.15rem 0;border-bottom:1px solid rgba(255,255,255,.03);}
.hist-row:last-child{border-bottom:none;}
.hist-take{color:var(--red);}
.hist-add{color:var(--green);}
.hist-time{color:rgba(106,94,72,.7);font-size:.68rem;}

/* CHART */
.chart-wrap{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:1.5rem;margin-bottom:1.5rem;}
.chart-title{font-family:'Cormorant Garamond',serif;font-size:1.15rem;font-weight:600;color:var(--cream);margin-bottom:1.25rem;}
.bar-chart{display:flex;flex-direction:column;gap:.7rem;}
.bar-row{display:flex;align-items:center;gap:.75rem;}
.bar-label{font-size:.8rem;color:var(--text);width:120px;flex-shrink:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.bar-track{flex:1;height:28px;background:rgba(255,255,255,.04);border-radius:6px;overflow:hidden;}
.bar-fill{height:100%;border-radius:6px;display:flex;align-items:center;padding-right:.6rem;justify-content:flex-end;font-size:.74rem;font-weight:600;color:rgba(0,0,0,.7);transition:width .8s cubic-bezier(.34,1.2,.64,1);min-width:40px;}

/* ══════════════════════════════════════
   SETTINGS PAGE
══════════════════════════════════════ */
.settings-grid{display:grid;grid-template-columns:1fr 1fr;gap:1.5rem;}
.settings-card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:1.75rem;transition:border-color var(--tr);}
.settings-card:hover{border-color:var(--border-hover);}
.settings-card.full{grid-column:1/-1;}
.settings-card-title{font-family:'Cormorant Garamond',serif;font-size:1.2rem;font-weight:600;color:var(--gold);margin-bottom:1.25rem;display:flex;align-items:center;gap:.5rem;}
.settings-form{display:flex;flex-direction:column;gap:1rem;}
.settings-divider{height:1px;background:var(--border);margin:1rem 0;}
.pwd-strength{height:3px;border-radius:3px;margin-top:.3rem;transition:all .3s;}
.pwd-strength.weak{background:var(--red);width:30%;}
.pwd-strength.ok{background:var(--gold);width:65%;}
.pwd-strength.strong{background:var(--green);width:100%;}

/* ALERT & EMPTY */
.alert-banner{background:rgba(224,82,82,.08);border:1px solid rgba(224,82,82,.2);border-radius:var(--radius-sm);padding:.75rem 1rem;margin-bottom:1.5rem;display:flex;align-items:center;gap:.6rem;font-size:.84rem;color:var(--red);}
.alert-banner strong{font-weight:700;}
.empty{text-align:center;padding:4rem 2rem;color:var(--muted);}
.empty-icon{font-size:3rem;margin-bottom:1rem;opacity:.35;}

/* TOAST */
.toast{position:fixed;bottom:2rem;right:2rem;z-index:9000;background:var(--green);color:#fff;border-radius:12px;padding:.8rem 1.4rem;font-size:.87rem;font-weight:600;box-shadow:0 4px 24px rgba(0,0,0,.5);transform:translateY(100px);opacity:0;transition:transform .3s cubic-bezier(.34,1.56,.64,1),opacity .3s;max-width:300px;display:flex;align-items:center;gap:.5rem;}
.toast.show{transform:translateY(0);opacity:1;}

::-webkit-scrollbar{width:5px;height:5px;}
::-webkit-scrollbar-track{background:transparent;}
::-webkit-scrollbar-thumb{background:var(--border);border-radius:10px;}

/* RESPONSIVE */
@media(max-width:900px){:root{--sidebar-w:220px;}.settings-grid{grid-template-columns:1fr;}}
@media(max-width:768px){
  :root{--sidebar-w:0px;}
  .hamburger{display:flex;}
  .sidebar{width:240px;transform:translateX(-100%);}
  .sidebar.open{transform:translateX(0);}
  .sidebar-overlay.open{display:block;}
  main{margin-left:0;padding:1.25rem;}
  .logo{font-size:1.3rem;}
  .date-badge{display:none;}
  .user-name{display:none;}
  .stats-row{grid-template-columns:1fr 1fr;}
  .form-grid{grid-template-columns:1fr;}
  .page-header{flex-direction:column;align-items:flex-start;}
  .page-title{font-size:1.6rem;}
  .bar-label{width:90px;font-size:.75rem;}
  .inv-grid{grid-template-columns:1fr 1fr;}
  .ing-header{grid-template-columns:1fr 70px 80px 70px 28px;}
  .ingredient-row{grid-template-columns:1fr 70px 80px 70px 28px;}
  .settings-grid{grid-template-columns:1fr;}
  .settings-card.full{grid-column:1;}
}
@media(max-width:520px){
  .stats-row{grid-template-columns:1fr;}
  main{padding:1rem;}
  th,td{padding:.7rem .8rem;font-size:.8rem;}
  .inv-grid{grid-template-columns:1fr;}
  .page-actions{width:100%;}
  .page-actions .btn{flex:1;justify-content:center;}
  .bar-label{display:none;}
  .toolbar{flex-direction:column;align-items:stretch;}
  .search-box{max-width:100%;}
  .ing-header,.ingredient-row{grid-template-columns:1fr 65px 75px 28px;}
  .ing-unit-col{display:none;}
}
</style>
</head>
<body>
<div id="gloader"></div>

<!-- ════ LOGIN PAGE ════ -->
<div id="loginPage" class="show">
  <div class="login-box">
    <div class="login-logo">Lazzat <em>Restoran</em></div>
    <div class="login-sub">Boshqaruv tizimiga kirish</div>
    <div class="login-field">
      <label>Foydalanuvchi nomi</label>
      <input type="text" id="loginUser" placeholder="admin" autocomplete="username" onkeydown="if(event.key==='Enter')doLogin()">
    </div>
    <div class="login-field">
      <label>Parol</label>
      <input type="password" id="loginPass" placeholder="••••••••" autocomplete="current-password" onkeydown="if(event.key==='Enter')doLogin()">
    </div>
    <div class="login-err" id="loginErr">Login yoki parol noto'g'ri</div>
    <button class="login-btn" onclick="doLogin()" id="loginBtn">Kirish</button>
    <div class="login-version">Lazzat Restoran v2.0 · SQLite</div>
  </div>
</div>

<!-- ════ MAIN APP ════ -->
<div id="app">
  <div id="gloader"></div>

  <header>
    <button class="hamburger" id="hamburgerBtn" onclick="toggleSidebar()">
      <span></span><span></span><span></span>
    </button>
    <div class="logo">Lazzat <em>Restoran</em></div>
    <div class="header-right">
      <div class="date-badge" id="dateBadge"></div>
      <button class="notif-btn" onclick="switchTab('inventory');closeSidebar()">
        🔔<span class="notif-dot" id="notifDot" style="display:none"></span>
      </button>
      <div class="user-chip" onclick="switchTab('settings');closeSidebar()">
        <div class="user-avatar" id="userAvatar">A</div>
        <span class="user-name" id="userNameChip">Admin</span>
      </div>
    </div>
  </header>

  <div class="sidebar-overlay" id="sidebarOverlay" onclick="closeSidebar()"></div>

  <div class="app-body">
    <aside class="sidebar" id="sidebar">
      <span class="nav-label">Asosiy</span>
      <button class="tab-btn active" id="btn-menu" onclick="switchTab('menu')">
        <span class="nav-icon">🍽️</span> Menyu
      </button>
      <button class="tab-btn" id="btn-inventory" onclick="switchTab('inventory')">
        <span class="nav-icon">📦</span> Ombor
        <span class="nav-badge" id="lowBadge" style="display:none">!</span>
      </button>
      <button class="tab-btn" id="btn-report" onclick="switchTab('report')">
        <span class="nav-icon">📊</span> Hisobot
      </button>
      <span class="nav-label">Tizim</span>
      <button class="tab-btn" id="btn-settings" onclick="switchTab('settings')">
        <span class="nav-icon">⚙️</span> Sozlamalar
      </button>
      <div class="sidebar-footer">
        <button class="logout-btn" onclick="doLogout()">
          <span>🚪</span> Chiqish
        </button>
      </div>
    </aside>

    <main>
      <!-- ══ MENU TAB ══ -->
      <div class="tab-content active" id="tab-menu">
        <div class="page-header">
          <div>
            <div class="page-title">Taomlar <span>Menyusi</span></div>
            <div class="page-subtitle">Narxlar, tan narxi va foyda nazorati</div>
          </div>
          <div class="page-actions">
            <button class="btn" onclick="openFoodModal()">＋ Taom qo'shish</button>
          </div>
        </div>
        <div class="stats-row" id="menuStats"></div>
        <div class="toolbar">
          <div class="search-box">
            <span class="search-icon">🔍</span>
            <input type="text" id="menuSearch" placeholder="Taom qidirish..." oninput="filterMenu()">
          </div>
          <div class="filter-chips" id="catChips">
            <button class="chip active" data-cat="all"      onclick="filterMenu(this)">Hammasi</button>
            <button class="chip" data-cat="asosiy"   onclick="filterMenu(this)">Asosiy</button>
            <button class="chip" data-cat="taom"     onclick="filterMenu(this)">Qo'shimcha</button>
            <button class="chip" data-cat="ichimlik" onclick="filterMenu(this)">Ichimlik</button>
            <button class="chip" data-cat="desert"   onclick="filterMenu(this)">Desert</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th>#</th><th>Taom nomi</th><th>Kategoriya</th><th>Mahsulotlar</th>
              <th>Tan narxi</th><th>Sotuv narxi</th><th>Foyda</th><th>%</th><th>Amal</th>
            </tr></thead>
            <tbody id="foodTableBody"></tbody>
          </table>
        </div>
      </div>

      <!-- ══ INVENTORY TAB ══ -->
      <div class="tab-content" id="tab-inventory">
        <div class="page-header">
          <div>
            <div class="page-title">Ombor <span>Mahsulotlari</span></div>
            <div class="page-subtitle">Zaxira nazorati va narxlar</div>
          </div>
          <div class="page-actions">
            <button class="btn" onclick="openInvModal()">＋ Mahsulot qo'shish</button>
          </div>
        </div>
        <div id="lowStockAlert"></div>
        <div class="toolbar">
          <div class="search-box">
            <span class="search-icon">🔍</span>
            <input type="text" id="invSearch" placeholder="Mahsulot qidirish..." oninput="filterInventory()">
          </div>
          <div class="filter-chips">
            <button class="chip active" data-inv="all" onclick="filterInventory(this)">Hammasi</button>
            <button class="chip" data-inv="low" onclick="filterInventory(this)">🔴 Kam</button>
            <button class="chip" data-inv="mid" onclick="filterInventory(this)">🟡 O'rtacha</button>
            <button class="chip" data-inv="ok"  onclick="filterInventory(this)">🟢 Yetarli</button>
          </div>
        </div>
        <div class="inv-grid" id="invGrid"></div>
      </div>

      <!-- ══ REPORT TAB ══ -->
      <div class="tab-content" id="tab-report">
        <div class="page-header">
          <div>
            <div class="page-title">Umumiy <span>Hisobot</span></div>
            <div class="page-subtitle">Foyda va reyting tahlili</div>
          </div>
        </div>
        <div class="stats-row" id="reportStats"></div>
        <div class="chart-wrap">
          <div class="chart-title">📈 Taom foydasi reytingi (so'mda)</div>
          <div class="bar-chart" id="profitChart"></div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th>Taom</th><th>Tan narxi</th><th>Sotuv narxi</th>
              <th>Foyda (dona)</th><th>Foyda %</th><th>Reyting</th>
            </tr></thead>
            <tbody id="reportBody"></tbody>
          </table>
        </div>
      </div>

      <!-- ══ SETTINGS TAB ══ -->
      <div class="tab-content" id="tab-settings">
        <div class="page-header">
          <div>
            <div class="page-title">⚙️ <span>Sozlamalar</span></div>
            <div class="page-subtitle">Restoran ma'lumotlari va xavfsizlik</div>
          </div>
        </div>
        <div class="settings-grid">

          <!-- Restoran ma'lumotlari -->
          <div class="settings-card">
            <div class="settings-card-title">🏪 Restoran ma'lumotlari</div>
            <div class="settings-form">
              <div class="form-group">
                <label>Restoran nomi</label>
                <input type="text" id="sRestName" placeholder="Lazzat Restoran">
              </div>
              <div class="form-group">
                <label>Manzil</label>
                <input type="text" id="sRestAddr" placeholder="Toshkent sh., ...">
              </div>
              <div class="form-group">
                <label>Telefon raqami</label>
                <input type="text" id="sRestPhone" placeholder="+998 ...">
              </div>
              <div class="form-group">
                <label>Valyuta belgisi</label>
                <select id="sCurrency">
                  <option value="so'm">so'm</option>
                  <option value="UZS">UZS</option>
                  <option value="USD">USD</option>
                </select>
              </div>
              <button class="btn btn-full" onclick="saveSettings()">💾 Saqlash</button>
            </div>
          </div>

          <!-- Profil -->
          <div class="settings-card">
            <div class="settings-card-title">👤 Profil</div>
            <div class="settings-form">
              <div class="form-group">
                <label>Foydalanuvchi nomi</label>
                <input type="text" id="sUsername" readonly>
              </div>
              <div class="form-group">
                <label>To'liq ism</label>
                <input type="text" id="sFullName" placeholder="Ismingiz">
              </div>
              <div class="form-group">
                <label>Rol</label>
                <input type="text" id="sRole" readonly>
              </div>
              <button class="btn btn-outline btn-full" onclick="saveProfile()">✏️ Profilni yangilash</button>
            </div>
          </div>

          <!-- Parol o'zgartirish -->
          <div class="settings-card full">
            <div class="settings-card-title">🔐 Parolni o'zgartirish</div>
            <div class="form-grid">
              <div class="form-group full">
                <label>Joriy parol</label>
                <input type="password" id="sCurPwd" placeholder="Joriy parolni kiriting" autocomplete="current-password">
              </div>
              <div class="form-group">
                <label>Yangi parol</label>
                <input type="password" id="sNewPwd" placeholder="Kamida 6 ta belgi" autocomplete="new-password" oninput="checkPwdStrength()">
                <div class="pwd-strength" id="pwdStrength" style="display:none"></div>
              </div>
              <div class="form-group">
                <label>Yangi parolni tasdiqlang</label>
                <input type="password" id="sNewPwd2" placeholder="Qayta kiriting" autocomplete="new-password">
              </div>
            </div>
            <div style="margin-top:1.25rem">
              <button class="btn btn-danger" onclick="changePassword()" style="gap:.5rem">🔑 Parolni o'zgartirish</button>
            </div>
          </div>

          <!-- Tizim haqida -->
          <div class="settings-card full">
            <div class="settings-card-title">ℹ️ Tizim haqida</div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:1rem">
              <div style="background:var(--card2);border:1px solid var(--border);border-radius:var(--radius-sm);padding:1rem">
                <div style="font-size:.72rem;color:var(--muted);text-transform:uppercase;letter-spacing:1px;margin-bottom:.4rem">Versiya</div>
                <div style="color:var(--cream);font-weight:600">Lazzat Restoran v2.0</div>
              </div>
              <div style="background:var(--card2);border:1px solid var(--border);border-radius:var(--radius-sm);padding:1rem">
                <div style="font-size:.72rem;color:var(--muted);text-transform:uppercase;letter-spacing:1px;margin-bottom:.4rem">Ma'lumotlar bazasi</div>
                <div style="color:var(--green);font-weight:600">SQLite · Faol</div>
              </div>
              <div style="background:var(--card2);border:1px solid var(--border);border-radius:var(--radius-sm);padding:1rem">
                <div style="font-size:.72rem;color:var(--muted);text-transform:uppercase;letter-spacing:1px;margin-bottom:.4rem">Backend</div>
                <div style="color:var(--cream);font-weight:600">Python · FastAPI</div>
              </div>
              <div style="background:var(--card2);border:1px solid var(--border);border-radius:var(--radius-sm);padding:1rem">
                <div style="font-size:.72rem;color:var(--muted);text-transform:uppercase;letter-spacing:1px;margin-bottom:.4rem">API Docs</div>
                <a href="/docs" target="_blank" style="color:var(--blue);font-weight:600;text-decoration:none">localhost:8000/docs →</a>
              </div>
            </div>
          </div>

        </div>
      </div>
    </main>
  </div>
</div>

<!-- FOOD MODAL -->
<div class="modal-overlay" id="foodModal">
  <div class="modal">
    <div class="modal-header">
      <div class="modal-title" id="foodModalTitle">Yangi taom qo'shish</div>
      <button class="modal-close" onclick="closeFoodModal()">✕</button>
    </div>
    <div class="form-grid">
      <div class="form-group full">
        <label>Taom nomi</label>
        <input type="text" id="fName" placeholder="Masalan: Osh, Lag'mon...">
      </div>
      <div class="form-group">
        <label>Kategoriya</label>
        <select id="fCat">
          <option value="asosiy">🍛 Asosiy taom</option>
          <option value="taom">🥗 Qo'shimcha taom</option>
          <option value="ichimlik">🍵 Ichimlik</option>
          <option value="desert">🍮 Desert</option>
        </select>
      </div>
      <div class="form-group">
        <label>Sotuv narxi (so'm)</label>
        <input type="number" id="fSellPrice" placeholder="0" min="0" oninput="recalcCost()">
      </div>
      <div class="form-group full">
        <label>Mahsulotlar (tan narxi hisobi)</label>
        <div class="ing-header">
          <span>Mahsulot</span><span>Miqdor</span><span>Narxi/bir</span>
          <span class="ing-unit-col">Birlik</span><span></span>
        </div>
        <div id="ingredientsList"></div>
        <button class="add-ing-btn" onclick="addIngRow()">＋ Mahsulot qo'shish</button>
        <div class="ing-cost-total" id="ingCostTotal" style="display:none">
          Jami tan narxi: <span id="ingCostVal">0</span>
        </div>
      </div>
      <div class="form-group">
        <label>Jami tan narxi (so'm)</label>
        <input type="number" id="fCostPrice" placeholder="Avtomatik" readonly>
      </div>
      <div class="form-group">
        <label>Tavsif (ixtiyoriy)</label>
        <input type="text" id="fDesc" placeholder="Qisqacha tavsif">
      </div>
    </div>
    <div class="form-actions">
      <button class="btn btn-ghost" onclick="closeFoodModal()">Bekor qilish</button>
      <button class="btn" onclick="saveFood()">💾 Saqlash</button>
    </div>
  </div>
</div>

<!-- INVENTORY MODAL -->
<div class="modal-overlay" id="invModal">
  <div class="modal">
    <div class="modal-header">
      <div class="modal-title">Mahsulot qo'shish / tahrirlash</div>
      <button class="modal-close" onclick="closeInvModal()">✕</button>
    </div>
    <div class="form-grid">
      <div class="form-group full">
        <label>Mahsulot nomi</label>
        <input type="text" id="iName" placeholder="Masalan: Un, Guruch, Go'sht...">
      </div>
      <div class="form-group">
        <label>Miqdori</label>
        <input type="number" id="iAmount" placeholder="0" step="0.1" min="0">
      </div>
      <div class="form-group">
        <label>O'lchov birligi</label>
        <select id="iUnit">
          <option value="kg">kg</option><option value="gr">gr</option>
          <option value="litr">litr</option><option value="ml">ml</option>
          <option value="dona">dona</option><option value="quti">quti</option>
          <option value="pachka">pachka</option>
        </select>
      </div>
      <div class="form-group">
        <label>Narxi (birligi, so'm)</label>
        <input type="number" id="iPrice" placeholder="0" min="0">
      </div>
      <div class="form-group">
        <label>Minimal chegara</label>
        <input type="number" id="iMin" placeholder="0" step="0.1" min="0">
      </div>
    </div>
    <div class="form-actions">
      <button class="btn btn-ghost" onclick="closeInvModal()">Bekor qilish</button>
      <button class="btn" onclick="saveInventory()">💾 Saqlash</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
// ═══ API ══════════════════════════════════════════════════════
async function api(method,path,body){
  const opts={method,headers:{'Content-Type':'application/json'},credentials:'include'};
  if(body!==undefined) opts.body=JSON.stringify(body);
  const res=await fetch(path,opts);
  if(res.status===204) return null;
  const data=await res.json();
  if(res.status===401){showLogin();throw new Error('Sessiya tugadi');}
  if(!res.ok) throw new Error(data.detail||'Xatolik');
  return data;
}
function normF(f){
  return{id:f.id,name:f.name,cat:f.cat,sellPrice:f.sell_price,costPrice:f.cost_price,desc:f.description||'',
    ingredients:(f.ingredients||[]).map(i=>({...i,pricePerUnit:i.price_per_unit,totalCost:i.amount*i.price_per_unit}))};
}
function normI(i){
  return{id:i.id,name:i.name,amount:i.amount,unit:i.unit,
    pricePerUnit:i.price_per_unit,minAmount:i.min_amount,history:i.history||[]};
}

// ═══ STATE ════════════════════════════════════════════════════
let foods=[],inventory=[],currentUser=null;
let editFid=null,editIid=null,ingRows=[],activeCat='all',activeInv='all';

// ═══ UTILS ════════════════════════════════════════════════════
const fmt=n=>Number(n).toLocaleString('uz-UZ')+" so'm";
const uid=()=>Date.now()+Math.random();
function load(on){document.getElementById('gloader').classList.toggle('on',on);}
function toast(msg,color='#4caf7d',icon='✓'){
  const t=document.getElementById('toast');
  t.innerHTML=`<span>${icon}</span> ${msg}`;t.style.background=color;
  t.classList.add('show');clearTimeout(t._t);
  t._t=setTimeout(()=>t.classList.remove('show'),2800);
}
function setDate(){
  document.getElementById('dateBadge').textContent=
    new Date().toLocaleDateString('uz-UZ',{weekday:'short',year:'numeric',month:'short',day:'numeric'});
}
function stockStatus(item){
  const p=item.amount/Math.max(item.minAmount,0.001);
  if(p<=1)return{cls:'low',label:'Kam qoldi',fillCls:'fill-low',stCls:'status-low'};
  if(p<=2)return{cls:'mid',label:"O'rtacha",fillCls:'fill-mid',stCls:'status-mid'};
  return{cls:'ok',label:'Yetarli',fillCls:'fill-ok',stCls:'status-ok'};
}
function notifBadge(){
  const low=inventory.filter(i=>i.amount<=i.minAmount).length;
  document.getElementById('lowBadge').style.display=low?'inline-block':'none';
  if(low)document.getElementById('lowBadge').textContent=low;
  document.getElementById('notifDot').style.display=low?'block':'none';
}

// ═══ AUTH ═════════════════════════════════════════════════════
function showLogin(){
  document.getElementById('loginPage').classList.add('show');
  document.getElementById('app').classList.remove('show');
  document.getElementById('loginPass').value='';
  document.getElementById('loginErr').classList.remove('show');
  setTimeout(()=>document.getElementById('loginUser').focus(),100);
}
function showApp(){
  document.getElementById('loginPage').classList.remove('show');
  document.getElementById('app').classList.add('show');
}

async function doLogin(){
  const username=document.getElementById('loginUser').value.trim();
  const password=document.getElementById('loginPass').value;
  const btn=document.getElementById('loginBtn');
  const err=document.getElementById('loginErr');
  if(!username||!password){err.textContent='Ma\'lumotlarni to\'ldiring';err.classList.add('show');return;}
  btn.textContent='Kirilmoqda...';btn.disabled=true;
  err.classList.remove('show');
  try{
    const res=await api('POST','/api/auth/login',{username,password});
    currentUser=res;
    updateUserUI();
    showApp();
    loadMenu();
    loadSettings();
  }catch(e){
    err.textContent=e.message||'Login yoki parol noto\'g\'ri';
    err.classList.add('show');
  }finally{
    btn.textContent='Kirish';btn.disabled=false;
  }
}

async function doLogout(){
  try{await api('POST','/api/auth/logout');}catch(e){}
  currentUser=null;
  foods=[];inventory=[];
  showLogin();
}

function updateUserUI(){
  if(!currentUser)return;
  const name=currentUser.full_name||currentUser.username;
  document.getElementById('userAvatar').textContent=name[0].toUpperCase();
  document.getElementById('userNameChip').textContent=name;
}

async function checkSession(){
  try{
    const user=await api('GET','/api/auth/me');
    currentUser=user;
    updateUserUI();
    showApp();
    loadMenu();
    loadSettings();
  }catch(e){
    showLogin();
  }
}

// ═══ SIDEBAR ══════════════════════════════════════════════════
function toggleSidebar(){
  const sb=document.getElementById('sidebar');
  const ov=document.getElementById('sidebarOverlay');
  const btn=document.getElementById('hamburgerBtn');
  const open=sb.classList.toggle('open');
  ov.classList.toggle('open',open);btn.classList.toggle('open',open);
}
function closeSidebar(){
  ['sidebar','sidebarOverlay'].forEach(id=>document.getElementById(id).classList.remove('open'));
  document.getElementById('hamburgerBtn').classList.remove('open');
}

// ═══ TABS ═════════════════════════════════════════════════════
function switchTab(name){
  document.querySelectorAll('.tab-content').forEach(e=>e.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(e=>e.classList.remove('active'));
  document.getElementById('tab-'+name).classList.add('active');
  document.getElementById('btn-'+name).classList.add('active');
  if(name==='menu')      loadMenu();
  if(name==='inventory') loadInventory();
  if(name==='report')    loadReport();
  if(name==='settings')  loadSettings();
  closeSidebar();
}

// ═══ FILTER ═══════════════════════════════════════════════════
function filterMenu(el){
  if(el){document.querySelectorAll('#catChips .chip').forEach(c=>c.classList.remove('active'));el.classList.add('active');activeCat=el.dataset.cat;}
  const q=document.getElementById('menuSearch').value.toLowerCase();
  document.querySelectorAll('#foodTableBody tr[data-id]').forEach(r=>{
    r.style.display=(activeCat==='all'||r.dataset.cat===activeCat)&&(!q||r.dataset.name.includes(q))?'':'none';
  });
}
function filterInventory(el){
  if(el){document.querySelectorAll('[data-inv]').forEach(c=>c.classList.remove('active'));el.classList.add('active');activeInv=el.dataset.inv;}
  const q=document.getElementById('invSearch').value.toLowerCase();
  document.querySelectorAll('.inv-card[data-status]').forEach(c=>{
    c.style.display=(activeInv==='all'||c.dataset.status===activeInv)&&(!q||c.dataset.name.includes(q))?'':'none';
  });
}

// ═══ MENU ═════════════════════════════════════════════════════
const catClass=c=>'cat-'+c;
const catLabel=c=>({asosiy:"Asosiy",taom:"Qo'shimcha",ichimlik:"Ichimlik",desert:"Desert"}[c]||c);

async function loadMenu(){
  load(true);
  try{
    foods=(await api('GET','/api/foods')).map(normF);
    const total=foods.length;
    const totalCost=foods.reduce((s,f)=>s+f.costPrice,0);
    const totalRev=foods.reduce((s,f)=>s+f.sellPrice,0);
    const profit=totalRev-totalCost;
    const avgM=total?foods.reduce((s,f)=>s+((f.sellPrice-f.costPrice)/Math.max(f.sellPrice,1))*100,0)/total:0;
    document.getElementById('menuStats').innerHTML=`
      <div class="stat-card"><div class="stat-icon">🍽️</div><div class="stat-label">Jami taomlar</div><div class="stat-value">${total}</div><div class="stat-sub">menyu pozitsiyasi</div></div>
      <div class="stat-card"><div class="stat-icon">📊</div><div class="stat-label">O'rtacha marja</div><div class="stat-value">${avgM.toFixed(1)}%</div><div class="stat-sub">foyda ulushi</div></div>
      <div class="stat-card"><div class="stat-icon">💸</div><div class="stat-label">Jami tan narx</div><div class="stat-value" style="font-size:1.2rem">${fmt(totalCost)}</div><div class="stat-sub">barcha taomlar</div></div>
      <div class="stat-card"><div class="stat-icon">💰</div><div class="stat-label">Potensial foyda</div><div class="stat-value" style="font-size:1.2rem;color:var(--green)">${fmt(profit)}</div><div class="stat-sub">agar hammasi sotilsa</div></div>`;
    const tbody=document.getElementById('foodTableBody');
    if(!foods.length){tbody.innerHTML=`<tr><td colspan="9"><div class="empty"><div class="empty-icon">🍽️</div><p>Hozircha taomlar yo'q</p></div></td></tr>`;return;}
    tbody.innerHTML=foods.map((f,i)=>{
      const p=f.sellPrice-f.costPrice;
      const pct=((p/Math.max(f.sellPrice,1))*100).toFixed(1);
      const pc=pct>=60?'profit-high':pct>=35?'profit-mid':'profit-low';
      const ings=f.ingredients.slice(0,3).map(ig=>`<span style="font-size:.73rem;color:var(--muted);background:rgba(255,255,255,.04);padding:1px 5px;border-radius:4px">${ig.name}</span>`).join('')+
        (f.ingredients.length>3?`<span style="font-size:.72rem;color:var(--gold-dim)">+${f.ingredients.length-3}</span>`:'');
      return `<tr data-id="${f.id}" data-cat="${f.cat}" data-name="${f.name.toLowerCase()}">
        <td style="color:var(--muted);font-size:.78rem">${i+1}</td>
        <td><div class="food-name">${f.name}</div><div class="food-desc">${f.desc||''}</div></td>
        <td><span class="cat-badge ${catClass(f.cat)}">${catLabel(f.cat)}</span></td>
        <td><div style="display:flex;flex-wrap:wrap;gap:3px;max-width:200px">${ings}</div></td>
        <td class="price price-cost">${fmt(f.costPrice)}</td>
        <td class="price price-sell">${fmt(f.sellPrice)}</td>
        <td class="price" style="color:var(--green)">${fmt(p)}</td>
        <td><span class="profit-badge ${pc}">${pct}%</span></td>
        <td><div style="display:flex;gap:.35rem">
          <button class="btn btn-outline btn-sm btn-icon" onclick="openFoodModal(${f.id})">✏️</button>
          <button class="btn btn-danger btn-sm btn-icon" onclick="deleteFood(${f.id})">🗑️</button>
        </div></td>
      </tr>`;
    }).join('');
    filterMenu();
  }catch(e){if(e.message!=='Sessiya tugadi')toast('Menyu yuklanmadi: '+e.message,'#e05252','⚠️');}
  finally{load(false);}
}

// ═══ FOOD MODAL ═══════════════════════════════════════════════
function openFoodModal(id=null){
  editFid=id;ingRows=[];
  document.getElementById('foodModalTitle').textContent=id?"Taomni tahrirlash":"Yangi taom qo'shish";
  if(id){
    const f=foods.find(x=>x.id===id);
    document.getElementById('fName').value=f.name;
    document.getElementById('fCat').value=f.cat;
    document.getElementById('fSellPrice').value=f.sellPrice;
    document.getElementById('fCostPrice').value=f.costPrice;
    document.getElementById('fDesc').value=f.desc||'';
    ingRows=f.ingredients.map(ig=>({...ig,rowId:uid()}));
  }else{
    ['fName','fSellPrice','fCostPrice','fDesc'].forEach(i=>document.getElementById(i).value='');
    document.getElementById('fCat').value='asosiy';
  }
  renderIngRows();
  document.getElementById('foodModal').classList.add('open');
  setTimeout(()=>document.getElementById('fName').focus(),100);
}
function closeFoodModal(){document.getElementById('foodModal').classList.remove('open');}
function renderIngRows(){
  const c=document.getElementById('ingredientsList');c.innerHTML='';
  ingRows.forEach(row=>{
    const d=document.createElement('div');d.className='ingredient-row';
    d.innerHTML=`
      <input type="text" placeholder="Mahsulot" value="${row.name||''}" oninput="updIng('${row.rowId}','name',this.value)">
      <input type="number" placeholder="Miqdor" value="${row.amount||''}" step="0.1" min="0" oninput="updIng('${row.rowId}','amount',this.value)">
      <input type="number" placeholder="Narxi" value="${row.pricePerUnit||''}" min="0" oninput="updIng('${row.rowId}','pricePerUnit',this.value)">
      <select class="ing-unit-col" onchange="updIng('${row.rowId}','unit',this.value)">
        ${['gr','kg','ml','litr','dona','quti'].map(u=>`<option value="${u}"${row.unit===u?' selected':''}>${u}</option>`).join('')}
      </select>
      <button class="remove-ing" onclick="rmIng('${row.rowId}')">✕</button>`;
    c.appendChild(d);
  });
  recalcCost();
}
function addIngRow(){ingRows.push({rowId:uid(),name:'',amount:'',unit:'gr',pricePerUnit:'',totalCost:0});renderIngRows();}
function updIng(id,f,v){const r=ingRows.find(x=>x.rowId===id);if(r){r[f]=v;}recalcCost();}
function rmIng(id){ingRows=ingRows.filter(x=>x.rowId!==id);renderIngRows();}
function recalcCost(){
  const t=Math.round(ingRows.reduce((s,r)=>s+(parseFloat(r.amount)||0)*(parseFloat(r.pricePerUnit)||0),0));
  document.getElementById('fCostPrice').value=t;
  const el=document.getElementById('ingCostTotal');
  el.style.display=ingRows.length?'block':'none';
  document.getElementById('ingCostVal').textContent=fmt(t);
}
async function saveFood(){
  const name=document.getElementById('fName').value.trim();
  const sell=parseFloat(document.getElementById('fSellPrice').value)||0;
  const cost=parseFloat(document.getElementById('fCostPrice').value)||0;
  if(!name){toast("Taom nomini kiriting!","#e05252","⚠️");return;}
  if(!sell){toast("Sotuv narxini kiriting!","#e05252","⚠️");return;}
  const body={name,sell_price:sell,cost_price:cost,
    cat:document.getElementById('fCat').value,
    description:document.getElementById('fDesc').value,
    ingredients:ingRows.map(r=>({name:r.name,amount:parseFloat(r.amount)||0,unit:r.unit||'gr',price_per_unit:parseFloat(r.pricePerUnit)||0}))};
  try{
    load(true);
    editFid?await api('PUT',`/api/foods/${editFid}`,body):await api('POST','/api/foods',body);
    toast(editFid?"Taom yangilandi ✓":"Yangi taom qo'shildi ✓");
    closeFoodModal();await loadMenu();
  }catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}
async function deleteFood(id){
  if(!confirm("Bu taomni o'chirmoqchimisiz?"))return;
  try{load(true);await api('DELETE',`/api/foods/${id}`);toast("Taom o'chirildi","#e05252","🗑️");await loadMenu();}
  catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}

// ═══ INVENTORY ════════════════════════════════════════════════
async function loadInventory(){
  load(true);
  try{
    inventory=(await api('GET','/api/inventory')).map(normI);
    notifBadge();renderInventory();
  }catch(e){if(e.message!=='Sessiya tugadi')toast('Ombor yuklanmadi','#e05252','⚠️');}
  finally{load(false);}
}
function renderInventory(){
  const low=inventory.filter(i=>i.amount<=i.minAmount);
  document.getElementById('lowStockAlert').innerHTML=low.length
    ?`<div class="alert-banner">⚠️ <strong>${low.length} ta mahsulot</strong> minimal chegaradan past: ${low.map(i=>i.name).join(', ')}</div>`:'';
  const grid=document.getElementById('invGrid');
  if(!inventory.length){grid.innerHTML=`<div class="empty" style="grid-column:1/-1"><div class="empty-icon">📦</div><p>Ombor bo'sh</p></div>`;return;}
  const mx=Math.max(...inventory.map(i=>i.amount/Math.max(i.minAmount,0.001)));
  grid.innerHTML=inventory.map(item=>{
    const st=stockStatus(item);
    const pct=Math.min(100,(item.amount/Math.max(item.minAmount,0.001)/Math.max(mx,1))*100);
    const hist=(item.history||[]).slice(0,4);
    const histHtml=hist.length
      ?hist.map(h=>`<div class="hist-row"><span class="${h.type==='take'?'hist-take':'hist-add'}">${h.type==='take'?'−':'+'}${h.amount} ${item.unit}</span><span class="hist-time">${h.created_at||''}</span></div>`).join('')
      :`<span style="opacity:.5">Tarix yo'q</span>`;
    return `<div class="inv-card" data-status="${st.cls}" data-name="${item.name.toLowerCase()}" id="icard-${item.id}">
      <div class="inv-card-top">
        <div><div class="inv-name">${item.name}</div><div class="inv-unit">${item.unit} · min: ${item.minAmount} ${item.unit}</div></div>
        <div class="inv-actions">
          <button class="btn btn-outline btn-sm btn-icon" onclick="openInvModal(${item.id})">✏️</button>
          <button class="btn btn-danger btn-sm btn-icon" onclick="deleteInv(${item.id})">🗑️</button>
        </div>
      </div>
      <div class="inv-amount" id="iamt-${item.id}">${item.amount}<span class="inv-amount-unit"> ${item.unit}</span></div>
      <div class="inv-price">${fmt(item.pricePerUnit)} / ${item.unit}</div>
      <div class="inv-progress">
        <div class="inv-progress-bar"><div class="inv-progress-fill ${st.fillCls}" id="ibar-${item.id}" style="width:${pct}%"></div></div>
        <div class="inv-progress-labels">
          <span class="inv-status ${st.stCls}" id="ist-${item.id}">${st.label}</span>
          <span class="inv-total-val" id="itot-${item.id}">Jami: ${fmt(item.amount*item.pricePerUnit)}</span>
        </div>
      </div>
      <div class="adj-tabs">
        <button class="adj-tab active-take" id="itab-take-${item.id}" onclick="setMode(${item.id},'take')">📤 Olish</button>
        <button class="adj-tab" id="itab-add-${item.id}" onclick="setMode(${item.id},'add')">📥 Qo'shish</button>
      </div>
      <div class="inv-adjust">
        <button class="adj-btn minus" onclick="stepAdj(${item.id},-1)">−</button>
        <input class="adj-input" type="number" id="iadj-${item.id}" value="1" min="0.01" step="0.1">
        <span class="adj-unit-label">${item.unit}</span>
        <button class="adj-confirm take" id="iconfirm-${item.id}" onclick="applyAdj(${item.id})">Olindi</button>
      </div>
      <div class="inv-history" id="ihist-${item.id}">${histHtml}</div>
    </div>`;
  }).join('');
  filterInventory();
}
const adjModes={};
function setMode(id,mode){
  adjModes[id]=mode;
  const tt=document.getElementById('itab-take-'+id),ta=document.getElementById('itab-add-'+id),c=document.getElementById('iconfirm-'+id);
  if(mode==='take'){tt.className='adj-tab active-take';ta.className='adj-tab';c.className='adj-confirm take';c.textContent='Olindi';}
  else{tt.className='adj-tab';ta.className='adj-tab active-add';c.className='adj-confirm add';c.textContent="Qo'shildi";}
}
function stepAdj(id,d){
  const inp=document.getElementById('iadj-'+id);
  const item=inventory.find(x=>x.id===id);
  const step=['dona','quti','pachka'].includes(item?.unit)?1:0.5;
  inp.value=Math.max(0.01,+(parseFloat(inp.value||0)+d*step).toFixed(2));
}
async function applyAdj(id){
  const item=inventory.find(x=>x.id===id);if(!item)return;
  const mode=adjModes[id]||'take';
  const qty=parseFloat(document.getElementById('iadj-'+id).value)||0;
  if(qty<=0){toast("Miqdorni kiriting!","#e05252","⚠️");return;}
  try{
    const upd=normI(await api('PATCH',`/api/inventory/${id}/adjust`,{type:mode,amount:qty}));
    inventory[inventory.findIndex(x=>x.id===id)]=upd;
    const amtEl=document.getElementById('iamt-'+id);
    amtEl.style.color=mode==='take'?'var(--red)':'var(--green)';
    amtEl.innerHTML=`${upd.amount}<span class="inv-amount-unit"> ${upd.unit}</span>`;
    setTimeout(()=>amtEl.style.color='var(--gold)',700);
    const st=stockStatus(upd);
    const mx2=Math.max(...inventory.map(i=>i.amount/Math.max(i.minAmount,0.001)));
    const pct2=Math.min(100,(upd.amount/Math.max(upd.minAmount,0.001)/Math.max(mx2,1))*100);
    document.getElementById('ibar-'+id).className='inv-progress-fill '+st.fillCls;
    document.getElementById('ibar-'+id).style.width=pct2+'%';
    document.getElementById('ist-'+id).className='inv-status '+st.stCls;
    document.getElementById('ist-'+id).textContent=st.label;
    document.getElementById('itot-'+id).textContent='Jami: '+fmt(upd.amount*upd.pricePerUnit);
    document.getElementById('icard-'+id).dataset.status=st.cls;
    const hist=(upd.history||[]).slice(0,4);
    document.getElementById('ihist-'+id).innerHTML=hist.length
      ?hist.map(h=>`<div class="hist-row"><span class="${h.type==='take'?'hist-take':'hist-add'}">${h.type==='take'?'−':'+'}${h.amount} ${upd.unit}</span><span class="hist-time">${h.created_at||''}</span></div>`).join('')
      :`<span style="opacity:.5">Tarix yo'q</span>`;
    document.getElementById('iadj-'+id).value=1;
    notifBadge();
    const low2=inventory.filter(i=>i.amount<=i.minAmount);
    document.getElementById('lowStockAlert').innerHTML=low2.length
      ?`<div class="alert-banner">⚠️ <strong>${low2.length} ta mahsulot</strong> minimal chegaradan past: ${low2.map(i=>i.name).join(', ')}</div>`:'';
    toast(mode==='take'?`${item.name}: ${qty} ${item.unit} olindi`:`${item.name}: ${qty} ${item.unit} qo'shildi`,
      mode==='take'?'#e05252':'#4caf7d',mode==='take'?'📤':'📥');
  }catch(e){toast(e.message,"#e05252","⚠️");}
}
function openInvModal(id=null){
  editIid=id;
  if(id){const item=inventory.find(x=>x.id===id);
    document.getElementById('iName').value=item.name;document.getElementById('iAmount').value=item.amount;
    document.getElementById('iUnit').value=item.unit;document.getElementById('iPrice').value=item.pricePerUnit;
    document.getElementById('iMin').value=item.minAmount;
  }else{
    ['iName','iAmount','iPrice','iMin'].forEach(i=>document.getElementById(i).value='');
    document.getElementById('iUnit').value='kg';
  }
  document.getElementById('invModal').classList.add('open');
  setTimeout(()=>document.getElementById('iName').focus(),100);
}
function closeInvModal(){document.getElementById('invModal').classList.remove('open');}
async function saveInventory(){
  const name=document.getElementById('iName').value.trim();
  if(!name){toast("Mahsulot nomini kiriting!","#e05252","⚠️");return;}
  const body={name,amount:parseFloat(document.getElementById('iAmount').value)||0,
    unit:document.getElementById('iUnit').value,
    price_per_unit:parseFloat(document.getElementById('iPrice').value)||0,
    min_amount:parseFloat(document.getElementById('iMin').value)||0};
  try{
    load(true);
    editIid?await api('PUT',`/api/inventory/${editIid}`,body):await api('POST','/api/inventory',body);
    toast(editIid?"Mahsulot yangilandi ✓":"Mahsulot qo'shildi ✓");
    closeInvModal();await loadInventory();
  }catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}
async function deleteInv(id){
  if(!confirm("Bu mahsulotni o'chirmoqchimisiz?"))return;
  try{load(true);await api('DELETE',`/api/inventory/${id}`);toast("Mahsulot o'chirildi","#e05252","🗑️");await loadInventory();}
  catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}

// ═══ REPORT ═══════════════════════════════════════════════════
async function loadReport(){
  load(true);
  try{
    const [st,top]=await Promise.all([api('GET','/api/stats/report'),api('GET','/api/stats/top-foods')]);
    document.getElementById('reportStats').innerHTML=`
      <div class="stat-card"><div class="stat-icon">💵</div><div class="stat-label">Jami sotuv</div><div class="stat-value" style="font-size:1.15rem">${fmt(st.total_revenue)}</div><div class="stat-sub">barcha taomlar yig'indisi</div></div>
      <div class="stat-card"><div class="stat-icon">📉</div><div class="stat-label">Jami tan narxi</div><div class="stat-value" style="font-size:1.15rem;color:var(--red)">${fmt(st.total_cost)}</div><div class="stat-sub">xarajatlar yig'indisi</div></div>
      <div class="stat-card"><div class="stat-icon">📈</div><div class="stat-label">Jami foyda</div><div class="stat-value" style="font-size:1.15rem;color:var(--green)">${fmt(st.total_profit)}</div><div class="stat-sub">sof foyda</div></div>
      <div class="stat-card"><div class="stat-icon">🎯</div><div class="stat-label">O'rt. marja</div><div class="stat-value">${st.avg_margin}%</div><div class="stat-sub">foyda ulushi</div></div>
      <div class="stat-card"><div class="stat-icon">🏪</div><div class="stat-label">Ombor qiymati</div><div class="stat-value" style="font-size:1rem;color:var(--blue)">${fmt(st.total_inventory_value)}</div><div class="stat-sub">zaxira jami</div></div>
      <div class="stat-card"><div class="stat-icon">⚠️</div><div class="stat-label">Kam mahsulot</div><div class="stat-value" style="${st.low_stock_count?'color:var(--red)':'color:var(--green)'}">${st.low_stock_count}</div><div class="stat-sub">${st.low_stock_count?"zaxira to'ldiring":'hammasi yetarli'}</div></div>`;
    const mx=Math.max(...top.map(f=>f.profit),1);
    const colors=['#c9a84c','#e8c96a','#4caf7d','#5b8dee','#a07cd4','#e05252'];
    document.getElementById('profitChart').innerHTML=top.slice(0,8).map((f,i)=>{
      const p=((f.profit/mx)*100).toFixed(1);
      return `<div class="bar-row"><div class="bar-label" title="${f.name}">${f.name}</div>
        <div class="bar-track"><div class="bar-fill" style="width:${p}%;background:${colors[i%6]};transition-delay:${i*.08}s">${fmt(f.profit)}</div></div></div>`;
    }).join('');
    const md=["🥇","🥈","🥉"];
    document.getElementById('reportBody').innerHTML=top.map((f,i)=>{
      const pct=f.margin_pct||0;
      const pc=pct>=60?'profit-high':pct>=35?'profit-mid':'profit-low';
      return `<tr>
        <td><span style="margin-right:6px">${md[i]||''}</span><span class="food-name">${f.name}</span></td>
        <td class="price price-cost">${fmt(f.cost_price)}</td>
        <td class="price price-sell">${fmt(f.sell_price)}</td>
        <td class="price" style="color:var(--green)">${fmt(f.profit)}</td>
        <td><span class="profit-badge ${pc}">${pct}%</span></td>
        <td>${i<3?md[i]:'⭐'.repeat(Math.max(1,5-i))}</td>
      </tr>`;
    }).join('');
  }catch(e){if(e.message!=='Sessiya tugadi')toast('Hisobot yuklanmadi','#e05252','⚠️');}
  finally{load(false);}
}

// ═══ SETTINGS ═════════════════════════════════════════════════
async function loadSettings(){
  try{
    const [settings]=await Promise.all([api('GET','/api/settings')]);
    document.getElementById('sRestName').value=settings.restaurant_name||'';
    document.getElementById('sRestAddr').value=settings.restaurant_address||'';
    document.getElementById('sRestPhone').value=settings.restaurant_phone||'';
    document.getElementById('sCurrency').value=settings.currency||"so'm";
    if(currentUser){
      document.getElementById('sUsername').value=currentUser.username||'';
      document.getElementById('sFullName').value=currentUser.full_name||'';
      document.getElementById('sRole').value=currentUser.role==='admin'?'Administrator':'Xodim';
    }
  }catch(e){}
}

async function saveSettings(){
  try{
    load(true);
    await api('PUT','/api/settings',{
      restaurant_name:document.getElementById('sRestName').value,
      restaurant_address:document.getElementById('sRestAddr').value,
      restaurant_phone:document.getElementById('sRestPhone').value,
      currency:document.getElementById('sCurrency').value,
      low_stock_notify:'1',
    });
    toast("Sozlamalar saqlandi ✓");
  }catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}

async function saveProfile(){
  try{
    load(true);
    const fullName=document.getElementById('sFullName').value.trim();
    await api('PUT','/api/auth/profile',{full_name:fullName});
    if(currentUser) currentUser.full_name=fullName;
    updateUserUI();
    toast("Profil yangilandi ✓");
  }catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}

function checkPwdStrength(){
  const v=document.getElementById('sNewPwd').value;
  const el=document.getElementById('pwdStrength');
  if(!v){el.style.display='none';return;}
  el.style.display='block';
  if(v.length<6)el.className='pwd-strength weak';
  else if(v.length<10||!/[0-9]/.test(v))el.className='pwd-strength ok';
  else el.className='pwd-strength strong';
}

async function changePassword(){
  const cur=document.getElementById('sCurPwd').value;
  const n1=document.getElementById('sNewPwd').value;
  const n2=document.getElementById('sNewPwd2').value;
  if(!cur){toast("Joriy parolni kiriting!","#e05252","⚠️");return;}
  if(n1.length<6){toast("Yangi parol kamida 6 ta belgi!","#e05252","⚠️");return;}
  if(n1!==n2){toast("Parollar mos emas!","#e05252","⚠️");return;}
  try{
    load(true);
    await api('POST','/api/auth/change-password',{current_password:cur,new_password:n1});
    document.getElementById('sCurPwd').value='';
    document.getElementById('sNewPwd').value='';
    document.getElementById('sNewPwd2').value='';
    document.getElementById('pwdStrength').style.display='none';
    toast("Parol muvaffaqiyatli o'zgartirildi 🔐");
  }catch(e){toast(e.message,"#e05252","⚠️");}finally{load(false);}
}

// ═══ INIT ═════════════════════════════════════════════════════
setDate();
checkSession();

document.getElementById('foodModal').addEventListener('click',e=>{if(e.target===e.currentTarget)closeFoodModal();});
document.getElementById('invModal').addEventListener('click',e=>{if(e.target===e.currentTarget)closeInvModal();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){closeFoodModal();closeInvModal();}});
document.querySelector('[onclick="switchTab(\'report\')"]').addEventListener('click',()=>{
  setTimeout(()=>{
    document.querySelectorAll('.bar-fill').forEach(el=>{const w=el.style.width;el.style.width='0';requestAnimationFrame(()=>requestAnimationFrame(()=>el.style.width=w));});
  },80);
});
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def root():
    return HTMLResponse(HTML)


# ═══════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("""
╔══════════════════════════════════════════════════════╗
║   LAZZAT RESTORAN v2.0 — Boshqaruv tizimi           ║
╠══════════════════════════════════════════════════════╣
║   Brauzer:   http://localhost:8000                   ║
║   API docs:  http://localhost:8000/docs              ║
║   Login:     admin  /  admin123                      ║
║   To'xtatish: Ctrl+C                                ║
╚══════════════════════════════════════════════════════╝
""")
    uvicorn.run("lazzat:app", host="0.0.0.0", port=8000, reload=False)

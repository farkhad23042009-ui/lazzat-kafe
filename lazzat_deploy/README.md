# Lazzat Restoran — Render.com ga Deploy qilish

## Fayllar
```
lazzat.py          ← asosiy dastur (backend + frontend)
requirements.txt   ← Python paketlar
render.yaml        ← Render konfiguratsiya
.gitignore         ← Git uchun
```

---

## Bosqichma-bosqich qo'llanma

### 1-qadam — GitHub ga yuklash

1. **github.com** ga kiring (agar account yo'q bo'lsa, ro'yxatdan o'ting)
2. **"New repository"** tugmasini bosing
3. Nom bering: `lazzat-restoran`
4. **"Create repository"** bosing
5. Kompyuterda terminal/cmd oching va quyidagilarni bajaring:

```bash
cd lazzat_deploy_papkasi   # fayllar joylashgan papka

git init
git add .
git commit -m "Lazzat Restoran v2.0"
git branch -M main
git remote add origin https://github.com/SIZNING_USERNAME/lazzat-restoran.git
git push -u origin main
```

---

### 2-qadam — Render.com da deploy

1. **render.com** ga kiring → **Google** yoki **GitHub** bilan ro'yxatdan o'ting
2. Dashboard da **"New +"** → **"Web Service"** bosing
3. **"Connect a repository"** → GitHub ni ulang → `lazzat-restoran` ni tanlang
4. Quyidagi sozlamalarni tekshiring:

| Maydon | Qiymat |
|--------|--------|
| Name | lazzat-restoran |
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn lazzat:app --host 0.0.0.0 --port $PORT` |
| Instance Type | **Free** |

5. **"Advanced"** → **"Add Disk"**:
   - Name: `lazzat-data`
   - Mount Path: `/data`
   - Size: 1 GB

6. **"Create Web Service"** bosing

---

### 3-qadam — Tayyor! 🎉

Bir necha daqiqadan so'ng saytingiz tayyor bo'ladi:
```
https://lazzat-restoran.onrender.com
```

**Default login:**
- Login: `admin`
- Parol: `admin123`

> ⚠️ Kirgandan so'ng **Sozlamalar → Parolni o'zgartirish** bo'limidan parolni o'zgartiring!

---

## Muhim eslatmalar

- **Bepul plan** — sayt 15 daqiqa ishlatilmasa "uxlab qoladi", birinchi so'rovda 30-60 soniya kutish kerak
- **Ma'lumotlar** — `/data` diskida saqlanadi, o'chirmasa yo'qolmaydi
- **Yangilash** — kodni o'zgartirib `git push` qilsangiz, Render avtomatik yangilaydi

---

## Lokal ishlatish (test uchun)

```bash
pip install fastapi uvicorn aiosqlite pydantic
python lazzat.py
# http://localhost:8000
```

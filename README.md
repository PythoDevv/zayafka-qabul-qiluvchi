# Zayavka bot

Telegram kanal va guruhlarga kelgan zayavkalarni (join request) avtomatik qabul qiluvchi bot va Mini App.

- **Yangi zayavkalar.** Bot ularni `chat_join_request` update'i orqali oladi.
- **Eski zayavkalar.** Bot API ularni ro'yxat qilib bera olmaydi. Shuning uchun **yordamchi akkaunt** (Telethon) `messages.getChatInviteImporters` orqali ro'yxatni o'qiydi, qabul qilishni esa bot bajaradi.
- **Limit.** Har bir muvaffaqiyatli qabul limitdan 1 ta yechadi. Bekor qilingan zayavka limitdan yechilmaydi. Limit bepul beriladi: har bir referal uchun +1000 (miqdori admin paneldan o'zgartiriladi).
- **Mini App bo'limlari:** Bosh sahifa, Kanallar, Sahifam. Admin panel faqat `ADMIN_IDS`dagilarga ko'rinadi.

## Servislar (docker compose)

| servis | vazifa |
|---|---|
| `bot` | aiogram polling: /start, referal, kanal ulash, zayavkalarni saqlash |
| `api` | FastAPI `/api/v1`, Telegram initData orqali avtorizatsiya |
| `worker` | **bitta nusxa**: qabul qilish navbati, yordamchi akkaunt bilan skan, broadcast |
| `web` | nginx: React build va `/api` proxy |
| `caddy` | HTTPS (Let's Encrypt avtomatik) |
| `postgres`, `redis` | tashqariga ochilmagan |

## Serverga o'rnatish (yangi Ubuntu server)

```bash
curl -fsSL https://get.docker.com | sh          # Docker
# loyiha papkasini serverga ko'chiring (git clone yoki rsync)
cd zayavka_bot && cp .env.example .env && nano .env   # BOT_TOKEN, DOMAIN, WEBAPP_URL, ADMIN_IDS, parol
docker compose up -d --build
```

1. Domenning A-yozuvi server IP manziliga qarashi kerak. Caddy SSL sertifikatini o'zi oladi (80 va 443 portlar ochiq bo'lishi kerak).
2. BotFather sozlamalari:
   - `/setdomain` → domen;
   - Bot Settings → Configure Mini App → `https://DOMAIN/`;
   - **Allow Groups** yoqilgan bo'lishi kerak.

### Yordamchi akkaunt (eski zayavkalar uchun)
1. https://my.telegram.org → API development tools. U yerdan olingan `TG_API_ID` va `TG_API_HASH`ni `.env`ga yozing.
2. `docker compose run --rm -it worker python -m app.helper_login`. Bu buyruq telefon raqam va kodni so'raydi, oxirida `HELPER_SESSION=...` qatorini chiqaradi. O'sha qatorni `.env`ga qo'shing.
3. `docker compose up -d worker`.

Shundan keyin kanal egasi kanaliga ikki adminni qo'shadi: bot va yordamchi akkaunt. Yordamchiga faqat «Foydalanuvchi qo'shish» huquqi beriladi. Keyin ilovada «Yangilash» bosiladi.

> `HELPER_SESSION` akkauntga to'liq kirish beradi. Uni hech kimga bermang. Asosiy shaxsiy akkauntni emas, alohida (zaxira) raqamni ishlating.

## Yangilash
```bash
docker compose up -d --build   # migratsiya (migrate servisi) avtomatik bajariladi
```

## Testlar
Testlar jadvallarni **o'chirib qayta yaratadi**. Ularni faqat vaqtinchalik bazada ishga tushiring:
```bash
docker run -d --name zv-pg -e POSTGRES_USER=zayavka -e POSTGRES_PASSWORD=zayavka postgres:16-alpine
# backend image ichida, DATABASE_URL vaqtinchalik bazaga qaratilgan holda:
ALLOW_DB_WIPE=1 pytest -q tests
```

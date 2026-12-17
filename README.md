# YT Downloader | Tojjam — @MediaGrabberXBot

ربات تلگرام دانلود از یوتیوب (MP3 و ویدیو) با جستجوی لحظه‌ای اینلاین.

## امکانات
- 🔎 **جستجوی اینلاین**: تو هر چتی `@MediaGrabberXBot عبارت` → نتایج با کاور، کانال، مدت و بازدید
- 🔗 ارسال لینک (watch / shorts / youtu.be / music) یا نوشتن اسم → لیست نتایج
- 🎵 MP3 (بیت‌ریت خودکار متناسب با طول) و 🎬 ویدیو 240p تا 1080p با نمایش حجم تخمینی
- 📊 نوار پیشرفت زنده (دانلود ← پردازش ← ارسال)
- ⚡️ کش `file_id`: ویدیوی تکراری فوری ارسال می‌شه (بدون دانلود مجدد)
- 🖼 دریافت کاور با کیفیت بالا
- 🧠 دیبانس جستجوی اینلاین (به ازای هر کاراکتر درخواست الکی نمی‌زنه) + کش نتایج
- 🚦 محدودیت دانلود همزمان + یک دانلود فعال برای هر کاربر
- 📈 `/stats` برای ادمین

## راه‌اندازی

### ۱) تنظیمات BotFather (مهم برای اینلاین)
```
/setinline  ← @MediaGrabberXBot ← متن placeholder مثلا: اسم آهنگ یا ویدیو…
```

### ۲) نصب
نیازمندی‌ها: Python 3.10+ و **ffmpeg** (برای MP3 و ادغام ویدیو/صدا)

```bash
cd tojjam-bot
python -m venv .venv
source .venv/bin/activate        # ویندوز: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # و BOT_TOKEN رو داخلش بذار
python -m bot.main
```

### ۳) یا با Docker (ffmpeg و Deno داخلش هست)
```bash
cp .env.example .env   # BOT_TOKEN رو بذار
docker compose up -d --build
docker compose logs -f
```


## نکات
- **حد ۵۰ مگابایت**: ربات‌های تلگرام فقط تا 50MB آپلود می‌کنن. برای 2GB باید Local Bot API Server بالا بیاری و `TELEGRAM_API_SERVER` و `MAX_FILE_MB` رو تنظیم کنی.
- **آپدیت yt-dlp**: یوتیوب مدام عوض می‌شه. اگه دانلود خراب شد اول این رو بزن:
  `pip install -U "yt-dlp[default]"`
- نسخه‌های جدید yt-dlp برای بعضی ویدیوها به یک JS runtime مثل **Deno** نیاز دارن (تو Dockerfile نصب شده).
- خطای «not a bot» یا ویدیوی محدود سنی → فایل کوکی یوتیوب (`COOKIES_FILE`) بده.
- اگه تلگرام یا یوتیوب از سرورت بسته‌ست از `TELEGRAM_PROXY` / `YT_PROXY` استفاده کن.
- فقط محتوایی رو دانلود کن که حق‌ش رو داری (قوانین کپی‌رایت و شرایط استفاده یوتیوب).

## ساختار
```
tojjam-bot/
├── bot/
│   ├── main.py       # نقطه شروع
│   ├── handlers.py   # دستورات، جستجو، اینلاین، دانلود
│   ├── youtube.py    # جستجو/اطلاعات/دانلود با yt-dlp
│   ├── db.py         # SQLite: کاربران و کش file_id
│   ├── config.py     # خواندن .env
│   └── utils.py
├── requirements.txt
├── Dockerfile / docker-compose.yml
└── .env.example
```

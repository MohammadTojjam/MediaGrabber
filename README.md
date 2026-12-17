# MediaGrabber | Tojjam

ربات تلگرامی دانلود رسانه از یوتیوب، ساخته‌شده با پایتون.

**ربات تلگرام:** [@MediaGrabberXBot](https://t.me/MediaGrabberXBot)

## قابلیت‌ها

- دانلود رسانه از یوتیوب
- رابط کاربری تعاملی در تلگرام
- دکمه‌های تعاملی
- ذخیره اطلاعات با پایگاه داده SQLite
- پشتیبانی از Docker
- مدیریت تنظیمات با فایل محیطی

## فناوری‌های استفاده‌شده

- Python
- Telegram Bot API
- SQLite
- Docker

## نصب و راه‌اندازی

۱. دریافت پروژه:

```bash
git clone https://github.com/MohammadTojjam/MediaGrabber.git
cd MediaGrabber
```

۲. نصب وابستگی‌ها:

```bash
pip install -r requirements.txt
```

۳. ساخت فایل `.env` با استفاده از `.env.example`.

۴. قرار دادن توکن ربات تلگرام در فایل `.env`.

۵. اجرای ربات:

```bash
python -m bot.main
```

## اجرای پروژه با Docker

```bash
docker compose up -d --build
```

## نکات امنیتی

- فایل `.env` را منتشر نکنید.
- توکن ربات را در اختیار دیگران قرار ندهید.
- فایل کوکی و اطلاعات خصوصی کاربران را در گیت‌هاب قرار ندهید.

## توسعه‌دهنده

**محمد توجم**

گیت‌هاب: [MohammadTojjam](https://github.com/MohammadTojjam)

تلگرام: [MediaGrabberXBot](https://t.me/MediaGrabberXBot)

---

ساخته‌شده با Python | پروژه MediaGrabber
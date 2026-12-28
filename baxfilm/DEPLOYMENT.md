# BAXFILM

## راه‌اندازی محلی

Python 3.11 یا جدیدتر را نصب کنید و در پوشه پروژه اجرا کنید.

```sh
python -m venv .venv
python -m pip install -r requirements.txt
python main.py
```

محیط مجازی را پیش از نصب فعال کنید.

## اجرا روی سرور لینوکس

```sh
python -m pip install -r requirements-prod.txt
PORT=5000 gunicorn --worker-class gthread --threads 32 --workers 1 --bind 0.0.0.0:5000 main:app
```

فایل Procfile برای سرویس‌های سازگار با این قالب آماده است. برنامه به یک worker نیاز دارد چون وضعیت زنده اتاق‌ها در حافظه پردازش نگهداری می‌شود.

پوشه‌های `database` و `uploads` باید روی فضای پایدار و قابل نوشتن قرار بگیرند. پایگاه داده SQLite در `database/bozfilm.db` ساخته می‌شود. در اولین اجرا جداول و داده‌های اولیه ساخته می‌شوند.

تنظیمات عمومی اجرا در `.env.example` آمده‌اند. متغیر `ANIFLOW_BASE_URL` نشانی سرویس پخش انیمه را تعیین می‌کند.

## ساخت بسته

```sh
python scripts/build_deploy.py
python scripts/build_deploy.py --with-data
```

خروجی در `dist/BAXFILM-deploy.zip` قرار می‌گیرد. گزینه دوم پایگاه داده موجود و فایل‌های آپلودشده را نیز اضافه می‌کند.

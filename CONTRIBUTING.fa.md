<div dir="rtl">

<p align="left"><a href="CONTRIBUTING.md">English</a> · <strong>فارسی</strong></p>

# مشارکت در chabokan-ctl

از بهبود ابزار استقرار چابکان سپاسگزاریم. این پروژه **عمومی** و **MIT** است.

## قبل از شروع

1. [README.fa.md](README.fa.md) را بخوانید.
2. [CODE_OF_CONDUCT.fa.md](CODE_OF_CONDUCT.fa.md) را رعایت کنید.
3. **هرگز** secret commit نکنید: `.env.chabokan`، توکن Hub، رمز FTP.

## راه‌اندازی محلی

```bash
git clone https://github.com/Ali-Rashidi-80/chabokan-ctl.git
cd chabokan-ctl
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -q
```

## انتظارات PR

| انتظار | نحوه |
|--------|------|
| diff متمرکز | یک موضوع در هر PR |
| تست | برای رفتار تغییرکرده |
| lint | `ruff check src tests` |
| ایمنی | تضعیف verify FTP یا guard purge ممنوع |
| مستندات | انگلیسی پیش‌فرض؛ `.fa.md` برای فایل‌های community |

## بررسی‌های پیشنهادی

```bash
pytest -q
ruff check src tests
chabokan --help
```

## monorepo

[docs/dual-repo.md](docs/dual-repo.md) — sync اختیاری به checkout دیگر.

</div>

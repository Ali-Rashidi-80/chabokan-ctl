<div dir="rtl">

<p align="left"><a href="SECURITY.md">English</a> · <strong>فارسی</strong></p>

# سیاست امنیت

## نسخه‌های پشتیبانی‌شده

| نسخه | پشتیبانی |
|------|----------|
| **2.0.x** | بله |
| اسکریپت‌های 1.x | خیر — به بسته v2 مهاجرت کنید |

## گزارش آسیب‌پذیری

**issue عمومی** با جزئیات exploit، توکن یا رمز FTP باز نکنید.

1. [GitHub private advisory](https://github.com/Ali-Rashidi-80/chabokan-ctl/security/advisories/new) یا تماس خصوصی ([SUPPORT.fa.md](SUPPORT.fa.md)).
2. نسخه، دستور affected، impact، reproduction **بدون** secret واقعی.
3. در صورت leak توکن — فوراً اطلاع دهید.

## دامنه

**در scope:** leak credential در CLI، purge نادرست، skip/verify کاذب.

**خارج از scope:** زیرساخت Hub چابکان، DoS علیه API ثالث.

## پیش‌فرض‌های ایمن

- `credentials fetch` redact — فقط `--show-secrets` برای نمایش کامل
- `.env.chabokan` در gitignore
- تست live روی production ممنوع

</div>

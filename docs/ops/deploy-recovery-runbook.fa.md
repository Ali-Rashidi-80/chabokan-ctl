# راهنمای بازیابی deploy (FA)

راهنمای عملیاتی برای استقرار جداگانهٔ فرانت/API روی Chabokan + nginx.

> نسخهٔ انگلیسی: [`deploy-recovery-runbook.md`](./deploy-recovery-runbook.md)

---

## هدف

کوتاه نگه داشتن پنجرهٔ خطا و بازیابی تب‌های باز بدون hard refresh هنگام warmup API پس از ship.

---

## تعریف probeها

| Endpoint | معنی | استفاده |
|----------|------|---------|
| `/health` (nginx محلی) | کانتینر فرانت زنده | HEALTHCHECK Docker فرانت |
| `/api/health` | خلاصه API (ممکن است degraded) | فقط ops — **نه** gate ship |
| `/health/live` | پروسه API زنده | probe liveness اختیاری |
| `/api/ready` | DB + lock + warmup | **gate ship API** + poll بازیابی فرانت |

در toolkit (`platform/platform_profiles.py`):

- `/api/ready` — `stealth: false`، فقط کد 200 — شکست در انتظار ship
- `/api/health` — `stealth: true`، 502/503 مجاز — فقط اطلاعات doctor/monitor

---

## استقرار استاندارد

1. **Ship API** — `chabokan ship api`
2. **انتظار readiness** — toolkit روی `/api/ready` منتظر می‌ماند؛ تأیید دستی:
   `curl -fsS https://api.example.com/api/ready` → 200 و `"status":"ready"`
3. **Ship web** — `chabokan ship web` (یا `chabokan ship all` در یک batch)
4. **Smoke** — `chabokan doctor api --source both` و `chabokan doctor web`

### دلایل skip وب (همان batch)

| دلیل | اقدام |
|------|--------|
| `api_deploy_failed` | FTP/restart API را بررسی کنید؛ لاگ build Hub |
| `api_health_not_ready` | صبر کنید؛ DB/migration؛ تا `/api/ready` = 200 وب ship نکنید |

---

## Rollback

1. image/tag قبلی API؛ انتظار `/api/ready` = 200
2. artifact قبلی web در صورت تغییر bundle
3. بنر skew نسخه → یک refresh عادی

---

## علامت → اقدام

| علامت | علت محتمل | اقدام |
|-------|-----------|--------|
| بنر deploy / warmup | warmup API یا circuit باز | ۱۰–۳۰ ثانیه صبر |
| 503 `application_warming_up` | warmup / startup lock | `Retry-After`؛ API را restart نکنید |
| 502 مداوم پس از ship web | pin کهنه nginx | readiness را دوباره چک کنید؛ restart فرانت |
| بنر skew `version.json` | web جدید با تب باز | یک refresh |
| WS 1006 پس از redeploy فقط API | pin IP کهنه | restart/redeploy فرانت |
| skip وب در recap | gate API شکست خورده | جدول دلایل skip بالا |

---

## بررسی پس از deploy

- خطاهای کلاینت: `TimeoutError`, `Gateway temporarily unavailable`
- زمان ship API → اولین `/api/ready` 200
- recap `chabokan ship` باید gate سلامت API را قبل از web نشان دهد
- جدول وضعیت لایه فقط سرویس‌های batch فعلی را لیست می‌کند

---

## تأیید با toolkit

```powershell
.\scripts\run-qa.ps1
chabokan doctor api --source both
chabokan doctor web
curl -fsS https://api.example.com/api/ready
```

`api.example.com` را با `public_url` در `chabokan.project.yaml` جایگزین کنید.

---

## مرتبط

- [معماری](../architecture.md)
- [استک‌ها](../stacks.md)
- [FTP و restart](../ftp-and-restart.md)
- [دستورات](../commands.md)

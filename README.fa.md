<div dir="rtl">

# chabokan-ctl

<p align="center">
  <img src="docs/assets/chabokan-ctl-logo-3d.png" alt="لوگوی chabokan-ctl" width="160" height="160" />
</p>

<p align="center">
<a href="README.md">English</a> · <strong>فارسی</strong>
</p>

[![CI](https://github.com/Ali-Rashidi-80/chabokan-ctl/actions/workflows/ci.yml/badge.svg)](https://github.com/Ali-Rashidi-80/chabokan-ctl/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-2.0.6-informational.svg)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-338%20unit-22C55E.svg)](tests/)

> **ابزار استقرار عمومی برای PaaS [چابکان](https://chabokan.net)** — بسته‌بندی/استیج → FTP (مانیفست) → ری‌استارت فقط در صورت تغییر محتوا → لاگ Hub → سلامت HTTP. رابط CLI انگلیسی. نام پروژه، سرویس‌های Hub و مقصد FTP فقط از **فایل** `chabokan.project.yaml` و env شما خوانده می‌شود — هیچ نام مشتری خاصی در کد پیش‌فرض نیست.

**پیوندهای سریع:** [شروع سریع](#شروع-سریع) · [پیکربندی](#پیکربندی) · [دستورات](#دستورات) · [دفاع در برابر ری‌استارت کاذب](#دفاع-در-برابر-ری‌استارت-کاذب) · [معماری](#معماری) · [مستندات](docs/README.md) · [English](README.md) · [مشارکت](CONTRIBUTING.fa.md) · [امنیت](SECURITY.fa.md) · [مجوز](#مجوز)

---

## چیست؟

**chabokan-ctl** یک CLI پایتون در سطح production (به‌همراه منوی Tk اختیاری) برای تیم‌هایی است که روی **چابکان** (PaaS ایرانی) استقرار می‌کنند. بخش‌های تکراری و خطاپذیر همگام‌سازی FTP، فراخوانی Hub API، تحلیل لاگ، دید هزینه و بررسی سلامت را در یک جریان Rich یکپارچه می‌کند.

```text
stage/package → FTP (manifest) → content-only restart → Hub logs → HTTP health
```

برای توسعه‌دهندگانی که به **استقرار تکرارپذیر**، **جلوگیری از ری‌استارت کاذب** و **اعتبارسنجی صادقانه FTP** نیاز دارند — نه یک اسکریپت bash که با هر لمس متادیتا ری‌استارت می‌زند.

ایجاد: **علی رشیدی**. ابزار MIT عمومی، سخت‌گیرانه‌شده از جریان‌های استقرار production روی Chabokan PaaS.

---

## فهرست مطالب

- [چرا chabokan-ctl](#چرا-chabokan-ctl)
- [قابلیت‌ها](#قابلیت‌ها)
- [معماری](#معماری)
- [خط لوله ship](#خط-لوله-ship)
- [ساختار مخزن](#ساختار-مخزن)
- [پیش‌نیازها](#پیش‌نیازها)
- [شروع سریع](#شروع-سریع)
- [نصب](#نصب)
- [پیکربندی](#پیکربندی)
- [دستورات](#دستورات)
- [دفاع در برابر ری‌استارت کاذب](#دفاع-در-برابر-ری‌استارت-کاذب)
- [تست](#تست)
- [نقشه مستندات](#نقشه-مستندات)
- [سوالات متداول](#سوالات-متداول)
- [عیب‌یابی](#عیب‌یابی)
- [امنیت](#امنیت)
- [مشارکت](#مشارکت)
- [مجوز](#مجوز)
- [تماس](#تماس)

---

## چرا chabokan-ctl

| درد روی چابکان | راه‌حل chabokan-ctl |
|----------------|---------------------|
| FTP دستی + ری‌استارت از پنل | `chabokan ship all` — آپلود مرحله‌ای، verify، ری‌استارت مشروط |
| ری‌استارت با تغییر timestamp در `PACKAGE.txt` | مانیفست fingerprint پایدار + سیاست ری‌استارت **فقط محتوا** |
| «۰ آپلود / N رد» ولی remote کهنه | verify با RETR-MD5؛ مانیفست فقط hint است، نه مرجع skip |
| orphan purge که uploads/logs را می‌زند | نرمال‌سازی مسیر + guard حذف انبوه (≥۵۰٪ abort) |
| لاگ Hub بعد از ری‌استارت ناپدید | `chabokan file-logs` از FTP دائمی `logs/` |
| خطای مبهم deploy | audit پیش از deploy، جدول post-deploy، doctor |
| به‌هم‌ریختگی فارسی در ترمینال ویندوز | `rtl-probe` اختیاری؛ UI محصول انگلیسی به‌صورت پیش‌فرض |

---

## قابلیت‌ها

| حوزه | امکانات |
|------|---------|
| **Ship / deploy** | استیج، MD5 موازی، آپلود/رد FTP، verify، سیاست ری‌استارت، gate `/api/ready`، skip ایمن وب |
| **Hub API (v1.3.0)** | احراز هویت `Authorization: Bearer` (توکن‌های `hub_*` با فالبک `Token` قدیمی)، آدرس رسمی `https://hub.chabokan.net/api/v1` و فالبک `hub.cloudiva.net/api/v1`، لاگ/شروع/توقف/ری‌استارت/تغییر منابع (`services resize`)، دیپلوی zip (`deploy-api`)، اتصال/حذف دامنه (`domain connect|remove`)، بررسی کد تخفیف (`coupon check`)، مدیریت کامل VPS (`vps *`)، دریافت credentials و هزینه — نیازمند `--yes` برای عملیات هزینه‌دار/مخرب |
| **FTP** | ایندکس MLSD، RETR موازی، orphan purge با guard ایمنی، preserve prefixes |
| **لاگ** | audit پیش از deploy، تحلیل post-deploy، pull file-logs پایدار |
| **Health** | probeهای stack-aware (`python-fastapi`, `nginx-static`, `nextjs`, …) |
| **CLI UX** | Typer + rich-click، `--plain` / `--json`، usage-assist برای اشتباهات رایج |
| **منو / GUI** | `chabokan menu` (Tk در ویندوز)، دیالوگ نتیجه پس از doctor/ship |
| **ایمنی** | تست‌های ماتریس atomic safety، contract برای پایداری `PACKAGE.txt` |
| **آزمایش RTL** | `rtl-probe` برای آزمایش نمایش فارسی در ترمینال (نه UI محصول) |

---

## معماری

نقشهٔ سطح‌بالای ماژول‌ها (جزئیات: [docs/architecture.md](docs/architecture.md)):

```text
cli/     Typer + rich-click entrypoint
core/    config, credentials, API client, project YAML
ftp/     FTP client + restart_policy
ship/    pipeline, staging
logs/    build_state, analysis, display
ui/      console, theme, stylekit, RTL, menu
health/  parallel HTTP probes
billing/ wallet / cost helpers
platform/ stack profiles
```

```mermaid
flowchart TB
  subgraph cli [لایه CLI]
    TY[Typer / rich-click]
    MENU[منوی Tk اختیاری]
  end

  subgraph core [هسته]
    CFG[chabokan.project.yaml]
    ENV[.env.chabokan secrets]
    API[کلاینت Hub API]
  end

  subgraph ship [خط لوله ship]
    STG[Stage / package]
    FTP[همگام FTP + verify]
    RST[سیاست ری‌استارت]
    HLTH[Health probes]
  end

  subgraph obs [مشاهده‌پذیری]
    LOGS[تحلیل لاگ]
    DOC[Doctor / monitor]
    BILL[جدول هزینه]
  end

  TY --> CFG
  TY --> ENV
  TY --> STG
  STG --> FTP
  FTP --> RST
  RST --> API
  API --> LOGS
  LOGS --> DOC
  API --> BILL
  RST --> HLTH
  MENU --> TY
```

`REPO_ROOT` با پیمایش والدین تا یافتن `chabokan.project.yaml` (یا `chabokan.project.example.yaml`) تشخیص داده می‌شود. از مخزن اپلیکیشن، چیدمان monorepo (`packages/`)، یا این checkout مستقل کار می‌کند.

---

## خط لوله ship

جریان end-to-end برای `chabokan ship all`:

```mermaid
sequenceDiagram
  participant Dev as توسعه‌دهنده
  participant CTL as chabokan-ctl
  participant Stage as استیج محلی
  participant FTP as FTP چابکان
  participant Hub as Hub API چابکان
  participant App as سرویس در حال اجرا

  Dev->>CTL: chabokan ship all
  CTL->>Stage: stage_service (package tree)
  CTL->>FTP: classify + upload changed files
  CTL->>FTP: RETR-MD5 verify (skip authority)
  alt محتوا تغییر کرد
    CTL->>Hub: restart service
    CTL->>Hub: tail build/runtime logs
    CTL->>App: HTTP health wait
  else فقط متادیتا
    CTL-->>Dev: Restart skipped — metadata only
  end
  CTL-->>Dev: خلاصه deploy + cost/wallet (اختیاری)
```

سه لایه دفاع **PACKAGE.txt** (جزئیات: [docs/ftp-and-restart.md](docs/ftp-and-restart.md)):

1. **محتوای پایدار** — `Content-Fingerprint` از path+size مرتب‌شده؛ بدون timestamp `Generated:`.
2. **UTF-8 بدون BOM** — PowerShell نباید `EF BB BF` بنویسد.
3. **رد + ری‌استارت محتوا** — `ftp_skip_paths` پیش‌فرض شامل `PACKAGE.txt`؛ basenameهای متادیتا در تصمیم restart نادیده گرفته می‌شوند.

### استقرار تفکیکی (API + web) — v2.0.6+

وقتی API و فرانت سرویس‌های جدا در چابکان هستند:

```text
chabokan ship api  →  GET /api/ready = 200  →  chabokan ship web
```

`web_ship_blocked_by_api()` در همان batch وب را skip می‌کند اگر deploy API شکست خورده یا
`/api/ready` عبور نکرده (`api_deploy_failed` / `api_health_not_ready`).
`/api/health` فقط اطلاعات ops (stealth) است — gate ship نیست.

راهنمای ops: [deploy-recovery-runbook.fa.md](docs/ops/deploy-recovery-runbook.fa.md) · [EN](docs/ops/deploy-recovery-runbook.md)

---

## ساختار مخزن

```text
chabokan-ctl/
├── src/chabokan_ctl/     # بستهٔ پایتون (۵۹ ماژول)
├── tests/                # ۲۸۷ تست unit/contract (+ ۲ live opt-in)
├── docs/                 # MkDocs + نقشه README
├── scripts/              # chabokan.ps1 کمک‌ور ویندوز
├── chabokan.project.yaml # پروفایل dev/test (myapp عمومی)
├── chabokan.project.example.yaml
├── pyproject.toml        # Hatchling، entry point chabokan
├── mkdocs.yml
└── .github/workflows/    # CI (pytest, ruff, build)
```

---

## پیش‌نیازها

| مورد | توضیح |
|------|-------|
| Python **3.11+** | 3.12 در ماتریس CI پشتیبانی می‌شود |
| حساب Hub چابکان | توکن API + credentials FTP هر سرویس |
| مخزن اپلیکیشن | درخت deployable (Docker / static / FastAPI و غیره) |
| ویندوز (اختیاری) | منوی Tk + `scripts/chabokan.ps1` با UTF-8 |

---

## شروع سریع

```bash
git clone https://github.com/Ali-Rashidi-80/chabokan-ctl.git
cd chabokan-ctl
pip install -e ".[dev]"
chabokan --help
```

اتصال به مخزن اپلیکیشن:

```bash
cp chabokan.project.example.yaml /path/to/your-app/chabokan.project.yaml
# ویرایش سرویس‌ها، URLها، ریشه‌های FTP
cp .env.chabokan.example /path/to/your-app/.env.chabokan
# پر کردن secrets CHABOKAN_* (gitignore .env.chabokan)
cd /path/to/your-app
chabokan preflight all
chabokan ship all
```

---

## نصب

```bash
pip install -e .
# یا از PyPI (پس از انتشار):
# pip install chabokan-ctl
chabokan --help
```

کمک‌ور ویندوز (اختیاری، UTF-8):

```powershell
.\scripts\chabokan.ps1 --help
```

---

## پیکربندی

1. [`chabokan.project.example.yaml`](chabokan.project.example.yaml) را در **ریشه مخزن اپلیکیشن** به
   `chabokan.project.yaml` کپی کنید.
   برای هر نوع stack چابکان (Python، Node، PHP، DB، MinIO، …) مرجع کامل
   [`chabokan.project.yaml`](chabokan.project.yaml) در این مخزن را ببینید.
2. `.env.chabokan` (gitignored) با `CHABOKAN_API_TOKEN` و متغیرهای FTP بسازید.
3. `chabokan preflight all` را اجرا کنید.

کلیدهای env نمونه (از [`.env.chabokan.example`](.env.chabokan.example)):

```env
CHABOKAN_API_TOKEN=...
CHABOKAN_API_FTP_HOST=...
CHABOKAN_API_FTP_USER=...
CHABOKAN_API_FTP_PASS=...
CHABOKAN_WEB_FTP_HOST=...
CHABOKAN_WEB_FTP_USER=...
CHABOKAN_WEB_FTP_PASS=...
```

دریافت credentials از Hub (پیش‌فرض redact):

```bash
chabokan credentials fetch my-wp-service
chabokan credentials fetch my-wp-service --show-secrets  # فقط آگاهانه
```

---

## دستورات

| دستور | هدف |
|---|---|
| `chabokan menu` | راهنمای تعاملی |
| `chabokan ship all` | خط لوله کامل |
| `chabokan doctor api` | لاگ + HTTP |
| `chabokan file-logs api` | لاگ پایدار FTP |
| `chabokan monitor` | هزینه + سلامت |
| `chabokan rtl-probe` | آزمایش RTL ترمینال (اختیاری) |

گروه‌های گسترده (جزئیات: [docs/commands.md](docs/commands.md)):

| گروه | نمونه‌ها |
|---|---|
| menu (help) | `chabokan menu`, `chabokan menu ship`, `chabokan menu --no-gui` |
| ship / deploy | `chabokan ship all`, `chabokan deploy web --wait` |
| preflight / audit | `chabokan preflight all`, `chabokan predeploy-audit` |
| service | `chabokan service logs api --tail 80`, `chabokan services list` |
| credentials | `chabokan credentials fetch wp` |
| ftp | `chabokan ftp test web`, `chabokan ftp sync api` |
| doctor | `chabokan doctor all`, `chabokan doctor api --source both` |
| cost / monitor | `chabokan cost`, `chabokan monitor` |
| package | `chabokan package web --no-zip` |

**پرچم‌های سراسری:** `--plain`, `--rtl auto|shaped|visual|on|off`, `--json`, `--gui/--no-gui`, `--env-file`, `--verbose`.

---

## دفاع در برابر ری‌استارت کاذب

`PACKAGE.txt` پایدار (بدون timestamp)، UTF-8 بدون BOM، ری‌استارت فقط وقتی مسیرهای **محتوا**
تغییر کرده‌اند. در sync فقط متادیتا:

```text
Restart skipped — metadata only
```

وقتی فقط متادیتا آپلود می‌شود، خط `Restarting …` چاپ نمی‌شود.

وقتی محتوای FTP تغییر نکرده اما rebuild Docker لازم است:

```bash
chabokan ship api --force-restart
```

سیاست کامل: [docs/ftp-and-restart.md](docs/ftp-and-restart.md).

---

## تست

```bash
pip install -e ".[dev]"
pytest -q
ruff check src tests
black --check src tests
isort --check-only src tests
mypy src/chabokan_ctl
python -m compileall -q src tests
```

یک‌جا در ویندوز (مطابق CI):

```powershell
.\scripts\run-qa.ps1
```

| مجموعه | تعداد | یادداشت |
|--------|-------|---------|
| Unit + contract | **287** | CI پیش‌فرض؛ بدون شبکه |
| Skipped live | 2 | Hub/FTP opt-in |
| Live Hub | opt-in | `CHABOKAN_LIVE_TESTS=1` — **فقط** پروژهٔ non-production |

دستورات smoke (از [ACCEPTANCE.md](ACCEPTANCE.md)):

```text
chabokan --help
chabokan menu --no-gui
chabokan rtl-probe --json-out
```

---

## نقشه مستندات

| سند | توضیح |
|-----|-------|
| [docs/README.md](docs/README.md) | فهرست مستندات |
| [docs/getting-started.md](docs/getting-started.md) | راه‌اندازی اولیه |
| [docs/architecture.md](docs/architecture.md) | نقشه ماژول‌ها |
| [docs/commands.md](docs/commands.md) | مرجع دستورات |
| [docs/ftp-and-restart.md](docs/ftp-and-restart.md) | verify FTP + سیاست restart |
| [docs/gui-and-menu.md](docs/gui-and-menu.md) | منوی Tk + دیالوگ‌ها |
| [docs/i18n-persian.md](docs/i18n-persian.md) | یادداشت‌های RTL probe |
| [docs/stacks.md](docs/stacks.md) | پروفایل‌های stack |
| [docs/ops/deploy-recovery-runbook.md](docs/ops/deploy-recovery-runbook.md) | ops استقرار تفکیکی (EN) |
| [docs/ops/deploy-recovery-runbook.fa.md](docs/ops/deploy-recovery-runbook.fa.md) | راهنمای بازیابی deploy (FA) |
| [docs/migration-v2.md](docs/migration-v2.md) | اسکریپت v1 → بسته v2 |
| [CHANGELOG.md](CHANGELOG.md) | تاریخچه نسخه |
| [ACCEPTANCE.md](ACCEPTANCE.md) | تعریف «تمام‌شده» |

ساخت سایت MkDocs محلی:

```bash
pip install -e ".[dev]"
mkdocs serve
```

---

## سوالات متداول

**به یک پروژهٔ مشتری خاص وابسته است؟**  
خیر. از v2.0.5+ سرویس‌ها فقط از YAML شما بارگذاری می‌شوند. هیچ tenant یا نام سرویس hard-code نیست.

**چرا UI انگلیسی است؟**  
FA/EN مخلوط در ستون‌های help Click مرز جعبه‌های BiDi را در Windows Terminal می‌شکند. فارسی از طریق `rtl-probe` برای آزمایش ترمینال در دسترس است.

**از monorepo قابل استفاده است؟**  
بله. با `pip install -e packages/chabokan-ctl` نصب کنید و `chabokan.project.yaml` را در ریشه monorepo قرار دهید. برای mirror اختیاری: [docs/dual-repo.md](docs/dual-repo.md).

**آیا ship همیشه restart می‌زند؟**  
فقط وقتی **محتوای** FTP تغییر کرده (با RETR-MD5 اثبات شده). آپلود فقط متادیتا restart را skip می‌کند.

---

## عیب‌یابی

| علامت | علت محتمل | راه‌حل |
|-------|-----------|--------|
| `Missing .env.chabokan` | فایل secrets ساخته نشده | از `.env.chabokan.example` کپی و پر کنید |
| `Restart skipped — metadata only` | فقط PACKAGE/manifest عوض شده | طبیعی است؛ در صورت نیاز rebuild image: `--force-restart` |
| شکست verify FTP پس از purge | ناهماهنگی نرمال‌سازی مسیر (نسخه‌های قدیم) | ارتقا به ≥2.0.2؛ preserve prefixes را چک کنید |
| به‌هم‌ریختگی فارسی در ترمینال | استراتژی RTL نادرست | `chabokan rtl-probe`؛ `CHABOKAN_RTL=logical` |
| ردیف خالی در `--help` | rich-click قدیمی | ارتقا به نسخه ≥2.0.4 |

---

## امنیت

- **هرگز** `.env.chabokan`، توکن production یا رمز FTP را commit نکنید.
- `credentials fetch` secrets را **redact** می‌کند مگر `--show-secrets` صریح باشد.
- آسیب‌پذیری را طبق [SECURITY.fa.md](SECURITY.fa.md) گزارش دهید — جزئیات exploit در issue عمومی ننویسید.

---

## مشارکت

[CONTRIBUTING.fa.md](CONTRIBUTING.fa.md) و [docs/contributing.md](docs/contributing.md). PR برای رفع bug، مستندات و بهبود ایمنی خوش‌آمد است. تست ship زنده باید روی پروژه sandbox جداگانه باشد.

---

## مجوز

MIT — [LICENSE](LICENSE).

---

## تماس

- **GitHub:** [Ali-Rashidi-80/chabokan-ctl](https://github.com/Ali-Rashidi-80/chabokan-ctl)
- **Issues:** [github.com/Ali-Rashidi-80/chabokan-ctl/issues](https://github.com/Ali-Rashidi-80/chabokan-ctl/issues)
- **پشتیبانی:** [SUPPORT.fa.md](SUPPORT.fa.md)

</div>

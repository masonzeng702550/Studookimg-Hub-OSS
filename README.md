# Studookimg-Hub-OSS

> **Studookimg** = **Stu**dy + r**oo**m + boo**k**ing + stud**i**o — a portmanteau for the kind of
> space this tool helps you manage. The `-Hub-OSS` suffix marks this as the open-source hub edition.
>
> **Studookimg** 取自 **Stu**dy（自習）+ r**oo**m（教室）+ boo**k**ing（預約）+ stud**i**o（工作室）
> 四字組合；`-Hub-OSS` 後綴代表「中央管理樞紐」的開源版本。

A self-hosted study-room reservation system built with Flask, deployable to Vercel.
Users book rooms via Google sign-in; staff manage availability, check-ins, and audit logs.

一套可自架的自習室／教室預約系統，使用 Flask 開發、可一鍵部署至 Vercel。
使用者透過 Google 帳號登入預約教室，管理員可控管時段、報到狀態與審計紀錄。

> Originally written for a single campus, this project has been generalized for any organization
> (school, co-working space, library) that wants a lightweight room-booking system without
> SaaS lock-in. Configure rooms, time slots, and the allowed email domain via environment
> variables — no code changes needed.
>
> 本專案最初為單一校園撰寫，現已通用化，適用於任何組織（學校、共同工作空間、圖書館等）
> 想要一套輕量、不被 SaaS 綁定的教室預約系統。教室、時段、可登入網域全部透過環境變數設定，
> 無需改動程式碼。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11+-blue)
![Flask](https://img.shields.io/badge/flask-3.x-grey)

📖 **跳到中文說明：** [功能特色](#功能特色) · [快速開始](#快速開始) · [環境設定](#環境設定) · [部署](#部署) · [安全性](#安全性)

---

## Features

### For end users
- Browse this week and next week's room availability at a glance
- One-click booking with conflict prevention (one slot per user at a time)
- "Quiet mode" toggle for distraction-free study
- Save changes in batch — bookings and cancellations apply atomically
- QR-code check-in with rotating one-time tokens
- Optional check-out photo for room-condition audit

### For staff
- Month calendar view with month-to-month navigation
- Per-room slot toggles (open / closed / locked) with bulk operations
- Three-tier role model: `admin` / `teacher` / `student`
- Account management page (admin only) to promote / demote roles
- Full audit log (login, booking, cancellation, slot toggles)

### Integrations (all optional)
- **Google OAuth 2.0** sign-in
- **Cloudflare Turnstile** human verification on the login page
- **Google Calendar** sync — bookings are mirrored as calendar events
- **ICS feed** — per-user subscription URL for any calendar app
- **Web Push** notifications (start / end reminders, no-show alerts)

---

## Tech stack

| Layer    | Choice                                     |
|----------|--------------------------------------------|
| Backend  | Python 3.11+, Flask 3                      |
| Database | SQLAlchemy (SQLite by default, Postgres in prod) |
| Frontend | Server-rendered Jinja2 + Tailwind + vanilla JS |
| Auth     | Authlib (Google OAuth) + Flask-Login       |
| Deploy   | Vercel Serverless Functions (or any WSGI host) |

---

## Quick start

```bash
git clone https://github.com/<you>/Studookimg-Hub-OSS.git
cd Studookimg-Hub-OSS

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env — at minimum set SECRET_KEY, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET.
# Leave DATABASE_URL blank to use SQLite for local development.

python run.py
# → http://localhost:8080
```

On first boot the DB is auto-created and seeded with 8 example rooms
(`Room A` … `Room H`) and 9 default time slots. Edit
[`app/seed.py`](app/seed.py) to match your venue.

---

## Configuration

All runtime settings come from environment variables. See [`.env.example`](.env.example) for
the full list. The minimum to run is:

| Variable               | Required | Purpose                                                |
|------------------------|----------|--------------------------------------------------------|
| `SECRET_KEY`           | yes      | Flask session signing key                              |
| `GOOGLE_CLIENT_ID`     | yes      | OAuth 2.0 client ID                                    |
| `GOOGLE_CLIENT_SECRET` | yes      | OAuth 2.0 client secret                                |
| `DATABASE_URL`         | no       | SQLAlchemy URL (defaults to local SQLite)              |
| `ALLOWED_EMAIL_DOMAIN` | no       | Restrict sign-in to one domain, e.g. `your-org.com`    |
| `ADMIN_EMAILS`         | no       | Comma-separated list auto-promoted to `admin`          |
| `TURNSTILE_SECRET_KEY` | no       | Enables CAPTCHA on login if set                        |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` | no | Enables Web Push notifications        |
| `CRON_SECRET`          | no       | Bearer-token guard for `/api/cron/notify`              |

### Google Cloud setup

1. Create an OAuth 2.0 Client ID in [Google Cloud Console](https://console.cloud.google.com/apis/credentials).
2. Add authorized redirect URIs:
   - `https://your-deployment.example.com/auth/callback`
   - `http://localhost:8080/auth/callback` (for local dev)
3. Enable the **Google Calendar API** if you want booking → calendar sync.

---

## Deployment

### Vercel

1. Fork or import this repo into Vercel.
2. Add a Postgres database (Vercel Storage → Neon, or any hosted PG).
3. Set the environment variables above in your Project Settings.
4. Deploy.

The Flask app is mounted by [`api/index.py`](api/index.py) per Vercel's Python runtime
contract; routes are mapped through [`vercel.json`](vercel.json).

### Cron for push notifications

Vercel Hobby caps cron at one invocation per day. To fire `/api/cron/notify` every minute,
use a free external scheduler such as [cron-job.org](https://cron-job.org).
See [`docs/setup-cron.md`](docs/setup-cron.md) for the recipe.

### Anywhere else

It's a normal WSGI app — `from app import create_app; app = create_app()`. Run under
gunicorn, uwsgi, or your platform of choice. SQLite works for single-process
deployments; use Postgres for anything serious.

---

## Project layout

```
.
├── api/index.py           # Vercel entrypoint (wraps create_app)
├── app/
│   ├── __init__.py        # App factory + lightweight migrations
│   ├── auth.py            # Google OAuth + Turnstile
│   ├── gcal.py            # Google Calendar API helpers
│   ├── models.py          # SQLAlchemy models
│   ├── seed.py            # First-run rooms + time slots (edit this!)
│   ├── routes/
│   │   ├── admin.py       # Staff dashboard + account management
│   │   ├── student.py     # Booking endpoints for end users
│   │   ├── checkin.py     # QR check-in flow
│   │   ├── calendar.py    # ICS feed
│   │   └── push.py        # Web Push subscriptions + cron
│   ├── static/            # CSS, service worker, push glue
│   └── templates/         # Jinja2 templates
├── docs/setup-cron.md
├── requirements.txt
├── vercel.json
└── run.py                 # Local dev server
```

---

## Security notes

- QR check-in tokens are 32 bytes of `secrets.token_urlsafe`, one-time-use, expiring after 60s.
- Device kiosks use `werkzeug.security` password hashing + bearer-token sessions.
- No application-level secrets are committed; everything sensitive comes from `.env`.
- Web Push uses standard VAPID; keys are user-supplied.
- If you fork this repo, **rotate any keys** in your `.env` before going live.

Found a security issue? Please open a private security advisory on GitHub rather than
filing a public issue.

---

## Contributing

PRs welcome. Please:

1. Open an issue first for non-trivial changes.
2. Keep code style consistent (PEP 8 for Python; no formatter is enforced).
3. Avoid adding new top-level dependencies unless they pull their weight.

---

## License

[MIT](LICENSE) — do what you like, just keep the copyright notice.

---

# 中文說明

## 功能特色

### 一般使用者
- 一目了然瀏覽本週與下週所有教室的可借用時段
- 一鍵預約，自動防止衝突（同一時段每人只能借一間）
- 可切換「勿擾模式」標記，避免他人打擾
- 批次儲存：新增與取消同步生效
- QR Code 報到，採用一次性、會自動輪換的隨機 Token
- 可選擇報離時上傳照片（用於空間管理稽核）

### 教師 / 管理員
- 月曆檢視，可跨月切換
- 每間教室、每時段獨立開關（開放／關閉／鎖定），支援批次操作
- 三層角色：`admin`（管理員）／ `teacher`（教師）／ `student`（學生）
- 管理員可至「帳號管理」頁面變更任何使用者的角色
- 完整操作紀錄（登入、預約、取消、時段開關）

### 整合（皆為選配）
- **Google OAuth 2.0** 登入
- **Cloudflare Turnstile** 登入頁人機驗證
- **Google Calendar** 同步——預約即時寫入個人行事曆
- **ICS 訂閱**——每位使用者一組訂閱網址
- **Web Push** 推播（開始／結束前 5 分鐘提醒、未報到通知）

---

## 技術棧

| 層級     | 採用                                               |
|----------|----------------------------------------------------|
| 後端     | Python 3.11+、Flask 3                              |
| 資料庫   | SQLAlchemy（預設 SQLite，正式環境建議 PostgreSQL） |
| 前端     | Jinja2 伺服端渲染 + Tailwind CSS + 原生 JavaScript |
| 認證     | Authlib（Google OAuth）+ Flask-Login               |
| 部署     | Vercel Serverless Functions（或任何 WSGI 主機）    |

---

## 快速開始

```bash
git clone https://github.com/<你的帳號>/Studookimg-Hub-OSS.git
cd Studookimg-Hub-OSS

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# 編輯 .env：至少要填 SECRET_KEY、GOOGLE_CLIENT_ID、GOOGLE_CLIENT_SECRET
# DATABASE_URL 留空即可，本地會使用 SQLite

python run.py
# → http://localhost:8080
```

首次啟動會自動建立資料庫，並預先放入 8 間範例教室（`Room A` … `Room H`）與
9 個預設時段。請編輯 [`app/seed.py`](app/seed.py) 套用你實際的教室與時段。

---

## 環境設定

所有設定皆透過環境變數提供，完整清單請見 [`.env.example`](.env.example)。最低必要：

| 變數                                     | 必填 | 用途                                              |
|------------------------------------------|------|---------------------------------------------------|
| `SECRET_KEY`                             | 是   | Flask session 簽章金鑰                            |
| `GOOGLE_CLIENT_ID`                       | 是   | OAuth 2.0 用戶端 ID                               |
| `GOOGLE_CLIENT_SECRET`                   | 是   | OAuth 2.0 用戶端密碼                              |
| `DATABASE_URL`                           | 否   | SQLAlchemy 連線字串（預設使用本地 SQLite）        |
| `ALLOWED_EMAIL_DOMAIN`                   | 否   | 限制登入網域（例如 `your-org.com`），留空 = 不限 |
| `ADMIN_EMAILS`                           | 否   | 逗號分隔的 email 清單，首次登入自動授予 admin    |
| `TURNSTILE_SECRET_KEY`                   | 否   | 設定後啟用登入頁人機驗證                          |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` | 否   | 設定後啟用 Web Push 推播                          |
| `CRON_SECRET`                            | 否   | `/api/cron/notify` 的 Bearer Token 防護           |

### Google Cloud 設定

1. 至 [Google Cloud Console](https://console.cloud.google.com/apis/credentials) 建立 OAuth 2.0 用戶端 ID。
2. 已授權的重新導向 URI 加入：
   - `https://你的網域.example.com/auth/callback`
   - `http://localhost:8080/auth/callback`（本地開發用）
3. 若需要預約自動寫入行事曆，請啟用 **Google Calendar API**。

---

## 部署

### Vercel

1. 將此 Repo Fork 或匯入 Vercel
2. 新增 Postgres 資料庫（Vercel Storage → Neon，或任何託管 PG）
3. 在 Project Settings 設定上述環境變數
4. 部署

Flask app 透過 [`api/index.py`](api/index.py) 掛載到 Vercel 的 Python Runtime，路由設定於 [`vercel.json`](vercel.json)。

### 推播 Cron

Vercel Hobby 方案的 Cron 每日僅能觸發一次。要讓 `/api/cron/notify` 每分鐘執行，請使用免費外部排程服務（例如 [cron-job.org](https://cron-job.org)）。詳細設定請見 [`docs/setup-cron.md`](docs/setup-cron.md)。

### 自架在其他平台

這是標準的 WSGI 應用——`from app import create_app; app = create_app()`，可用 gunicorn、uwsgi 或任何 Python 服務商運行。SQLite 適合單一 process 部署；多 worker 或多區域請改用 Postgres。

---

## 安全性

- QR 報到 Token 採 `secrets.token_urlsafe(32)` 隨機產生，一次性，60 秒後失效
- 報到裝置使用 `werkzeug.security` 雜湊密碼 + Bearer Token Session
- 程式碼內不含任何 Secret，所有敏感資訊都從 `.env` 讀取
- Web Push 採標準 VAPID，金鑰由使用者自行產生
- 若你 fork 本 Repo，請務必**重新產生所有金鑰**再部署

若發現安全性問題，請至 GitHub 開立 **Private Security Advisory**，請勿在公開 Issue 中揭露。

---

## 貢獻

歡迎 PR。請：

1. 重大變更請先開 Issue 討論
2. 維持程式風格一致（Python 遵循 PEP 8，未強制使用 formatter）
3. 新增頂層依賴前請評估必要性

---

## 授權

[MIT](LICENSE) — 自由使用，請保留版權宣告。

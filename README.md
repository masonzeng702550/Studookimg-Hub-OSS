# Studookimg-Hub-OSS

> **Studookimg** = **Stu**dy + r**oo**m + boo**k**ing + stud**i**o — a portmanteau for the kind of
> space this tool helps you manage. The `-Hub-OSS` suffix marks this as the open-source hub edition.

A self-hosted study-room reservation system built with Flask, deployable to Vercel.
Users book rooms via Google sign-in; staff manage availability, check-ins, and audit logs.

> Originally written for a single campus, this project has been generalized for any organization
> (school, co-working space, library) that wants a lightweight room-booking system without
> SaaS lock-in. Configure rooms, time slots, and the allowed email domain via environment
> variables — no code changes needed.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11+-blue)
![Flask](https://img.shields.io/badge/flask-3.x-grey)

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

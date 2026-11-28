# Warehouse Management System — API

Django 5.2 LTS + Django REST Framework backend for the 5×5 automated warehouse system.

## Supported Runtime

- Python **3.12**
- Django **5.2 LTS**

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Configure environment variables (copy `.env.example` to `.env.local` or export in your shell):

- `DJANGO_SECRET_KEY`: Secret key for signing tokens/sessions (required in hosted deployments with `DATABASE_URL`; locally falls back to an ephemeral key when unset).
- `DJANGO_DEBUG`: Set to `1` for debug mode (defaults to `False`).
- `DJANGO_ALLOWED_HOSTS`: Comma-separated allowed hosts (default `127.0.0.1,localhost`).
- `CORS_ALLOWED_ORIGINS`: Comma-separated allowed UI origins.
- `SQLITE_PATH`: Path to local SQLite database file (default `db.sqlite3`).
- `DATABASE_URL`: PostgreSQL connection string for hosted environments; overrides `SQLITE_PATH` when set.
- `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD`
- `EVAL_AUDITOR_USERNAME`, `EVAL_AUDITOR_PASSWORD`
- `EVAL_TECHNICIAN_USERNAME`, `EVAL_TECHNICIAN_PASSWORD`

## Migrate, Seed, and Run

```bash
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

## Implemented Endpoints

- `GET /health/` — unauthenticated readiness check returning `{"status": "ok", "database": "ok"}`.
- `POST /api/auth/login/` — SimpleJWT login returning `{access, refresh, user: {id, username, role}}`.
- `POST /api/auth/refresh/` — SimpleJWT refresh returning `{access}`.
- `GET /api/auth/me/` — authenticated user identity `{id, username, role}`.
- `GET/POST /api/users/` — admin-only user listing and creation (`auditor` or `technician` only).
- `GET/PATCH /api/users/<id>/` — admin-only user retrieval and `role` / `is_active` updates (blocks self-modification and deactivating/demoting the last active admin).
- `POST /api/users/<id>/set-password/` — admin-only password reset enforcing min 12 chars, no whitespace, and Django password validators.

## Tests

```bash
python manage.py test
```

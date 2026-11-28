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

## Endpoints

| Method & Path | Access | Description |
| --- | --- | --- |
| `GET /health/` | Public | Unauthenticated readiness check (`{"status": "ok", "database": "ok"}`). |
| `POST /api/auth/login/` | Public | SimpleJWT login returning `{access, refresh, user: {id, username, role}}`. |
| `POST /api/auth/refresh/` | Public | SimpleJWT refresh returning `{access}` (rejects deactivated users). |
| `GET /api/auth/me/` | Any authenticated | Current active user `{id, username, role}`. |
| `GET /api/locations/` | Any authenticated | All 25 grid locations (`A1..E5`) with inline stored `pallet` or `null`. |
| `GET /api/pallets/?status=stored\|unloaded` | Any authenticated | List pallets, optionally filtered by `status`. |
| `GET /api/pallets/<id>/` | Any authenticated | Retrieve a single pallet record. |
| `POST /api/operations/load/` | Technician / Admin | Atomically load a pallet into a free storage bay (`201`, `{location, pallet}`). |
| `POST /api/operations/unload/` | Technician / Admin | Atomically unload a stored pallet back to `A1` (`200`, `{location, pallet}`). |
| `GET /api/shuttle/` | Any authenticated | Current shuttle identifier, status, battery percentage, and timestamp. |
| `GET /api/dashboard/` | Auditor / Admin | Capacity (`24`), live `occupied`/`free`, 7-day `Asia/Kolkata` history, `recent_movements` (10), and `pallets_summary`. |
| `GET /api/movements/?limit=N` | Auditor / Admin | Newest-first movement audit log (`limit` 1..500, default 100). |
| `GET /api/users/` | Admin | List all user accounts. |
| `POST /api/users/` | Admin | Create an `auditor` or `technician` account (admin creation blocked). |
| `GET /api/users/<id>/` | Admin | Retrieve a user account. |
| `PATCH /api/users/<id>/` | Admin | Update `role` or `is_active` (protects self and last active admin). |
| `POST /api/users/<id>/set-password/` | Admin | Reset a user's password (12–128 chars, no whitespace, Django validators). |

All errors follow `{"detail", "code", "field_errors"}`.

## Tests

```bash
python manage.py test
```

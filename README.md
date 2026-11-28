# Warehouse Management System — API

Django 5.2 LTS + Django REST Framework API for the 5×5 automated warehouse system.

- **UI repository**: https://github.com/Fb-JAYRAJ/wms-ui
- **Shared API contract**: [API_CONTRACT.md](API_CONTRACT.md)
- **Backend design decisions**: [DESIGN.md](DESIGN.md)
- **Assessment brief**: [Design_Round.md](Design_Round.md)

## Supported Runtime

- **Python**: `3.12` (verified on `3.12.16`)
- **Framework**: Django `5.2 LTS` (`5.2.19`) + Django REST Framework `3.18.3` + SimpleJWT `5.5.1`

## Local Setup

```bash
git clone https://github.com/Fb-JAYRAJ/wms-api.git
cd wms-api
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Environment Variables

Copy [.env.example](.env.example) to `.env.local` (never commit real secrets) or export variables in your shell:

| Variable | Required | Default / Example | Description |
| --- | --- | --- | --- |
| `SQLITE_PATH` | No (local) | `db.sqlite3` | Local SQLite database path. Takes precedence over `DATABASE_URL` when set; defaults to `db.sqlite3` when neither is set. |
| `DATABASE_URL` | Hosted | `postgresql://user:<password>@host:5432/dbname?sslmode=require` | Relational database URL (PostgreSQL) used when `SQLITE_PATH` is unset. |
| `DJANGO_SECRET_KEY` | Hosted | `<random-secret-key>` | Signing key for JWT/sessions. Required when `DATABASE_URL` is active (`SQLITE_PATH` unset) and `DJANGO_DEBUG!=1`; locally falls back to an ephemeral key per process if unset. |
| `DJANGO_ALLOWED_HOSTS` | No | `127.0.0.1,localhost` | Comma-separated list of allowed HTTP `Host` headers. |
| `CORS_ALLOWED_ORIGINS` | UI cross-origin | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed frontend origins for CORS. |
| `DJANGO_DEBUG` | No | `0` (`False`) | Set to `1` to enable Django debug mode; defaults to `False`. |
| `EVAL_ADMIN_USERNAME` | For `seed_demo` | `demo_admin` | Demo admin account username created/updated by `seed_demo`. |
| `EVAL_ADMIN_PASSWORD` | For `seed_demo` | `<admin-password-placeholder>` | Demo admin account password (12–128 chars, no whitespace). |
| `EVAL_AUDITOR_USERNAME` | For `seed_demo` | `demo_auditor` | Demo auditor account username created/updated by `seed_demo`. |
| `EVAL_AUDITOR_PASSWORD` | For `seed_demo` | `<auditor-password-placeholder>` | Demo auditor account password (12–128 chars, no whitespace). |
| `EVAL_TECHNICIAN_USERNAME` | For `seed_demo` | `demo_technician` | Demo technician account username created/updated by `seed_demo`. |
| `EVAL_TECHNICIAN_PASSWORD` | For `seed_demo` | `<technician-password-placeholder>` | Demo technician account password (12–128 chars, no whitespace). |

## Migrate, Seed, and Run Locally

Export the six `EVAL_*` variables (using disposable credentials), then run migrations, seed demo data, and start the server:

```bash
export EVAL_ADMIN_USERNAME=demo_admin
export EVAL_ADMIN_PASSWORD='<replace-with-disposable-admin-password>'
export EVAL_AUDITOR_USERNAME=demo_auditor
export EVAL_AUDITOR_PASSWORD='<replace-with-disposable-auditor-password>'
export EVAL_TECHNICIAN_USERNAME=demo_technician
export EVAL_TECHNICIAN_PASSWORD='<replace-with-disposable-technician-password>'

python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

`seed_demo` is idempotent and non-destructive:
1. Ensures all 25 grid locations (`A1..E5`, with only `A1` marked as transfer point).
2. Creates or updates the three demo users from `EVAL_*` without touching non-demo accounts or printing passwords.
3. Creates `SHUTTLE-01` (`idle`, `87%`) if no shuttle exists.
4. Seeds reproducible 7-day sample history (`random.Random(20261201)`) only when both `Pallet` and `Movement` tables are empty, leaving 8–12 pallets stored.

## Hosted Deployment Differences

- **Database (`DATABASE_URL` vs. `SQLITE_PATH`)**: If `SQLITE_PATH` is set, SQLite is always used (`timeout=20`, `transaction_mode="IMMEDIATE"`), even if `DATABASE_URL` is also set. Otherwise, hosted environments configure PostgreSQL via `DATABASE_URL` (`dj-database-url` + `psycopg[binary]`, `conn_max_age=600`, `conn_health_checks=True`) with row-level `SELECT ... FOR UPDATE` locking and no SQLite-only options. If neither variable is set, Django defaults to `db.sqlite3`.
- **Static Files (`whitenoise`)**: Hosted builds run `python manage.py collectstatic --noinput` into `STATIC_ROOT` (`staticfiles/`). When `staticfiles/` exists, `WHITENOISE_AUTOREFRESH` is `False` so WhiteNoise serves pre-indexed files from memory; locally without `staticfiles/`, `WHITENOISE_AUTOREFRESH` stays enabled so startup emits no directory warning.
- **WSGI Server (`gunicorn`)**: Hosted environments run `gunicorn config.wsgi:application` with `DJANGO_DEBUG=0`, a persistent `DJANGO_SECRET_KEY`, and explicit `DJANGO_ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS`, rather than Django's single-process `runserver`.

## Endpoints

All JSON errors follow `{"detail": "...", "code": "...", "field_errors": {...}}` with statuses `400`, `401`, `403`, `404`, or `409`.

| Method & Path | Access | Request / Query | Response |
| --- | --- | --- | --- |
| `GET /health/` | Public (`AllowAny`) | — | `200` `{"status": "ok", "database": "ok"}` (`503` on DB error) |
| `POST /api/auth/login/` | Public (`AllowAny`) | `{username, password}` | `200` `{access, refresh, user: {id, username, role}}` |
| `POST /api/auth/refresh/` | Public (`AllowAny`) | `{refresh}` | `200` `{access}` |
| `GET /api/auth/me/` | Any active authenticated | — | `200` `{id, username, role}` |
| `GET /api/locations/` | Any active authenticated | — | `200` list of 25 `[{code, row, col, is_transfer_point, pallet\|null}]` |
| `GET /api/pallets/` | Any active authenticated | Optional `?status=stored\|unloaded` | `200` list of pallets |
| `GET /api/pallets/<id>/` | Any active authenticated | — | `200` pallet object |
| `POST /api/operations/load/` | Technician / Admin | `{pallet_number, barcode, item_name, quantity, location}` | `201` `{location, pallet}` (`409` on `location_occupied`, `duplicate_pallet`, `duplicate_barcode`; `400` on `invalid_location` / field errors) |
| `POST /api/operations/unload/` | Technician / Admin | `{location}` | `200` `{location, pallet}` (`409` on `location_empty`; `400` on `invalid_location`) |
| `GET /api/shuttle/` | Any active authenticated | — | `200` `{id, identifier, status, battery_percent, updated_at}` |
| `GET /api/dashboard/` | Auditor / Admin | — | `200` `{capacity: 24, occupied, free, history: [{date, occupied, free}] x7, recent_movements, pallets_summary}` |
| `GET /api/movements/` | Auditor / Admin | Optional `?limit=1..500` (default `100`) | `200` newest-first movement list |
| `GET /api/users/` | Admin | — | `200` list of `[{id, username, role, is_active, date_joined}]` |
| `POST /api/users/` | Admin | `{username, password, role}` (`auditor` \| `technician`) | `201` created user |
| `GET /api/users/<id>/` | Admin | — | `200` user object |
| `PATCH /api/users/<id>/` | Admin | `{role?, is_active?}` (`role` in `auditor` \| `technician`) | `200` updated user (blocks `admin` role assignment, self-modification, & last active admin demotion/deactivation) |
| `POST /api/users/<id>/set-password/` | Admin | `{password}` | `200` `{"detail": "Password updated successfully.", "id": <id>}` |

## Running Tests

```bash
python manage.py test -v 2
```

All tests run against an in-memory SQLite test database (plus an isolated temporary file-backed SQLite concurrency test and `postgres://` `DATABASE_URL` settings parsing test that does not require a live PostgreSQL instance).

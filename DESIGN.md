# Backend Design Decisions

This document records implementation choices made where requirements left room for interpretation.

## Settings & Environment Defaults

- **Database selection precedence**: `config/settings.py` checks `SQLITE_PATH` first (`SQLITE_PATH` > `DATABASE_URL` > default `db.sqlite3`). If `SQLITE_PATH` is non-empty, SQLite is always used even when `DATABASE_URL` is also set so evaluation overrides always take effect. SQLite-specific `OPTIONS` (`timeout=20`, `transaction_mode="IMMEDIATE"`) are configured only in the SQLite branch.
- **Ephemeral local `DJANGO_SECRET_KEY` fallback**: When `DJANGO_SECRET_KEY` is unset, `config/settings.py` raises `ImproperlyConfigured` if `DATABASE_URL` is active (`SQLITE_PATH` unset) with `DEBUG=False`, preventing insecure hosted deployments. For local SQLite tooling and automated evaluation (`migrate`, `seed_demo`, `runserver --noreload`), it falls back to `django.core.management.utils.get_random_secret_key()` so no static secret string is committed to the repository.
- **`ALLOWED_HOSTS` default**: Defaults to `127.0.0.1,localhost` when `DJANGO_ALLOWED_HOSTS` is unset, and `evaluation.json` sets `DJANGO_ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS` (`{ui_url}`) per `Design_Round.md`.
- **Static files storage**: Uses `whitenoise.storage.CompressedStaticFilesStorage` with `STATIC_ROOT = BASE_DIR / "staticfiles"` and `WHITENOISE_AUTOREFRESH = DEBUG or not STATIC_ROOT.is_dir()`. This keeps `WhiteNoiseMiddleware` active in `MIDDLEWARE` while eliminating the missing-`staticfiles/` startup warning during local runs and tests when `collectstatic` has not been executed.

## Authentication, Permissions, and User Administration

- **Immediate rejection of deactivated users**: `SIMPLE_JWT["CHECK_USER_IS_ACTIVE"] = True` and `JWTAuthentication` queries the user row on each authenticated request, so setting `is_active=False` invalidates both existing access tokens and refresh tokens immediately.
- **Role creation vs. role editing**: Both `POST /api/users/` and `PATCH /api/users/<id>/` restrict assignable `role` values to `auditor` or `technician` (`admin` role assignment via API is rejected with HTTP `400`). `PATCH /api/users/<id>/` enforces that admins cannot change their own role or deactivate themselves, and the last active admin can never be deactivated or demoted (checked inside `transaction.atomic()` with `select_for_update()`).
- **Password validation**: Both user creation and `POST /api/users/<id>/set-password/` disable DRF whitespace trimming (`trim_whitespace=False`) so leading/trailing spaces are rejected rather than stripped, enforce 12–128 characters with zero whitespace, and run Django's configured `AUTH_PASSWORD_VALIDATORS`.
- **Uniform error envelope**: `config.exceptions.custom_exception_handler` (plus JSON `handler404`/`handler500`) normalizes all errors into `{"detail", "code", "field_errors"}`.

## Warehouse Operations, Queries, and Dashboard

- **SQLite concurrency**: SQLite connections set `timeout=20` and `transaction_mode="IMMEDIATE"` so concurrent write operations serialize cleanly at transaction start instead of failing snapshot upgrades. Both SQLite and PostgreSQL also guard against races using an inner `transaction.atomic()` savepoint around `Pallet.objects.create(...)` that maps partial unique constraint `IntegrityError`s to HTTP `409` (`location_occupied`, `duplicate_pallet`, `duplicate_barcode`).
- **Load/unload payloads & immediate completion**: `POST /api/operations/load/` returns `201 Created` and `POST /api/operations/unload/` returns `200 OK`, both returning `{"location": <updated location with inline pallet|null>, "pallet": <pallet>}`. Per the brief, load and unload complete immediately and never depend on `Shuttle.status`; `GET /api/shuttle/` remains read-only.
- **Dashboard history definition**: `warehouse.services.build_occupancy_history` builds 7 chronological daily entries ending today in `Asia/Kolkata`. Past days count pallets where `loaded_at <= 23:59:59.999999 IST` and (`unloaded_at is None` or `unloaded_at > 23:59:59.999999 IST`); today's entry equals the live `status="stored"` count, and `free = 24 - occupied`.
- **Movement limit**: `GET /api/movements/` returns a JSON array ordered newest-first (`-created_at`, `-id`), bounded by `?limit=` (default `100`, valid range `1..500`).

## Data Model Decisions

- **`Location` coordinates**: Columns `col` are stored as `"A"`..`"E"` (`CharField(max_length=1)`) and rows `row` as `1`..`5` (`PositiveSmallIntegerField`), matching the brief's `A–E` columns and `1–5` rows with `code = f"{col}{row}"`. A database `CheckConstraint` enforces that `is_transfer_point` is `True` if and only if `code == "A1"`.
- **Transfer point protection on `Pallet`**: Because SQL `CHECK` constraints cannot join across tables, `Pallet.clean()` rejects `location.is_transfer_point == True`, while `limit_choices_to={"is_transfer_point": False}` filters admin/form choices. Database-level partial `UniqueConstraint`s on `location`, `pallet_number`, and `barcode` (where `status="stored"`) allow historical `unloaded` rows to reuse identifiers and bays later.
- **Explicit timestamps (`default=timezone.now`)**: `Pallet.loaded_at` and `Movement.created_at` use `default=timezone.now` instead of `auto_now_add=True` so backdated events in `seed_demo` and tests are saved directly without post-insert overrides.
- **`Movement.location_code` snapshot**: `Movement` stores `location_code` (`CharField`) alongside snapshotted `pallet_number`, `barcode`, `item_name`, and `quantity` so movement logs remain self-contained historical snapshots.

## `seed_demo` Idempotency & 7-Day History

- **Validation before writes**: `seed_demo` checks all six `EVAL_*` variables up front before touching the database, ensures usernames are distinct, and never logs or prints passwords.
- **Preserving non-demo and modified state**: Locations (`A1`..`E5`) use `get_or_create`. Only the three usernames read from `EVAL_*_USERNAME` are created or updated. `SHUTTLE-01` (`idle`, `87%`) is created only if `Shuttle.objects.exists()` is `False`. Sample history runs only when both `Pallet` and `Movement` tables are empty.
- **Reproducible 7-day timeline**: Uses `random.Random(20261201)` anchored to `timezone.localtime(timezone.now())` in `Asia/Kolkata`, placing strictly monotonic load/unload pairs across the past 7 calendar days (up to 2 minutes before execution time) and landing between 8 and 12 currently stored pallets. Every seeded `Pallet` and `Movement` is validated with `full_clean()` and stays mutually consistent at every historical timestamp.

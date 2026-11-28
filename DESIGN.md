# Backend Design Decisions

This document records implementation choices made where requirements left room for interpretation.

## Settings & Environment Defaults

- **Ephemeral local `DJANGO_SECRET_KEY` fallback**: When `DJANGO_SECRET_KEY` is unset, `config/settings.py` raises `ImproperlyConfigured` if `DATABASE_URL` is configured with `DEBUG=False`, preventing insecure hosted deployments. For local SQLite tooling and automated evaluation (`migrate`, `seed_demo`, `runserver --noreload`), it falls back to `django.core.management.utils.get_random_secret_key()` so no static secret string is committed to the repository.
- **`ALLOWED_HOSTS` default**: Defaults to `127.0.0.1,localhost` when `DJANGO_ALLOWED_HOSTS` is unset, and `evaluation.json` sets `DJANGO_ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS` (`{ui_url}`) per `Design_Round.md`.
- **Static files storage**: Uses `whitenoise.storage.CompressedStaticFilesStorage` instead of manifest storage so `DEBUG=False` local evaluation runs do not require running `collectstatic` beforehand.

## Data Model Decisions

- **`Location` coordinates**: Columns `col` are stored as `"A"`..`"E"` (`CharField(max_length=1)`) and rows `row` as `1`..`5` (`PositiveSmallIntegerField`), matching the brief's `A–E` columns and `1–5` rows with `code = f"{col}{row}"`. A database `CheckConstraint` enforces that `is_transfer_point` is `True` if and only if `code == "A1"`.
- **Transfer point protection on `Pallet`**: Because SQL `CHECK` constraints cannot join across tables, `Pallet.clean()` rejects `location.is_transfer_point == True`, while `limit_choices_to={"is_transfer_point": False}` filters admin/form choices. Database-level partial `UniqueConstraint`s on `location`, `pallet_number`, and `barcode` (where `status="stored"`) allow historical `unloaded` rows to reuse identifiers and bays later.
- **Explicit timestamps (`default=timezone.now`)**: `Pallet.loaded_at` and `Movement.created_at` use `default=timezone.now` instead of `auto_now_add=True` so backdated events in `seed_demo` and tests are saved directly without post-insert overrides.
- **`Movement.location_code` snapshot**: `Movement` stores `location_code` (`CharField`) alongside snapshotted `pallet_number`, `barcode`, `item_name`, and `quantity` so movement logs remain self-contained historical snapshots.

## `seed_demo` Idempotency & 7-Day History

- **Validation before writes**: `seed_demo` checks all six `EVAL_*` variables up front before touching the database, ensures usernames are distinct, and never logs or prints passwords.
- **Preserving non-demo and modified state**: Locations (`A1`..`E5`) use `get_or_create`. Only the three usernames read from `EVAL_*_USERNAME` are created or updated. `SHUTTLE-01` (`idle`, `87%`) is created only if `Shuttle.objects.exists()` is `False`. Sample history runs only when both `Pallet` and `Movement` tables are empty.
- **Reproducible 7-day timeline**: Uses `random.Random(20261201)` anchored to `timezone.localtime(timezone.now())` in `Asia/Kolkata`, placing strictly monotonic load/unload pairs across the past 7 calendar days (up to 2 minutes before execution time) and landing between 8 and 12 currently stored pallets. Every seeded `Pallet` and `Movement` is validated with `full_clean()` and stays mutually consistent at every historical timestamp.

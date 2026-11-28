"""Idempotent demo data seeding command for local evaluation and deployments."""

import os
import random
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from warehouse.models import Location, Movement, Pallet, Shuttle

SAMPLE_ITEMS = (
    "Industrial Bearings Pack",
    "Servo Motor Kit",
    "Hydraulic Valve Assembly",
    "Copper Wiring Spools",
    "PLC Control Module",
    "Reinforced Packaging Cartons",
    "Steel Fastener Crates",
    "Optical Barcode Scanners",
    "Lithium Battery Modules",
    "Aluminum Extrusion Bars",
    "Conveyor Roller Set",
    "Safety Helmets Case",
    "Pneumatic Cylinder Kit",
    "Thermal Label Rolls",
    "Sensor Array Module",
    "Gearbox Housing Unit",
)

DEMO_SEED = 20261201


class Command(BaseCommand):
    help = "Idempotently seed locations, demo users, shuttle, and 7-day sample warehouse history."

    def handle(self, *args, **options):
        demo_specs = self._read_eval_credentials()

        with transaction.atomic():
            locations_created = self._ensure_locations()
            demo_users = self._ensure_demo_users(demo_specs)
            shuttle_created = self._ensure_shuttle()
            pallets_created, stored_count, movements_created = self._seed_sample_history(
                demo_users
            )

        self.stdout.write(
            f"Locations ready: {Location.objects.count()} total ({locations_created} created)."
        )
        self.stdout.write(
            "Demo users ready: "
            + ", ".join(f"{role}={user.username}" for role, user in demo_users.items())
            + "."
        )
        shuttle_note = "created" if shuttle_created else "existing shuttle preserved"
        self.stdout.write(f"Shuttle ready: {Shuttle.objects.count()} total ({shuttle_note}).")
        if pallets_created or movements_created:
            self.stdout.write(
                f"Sample history seeded: {pallets_created} pallets "
                f"({stored_count} currently stored), {movements_created} movements."
            )
        else:
            self.stdout.write(
                "Sample history skipped: existing pallets/movements preserved "
                f"(pallets={Pallet.objects.count()}, movements={Movement.objects.count()})."
            )

    def _read_eval_credentials(self):
        User = get_user_model()
        specs = [
            ("admin", "EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", User.Role.ADMIN, True, True),
            ("auditor", "EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", User.Role.AUDITOR, False, False),
            (
                "technician",
                "EVAL_TECHNICIAN_USERNAME",
                "EVAL_TECHNICIAN_PASSWORD",
                User.Role.TECHNICIAN,
                False,
                False,
            ),
        ]
        missing = []
        resolved = []
        seen_usernames = set()

        for key, user_env, pass_env, role, is_staff, is_superuser in specs:
            username = os.environ.get(user_env, "").strip()
            password = os.environ.get(pass_env, "")
            if not username:
                missing.append(user_env)
            if not password:
                missing.append(pass_env)
            if username:
                if username in seen_usernames:
                    raise CommandError(
                        f"Demo usernames must be distinct; duplicate username '{username}' found."
                    )
                seen_usernames.add(username)
            resolved.append((key, username, password, role, is_staff, is_superuser))

        if missing:
            raise CommandError(
                "Missing required environment variable(s): " + ", ".join(missing)
            )
        return resolved

    def _ensure_locations(self) -> int:
        created_count = 0
        for row in Location.ROWS:
            for col in Location.COLUMNS:
                code = f"{col}{row}"
                _, created = Location.objects.get_or_create(
                    code=code,
                    defaults={
                        "row": row,
                        "col": col,
                        "is_transfer_point": code == Location.TRANSFER_POINT_CODE,
                    },
                )
                if created:
                    created_count += 1
        return created_count

    def _ensure_demo_users(self, demo_specs):
        User = get_user_model()
        users = {}
        for key, username, password, role, is_staff, is_superuser in demo_specs:
            user, _ = User.objects.get_or_create(
                username=username,
                defaults={
                    "role": role,
                    "is_active": True,
                    "is_staff": is_staff,
                    "is_superuser": is_superuser,
                },
            )
            user.role = role
            user.is_active = True
            user.is_staff = is_staff
            user.is_superuser = is_superuser
            user.set_password(password)
            user.save()
            users[key] = user
        return users

    def _ensure_shuttle(self) -> bool:
        if Shuttle.objects.exists():
            return False
        shuttle = Shuttle(
            identifier="SHUTTLE-01",
            status=Shuttle.Status.IDLE,
            battery_percent=87,
        )
        shuttle.full_clean()
        shuttle.save()
        return True

    def _seed_sample_history(self, demo_users):
        if Pallet.objects.exists() or Movement.objects.exists():
            return 0, 0, 0

        rng = random.Random(DEMO_SEED)
        storage_locations = list(
            Location.objects.filter(is_transfer_point=False).order_by("row", "col")
        )
        actors = [demo_users["technician"], demo_users["technician"], demo_users["admin"]]

        now = timezone.localtime(timezone.now())
        today = now.date()
        tz = timezone.get_current_timezone()

        midnight = datetime.combine(today, time(0, 1), tzinfo=tz)
        cutoff = now - timedelta(minutes=2)
        include_today = cutoff > midnight + timedelta(minutes=10)
        offsets = [6, 5, 4, 3, 2, 1, 0] if include_today else [6, 5, 4, 3, 2, 1]

        target_final = rng.randint(8, 12)
        occupied: dict[str, Pallet] = {}
        pallet_seq = 0
        pallets_created = 0
        movements_created = 0

        for idx, offset in enumerate(offsets):
            if offset > 0:
                day_date = today - timedelta(days=offset)
                day_start = datetime.combine(day_date, time(8, 30), tzinfo=tz)
                day_end = datetime.combine(day_date, time(19, 0), tzinfo=tz)
            else:
                day_start = midnight
                day_end = cutoff

            cur = len(occupied)
            is_first = idx == 0
            is_last = idx == len(offsets) - 1

            if is_first:
                loads = rng.randint(5, 7)
                unloads = rng.randint(1, 2)
            elif is_last:
                net = target_final - cur
                desired_churn = rng.randint(1, 2)
                if net >= 0:
                    max_churn = max(0, len(storage_locations) - cur - net)
                    churn = min(desired_churn, max_churn)
                    loads = net + churn
                    unloads = churn
                else:
                    max_churn = max(0, len(storage_locations) - cur)
                    churn = min(desired_churn, max_churn)
                    loads = churn
                    unloads = (-net) + churn
            else:
                max_loads = min(5, len(storage_locations) - cur)
                loads = rng.randint(min(2, max_loads), max_loads) if max_loads >= 1 else 0
                min_unloads = max(0, cur + loads - 18)
                max_unloads = max(min_unloads, min(4, cur + loads - 4))
                unloads = rng.randint(min_unloads, max_unloads)

            timestamps = self._sample_timestamps(rng, day_start, day_end, loads + unloads)

            for ts in timestamps:
                possible = []
                if loads > 0 and len(occupied) < len(storage_locations):
                    possible.append("load")
                if unloads > 0 and len(occupied) > 0:
                    possible.append("unload")
                action = rng.choice(possible)
                actor = rng.choice(actors)

                if action == "load":
                    free_locs = [loc for loc in storage_locations if loc.code not in occupied]
                    loc = rng.choice(free_locs)
                    pallet_seq += 1
                    pallet = Pallet(
                        pallet_number=f"PLT-{pallet_seq:04d}",
                        barcode=f"BC-2026-{pallet_seq:05d}",
                        item_name=rng.choice(SAMPLE_ITEMS),
                        quantity=rng.randint(5, 120),
                        location=loc,
                        status=Pallet.Status.STORED,
                        loaded_at=ts,
                        loaded_by=actor,
                    )
                    pallet.full_clean()
                    pallet.save()
                    pallets_created += 1

                    movement = Movement(
                        pallet=pallet,
                        type=Movement.Type.LOAD,
                        location_code=loc.code,
                        user=actor,
                        created_at=ts,
                        pallet_number=pallet.pallet_number,
                        barcode=pallet.barcode,
                        item_name=pallet.item_name,
                        quantity=pallet.quantity,
                    )
                    movement.full_clean()
                    movement.save()
                    movements_created += 1
                    occupied[loc.code] = pallet
                    loads -= 1
                else:
                    loc_code = rng.choice(sorted(occupied.keys()))
                    pallet = occupied.pop(loc_code)
                    pallet.status = Pallet.Status.UNLOADED
                    pallet.unloaded_at = ts
                    pallet.unloaded_by = actor
                    pallet.full_clean()
                    pallet.save(update_fields=["status", "unloaded_at", "unloaded_by"])

                    movement = Movement(
                        pallet=pallet,
                        type=Movement.Type.UNLOAD,
                        location_code=loc_code,
                        user=actor,
                        created_at=ts,
                        pallet_number=pallet.pallet_number,
                        barcode=pallet.barcode,
                        item_name=pallet.item_name,
                        quantity=pallet.quantity,
                    )
                    movement.full_clean()
                    movement.save()
                    movements_created += 1
                    unloads -= 1

        return pallets_created, len(occupied), movements_created

    def _sample_timestamps(self, rng, start: datetime, end: datetime, count: int):
        if count == 0:
            return []
        span = max(count, int((end - start).total_seconds()))
        offsets = sorted(rng.sample(range(span), count))
        return [start + timedelta(seconds=sec) for sec in offsets]

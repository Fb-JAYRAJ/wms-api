import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.backends.postgresql.base import DatabaseWrapper as PgDatabaseWrapper
from django.db.models import ProtectedError
from django.db.models.query import QuerySet
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from config.exceptions import ConflictError
from warehouse.models import Location, Movement, Pallet, Shuttle
from warehouse.services import build_occupancy_history, load_pallet

User = get_user_model()


class LocationModelTests(TestCase):
    def test_a1_is_transfer_point_and_storage_locations_are_not(self):
        a1 = Location.objects.create(code="A1", row=1, col="A", is_transfer_point=True)
        b2 = Location.objects.create(code="B2", row=2, col="B", is_transfer_point=False)
        a1.full_clean()
        b2.full_clean()

        bad_transfer = Location(code="B3", row=3, col="B", is_transfer_point=True)
        with self.assertRaises(ValidationError):
            bad_transfer.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Location.objects.create(code="C3", row=3, col="C", is_transfer_point=True)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Location.objects.create(code="D4", row=6, col="D", is_transfer_point=False)

        mismatched = Location(code="B2", row=3, col="B", is_transfer_point=False)
        with self.assertRaises(ValidationError):
            mismatched.full_clean()


class PalletAndMovementModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tech_user",
            password="strong-password-123",
            role=User.Role.TECHNICIAN,
        )
        self.a1 = Location.objects.create(code="A1", row=1, col="A", is_transfer_point=True)
        self.b2 = Location.objects.create(code="B2", row=2, col="B", is_transfer_point=False)
        self.c3 = Location.objects.create(code="C3", row=3, col="C", is_transfer_point=False)

    def test_pallet_cannot_be_placed_at_transfer_point_in_validation(self):
        pallet = Pallet(
            pallet_number="PLT-001",
            barcode="BC-001",
            item_name="Servo Motor",
            quantity=10,
            location=self.a1,
            loaded_by=self.user,
        )
        with self.assertRaises(ValidationError) as ctx:
            pallet.full_clean()
        self.assertIn("location", ctx.exception.message_dict)

    def test_pallet_quantity_must_be_positive(self):
        pallet = Pallet(
            pallet_number="PLT-001",
            barcode="BC-001",
            item_name="Servo Motor",
            quantity=0,
            location=self.b2,
            loaded_by=self.user,
        )
        with self.assertRaises(ValidationError):
            pallet.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-001",
                    barcode="BC-001",
                    item_name="Servo Motor",
                    quantity=0,
                    location=self.b2,
                    loaded_by=self.user,
                )

    def test_pallet_validation_rejects_blank_strings_and_inconsistent_timestamps(self):
        blank_item = Pallet(
            pallet_number="   ",
            barcode="BC-002",
            item_name="   ",
            quantity=5,
            location=self.b2,
            loaded_by=self.user,
        )
        with self.assertRaises(ValidationError) as ctx:
            blank_item.full_clean()
        self.assertIn("pallet_number", ctx.exception.message_dict)
        self.assertIn("item_name", ctx.exception.message_dict)

        now = timezone.now()
        stored_with_unloaded = Pallet(
            pallet_number="PLT-003",
            barcode="BC-003",
            item_name="Valves",
            quantity=5,
            location=self.b2,
            status=Pallet.Status.STORED,
            loaded_at=now,
            unloaded_at=now,
            loaded_by=self.user,
        )
        with self.assertRaises(ValidationError):
            stored_with_unloaded.full_clean()

        inverted_times = Pallet(
            pallet_number="PLT-004",
            barcode="BC-004",
            item_name="Valves",
            quantity=5,
            location=self.b2,
            status=Pallet.Status.UNLOADED,
            loaded_at=now,
            unloaded_at=now - timedelta(minutes=5),
            loaded_by=self.user,
            unloaded_by=self.user,
        )
        with self.assertRaises(ValidationError):
            inverted_times.full_clean()

    def test_partial_unique_constraints_apply_only_while_stored(self):
        first = Pallet.objects.create(
            pallet_number="PLT-100",
            barcode="BC-100",
            item_name="Bearings",
            quantity=25,
            location=self.b2,
            status=Pallet.Status.STORED,
            loaded_by=self.user,
        )

        # Same location while stored -> blocked
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-101",
                    barcode="BC-101",
                    item_name="Valves",
                    quantity=5,
                    location=self.b2,
                    status=Pallet.Status.STORED,
                    loaded_by=self.user,
                )

        # Same pallet_number while stored -> blocked
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-100",
                    barcode="BC-102",
                    item_name="Valves",
                    quantity=5,
                    location=self.c3,
                    status=Pallet.Status.STORED,
                    loaded_by=self.user,
                )

        # Same barcode while stored -> blocked
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-103",
                    barcode="BC-100",
                    item_name="Valves",
                    quantity=5,
                    location=self.c3,
                    status=Pallet.Status.STORED,
                    loaded_by=self.user,
                )

        # Once unloaded, location, pallet_number, and barcode can be reused
        first.status = Pallet.Status.UNLOADED
        first.unloaded_at = timezone.now()
        first.unloaded_by = self.user
        first.save()

        reused = Pallet.objects.create(
            pallet_number="PLT-100",
            barcode="BC-100",
            item_name="Bearings",
            quantity=30,
            location=self.b2,
            status=Pallet.Status.STORED,
            loaded_by=self.user,
        )
        reused.full_clean()
        self.assertEqual(Pallet.objects.filter(status=Pallet.Status.STORED).count(), 1)

    def test_location_and_user_are_protected_on_delete(self):
        pallet = Pallet.objects.create(
            pallet_number="PLT-200",
            barcode="BC-200",
            item_name="Conveyor Rollers",
            quantity=12,
            location=self.b2,
            loaded_by=self.user,
        )
        Movement.objects.create(
            pallet=pallet,
            type=Movement.Type.LOAD,
            location_code=self.b2.code,
            user=self.user,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
        )

        with self.assertRaises(ProtectedError):
            self.b2.delete()
        with self.assertRaises(ProtectedError):
            self.user.delete()
        with self.assertRaises(ProtectedError):
            pallet.delete()

    def test_movement_validation_and_constraints(self):
        pallet = Pallet.objects.create(
            pallet_number="PLT-300",
            barcode="BC-300",
            item_name="Label Rolls",
            quantity=50,
            location=self.b2,
            loaded_by=self.user,
        )
        bad_loc_movement = Movement(
            pallet=pallet,
            type=Movement.Type.LOAD,
            location_code="A1",
            user=self.user,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
        )
        with self.assertRaises(ValidationError):
            bad_loc_movement.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Movement.objects.create(
                    pallet=pallet,
                    type=Movement.Type.LOAD,
                    location_code="B2",
                    user=self.user,
                    pallet_number=pallet.pallet_number,
                    barcode=pallet.barcode,
                    item_name=pallet.item_name,
                    quantity=0,
                )


class ShuttleModelTests(TestCase):
    def test_battery_percent_bounds_validated_and_constrained(self):
        valid = Shuttle(identifier="SHUTTLE-01", status=Shuttle.Status.IDLE, battery_percent=100)
        valid.full_clean()

        over = Shuttle(identifier="SHUTTLE-02", status=Shuttle.Status.CHARGING, battery_percent=101)
        with self.assertRaises(ValidationError):
            over.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Shuttle.objects.create(
                    identifier="SHUTTLE-03",
                    status=Shuttle.Status.FAULT,
                    battery_percent=150,
                )


class SeedDemoCommandTests(TestCase):
    EVAL_ENV = {
        "EVAL_ADMIN_USERNAME": "demo_admin",
        "EVAL_ADMIN_PASSWORD": "AdminTestPassword123!",
        "EVAL_AUDITOR_USERNAME": "demo_auditor",
        "EVAL_AUDITOR_PASSWORD": "AuditorTestPassword123!",
        "EVAL_TECHNICIAN_USERNAME": "demo_technician",
        "EVAL_TECHNICIAN_PASSWORD": "TechTestPassword123!",
    }

    def test_missing_eval_env_vars_fails_clearly_without_leaking_passwords(self):
        partial_env = {
            "EVAL_ADMIN_USERNAME": "demo_admin",
            "EVAL_ADMIN_PASSWORD": "SecretShouldNeverAppear999!",
        }
        with patch.dict(os.environ, partial_env, clear=True):
            with self.assertRaises(CommandError) as ctx:
                call_command("seed_demo")
        message = str(ctx.exception)
        self.assertIn("EVAL_AUDITOR_USERNAME", message)
        self.assertIn("EVAL_TECHNICIAN_PASSWORD", message)
        self.assertNotIn("SecretShouldNeverAppear999!", message)

    def test_seed_demo_populates_expected_records_and_is_idempotent(self):
        out1 = io.StringIO()
        with patch.dict(os.environ, self.EVAL_ENV, clear=False):
            call_command("seed_demo", stdout=out1)

        output1 = out1.getvalue()
        for key in (
            "EVAL_ADMIN_PASSWORD",
            "EVAL_AUDITOR_PASSWORD",
            "EVAL_TECHNICIAN_PASSWORD",
        ):
            self.assertNotIn(self.EVAL_ENV[key], output1)

        self.assertEqual(Location.objects.count(), 25)
        self.assertEqual(Location.objects.filter(is_transfer_point=True).count(), 1)
        self.assertTrue(Location.objects.get(code="A1").is_transfer_point)
        self.assertEqual(Location.objects.filter(is_transfer_point=False).count(), 24)

        self.assertEqual(User.objects.count(), 3)
        admin = User.objects.get(username="demo_admin")
        auditor = User.objects.get(username="demo_auditor")
        technician = User.objects.get(username="demo_technician")
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertEqual(auditor.role, User.Role.AUDITOR)
        self.assertEqual(technician.role, User.Role.TECHNICIAN)
        self.assertTrue(admin.check_password(self.EVAL_ENV["EVAL_ADMIN_PASSWORD"]))
        self.assertTrue(auditor.check_password(self.EVAL_ENV["EVAL_AUDITOR_PASSWORD"]))
        self.assertTrue(technician.check_password(self.EVAL_ENV["EVAL_TECHNICIAN_PASSWORD"]))

        self.assertEqual(Shuttle.objects.count(), 1)
        shuttle = Shuttle.objects.get()
        self.assertEqual(shuttle.identifier, "SHUTTLE-01")
        self.assertEqual(shuttle.status, Shuttle.Status.IDLE)
        self.assertEqual(shuttle.battery_percent, 87)

        stored_count = Pallet.objects.filter(status=Pallet.Status.STORED).count()
        self.assertGreaterEqual(stored_count, 8)
        self.assertLessEqual(stored_count, 12)

        total_pallets = Pallet.objects.count()
        total_movements = Movement.objects.count()
        unloaded_count = Pallet.objects.filter(status=Pallet.Status.UNLOADED).count()
        self.assertEqual(total_movements, total_pallets + unloaded_count)

        now = timezone.now()
        seven_days_ago = now - timedelta(days=7)
        for movement in Movement.objects.all():
            self.assertGreaterEqual(movement.created_at, seven_days_ago)
            self.assertLessEqual(movement.created_at, now)
            self.assertNotEqual(movement.location_code, "A1")

        # Create non-demo records and customize shuttle to verify rerun preserves them.
        non_demo_user = User.objects.create_user(
            username="custom_operator",
            password="CustomPassword123!",
            role=User.Role.TECHNICIAN,
        )
        shuttle.status = Shuttle.Status.CHARGING
        shuttle.battery_percent = 55
        shuttle.save()

        out2 = io.StringIO()
        updated_env = {**self.EVAL_ENV, "EVAL_ADMIN_PASSWORD": "UpdatedAdminPassword123!"}
        with patch.dict(os.environ, updated_env, clear=False):
            call_command("seed_demo", stdout=out2)

        self.assertEqual(Location.objects.count(), 25)
        self.assertEqual(User.objects.count(), 4)
        self.assertTrue(User.objects.filter(username="custom_operator").exists())
        admin.refresh_from_db()
        self.assertTrue(admin.check_password("UpdatedAdminPassword123!"))

        self.assertEqual(Shuttle.objects.count(), 1)
        shuttle.refresh_from_db()
        self.assertEqual(shuttle.status, Shuttle.Status.CHARGING)
        self.assertEqual(shuttle.battery_percent, 55)

        self.assertEqual(Pallet.objects.count(), total_pallets)
        self.assertEqual(Movement.objects.count(), total_movements)
        self.assertEqual(Pallet.objects.filter(status=Pallet.Status.STORED).count(), stored_count)
        self.assertTrue(non_demo_user.check_password("CustomPassword123!"))

    def test_seed_demo_is_reproducible_across_runs(self):
        with patch.dict(os.environ, self.EVAL_ENV, clear=False):
            call_command("seed_demo", stdout=io.StringIO())
        first_snapshot = list(
            Movement.objects.order_by("created_at", "id").values_list(
                "type", "location_code", "pallet_number", "barcode", "item_name", "quantity"
            )
        )

        Movement.objects.all().delete()
        Pallet.objects.all().delete()

        with patch.dict(os.environ, self.EVAL_ENV, clear=False):
            call_command("seed_demo", stdout=io.StringIO())
        second_snapshot = list(
            Movement.objects.order_by("created_at", "id").values_list(
                "type", "location_code", "pallet_number", "barcode", "item_name", "quantity"
            )
        )
        self.assertEqual(first_snapshot, second_snapshot)


def _create_all_locations():
    for row in Location.ROWS:
        for col in Location.COLUMNS:
            code = f"{col}{row}"
            Location.objects.create(
                code=code,
                row=row,
                col=col,
                is_transfer_point=(code == Location.TRANSFER_POINT_CODE),
            )


def _assert_error(test_case, response, expected_status: int, expected_code: str | None = None):
    test_case.assertEqual(response.status_code, expected_status, msg=response.content)
    data = response.json()
    test_case.assertEqual(set(data.keys()), {"detail", "code", "field_errors"})
    if expected_code is not None:
        test_case.assertEqual(data["code"], expected_code)
    return data


class WarehouseAPITests(TestCase):
    def setUp(self):
        _create_all_locations()
        self.shuttle = Shuttle.objects.create(
            identifier="SHUTTLE-01", status=Shuttle.Status.IDLE, battery_percent=87
        )
        self.admin = User.objects.create_user(
            username="wh_admin", password="AdminPassword123!", role=User.Role.ADMIN
        )
        self.auditor = User.objects.create_user(
            username="wh_auditor", password="AuditorPassword123!", role=User.Role.AUDITOR
        )
        self.tech = User.objects.create_user(
            username="wh_tech", password="TechPassword123!", role=User.Role.TECHNICIAN
        )

    def _client_for(self, username: str, password: str) -> APIClient:
        anon = APIClient()
        login_res = anon.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_res.json()['access']}")
        return client

    def _load_payload(self, **overrides):
        payload = {
            "pallet_number": "PLT-9001",
            "barcode": "BC-9001",
            "item_name": "Servo Motor Kit",
            "quantity": 15,
            "location": "B2",
        }
        payload.update(overrides)
        return payload

    def test_locations_returns_all_25_with_inline_pallet_and_constant_query_count(self):
        tech_client = self._client_for("wh_tech", "TechPassword123!")

        for idx, code in enumerate(["B2", "C3", "D4", "E5", "A2"], start=1):
            res = tech_client.post(
                "/api/operations/load/",
                self._load_payload(
                    pallet_number=f"PLT-{idx}",
                    barcode=f"BC-{idx}",
                    location=code,
                ),
                format="json",
            )
            self.assertEqual(res.status_code, 201)

        # Query 1: JWT user lookup; Query 2: 25 locations; Query 3: stored pallets + select_related
        with self.assertNumQueries(3):
            res = tech_client.get("/api/locations/")

        self.assertEqual(res.status_code, 200)
        items = res.json()
        self.assertEqual(len(items), 25)
        self.assertEqual(items[0]["code"], "A1")
        self.assertTrue(items[0]["is_transfer_point"])
        self.assertIsNone(items[0]["pallet"])

        by_code = {item["code"]: item for item in items}
        self.assertEqual(by_code["B2"]["pallet"]["pallet_number"], "PLT-1")
        self.assertEqual(by_code["B2"]["pallet"]["loaded_by"]["username"], "wh_tech")
        self.assertIsNone(by_code["B3"]["pallet"])

    def test_load_success_and_validation_failures(self):
        tech_client = self._client_for("wh_tech", "TechPassword123!")

        # Valid load with surrounding whitespace on text fields trims cleanly
        res = tech_client.post(
            "/api/operations/load/",
            self._load_payload(
                pallet_number="  PLT-TRIM  ",
                barcode="  BC-TRIM  ",
                item_name="  Copper Spools  ",
                quantity=100000,
                location="E5",
            ),
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertEqual(body["pallet"]["pallet_number"], "PLT-TRIM")
        self.assertEqual(body["pallet"]["barcode"], "BC-TRIM")
        self.assertEqual(body["pallet"]["item_name"], "Copper Spools")
        self.assertEqual(body["pallet"]["quantity"], 100000)
        self.assertEqual(body["pallet"]["location"], "E5")
        self.assertEqual(body["pallet"]["status"], "stored")
        self.assertEqual(body["location"]["code"], "E5")
        self.assertEqual(body["location"]["pallet"]["id"], body["pallet"]["id"])

        movement = Movement.objects.get(pallet_id=body["pallet"]["id"])
        self.assertEqual(movement.type, Movement.Type.LOAD)
        self.assertEqual(movement.location_code, "E5")
        self.assertEqual(movement.user, self.tech)
        self.assertEqual(movement.pallet_number, "PLT-TRIM")

        # Validation failures (400)
        invalid_cases = [
            ({"location": "A1"}, "invalid_location", "location"),
            ({"location": "B2\n"}, "invalid_location", "location"),
            ({"location": "A1\n"}, "invalid_location", "location"),
            ({"location": "Z9"}, "invalid_location", "location"),
            ({"location": "b2"}, "invalid_location", "location"),
            ({"location": ""}, "invalid_location", "location"),
            ({"pallet_number": "   "}, None, "pallet_number"),
            ({"pallet_number": "P" * 51}, None, "pallet_number"),
            ({"barcode": "   "}, None, "barcode"),
            ({"barcode": "B" * 51}, None, "barcode"),
            ({"item_name": "   "}, None, "item_name"),
            ({"item_name": "I" * 121}, None, "item_name"),
            ({"quantity": 0}, None, "quantity"),
            ({"quantity": -5}, None, "quantity"),
            ({"quantity": 100001}, None, "quantity"),
            ({"quantity": True}, None, "quantity"),
            ({"quantity": 1.5}, None, "quantity"),
            ({"quantity": "ten"}, None, "quantity"),
        ]
        for overrides, expected_code, field in invalid_cases:
            bad = tech_client.post(
                "/api/operations/load/",
                self._load_payload(
                    pallet_number=overrides.get("pallet_number", "PLT-VAL"),
                    barcode=overrides.get("barcode", "BC-VAL"),
                    item_name=overrides.get("item_name", "Valid Item"),
                    quantity=overrides.get("quantity", 5),
                    location=overrides.get("location", "B3"),
                ),
                format="json",
            )
            err = _assert_error(self, bad, 400, expected_code)
            self.assertIn(field, err["field_errors"], msg=overrides)

        # Missing location row in DB -> 400 invalid_location
        Location.objects.filter(code="D4").delete()
        missing_loc = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-MISS", barcode="BC-MISS", location="D4"),
            format="json",
        )
        _assert_error(self, missing_loc, 400, "invalid_location")

    def test_load_conflicts_and_reload_after_unload(self):
        tech_client = self._client_for("wh_tech", "TechPassword123!")

        first = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-A", barcode="BC-A", location="B2"),
            format="json",
        )
        self.assertEqual(first.status_code, 201)

        # Occupied location
        occ_res = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-B", barcode="BC-B", location="B2"),
            format="json",
        )
        _assert_error(self, occ_res, 409, "location_occupied")

        # Duplicate pallet_number
        dup_pallet = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-A", barcode="BC-C", location="B3"),
            format="json",
        )
        _assert_error(self, dup_pallet, 409, "duplicate_pallet")

        # Duplicate barcode
        dup_barcode = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-C", barcode="BC-A", location="B3"),
            format="json",
        )
        _assert_error(self, dup_barcode, 409, "duplicate_barcode")

        # Unload B2 -> 200
        unload_res = tech_client.post(
            "/api/operations/unload/",
            {"location": "B2"},
            format="json",
        )
        self.assertEqual(unload_res.status_code, 200)
        unload_body = unload_res.json()
        self.assertEqual(unload_body["location"]["code"], "B2")
        self.assertIsNone(unload_body["location"]["pallet"])
        self.assertEqual(unload_body["pallet"]["status"], "unloaded")
        self.assertIsNotNone(unload_body["pallet"]["unloaded_at"])
        self.assertEqual(unload_body["pallet"]["unloaded_by"]["username"], "wh_tech")

        # Unloading empty bay fails with 409 location_empty
        empty_res = tech_client.post(
            "/api/operations/unload/",
            {"location": "B2"},
            format="json",
        )
        _assert_error(self, empty_res, 409, "location_empty")

        # Unloading A1 or invalid code fails with 400 invalid_location
        _assert_error(
            self,
            tech_client.post("/api/operations/unload/", {"location": "A1"}, format="json"),
            400,
            "invalid_location",
        )
        _assert_error(
            self,
            tech_client.post("/api/operations/unload/", {"location": "Z9"}, format="json"),
            400,
            "invalid_location",
        )
        _assert_error(
            self,
            tech_client.post("/api/operations/unload/", {"location": "B2\n"}, format="json"),
            400,
            "invalid_location",
        )

        # Reloading previously unloaded pallet_number and barcode into same bay succeeds
        reload_res = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-A", barcode="BC-A", location="B2"),
            format="json",
        )
        self.assertEqual(reload_res.status_code, 201)

    def test_load_and_unload_ignore_shuttle_status(self):
        tech_client = self._client_for("wh_tech", "TechPassword123!")

        for shuttle_status in (Shuttle.Status.FAULT, Shuttle.Status.OFFLINE):
            self.shuttle.status = shuttle_status
            self.shuttle.save()

            load_res = tech_client.post(
                "/api/operations/load/",
                self._load_payload(
                    pallet_number=f"PLT-{shuttle_status}",
                    barcode=f"BC-{shuttle_status}",
                    location="B3",
                ),
                format="json",
            )
            self.assertEqual(load_res.status_code, 201)

            unload_res = tech_client.post(
                "/api/operations/unload/",
                {"location": "B3"},
                format="json",
            )
            self.assertEqual(unload_res.status_code, 200)

            shuttle_res = tech_client.get("/api/shuttle/")
            self.assertEqual(shuttle_res.status_code, 200)
            self.assertEqual(shuttle_res.json()["status"], shuttle_status)

    def test_unload_pallet_restricts_for_update_to_self_on_postgres_sql(self):
        tech_client = self._client_for("wh_tech", "TechPassword123!")
        load_res = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-A5", barcode="BC-A5", location="A5"),
            format="json",
        )
        self.assertEqual(load_res.status_code, 201)

        captured_queries = []
        original_first = QuerySet.first

        def capturing_first(qs):
            if qs.model is Pallet and qs.query.select_for_update:
                captured_queries.append(qs.query.clone())
            return original_first(qs)

        with patch.object(QuerySet, "first", capturing_first):
            unload_res = tech_client.post(
                "/api/operations/unload/",
                {"location": "A5"},
                format="json",
            )

        self.assertEqual(unload_res.status_code, 200)
        self.assertEqual(len(captured_queries), 1)
        query = captured_queries[0]
        self.assertEqual(query.select_for_update_of, ("self",))

        pg_conn = PgDatabaseWrapper(
            {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": "wms_db",
                "USER": "u",
                "PASSWORD": "p",
                "HOST": "localhost",
                "PORT": "5432",
                "OPTIONS": {},
                "TIME_ZONE": settings.TIME_ZONE,
                "CONN_MAX_AGE": 0,
                "CONN_HEALTH_CHECKS": False,
                "AUTOCOMMIT": True,
                "ATOMIC_REQUESTS": False,
            }
        )
        query.set_limits(high=1)
        with patch.object(pg_conn, "get_autocommit", return_value=False):
            pg_conn.features.__dict__["has_select_for_update_of"] = True
            pg_conn.features.__dict__["supports_select_for_update_with_limit"] = True
            sql, _ = query.get_compiler(connection=pg_conn).as_sql()

        self.assertIn("LEFT OUTER JOIN", sql)
        self.assertIn('FOR UPDATE OF "warehouse_pallet"', sql)
        self.assertFalse(sql.rstrip().endswith("FOR UPDATE"))

    def test_integrity_error_race_mapping_returns_409_codes(self):
        b2 = Location.objects.get(code="B2")
        c3 = Location.objects.get(code="C3")
        Pallet.objects.create(
            pallet_number="PLT-RACE",
            barcode="BC-RACE",
            item_name="Valves",
            quantity=5,
            location=b2,
            status=Pallet.Status.STORED,
            loaded_by=self.tech,
        )

        # Bypass pre-check .exists() to simulate concurrent insert hitting DB partial constraints
        with patch("django.db.models.query.QuerySet.exists", return_value=False):
            with self.assertRaises(ConflictError) as ctx_loc:
                load_pallet(
                    user=self.tech,
                    location_code="B2",
                    pallet_number="PLT-OTHER",
                    barcode="BC-OTHER",
                    item_name="Valves",
                    quantity=5,
                )
            self.assertEqual(ctx_loc.exception.default_code, "conflict")
            self.assertEqual(ctx_loc.exception.get_codes(), "location_occupied")

            with self.assertRaises(ConflictError) as ctx_pal:
                load_pallet(
                    user=self.tech,
                    location_code=c3.code,
                    pallet_number="PLT-RACE",
                    barcode="BC-OTHER",
                    item_name="Valves",
                    quantity=5,
                )
            self.assertEqual(ctx_pal.exception.get_codes(), "duplicate_pallet")

            with self.assertRaises(ConflictError) as ctx_bc:
                load_pallet(
                    user=self.tech,
                    location_code=c3.code,
                    pallet_number="PLT-OTHER",
                    barcode="BC-RACE",
                    item_name="Valves",
                    quantity=5,
                )
            self.assertEqual(ctx_bc.exception.get_codes(), "duplicate_barcode")

    def test_pallets_shuttle_and_movements_endpoints(self):
        auditor_client = self._client_for("wh_auditor", "AuditorPassword123!")
        tech_client = self._client_for("wh_tech", "TechPassword123!")

        r1 = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-1", barcode="BC-1", location="B2"),
            format="json",
        )
        r2 = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-2", barcode="BC-2", location="C3"),
            format="json",
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 201)
        tech_client.post("/api/operations/unload/", {"location": "B2"}, format="json")

        all_pallets = auditor_client.get("/api/pallets/")
        self.assertEqual(all_pallets.status_code, 200)
        self.assertEqual(len(all_pallets.json()), 2)

        stored_only = auditor_client.get("/api/pallets/?status=stored")
        self.assertEqual(stored_only.status_code, 200)
        self.assertEqual([p["pallet_number"] for p in stored_only.json()], ["PLT-2"])

        unloaded_only = auditor_client.get("/api/pallets/?status=unloaded")
        self.assertEqual(unloaded_only.status_code, 200)
        self.assertEqual([p["pallet_number"] for p in unloaded_only.json()], ["PLT-1"])

        bad_filter = auditor_client.get("/api/pallets/?status=invalid")
        _assert_error(self, bad_filter, 400, "invalid_status")

        detail_id = r1.json()["pallet"]["id"]
        detail = auditor_client.get(f"/api/pallets/{detail_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["status"], "unloaded")

        _assert_error(self, auditor_client.get("/api/pallets/999999/"), 404, "not_found")

        shuttle_res = auditor_client.get("/api/shuttle/")
        self.assertEqual(shuttle_res.status_code, 200)
        self.assertEqual(shuttle_res.json()["identifier"], "SHUTTLE-01")
        self.assertEqual(shuttle_res.json()["status"], "idle")
        self.assertEqual(shuttle_res.json()["battery_percent"], 87)

        movements_res = auditor_client.get("/api/movements/?limit=2")
        self.assertEqual(movements_res.status_code, 200)
        mv_items = movements_res.json()
        self.assertEqual(len(mv_items), 2)
        self.assertEqual(mv_items[0]["type"], "unload")
        self.assertEqual(mv_items[1]["type"], "load")
        self.assertEqual(mv_items[1]["pallet_number"], "PLT-2")

        _assert_error(self, auditor_client.get("/api/movements/?limit=0"), 400, "invalid_limit")
        _assert_error(self, auditor_client.get("/api/movements/?limit=abc"), 400, "invalid_limit")

    def test_permission_matrix_across_all_endpoints_and_roles(self):
        anon = APIClient()
        admin_client = self._client_for("wh_admin", "AdminPassword123!")
        auditor_client = self._client_for("wh_auditor", "AuditorPassword123!")
        tech_client = self._client_for("wh_tech", "TechPassword123!")

        seed_res = tech_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-PERM", barcode="BC-PERM", location="D2"),
            format="json",
        )
        self.assertEqual(seed_res.status_code, 201)
        pallet_id = seed_res.json()["pallet"]["id"]

        # Read endpoints: any authenticated role -> 200; anon -> 401
        read_paths = [
            "/api/locations/",
            "/api/pallets/",
            f"/api/pallets/{pallet_id}/",
            "/api/shuttle/",
        ]
        for path in read_paths:
            _assert_error(self, anon.get(path), 401)
            self.assertEqual(admin_client.get(path).status_code, 200)
            self.assertEqual(auditor_client.get(path).status_code, 200)
            self.assertEqual(tech_client.get(path).status_code, 200)

        # Auditor/Admin-only endpoints: technician -> 403; anon -> 401
        for path in ("/api/movements/", "/api/dashboard/"):
            _assert_error(self, anon.get(path), 401)
            _assert_error(self, tech_client.get(path), 403)
            self.assertEqual(auditor_client.get(path).status_code, 200)
            self.assertEqual(admin_client.get(path).status_code, 200)

        # Technician/Admin-only endpoints: auditor -> 403; anon -> 401
        _assert_error(
            self,
            anon.post(
                "/api/operations/load/",
                self._load_payload(pallet_number="PLT-ANON", barcode="BC-ANON", location="B3"),
                format="json",
            ),
            401,
        )
        _assert_error(
            self,
            auditor_client.post(
                "/api/operations/load/",
                self._load_payload(pallet_number="PLT-AUD", barcode="BC-AUD", location="B3"),
                format="json",
            ),
            403,
        )
        _assert_error(
            self,
            anon.post("/api/operations/unload/", {"location": "D2"}, format="json"),
            401,
        )
        _assert_error(
            self,
            auditor_client.post("/api/operations/unload/", {"location": "D2"}, format="json"),
            403,
        )

        # Admin can both load and unload
        admin_load = admin_client.post(
            "/api/operations/load/",
            self._load_payload(pallet_number="PLT-ADM", barcode="BC-ADM", location="D3"),
            format="json",
        )
        self.assertEqual(admin_load.status_code, 201)
        admin_unload = admin_client.post(
            "/api/operations/unload/", {"location": "D3"}, format="json"
        )
        self.assertEqual(admin_unload.status_code, 200)

    def test_dashboard_history_math_with_fixed_kolkata_timestamps(self):
        kolkata = ZoneInfo("Asia/Kolkata")
        fixed_now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=kolkata)

        b2 = Location.objects.get(code="B2")
        b3 = Location.objects.get(code="B3")
        c2 = Location.objects.get(code="C2")
        c3 = Location.objects.get(code="C3")
        d2 = Location.objects.get(code="D2")

        # Pallet 1: loaded Nov 22 10:00, unloaded Nov 24 15:00 -> occupies Nov 22, 23
        p1 = Pallet.objects.create(
            pallet_number="PLT-H1",
            barcode="BC-H1",
            item_name="Item A",
            quantity=10,
            location=b2,
            status=Pallet.Status.UNLOADED,
            loaded_at=datetime(2026, 11, 22, 10, 0, tzinfo=kolkata),
            unloaded_at=datetime(2026, 11, 24, 15, 0, tzinfo=kolkata),
            loaded_by=self.tech,
            unloaded_by=self.tech,
        )
        # Pallet 2: loaded Nov 23 23:59:59, unloaded Nov 25 00:00:00 -> occupies Nov 23, 24 (unloaded right after midnight on Nov 25)
        Pallet.objects.create(
            pallet_number="PLT-H2",
            barcode="BC-H2",
            item_name="Item B",
            quantity=20,
            location=b3,
            status=Pallet.Status.UNLOADED,
            loaded_at=datetime(2026, 11, 23, 23, 59, 59, tzinfo=kolkata),
            unloaded_at=datetime(2026, 11, 25, 0, 0, 0, tzinfo=kolkata),
            loaded_by=self.tech,
            unloaded_by=self.tech,
        )
        # Pallet 3: loaded Nov 24 09:00, still stored -> occupies Nov 24..28
        oldest = Pallet.objects.create(
            pallet_number="PLT-H3",
            barcode="BC-H3",
            item_name="Item A",
            quantity=30,
            location=c2,
            status=Pallet.Status.STORED,
            loaded_at=datetime(2026, 11, 24, 9, 0, tzinfo=kolkata),
            loaded_by=self.tech,
        )
        # Pallet 4: loaded Nov 26 20:00, still stored -> occupies Nov 26..28
        Pallet.objects.create(
            pallet_number="PLT-H4",
            barcode="BC-H4",
            item_name="Item C",
            quantity=45,
            location=c3,
            status=Pallet.Status.STORED,
            loaded_at=datetime(2026, 11, 26, 20, 0, tzinfo=kolkata),
            loaded_by=self.tech,
        )
        # Pallet 5: loaded Nov 28 09:00 (today), still stored -> occupies Nov 28 only
        Pallet.objects.create(
            pallet_number="PLT-H5",
            barcode="BC-H5",
            item_name="Item D",
            quantity=15,
            location=d2,
            status=Pallet.Status.STORED,
            loaded_at=datetime(2026, 11, 28, 9, 0, tzinfo=kolkata),
            loaded_by=self.tech,
        )

        # 12 movements so dashboard recent_movements caps at 10 newest
        for i in range(12):
            Movement.objects.create(
                pallet=p1,
                type=Movement.Type.LOAD,
                location_code="B2",
                user=self.tech,
                created_at=datetime(2026, 11, 22, 10, i, tzinfo=kolkata),
                pallet_number=f"PLT-M{i:02d}",
                barcode=f"BC-M{i:02d}",
                item_name="Item A",
                quantity=10,
            )

        expected_history = [
            {"date": "2026-11-22", "occupied": 1, "free": 23},
            {"date": "2026-11-23", "occupied": 2, "free": 22},
            {"date": "2026-11-24", "occupied": 2, "free": 22},
            {"date": "2026-11-25", "occupied": 1, "free": 23},
            {"date": "2026-11-26", "occupied": 2, "free": 22},
            {"date": "2026-11-27", "occupied": 2, "free": 22},
            {"date": "2026-11-28", "occupied": 3, "free": 21},
        ]
        self.assertEqual(build_occupancy_history(now=fixed_now), expected_history)

        auditor_client = self._client_for("wh_auditor", "AuditorPassword123!")
        with patch("warehouse.services.timezone.now", return_value=fixed_now):
            res = auditor_client.get("/api/dashboard/")

        self.assertEqual(res.status_code, 200)
        dash = res.json()
        self.assertEqual(dash["capacity"], 24)
        self.assertEqual(dash["occupied"], 3)
        self.assertEqual(dash["free"], 21)
        self.assertEqual(dash["history"], expected_history)
        self.assertEqual(dash["history"][-1]["occupied"], dash["occupied"])
        self.assertEqual(len(dash["recent_movements"]), 10)
        self.assertEqual(dash["recent_movements"][0]["pallet_number"], "PLT-M11")
        self.assertEqual(dash["pallets_summary"]["total_stored_units"], 90)
        self.assertEqual(dash["pallets_summary"]["distinct_items"], 3)
        self.assertEqual(dash["pallets_summary"]["oldest_stored_pallet"]["id"], oldest.id)


class ConcurrentLoadTests(SimpleTestCase):
    def test_two_concurrent_loads_to_same_location_yield_exactly_one_success(self):
        script = textwrap.dedent(
            """
            import json
            import threading
            import django

            django.setup()

            from django.core.management import call_command
            from django.db import connections
            from rest_framework.test import APIClient

            from accounts.models import User
            from warehouse.models import Location, Movement, Pallet, Shuttle

            call_command("migrate", verbosity=0)
            for row in Location.ROWS:
                for col in Location.COLUMNS:
                    code = f"{col}{row}"
                    Location.objects.create(
                        code=code,
                        row=row,
                        col=col,
                        is_transfer_point=(code == Location.TRANSFER_POINT_CODE),
                    )
            Shuttle.objects.create(
                identifier="SHUTTLE-01", status=Shuttle.Status.IDLE, battery_percent=87
            )
            User.objects.create_user(
                username="conc_tech",
                password="TechPassword123!",
                role=User.Role.TECHNICIAN,
            )
            token = APIClient().post(
                "/api/auth/login/",
                {"username": "conc_tech", "password": "TechPassword123!"},
                format="json",
            ).json()["access"]
            connections.close_all()

            barrier = threading.Barrier(2)
            results = []
            lock = threading.Lock()

            def worker(idx):
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
                try:
                    barrier.wait(timeout=5)
                    res = client.post(
                        "/api/operations/load/",
                        {
                            "pallet_number": f"PLT-CONC-{idx}",
                            "barcode": f"BC-CONC-{idx}",
                            "item_name": "Concurrent Item",
                            "quantity": 10,
                            "location": "C4",
                        },
                        format="json",
                    )
                    body = res.json()
                    with lock:
                        results.append((res.status_code, body.get("code", "")))
                finally:
                    connections.close_all()

            t1 = threading.Thread(target=worker, args=(1,))
            t2 = threading.Thread(target=worker, args=(2,))
            t1.start()
            t2.start()
            t1.join(timeout=15)
            t2.join(timeout=15)

            print(json.dumps({
                "results": results,
                "stored_count": Pallet.objects.filter(
                    location__code="C4", status=Pallet.Status.STORED
                ).count(),
                "movement_count": Movement.objects.filter(location_code="C4").count(),
            }))
            """
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "concurrent.sqlite3")
            env = {
                **os.environ,
                "SQLITE_PATH": db_path,
                "DJANGO_SETTINGS_MODULE": "config.settings",
                "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost,testserver",
            }
            proc = subprocess.run(
                [sys.executable, "-c", script],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])

        results = payload["results"]
        statuses = sorted(status_code for status_code, _ in results)
        self.assertEqual(statuses, [201, 409], msg=results)
        codes = [code for status_code, code in results if status_code == 409]
        self.assertEqual(codes, ["location_occupied"])
        self.assertEqual(payload["stored_count"], 1)
        self.assertEqual(payload["movement_count"], 1)

import io
import os
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from warehouse.models import Location, Movement, Pallet, Shuttle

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

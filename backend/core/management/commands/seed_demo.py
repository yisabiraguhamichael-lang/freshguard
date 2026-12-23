"""
Create a deterministic demo dataset for FreshGuard.

The command is safe to run repeatedly:

* demo accounts are created or updated and their documented passwords reset,
* fridges are upserted by ``device_uid``,
* food rows are upserted by ``(device, name)`` and their expiry dates refreshed,
* telemetry is only generated when a demo fridge has no readings yet.

Usage
-----
    pipenv run python manage.py seed_demo
    pipenv run python manage.py seed_demo --no-sensors
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core.models import FoodItem, SensorLog
from devices.models import FridgeDevice

User = get_user_model()

ADMIN_ACCOUNT = {
    "username": "admin",
    "email": "admin@freshguard.local",
    "password": "Admin12345!",
    "first_name": "Amina",
    "last_name": "Uwase",
}

CUSTOMER_ACCOUNT = {
    "username": "demo",
    "email": "demo@freshguard.local",
    "password": "Demo12345!",
    "first_name": "Jean",
    "last_name": "Mugisha",
}

# (device_uid, display name, owner key)
DEVICES = [
    ("FRIDGE-001", "Kitchen fridge", "demo"),
    ("FRIDGE-002", "Garage freezer", "demo"),
    ("FRIDGE-003", "Office fridge", "admin"),
]

# (device_uid, name, category, quantity, expiry offset in days, storage location)
FOOD_ITEMS = [
    ("FRIDGE-001", "Greek yoghurt", "Dairy", 2, 6, "Fridge"),
    ("FRIDGE-001", "Baby spinach", "Vegetables", 1, 2, "Fridge"),
    ("FRIDGE-001", "Cooked rice", "Leftovers", 1, 1, "Fridge"),
    ("FRIDGE-001", "Cheddar cheese", "Dairy", 1, 18, "Fridge"),
    ("FRIDGE-001", "Orange juice", "Beverages", 1, 9, "Fridge"),
    ("FRIDGE-001", "Strawberries", "Fruit", 1, -2, "Fridge"),
    ("FRIDGE-002", "Chicken thighs", "Meat", 2, 75, "Freezer"),
    ("FRIDGE-002", "Frozen peas", "Frozen", 1, 140, "Freezer"),
    ("FRIDGE-002", "Vanilla ice cream", "Frozen", 1, 60, "Freezer"),
    ("FRIDGE-002", "Salmon fillets", "Seafood", 2, 45, "Freezer"),
    ("FRIDGE-003", "Sourdough bread", "Bakery", 1, 4, "Pantry"),
    ("FRIDGE-003", "Tomatoes", "Vegetables", 4, 5, "Fridge"),
    ("FRIDGE-003", "Milk", "Dairy", 1, 0, "Fridge"),
    ("FRIDGE-003", "Apples", "Fruit", 6, 14, "Fridge"),
]


class Command(BaseCommand):
    help = "Seed demo accounts, fridges, food inventory and sensor telemetry."

    def add_arguments(self, parser):
        parser.add_argument(
            "--no-sensors",
            action="store_true",
            help="Skip telemetry generation for demo fridges.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        admin = self._upsert_user(ADMIN_ACCOUNT, role=User.Role.ADMIN, is_staff=True)
        customer = self._upsert_user(CUSTOMER_ACCOUNT, role=User.Role.CUSTOMER, is_staff=False)
        owners = {"admin": admin, "demo": customer}

        devices: dict[str, FridgeDevice] = {}
        for uid, name, owner_key in DEVICES:
            device, created = FridgeDevice.objects.update_or_create(
                device_uid=uid,
                defaults={"name": name, "owner": owners[owner_key]},
            )
            devices[uid] = device
            self.stdout.write(
                self.style.SUCCESS(f"{'Created' if created else 'Updated'} device {uid} ({name})")
            )

        food_created = 0
        food_updated = 0
        today = timezone.localdate()
        for uid, name, category, quantity, offset, location in FOOD_ITEMS:
            device = devices[uid]
            _, created = FoodItem.objects.update_or_create(
                device=device,
                name=name,
                defaults={
                    "category": category,
                    "quantity": quantity,
                    "expiry_date": today + timedelta(days=offset),
                    "storage_location": location,
                    "added_by": device.owner,
                },
            )
            food_created += int(created)
            food_updated += int(not created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Food inventory: {food_created} created, {food_updated} refreshed."
            )
        )

        if options["no_sensors"]:
            self.stdout.write(self.style.WARNING("Skipped sensor telemetry (--no-sensors)."))
        else:
            readings = self._seed_sensors(devices)
            self.stdout.write(
                self.style.SUCCESS(f"Sensor telemetry: {readings} new readings generated.")
            )

        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING("Demo accounts"))
        self.stdout.write(f"  System owner : {ADMIN_ACCOUNT['username']} / {ADMIN_ACCOUNT['password']}")
        self.stdout.write(f"  Customer     : {CUSTOMER_ACCOUNT['username']} / {CUSTOMER_ACCOUNT['password']}")
        self.stdout.write("")
        self.stdout.write(self.style.WARNING("Change these passwords before exposing the app publicly."))

    def _upsert_user(self, account: dict, *, role: str, is_staff: bool):
        username = account["username"]
        user, created = User.objects.get_or_create(
            username=username,
            defaults={"email": account["email"]},
        )
        user.email = account["email"]
        user.first_name = account["first_name"]
        user.last_name = account["last_name"]
        user.role = role
        user.is_staff = is_staff
        user.is_active = True
        user.set_password(account["password"])
        user.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if created else 'Updated'} {role.lower()} account '{username}'"
            )
        )
        return user

    def _seed_sensors(self, devices: dict[str, FridgeDevice]) -> int:
        created = 0
        now = timezone.now()

        for uid, device in devices.items():
            if SensorLog.objects.filter(device=device).exists():
                device.is_online = True
                device.save(update_fields=["is_online"])
                continue

            readings = []
            for index in range(18):
                # Deterministic, realistic drift: colder in the freezer, gentle
                # zig-zags so the dashboard trend chart has something to show.
                base_temp = 4.2 if device.name != "Garage freezer" else -18.0
                temp_delta = ((index % 5) - 2) * 0.28 + (0.12 if index > 12 else 0)
                humidity_base = 62 if device.name != "Garage freezer" else 48
                readings.append(
                    SensorLog(
                        device=device,
                        temperature=Decimal(str(round(base_temp + temp_delta, 2))),
                        humidity=Decimal(
                            str(round(humidity_base + ((index % 4) - 1.5) * 2.1, 2))
                        ),
                        air_quality=Decimal(str(280 + (index % 6) * 45)),
                        timestamp=now - timedelta(minutes=30 * (18 - index)),
                    )
                )
            SensorLog.objects.bulk_create(readings)
            device.is_online = True
            device.save(update_fields=["is_online"])
            created += len(readings)

        return created

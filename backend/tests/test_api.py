"""
API integration tests for authentication, devices, inventory, sensors and chat.

Run with:
    cd backend
    pytest

The chatbot network calls are mocked so the suite is deterministic and offline.
"""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from core.models import ChatMessage, FoodItem, SensorLog
from devices.models import FridgeDevice
from users.models import User
from utils.chatbot import ChatbotResult, answer_question

pytestmark = pytest.mark.django_db

PASSWORD = "S3cure-Fridge-Pass!"


def bearer_token(user: User) -> str:
    """Create a valid JWT access token for a test user."""
    return str(RefreshToken.for_user(user).access_token)


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def customer() -> User:
    return User.objects.create_user(
        username="customer1",
        email="customer1@example.com",
        password=PASSWORD,
        first_name="Aline",
        last_name="Uwase",
    )


@pytest.fixture
def other_customer() -> User:
    return User.objects.create_user(
        username="customer2",
        email="customer2@example.com",
        password=PASSWORD,
    )


@pytest.fixture
def admin_user() -> User:
    return User.objects.create_superuser(
        username="owner",
        email="owner@example.com",
        password=PASSWORD,
    )


@pytest.fixture
def authenticated_client_factory():
    """Return a factory that creates an APIClient authenticated as a user."""

    def _make(user: User) -> APIClient:
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {bearer_token(user)}")
        return client

    return _make


@pytest.fixture
def customer_client(authenticated_client_factory, customer) -> APIClient:
    return authenticated_client_factory(customer)


@pytest.fixture
def other_customer_client(authenticated_client_factory, other_customer) -> APIClient:
    return authenticated_client_factory(other_customer)


@pytest.fixture
def admin_client(authenticated_client_factory, admin_user) -> APIClient:
    return authenticated_client_factory(admin_user)


@pytest.fixture
def device(customer) -> FridgeDevice:
    return FridgeDevice.objects.create(
        device_uid="FRIDGE-001",
        name="Kitchen Smart Fridge",
        owner=customer,
    )


@pytest.fixture
def other_device(other_customer) -> FridgeDevice:
    return FridgeDevice.objects.create(
        device_uid="FRIDGE-002",
        name="Second Kitchen Fridge",
        owner=other_customer,
    )


# ---------------------------------------------------------------------------
# Authentication and role permissions
# ---------------------------------------------------------------------------


class TestAuthentication:
    def test_customer_registration_hashes_password_and_assigns_role(self, api_client):
        response = api_client.post(
            reverse("users:register"),
            {
                "username": "newcustomer",
                "email": "NewCustomer@Example.com",
                "password": PASSWORD,
                "password_confirm": PASSWORD,
                "first_name": "Eric",
                "last_name": "Mugisha",
            },
            format="json",
        )

        assert response.status_code == 201
        assert response.data["role"] == User.Role.CUSTOMER
        assert "password" not in response.data
        user = User.objects.get(username="newcustomer")
        assert user.check_password(PASSWORD)
        assert user.email == "newcustomer@example.com"

    def test_registration_rejects_password_mismatch(self, api_client):
        response = api_client.post(
            reverse("users:register"),
            {
                "username": "mismatch",
                "email": "mismatch@example.com",
                "password": PASSWORD,
                "password_confirm": "Different-Pass-123!",
            },
            format="json",
        )

        assert response.status_code == 400
        assert "password_confirm" in response.data
        assert not User.objects.filter(username="mismatch").exists()

    def test_login_accepts_email_and_returns_role_and_profile(self, api_client, customer):
        response = api_client.post(
            reverse("users:login"),
            {"username": customer.email, "password": PASSWORD},
            format="json",
        )

        assert response.status_code == 200
        assert "access" in response.data
        assert "refresh" in response.data
        assert response.data["user"]["role"] == User.Role.CUSTOMER
        assert response.data["user"]["username"] == customer.username

    def test_me_requires_jwt_and_returns_current_user(self, api_client, customer, customer_client):
        unauthorized = api_client.get(reverse("users:me"))
        assert unauthorized.status_code == 401

        response = customer_client.get(reverse("users:me"))
        assert response.status_code == 200
        assert response.data["id"] == customer.id

    def test_admin_can_list_users_but_customer_cannot(
        self, customer, customer_client, admin_client
    ):
        denied = customer_client.get(reverse("users:user-list"))
        assert denied.status_code == 403

        allowed = admin_client.get(reverse("users:user-list"))
        assert allowed.status_code == 200
        assert len(allowed.data) == 2
        assert allowed.data[0]["username"] == "owner"


# ---------------------------------------------------------------------------
# Device registration and isolation
# ---------------------------------------------------------------------------


class TestDevices:
    def test_customer_registers_device_with_generated_api_key(self, customer, customer_client):
        response = customer_client.post(
            reverse("devices:device-list"),
            {"device_uid": "fridge-100", "name": " Utility Fridge "},
            format="json",
        )

        assert response.status_code == 201
        assert response.data["device_uid"] == "FRIDGE-100"
        assert response.data["name"] == "Utility Fridge"
        assert response.data["owner"] == customer.id
        assert len(response.data["api_key"]) >= 32

    def test_customer_only_sees_own_devices_while_admin_sees_all(
        self,
        device,
        other_device,
        customer_client,
        admin_client,
    ):
        customer_response = customer_client.get(reverse("devices:device-list"))
        assert customer_response.status_code == 200
        assert [item["id"] for item in customer_response.data] == [device.id]

        admin_response = admin_client.get(reverse("devices:device-list"))
        assert admin_response.status_code == 200
        assert {item["id"] for item in admin_response.data} == {
            device.id,
            other_device.id,
        }

    def test_customer_cannot_read_another_customers_device(
        self, other_device, customer_client
    ):
        response = customer_client.get(
            reverse("devices:device-detail", args=[other_device.id])
        )
        assert response.status_code == 404

    def test_rotate_key_invalidates_previous_key(self, device, customer_client):
        old_key = device.api_key
        response = customer_client.post(
            reverse("devices:device-rotate-key", args=[device.id])
        )

        assert response.status_code == 200
        assert response.data["api_key"] != old_key
        device.refresh_from_db()
        assert device.api_key == response.data["api_key"]


# ---------------------------------------------------------------------------
# Food inventory
# ---------------------------------------------------------------------------


class TestInventory:
    def test_create_food_on_owned_device(self, customer, device, customer_client):
        expiry = timezone.localdate() + timedelta(days=10)
        response = customer_client.post(
            reverse("core:food-list"),
            {
                "device": device.id,
                "name": "  Milk ",
                "category": "Dairy",
                "quantity": 2,
                "expiry_date": expiry.isoformat(),
                "storage_location": "Fridge",
            },
            format="json",
        )

        assert response.status_code == 201
        assert response.data["name"] == "Milk"
        assert response.data["added_by"] == customer.id
        assert response.data["freshness_status"] == "fresh"
        assert response.data["days_until_expiry"] == 10

    def test_cannot_create_food_on_another_customers_device(
        self, other_device, customer_client
    ):
        response = customer_client.post(
            reverse("core:food-list"),
            {
                "device": other_device.id,
                "name": "Yogurt",
                "category": "Dairy",
                "quantity": 1,
                "expiry_date": timezone.localdate().isoformat(),
                "storage_location": "Fridge",
            },
            format="json",
        )

        assert response.status_code == 400
        assert "device" in response.data

    def test_inventory_is_owner_scoped_and_status_filterable(
        self, customer, other_customer, device, other_device
    ):
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Expired Spinach",
            category="Vegetable",
            quantity=1,
            expiry_date=timezone.localdate() - timedelta(days=1),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Fresh Apple",
            category="Fruit",
            quantity=4,
            expiry_date=timezone.localdate() + timedelta(days=12),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        FoodItem.objects.create(
            device=other_device,
            added_by=other_customer,
            name="Private Cheese",
            category="Dairy",
            quantity=1,
            expiry_date=timezone.localdate() + timedelta(days=5),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )

        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {bearer_token(customer)}")

        all_response = client.get(reverse("core:food-list"))
        assert all_response.status_code == 200
        assert {item["name"] for item in all_response.data} == {
            "Expired Spinach",
            "Fresh Apple",
        }

        expired_response = client.get(reverse("core:food-list"), {"status": "expired"})
        assert expired_response.status_code == 200
        assert [item["name"] for item in expired_response.data] == ["Expired Spinach"]

    def test_quantity_must_be_positive(self, device, customer_client):
        response = customer_client.post(
            reverse("core:food-list"),
            {
                "device": device.id,
                "name": "Orange",
                "category": "Fruit",
                "quantity": 0,
                "expiry_date": timezone.localdate().isoformat(),
                "storage_location": "Fridge",
            },
            format="json",
        )
        assert response.status_code == 400
        assert "quantity" in response.data

    def test_multipart_create_keeps_uploaded_image_and_exposes_url(
        self, device, customer_client, tmp_path
    ):
        png = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x05\x02"
            b"\x00\xa2\xc2\xb0\x1f\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        upload = SimpleUploadedFile("apple.jpg", png, content_type="image/png")
        with override_settings(MEDIA_ROOT=tmp_path):
            response = customer_client.post(
                reverse("core:food-list"),
                {
                    "device": device.id,
                    "name": "apple",
                    "category": "Fruit",
                    "quantity": 1,
                    "expiry_date": (timezone.localdate() + timedelta(days=30)).isoformat(),
                    "storage_location": "Fridge",
                    "image": upload,
                },
                format="multipart",
            )

            assert response.status_code == 201, response.data
            item = FoodItem.objects.get(id=response.data["id"])
            assert item.added_by_id == device.owner_id
            assert response.data["added_by"] == device.owner_id
            assert item.image.name.startswith("food-images/apple")
            assert item.image.name.endswith(".jpg")
            assert response.data["image_url"].startswith("http://testserver/media/food-images/")
            assert (tmp_path / item.image.name).exists()

    def test_new_customer_can_save_image_without_registering_a_device(
        self, customer, customer_client, other_customer_client, tmp_path
    ):
        png = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x05\x02"
            b"\x00\xa2\xc2\xb0\x1f\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        upload = SimpleUploadedFile("apple.png", png, content_type="image/png")
        with override_settings(MEDIA_ROOT=tmp_path):
            response = customer_client.post(
                reverse("core:food-list"),
                {
                    "name": "Apple",
                    "category": "Fruit",
                    "quantity": 1,
                    "expiry_date": (timezone.localdate() + timedelta(days=30)).isoformat(),
                    "storage_location": "Fridge",
                    "image": upload,
                },
                format="multipart",
            )

            assert response.status_code == 201, response.data
            item = FoodItem.objects.get(id=response.data["id"])
            assert item.device is None
            assert item.added_by_id == customer.id
            assert item.image.name.startswith("food-images/apple")
            assert response.data["device_name"] is None
            assert [entry["id"] for entry in customer_client.get(reverse("core:food-list")).data] == [
                item.id
            ]
            assert other_customer_client.get(reverse("core:food-list")).data == []


class TestFoodStorageGuide:
    """AI Insights uses these suggestions to pre-fill inventory entries."""

    def test_known_food_returns_location_and_expiry(self, customer_client):
        response = customer_client.get(
            reverse("core:food-storage-guide"), {"food": "Apple"}
        )

        assert response.status_code == 200
        assert response.data["food"] == "apple"
        assert response.data["category"] == "Fruit"
        assert response.data["storage_location"] == "Fridge"
        assert response.data["shelf_life_days"] == 30
        assert response.data["suggested_expiry_date"] == (
            timezone.localdate() + timedelta(days=30)
        ).isoformat()
        assert "crisper" in response.data["tip"]

    def test_unknown_food_returns_404(self, customer_client):
        response = customer_client.get(
            reverse("core:food-storage-guide"), {"food": "pizza"}
        )
        assert response.status_code == 404

    def test_missing_food_returns_400(self, customer_client):
        response = customer_client.get(reverse("core:food-storage-guide"))
        assert response.status_code == 400

    def test_guide_requires_authentication(self, api_client):
        response = api_client.get(
            reverse("core:food-storage-guide"), {"food": "apple"}
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# Sensor ingestion: JWT and hardware API key
# ---------------------------------------------------------------------------


class TestSensors:
    def test_customer_can_submit_simulated_reading_with_jwt(
        self, device, customer_client
    ):
        response = customer_client.post(
            reverse("core:sensor-list"),
            {
                "device": device.id,
                "temperature": "3.50",
                "humidity": "61.20",
                "air_quality": "48",
            },
            format="json",
        )

        assert response.status_code == 201
        assert response.data["device"] == device.id
        device.refresh_from_db()
        assert device.is_online is True
        assert SensorLog.objects.count() == 1

    def test_esp32_can_submit_with_api_key_without_jwt(self, device):
        client = APIClient()
        client.credentials(HTTP_X_DEVICE_API_KEY=device.api_key)

        response = client.post(
            reverse("core:sensor-list"),
            {
                "temperature": "2.75",
                "humidity": "58.00",
                "air_quality": "31",
            },
            format="json",
        )

        assert response.status_code == 201
        reading = SensorLog.objects.get()
        assert reading.device_id == device.id
        device.refresh_from_db()
        assert device.is_online is True

    def test_invalid_device_api_key_is_rejected(self):
        client = APIClient()
        client.credentials(HTTP_X_DEVICE_API_KEY="not-a-real-key")
        response = client.post(
            reverse("core:sensor-list"),
            {"temperature": "3.00", "humidity": "50.00"},
            format="json",
        )
        assert response.status_code == 401

    def test_api_key_cannot_spoof_another_device(self, device, other_device):
        client = APIClient()
        client.credentials(HTTP_X_DEVICE_API_KEY=device.api_key)
        response = client.post(
            reverse("core:sensor-list"),
            {
                "device": other_device.id,
                "temperature": "3.00",
                "humidity": "50.00",
            },
            format="json",
        )

        assert response.status_code == 400
        assert "device" in response.data
        assert SensorLog.objects.count() == 0

    def test_customer_cannot_post_to_another_device(
        self, other_device, customer_client
    ):
        response = customer_client.post(
            reverse("core:sensor-list"),
            {
                "device": other_device.id,
                "temperature": "3.00",
                "humidity": "50.00",
            },
            format="json",
        )
        assert response.status_code == 403

    def test_latest_endpoint_returns_newest_reading(self, device, customer_client):
        older = SensorLog.objects.create(
            device=device,
            temperature=6,
            humidity=50,
            timestamp=timezone.now() - timedelta(hours=1),
        )
        newer = SensorLog.objects.create(
            device=device,
            temperature=2,
            humidity=45,
            timestamp=timezone.now(),
        )

        response = customer_client.get(
            reverse("core:sensor-latest"), {"device": device.id}
        )
        assert response.status_code == 200
        assert response.data["id"] == newer.id
        assert response.data["id"] != older.id

    def test_analytics_summary_counts_inventory_and_telemetry(
        self, customer, device, customer_client
    ):
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Fresh Pear",
            quantity=2,
            expiry_date=timezone.localdate() + timedelta(days=8),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Old Lettuce",
            quantity=1,
            expiry_date=timezone.localdate() - timedelta(days=1),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        SensorLog.objects.create(device=device, temperature=3, humidity=55)

        response = customer_client.get(reverse("core:analytics-summary"))
        assert response.status_code == 200
        assert response.data["scope"] == "customer"
        assert response.data["total_food_items"] == 2
        assert response.data["fresh_items"] == 1
        assert response.data["expired_items"] == 1
        assert response.data["latest_sensor"]["device"] == device.id
        assert "users" not in response.data

    def test_admin_analytics_includes_system_user_counts(
        self, admin_client, admin_user, customer
    ):
        response = admin_client.get(reverse("core:analytics-summary"))
        assert response.status_code == 200
        assert response.data["scope"] == "admin"
        assert response.data["users"]["total"] == 2
        assert response.data["users"]["admins"] == 1
        assert response.data["users"]["customers"] == 1


# ---------------------------------------------------------------------------
# Chatbot API
# ---------------------------------------------------------------------------


class TestChat:
    def test_chat_persists_exchange_and_returns_translation(
        self, customer, customer_client, monkeypatch
    ):
        def fake_answer(message, language="en", user=None):
            return ChatbotResult(
                answer=f"Réponse pour {message}",
                source="Wikipedia: Test",
                language=language,
                query=message,
            )

        monkeypatch.setattr("core.views.answer_question", fake_answer)
        response = customer_client.post(
            reverse("core:chat"),
            {"message": "Comment conserver le lait?", "language": "fr"},
            format="json",
        )

        assert response.status_code == 201
        assert response.data["language"] == "fr"
        assert response.data["bot_response"].startswith("Réponse")
        stored = ChatMessage.objects.get(user=customer)
        assert stored.user_message == "Comment conserver le lait?"
        assert stored.language == "fr"

    def test_chat_rejects_unsupported_language(self, customer_client):
        response = customer_client.post(
            reverse("core:chat"),
            {"message": "Hello", "language": "de"},
            format="json",
        )
        assert response.status_code == 400
        assert "language" in response.data

    def test_chat_history_is_private_to_current_user(
        self, customer, other_customer, customer_client
    ):
        ChatMessage.objects.create(
            user=customer,
            user_message="Mine",
            bot_response="Mine too",
            language="en",
        )
        ChatMessage.objects.create(
            user=other_customer,
            user_message="Private",
            bot_response="Private answer",
            language="en",
        )

        response = customer_client.get(reverse("core:chat"))
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["user_message"] == "Mine"

    def test_chat_answers_live_fridge_inventory(
        self, customer_client, customer, device, other_device, other_customer
    ):
        today = timezone.localdate()
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Apple",
            category="Fruit",
            quantity=4,
            expiry_date=today + timedelta(days=10),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Spinach",
            category="Vegetable",
            quantity=2,
            expiry_date=today + timedelta(days=2),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Frozen Peas",
            category="Vegetable",
            quantity=1,
            expiry_date=today + timedelta(days=30),
            storage_location=FoodItem.StorageLocation.FREEZER,
        )
        FoodItem.objects.create(
            device=other_device,
            added_by=other_customer,
            name="Private Milk",
            category="Dairy",
            quantity=1,
            expiry_date=today + timedelta(days=5),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )

        response = customer_client.post(
            reverse("core:chat"),
            {"message": "Show me the food I have in the fridge", "language": "en"},
            format="json",
        )

        assert response.status_code == 201
        answer = response.data["bot_response"]
        assert "You have 2 food items in the Fridge" in answer
        assert "Apple" in answer
        assert "Spinach" in answer
        assert "Frozen Peas" not in answer
        assert "Private Milk" not in answer

    def test_chat_lists_real_categories_and_fruits(
        self, customer_client, customer, device
    ):
        today = timezone.localdate()
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Apple",
            category="Fruit",
            quantity=3,
            expiry_date=today + timedelta(days=9),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )
        FoodItem.objects.create(
            device=device,
            added_by=customer,
            name="Carrot",
            category="Vegetable",
            quantity=2,
            expiry_date=today + timedelta(days=14),
            storage_location=FoodItem.StorageLocation.FRIDGE,
        )

        categories = customer_client.post(
            reverse("core:chat"),
            {"message": "What categories do I have?", "language": "en"},
            format="json",
        )
        assert categories.status_code == 201
        assert "Fruit" in categories.data["bot_response"]
        assert "Vegetable" in categories.data["bot_response"]

        fruits = customer_client.post(
            reverse("core:chat"),
            {"message": "Show me the fruits I have", "language": "en"},
            format="json",
        )
        assert fruits.status_code == 201
        assert "Apple" in fruits.data["bot_response"]
        assert "Carrot" not in fruits.data["bot_response"]


# ---------------------------------------------------------------------------
# Chatbot engine fallback (offline, deterministic)
# ---------------------------------------------------------------------------


def test_chatbot_uses_curated_guide_when_wikipedia_is_unavailable(monkeypatch):
    monkeypatch.setattr(
        "utils.chatbot._wikipedia_lookup",
        lambda _query, **_kwargs: None,
    )
    result = answer_question("How long can I keep milk in the fridge?", "en")

    assert result.language == "en"
    assert "milk" in result.answer.lower()
    assert result.source == "Built-in food storage guide"


def test_chatbot_answers_fridge_temperature_without_wikipedia(monkeypatch):
    """A general temperature question must not return an unrelated article."""

    def fail_lookup(*_args, **_kwargs):
        raise AssertionError("Wikipedia must not be queried when no food is named.")

    monkeypatch.setattr("utils.chatbot._wikipedia_lookup", fail_lookup)
    result = answer_question("What temperature should my fridge be?", "en")

    assert result.language == "en"
    assert result.source == "Built-in food storage guide"
    assert "1-4 celsius" in result.answer.lower()
    assert "thermometer" in result.answer.lower()


def test_chatbot_answers_leftover_storage_question(monkeypatch):
    def fail_lookup(*_args, **_kwargs):
        raise AssertionError("Wikipedia must not be queried when no food is named.")

    monkeypatch.setattr("utils.chatbot._wikipedia_lookup", fail_lookup)
    result = answer_question("How should I store leftovers safely?", "en")

    assert "leftovers" in result.answer.lower()
    assert "3-4 days" in result.answer.lower()
    assert result.source == "Built-in food storage guide"


def test_chatbot_answers_power_cut_question(monkeypatch):
    def fail_lookup(*_args, **_kwargs):
        raise AssertionError("Wikipedia must not be queried when no food is named.")

    monkeypatch.setattr("utils.chatbot._wikipedia_lookup", fail_lookup)
    result = answer_question("What should I do during a power cut?", "en")

    assert "doors closed" in result.answer.lower()
    assert "4 hours" in result.answer.lower()
    assert result.source == "Built-in food storage guide"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("At what temp should the fridge be?", "1-4 celsius"),
        ("How do I keep vegetables fresh?", "crisper drawer"),
        ("My leftovers have been in the fridge for 5 days, are they safe?", "3-4 days"),
        ("How do I defrost food safely?", "thaw frozen food"),
        ("How should I clean the fridge door seals?", "warm soapy water"),
        ("Should I refrigerate bananas?", "room temperature"),
    ],
)
def test_chatbot_topic_phrasings(monkeypatch, question, expected):
    monkeypatch.setattr(
        "utils.chatbot._wikipedia_lookup",
        lambda *_args, **_kwargs: None,
    )
    result = answer_question(question, "en")

    assert result.source == "Built-in food storage guide"
    assert expected in result.answer.lower()


def test_chatbot_returns_friendly_guidance_for_unrelated_questions(monkeypatch):
    def fail_lookup(*_args, **_kwargs):
        raise AssertionError("Wikipedia must not be queried when no food is named.")

    monkeypatch.setattr("utils.chatbot._wikipedia_lookup", fail_lookup)
    result = answer_question("Can you recommend a good film?", "en")

    assert result.answer.startswith("I can help with")
    assert "shelf life" in result.answer.lower()
    assert "wikipedia" not in result.answer.lower()
    assert result.source == "Built-in food storage guide"


def test_chatbot_still_uses_wikipedia_for_known_food(monkeypatch):
    monkeypatch.setattr(
        "utils.chatbot._wikipedia_lookup",
        lambda *_args, **_kwargs: ("Rice", "Rice is a cereal grain."),
    )
    result = answer_question("How long can I keep cooked rice in the fridge?", "en")

    assert "one day" in result.answer.lower()
    assert "More context from Wikipedia" in result.answer
    assert "Rice is a cereal grain." in result.answer
    assert result.source == "Wikipedia: Rice"


# ---------------------------------------------------------------------------
# Personalised greetings and FreshGuard product answers
# ---------------------------------------------------------------------------


def test_chat_greets_signed_in_user_by_username(customer_client, customer):
    response = customer_client.post(
        reverse("core:chat"), {"message": "hello", "language": "en"}, format="json"
    )

    assert response.status_code == 201
    answer = response.data["bot_response"]
    assert answer.startswith("Welcome customer1 as user.")
    assert "FreshGuard assistant" in answer
    assert ChatMessage.objects.filter(user=customer).count() == 1


def test_chatbot_greets_anonymous_visitor():
    result = answer_question("Hi!", "en")

    assert result.answer.startswith("Welcome to FreshGuard.")
    assert result.source == "FreshGuard assistant"


def test_chatbot_answers_what_is_freshguard_offline(monkeypatch):
    def fail_lookup(*_args, **_kwargs):
        raise AssertionError("Wikipedia must not be queried for product questions.")

    monkeypatch.setattr("utils.chatbot._wikipedia_lookup", fail_lookup)
    result = answer_question("What is FreshGuard?", "en")

    assert result.source == "FreshGuard guide"
    assert "smart food-storage assistant" in result.answer.lower()


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What can you do?", "FreshGuard assistant"),
        ("How does it work?", "three steps"),
        ("How do I scan food with the camera?", "MobileNetV2"),
        ("How do I add food to my inventory?", "Inventory page"),
        ("How do I connect a device?", "ESP32"),
        ("How do I get an alert when food expires?", "expiring soon"),
        ("How do I reset my password?", "password-reset link"),
    ],
)
def test_chatbot_answers_freshguard_product_questions(monkeypatch, question, expected):
    monkeypatch.setattr("utils.chatbot._wikipedia_lookup", lambda *_a, **_k: None)
    result = answer_question(question, "en")

    assert result.source == "FreshGuard guide"
    assert expected.lower() in result.answer.lower()


def test_chatbot_answers_product_question_before_inventory(customer):
    result = answer_question("How do I add food to my inventory?", "en", user=customer)

    assert result.source == "FreshGuard guide"
    assert "Inventory page" in result.answer


def test_chatbot_combines_greeting_with_freshguard_question(customer):
    result = answer_question("hello, how do I add food?", "en", user=customer)

    assert result.answer.startswith("Welcome customer1 as user.")
    assert "Inventory page" in result.answer
    assert result.source == "FreshGuard guide"

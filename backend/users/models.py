"""Custom user model with explicit ADMIN and CUSTOMER roles."""

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower


class UserManager(BaseUserManager):
    """Manager that treats email as a required, case-insensitive identifier."""

    use_in_migrations = True

    def _create_user(self, username: str, email: str, password: str | None, **extra_fields):
        if not username:
            raise ValueError("A username is required.")
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).lower()
        user = self.model(username=username.strip(), email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, username: str, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("role", User.Role.CUSTOMER)
        return self._create_user(username, email, password, **extra_fields)

    def create_superuser(self, username: str, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.ADMIN)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("A superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("A superuser must have is_superuser=True.")
        return self._create_user(username, email, password, **extra_fields)


class User(AbstractUser):
    """Application user with a system-owner or end-customer role."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "System Owner"
        CUSTOMER = "CUSTOMER", "Customer"

    email = models.EmailField("email address", unique=True)
    role = models.CharField(
        max_length=16,
        choices=Role.choices,
        default=Role.CUSTOMER,
        db_index=True,
        help_text="Administrators manage every account and device in the system.",
    )

    objects = UserManager()

    REQUIRED_FIELDS = ["email"]

    class Meta:
        ordering = ["-date_joined"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="users_user_email_ci_unique"),
        ]

    def save(self, *args, **kwargs):
        # Superusers are always system owners, even when created through Django's
        # legacy management commands without an explicit role argument.
        if self.is_superuser:
            self.role = self.Role.ADMIN
        if self.email:
            self.email = self.email.lower().strip()
        super().save(*args, **kwargs)

    @property
    def is_admin_role(self) -> bool:
        """Return True for system owners regardless of Django's staff flag."""
        return self.role == self.Role.ADMIN or self.is_superuser or self.is_staff

    @property
    def display_name(self) -> str:
        """Human-friendly name used in API responses and the UI."""
        full_name = f"{self.first_name} {self.last_name}".strip()
        return full_name or self.username

    def __str__(self) -> str:
        return f"{self.username} ({self.get_role_display()})"

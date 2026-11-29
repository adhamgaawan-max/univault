from django.apps import AppConfig


class AuditConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "audit"

    def ready(self):
        from django.contrib.auth.models import update_last_login
        from django.contrib.auth.signals import user_logged_in

        # signals.on_login records the previous login before updating last_login,
        # so Django's own last_login update must not run first.
        user_logged_in.disconnect(update_last_login, dispatch_uid="update_last_login")
        from . import signals  # noqa: F401  (connects the login, logout and lockout signals)

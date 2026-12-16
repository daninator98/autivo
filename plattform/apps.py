from django.apps import AppConfig


class PlattformConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "plattform"
    verbose_name = "Plattform (Mandanten, Module, Abos)"

    def ready(self):
        from . import signale  # noqa: F401

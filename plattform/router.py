"""Plattform-Modelle liegen in der Datenbank „zentrale“, alles andere in der Datenbank der jeweiligen Firma."""
ZENTRALE = "zentrale"


def _plattform(model):
    return model._meta.app_label == "plattform"


class PlattformRouter:
    def db_for_read(self, model, **hints):
        return ZENTRALE if _plattform(model) else None

    def db_for_write(self, model, **hints):
        return ZENTRALE if _plattform(model) else None

    def allow_relation(self, a, b, **hints):
        if _plattform(a) or _plattform(b):
            return _plattform(a) and _plattform(b)
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label == "plattform":
            return db == ZENTRALE
        return db != ZENTRALE

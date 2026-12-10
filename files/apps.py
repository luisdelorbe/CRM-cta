from django.apps import AppConfig


class FilesConfig(AppConfig):
    name = "files"
    verbose_name = "Documents"

    def ready(self):
        from audit.tracking import track

        from . import registry
        from .models import Document

        track(Document)
        # Records that documents can be attached to. Each new module registers its own
        # (deals, accounts, products, orders...) in its AppConfig.ready().
        registry.register("accounts.Team")

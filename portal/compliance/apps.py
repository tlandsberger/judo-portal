from django.apps import AppConfig


class ComplianceConfig(AppConfig):
    name = "portal.compliance"
    verbose_name = "Erklärungen und Nachweise"

    def ready(self) -> None:
        from portal.core import scheduler

        from . import files, hooks, notices, retention

        files.register_all()
        hooks.register_all()
        scheduler.register_periodic(notices.run_remind)
        scheduler.register_daily(retention.run_daily)

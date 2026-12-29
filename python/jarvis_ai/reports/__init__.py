"""Live reports: pages of charts, tables, text and buttons that bots keep up to date."""

from jarvis_ai.reports.blocks import ReportError
from jarvis_ai.reports.service import Reports
from jarvis_ai.reports.store import InMemoryReports, ReportsRepository, reports_store


def build_reports(settings, pool=None) -> Reports:
    """Set .skills before use."""
    return Reports(reports_store(pool), settings.web_app_url)


__all__ = ["InMemoryReports", "ReportError", "Reports", "ReportsRepository", "build_reports", "reports_store"]

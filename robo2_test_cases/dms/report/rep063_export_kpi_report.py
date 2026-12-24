"""
REP-TC063: Export KPI Report
1. Go to https://ecmv6.robo2mation.com/workflow/workflow_report/kpi/
2. Click on "Excel or CSV" button while data is more than 100
Expected: 1. Selected users KPI report downloadable URL will be generated on requested downloads & reports can be downloaded from there
"""
import common as c

TEST_CASE_ID = "REP-TC063"
ROUTE = "/workflow/workflow_report/kpi/"
EXPORT_ACTIONS = ["CSV", "Excel"]


def test_export_large_kpi_report(session: c.ReportSession) -> str:
    session.login_as_role("wf_admin")
    session.open_report(ROUTE)
    total = session.report_page.total_items_count()
    if total <= 100:
        raise c.BlockedTest(
            f"KPI Report currently has {total} item(s), but REP-TC063 requires > 100 rows for backend export."
        )
    return session.export(
        EXPORT_ACTIONS, requested_download=True, mode="backend", download_from_queue=True
    )


if __name__ == "__main__":
    c.run_report_test(TEST_CASE_ID, ROUTE, test_export_large_kpi_report, __doc__)

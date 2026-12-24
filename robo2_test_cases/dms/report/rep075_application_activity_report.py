"""
REP-TC075: Application Activity Report
1. Go to https://ecmv6.robo2mation.com/workflow/workflow_report/overall_monitor/
2. Search by "Project", "App Number", "User" & "Status"
Expected: Only searched data should be shown
"""
import common as c

TEST_CASE_ID = "REP-TC075"
ROUTE = "/workflow/workflow_report/overall_monitor/"
SEARCH_LABELS = ["Project", "App Number", "User", "Status"]


def test_search_application_activity_report(session: c.ReportSession) -> str:
    session.login_as_role("wf_admin")
    session.open_report(ROUTE)
    return session.search_or_filter(
        SEARCH_LABELS, report_key="application_activity", search_mode="search"
    )


if __name__ == "__main__":
    c.run_report_test(
        TEST_CASE_ID, ROUTE, test_search_application_activity_report, __doc__
    )
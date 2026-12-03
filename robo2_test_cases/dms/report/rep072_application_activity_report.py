"""
REP-TC072: Application Activity Report
1. Go to https://ecmv6.robo2mation.com/workflow/workflow_report/overall_monitor/
2. User's without "All Process Information" & "Related Process Information"
Expected: Should see his/her participated applications
"""
import common as c

TEST_CASE_ID = "REP-TC072"
ROUTE = "/workflow/workflow_report/overall_monitor/"


def test_own_application_activity_report(session: c.ReportSession) -> str:
    # Participated applications may include cases initiated by another user (e.g. 'sharar')
    # where the general user participated in a task. Compare DataTables total item counts
    # (from .dataTables_info, not capped at Page 1's 100 rows) against wf_admin's total.
    session.login_as_role("wf_admin")
    session.open_report(ROUTE)
    admin_total = session.report_page.total_items_count()
    if admin_total == 0:
        raise AssertionError("Expected applications for wf_admin baseline, but total items was 0.")

    username = session.login_as_role("wf_user")
    session._require_non_manager_account("wf_user")
    session.open_report(ROUTE)
    with session.step(
        f"Verify '{username}' sees own participated applications (restricted vs admin total)"
    ):
        session.report_page.assert_table_contains(username, "own participated application")
        own_total = session.report_page.total_items_count()
        if own_total >= admin_total:
            raise AssertionError(
                f"Expected restricted participated application total for '{username}', "
                f"but saw {own_total} total item(s) vs admin's {admin_total}."
            )
    return (
        f"Role 'wf_user' ('{username}'): sees {own_total} participated application(s) "
        f"(restricted vs admin's {admin_total} total applications)."
    )


if __name__ == "__main__":
    c.run_report_test(
        TEST_CASE_ID, ROUTE, test_own_application_activity_report, __doc__
    )

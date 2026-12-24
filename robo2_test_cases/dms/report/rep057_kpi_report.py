"""
REP-TC057: KPI Report
1. Go to https://ecmv6.robo2mation.com/workflow/workflow_report/kpi/
Expected: Manager or HOD of a department/sub-department users should see their own departments or below sub departments KPI report
"""
import common as c

TEST_CASE_ID = "REP-TC057"
ROUTE = "/workflow/workflow_report/kpi/"


def test_manager_department_kpi_report(session: c.ReportSession) -> str:
    mgr_profile = c.get_profile("wf_manager")
    admin_profile = c.get_profile("wf_admin")
    if mgr_profile.username.strip().casefold() == admin_profile.username.strip().casefold():
        raise c.BlockedTest(
            f"Role 'wf_manager' resolved to admin account '{mgr_profile.username}'. "
            "Set REPORT_PROFILE_WF_MANAGER_USERNAME and REPORT_PROFILE_WF_MANAGER_PASSWORD in .env "
            "for a Department Manager / HOD user."
        )

    session.login_as_role("wf_admin")
    session.open_report(ROUTE)
    admin_total = session.report_page.total_items_count()

    username = session.login_as_role("wf_manager")
    session.open_report(ROUTE)
    rows_msg = session.verify_has_rows(f"department manager '{username}' KPI report")
    subordinate_msg = session.verify_other_user_visible(username)
    mgr_total = session.report_page.total_items_count()
    if admin_total > 0 and mgr_total >= admin_total:
        raise AssertionError(
            f"Manager '{username}' saw {mgr_total} KPI rows (>= admin's {admin_total}); department isolation may be broken."
        )
    return f"{rows_msg} {subordinate_msg} (manager total={mgr_total}, admin total={admin_total})."


if __name__ == "__main__":
    c.run_report_test(TEST_CASE_ID, ROUTE, test_manager_department_kpi_report, __doc__)
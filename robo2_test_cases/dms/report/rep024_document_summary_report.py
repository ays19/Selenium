"""
REP-TC024: Document Summary Report
1. Go to https://ecmv6.robo2mation.com/dms/dms_report/document_summary/
Expected:
1. Admin or permitted user should see all users document summary report
2. General users should see their own document summary report
"""
import common as c

TEST_CASE_ID = "REP-TC024"
ROUTE = "/dms/dms_report/document_summary/"


def test_document_summary_report(session: c.ReportSession) -> str:
    # 1. Manager sees rendered chart + 'All Users' selector
    session.login_as_role("dms_report_manager")
    session.open_report(ROUTE)
    with session.step("Verify manager sees 'All Users' selector on Document Summary"):
        session.report_page.assert_page_contains("All Users", "manager scope selector")
    manager_msg = f"Role 'dms_report_manager': summary chart loaded with 'All Users' selector"

    # 2. General user sees own summary chart (restricted from 'All Users' selector)
    session.login_as_role("dms_user")
    session._require_non_manager_account("dms_user")
    session.open_report(ROUTE)
    with session.step("Verify general user sees own summary without manager 'All Users' selector"):
        dropdown_text = session.report_page.user_dropdown_options_text()
        if "all users" in dropdown_text:
            raise AssertionError("General user unexpectedly had 'All Users' dropdown option on Document Summary.")
    user_msg = f"Role 'dms_user' ('{session.current_username}'): own summary chart loaded"

    return f"{manager_msg} | {user_msg}"


if __name__ == "__main__":
    c.run_report_test(TEST_CASE_ID, ROUTE, test_document_summary_report, __doc__)

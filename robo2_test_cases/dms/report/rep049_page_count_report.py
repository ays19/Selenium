"""
REP-TC049: Page Count Report
1. Go to https://ecmv6.robo2mation.com/dms/dms_report/page_counts/
2. Users without "DMS Report Manager" permission
Expected: Users should see their permitted doc type page count report
"""
import common as c

TEST_CASE_ID = "REP-TC049"
ROUTE = "/dms/dms_report/page_counts/"
EXPECTED_COLUMNS = ["Document Type", "Documents", "Pages", "Full Path"]


def test_own_page_count_report(session: c.ReportSession) -> str:
    session.login_as_role("dms_user")
    session._require_non_manager_account("dms_user")
    session.open_report(ROUTE)
    rows_msg = session.verify_has_rows("permitted Page Count Report")
    cols_msg = session.verify_columns(EXPECTED_COLUMNS)
    return f"{rows_msg} {cols_msg}"


if __name__ == "__main__":
    c.run_report_test(TEST_CASE_ID, ROUTE, test_own_page_count_report, __doc__)

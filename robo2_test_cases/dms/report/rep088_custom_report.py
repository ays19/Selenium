"""
REP-TC088: Custom Report
1. Go to https://ecmv6.robo2mation.com/workflow/workflow_report/general_report
2. User's only with "Related Process Information"
3. Assigned in any task as user/group user
Expected: Should see all users activity report of that assigned process
"""
import common as c

TEST_CASE_ID = "REP-TC088"
ROUTE = "/workflow/workflow_report/general_report"


def test_related_process_custom_report(session: c.ReportSession) -> str:
    rel_profile = c.get_profile("wf_related_process_user")
    admin_profile = c.get_profile("wf_admin")
    if rel_profile.username.strip().casefold() == admin_profile.username.strip().casefold():
        raise c.BlockedTest(
            f"Role 'wf_related_process_user' resolved to admin account '{rel_profile.username}'. "
            "Set REPORT_PROFILE_WF_RELATED_PROCESS_USER_USERNAME / PASSWORD in .env."
        )
    username = session.login_as_role("wf_related_process_user")
    session.open_custom_report(ROUTE)
    return session.verify_other_user_visible(username)


if __name__ == "__main__":
    c.run_report_test(TEST_CASE_ID, ROUTE, test_related_process_custom_report, __doc__)
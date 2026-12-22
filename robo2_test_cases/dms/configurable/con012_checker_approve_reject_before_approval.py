"""
CON-TC012: User Checker - Approve/Reject Request Before Approval
1. Login as User with "User Checker" Permission
2. Select a pending request (before approval) and reject with confirmation
Expected: Should be able to approve/reject request before approval, with proper confirmation message & activity report.
"""
from datetime import datetime

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC012"
ROUTE = cfg.APPROVAL_ROUTE
ACTIVITY_ROUTE = cfg.ACTIVITY_ROUTE


def test_checker_action_before_approval(session: c.ConfigurableSession) -> str:
    checker_user = session.login_as_role("user_checker")
    session.open_route(ROUTE)

    ts = datetime.now().strftime("%m%d%H%M%S")
    target = cfg.env_value("PENDING_REQUEST_USERNAME", "")

    with session.step(f"Select or create pending request ('{target or 'Pending'}') before approval and reject"):
        try:
            if target:
                session.user_page.search_table(target)
            row_txt = session.user_page.select_pending_row_for(target)
            if not target:
                target = next((tok for tok in row_txt.split() if "_" in tok), "")
        except LookupError:
            target = f"con012_{ts}"
            session.login_as_role("user_maker")
            session.open_route(ROUTE)
            session.user_page.create_user_request(
                target, "QaTest@1234", f"{target}@example.com", first_name="Con012", last_name=f"Pre{ts}"
            )
            checker_user = session.login_as_role("user_checker")
            session.open_route(ROUTE)
            session.user_page.search_table(target, verify_matches=True)
            session.user_page.select_pending_row_for(target)

        msg = session.user_page.reject_selected_request("Rejected before approval (CON-TC012)")
        if target:
            session.user_page.verify_approval_row_status(target, "Rejected")

    with session.step("Verify rejection is logged in Core Activity Report"):
        matched = session.user_page.assert_activity_logged(
            session.base_url,
            ACTIVITY_ROUTE,
            expected_keywords=[checker_user, "reject"],
            target_username=target,
        )

    return f"Rejected pending request '{target or 'Pending'}' before approval. Confirmation: '{msg}' | Activity: '{matched[:90]}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_checker_action_before_approval, __doc__)

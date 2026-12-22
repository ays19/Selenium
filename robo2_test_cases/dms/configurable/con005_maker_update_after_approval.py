"""
CON-TC005: User Maker - Send User Update Request After Approval
1. Login as User with "User Maker" Permission
2. Open Users panel (approved users list) and select an approved user
3. Click "Edit User", update user info, and submit
4. Verify Pending Update Request appears in User Approval Requests, confirmation message, and Activity Report entry
Expected: Should be able to send user update request after approval, with proper confirmation message & activity report.
"""
from datetime import datetime

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC005"
ROUTE = cfg.USERS_ROUTE
ACTIVITY_ROUTE = cfg.ACTIVITY_ROUTE


def test_maker_update_request_after_approval(session: c.ConfigurableSession) -> str:
    maker_username = session.login_as_role("user_maker")
    # Verify User Approval Requests is enabled BEFORE editing an approved user so edits never apply directly
    session.ensure_maker_checker_enabled()
    session.open_route(ROUTE)

    target_user = cfg.env_value("APPROVED_USER_USERNAME", "") or cfg.env_value("UPDATE_FLOW_USERNAME", "")
    if not target_user:
        raise c.BlockedTest("Set APPROVED_USER_USERNAME or UPDATE_FLOW_USERNAME in .env to avoid mutating random users.")

    ts = datetime.now().strftime("%m%d%H%M%S")
    updated_val = f"PostEdit{ts[-4:]}"

    with session.step(f"Select approved user '{target_user}' in Users list"):
        session.user_page.search_table(target_user, verify_matches=True)
        session.user_page.select_row_by_text(target_user)

    try:
        with session.step("Edit approved user details and submit update request"):
            confirmation_msg = session.user_page.edit_selected_user_and_submit(updated_value=updated_val)

        with session.step("Verify new Pending Update request appears in User Approval Requests"):
            session.open_route(cfg.APPROVAL_ROUTE)
            session.user_page.verify_approval_row_status(target_user, "Pending", require_update=True)

        with session.step("Verify update request is recorded in Core Activity Report"):
            matched_kw = session.user_page.assert_activity_logged(
                session.base_url,
                ACTIVITY_ROUTE,
                expected_keywords=[maker_username, "update"],
                target_username=target_user,
            )
    finally:
        session.cleanup_pending_request(target_user, require_update=True, reason="CON-TC005 cleanup")

    return (
        f"Submitted update request after approval for '{target_user}' ('{updated_val}'). "
        f"Confirmation: '{confirmation_msg}' | Pending Update verified | Activity: '{matched_kw[:90]}'."
    )


if __name__ == "__main__":
    c.run_configurable_test(
        TEST_CASE_ID, ROUTE, test_maker_update_request_after_approval, __doc__
    )

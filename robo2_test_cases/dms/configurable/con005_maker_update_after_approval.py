"""
CON-TC005: User Maker - Send User Update Request After Approval
1. Login as User with "User Maker" Permission
2. Open Users panel (approved users list) and select an approved user
3. Click "Edit User", update user info, and submit
4. Verify confirmation message and Activity Report entry
Expected: Should be able to send user update request after approval, with proper confirmation message & activity report.
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC005"
ROUTE = cfg.USERS_ROUTE
ACTIVITY_ROUTE = cfg.ACTIVITY_ROUTE


def test_maker_update_request_after_approval(session: c.ConfigurableSession) -> str:
    maker_username = session.login_as_role("user_maker")
    session.open_route(ROUTE)

    # Prefer APPROVED_USER_USERNAME or UPDATE_FLOW_USERNAME so we never mutate a random admin row
    target_user = cfg.env_value("APPROVED_USER_USERNAME", "") or cfg.env_value("UPDATE_FLOW_USERNAME", "")

    with session.step(
        f"Select approved user ('{target_user or 'first visible row'}') in Users list"
    ):
        if target_user:
            session.user_page.search_table(target_user)
        session.user_page.select_row_by_text(target_user)

    with session.step("Edit approved user details and submit update request"):
        confirmation_msg = session.user_page.edit_selected_user_and_submit()

    with session.step("Verify update request is recorded in Core Activity Report"):
        keywords = [k for k in (target_user, maker_username, "update", "user") if k]
        matched_kw = session.user_page.assert_activity_logged(
            session.base_url,
            ACTIVITY_ROUTE,
            expected_keywords=keywords,
        )

    return (
        f"Submitted update request after approval for '{target_user or 'selected user'}'. "
        f"Confirmation: '{confirmation_msg}' | Activity Report matched: '{matched_kw}'."
    )


if __name__ == "__main__":
    c.run_configurable_test(
        TEST_CASE_ID, ROUTE, test_maker_update_request_after_approval, __doc__
    )

"""
CON-TC016: User Checker - User Approval Requests Row Options & Optional Reject Comment
Expected:
i) By selecting user 4 options should be available: "Approve User", "Reject User", "View Changes" & "User Summary".
Notes: While rejecting a user a comment is optional.
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC016"
ROUTE = cfg.APPROVAL_ROUTE
EXPECTED_ACTIONS = ["Approve User", "Reject User", "View Changes", "User Summary"]
FORBIDDEN_MAKER_ACTIONS = ["Edit User"]


def test_checker_approval_row_options(session: c.ConfigurableSession) -> str:
    session.login_as_role("user_checker")
    session.open_route(ROUTE)

    with session.step("Select or create a pending update request and verify 4 Checker options"):
        try:
            session.user_page.select_pending_row_for("", require_update=True)
        except LookupError:
            target_user = cfg.env_value("UPDATE_FLOW_USERNAME", "") or cfg.env_value("APPROVED_USER_USERNAME", "")
            session.login_as_role("user_maker")
            session.open_route(cfg.USERS_ROUTE)
            if target_user:
                session.user_page.search_table(target_user, verify_matches=True)
            session.user_page.select_row_by_text(target_user)
            session.user_page.edit_selected_user_and_submit()

            session.login_as_role("user_checker")
            session.open_route(ROUTE)
            if target_user:
                session.user_page.search_table(target_user)
            session.user_page.select_pending_row_for(target_user, require_update=True)

        found = session.user_page.assert_row_actions_present(EXPECTED_ACTIONS)
        session.user_page.assert_row_actions_absent(FORBIDDEN_MAKER_ACTIONS)

    with session.step("Verify Reject User succeeds with EMPTY comment (confirming comment is optional)"):
        session.user_page.click_row_action("Reject User")
        msg = session.user_page.reject_selected_request(comment="", verify_mandatory=False)

    return (
        f"Checker verified all 4 Approval Request options ({found}), confirmed {FORBIDDEN_MAKER_ACTIONS} hidden, "
        f"and verified optional blank reject comment succeeded ('{msg}')."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_checker_approval_row_options, __doc__)

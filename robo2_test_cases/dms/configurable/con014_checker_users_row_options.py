"""
CON-TC014: User Checker - Users Row Selection Options
Expected:
i) By selecting user 2 options should be available for all users: "Block User", "User Summary".
ii) For Locked User: Another option named "Unlock" should be available.
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC014"
ROUTE = cfg.USERS_ROUTE
STANDARD_ACTIONS = ["Block User", "User Summary"]
FORBIDDEN_MAKER_ACTIONS = ["Edit User", "Delete User"]


def test_checker_users_row_options(session: c.ConfigurableSession) -> str:
    session.login_as_role("user_checker")
    session.open_route(ROUTE)
    with session.step("Select a standard user row and verify 2 Checker options (and absence of Maker-only options)"):
        session.user_page.select_row_by_text()
        found_std = session.user_page.assert_row_actions_present(STANDARD_ACTIONS)
        session.user_page.assert_row_actions_absent(FORBIDDEN_MAKER_ACTIONS)

    locked_username = cfg.locked_username()
    if not locked_username:
        raise c.BlockedTest(
            "Verified 2 Checker row options (and hidden Edit/Delete), but Expected (ii) ('Unlock' for Locked User) "
            "requires CONFIGURABLE_PROFILE_LOCKED_USER_USERNAME or LOCKED_USERNAME in .env."
        )

    with session.step(f"Search locked user '{locked_username}' and verify 'Unlock' option"):
        session.user_page.search_table(locked_username, verify_matches=True)
        session.user_page.select_row_by_text(locked_username)
        session.user_page.assert_row_actions_present(["Unlock"])

    return (
        f"Checker verified Users row options ({found_std}), confirmed {FORBIDDEN_MAKER_ACTIONS} hidden, "
        f"and verified 'Unlock' for locked user '{locked_username}'."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_checker_users_row_options, __doc__)

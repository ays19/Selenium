"""
CON-TC018: Approve User (Blocked Status)
Expected:
i) System shouldn't allow user to login & should show "This account is blocked. Please contact with administrator."
ii) System should show the user in all places (Groups, Departments, Branches, Workflow Task, Share Documents, ...)
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC018"
ROUTE = cfg.APPROVAL_ROUTE
EXPECTED_ERROR = "This account is blocked. Please contact with administrator."


def test_approve_blocked_user(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("blocked_user")

    if cfg.env_value("APPROVE_PENDING_BLOCKED", "false").lower() == "true":
        session.login_as_role("user_checker")
        session.open_route(ROUTE)
        with session.step(f"Approve pending blocked user '{profile.username}'"):
            session.user_page.search_table(profile.username)
            session.user_page.select_pending_row_for(profile.username)
            session.user_page.approve_selected_request()
        session.logout()
    elif session.login_page.active_username:
        session.logout()

    with session.step(f"Verify blocked user '{profile.username}' is restricted from login"):
        err = session.login_page.login_expect_error(
            session.base_url, profile.username, profile.password, EXPECTED_ERROR
        )

    session.login_as_role("admin")
    with session.step("Verify blocked user appears in Users and system modules (Groups, Departments, Branches)"):
        places = session.user_page.verify_user_visible_in_modules(
            session.base_url, cfg.USERS_ROUTE, profile.username
        )

    return f"Blocked user login restricted ('{err[:100]}') and verified visible in {places}."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_approve_blocked_user, __doc__)

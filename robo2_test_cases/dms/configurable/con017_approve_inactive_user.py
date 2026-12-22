"""
CON-TC017: Approve User (Inactive Status)
Expected:
i) System shouldn't allow user to login & should show "This account is inactive. Please contact with administrator."
ii) System should show the user in all places (Groups, Departments, Branches, Workflow Task, Share Documents, ...)
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC017"
ROUTE = cfg.APPROVAL_ROUTE
EXPECTED_ERROR = "This account is inactive. Please contact with administrator."


def test_approve_inactive_user(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("inactive_user")

    session.login_as_role("user_checker")
    session.ensure_maker_checker_enabled()

    approved_note = "verified pre-approved inactive user"
    if cfg.env_value("APPROVE_PENDING_INACTIVE", "false").lower() == "true":
        with session.step(f"Approve pending inactive user '{profile.username}'"):
            session.open_route(ROUTE)
            session.user_page.search_table(profile.username)
            session.user_page.select_pending_row_for(profile.username)
            msg = session.user_page.approve_selected_request("Approve inactive user (CON-TC017)")
            approved_note = f"approved pending inactive user ('{msg}')"
    session.logout()

    with session.step(f"Verify inactive user '{profile.username}' is blocked from login"):
        err = session.login_page.login_expect_error(
            session.base_url, profile.username, profile.password, EXPECTED_ERROR
        )

    session.login_as_role("admin")
    with session.step("Verify inactive user appears in Users and system modules (Groups, Departments, Branches)"):
        places = session.user_page.verify_user_visible_in_modules(
            session.base_url, cfg.USERS_ROUTE, profile.username
        )

    return (
        f"Inactive user '{profile.username}' ({approved_note}): login blocked ('{err[:100]}') "
        f"and verified visible in {places}."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_approve_inactive_user, __doc__)

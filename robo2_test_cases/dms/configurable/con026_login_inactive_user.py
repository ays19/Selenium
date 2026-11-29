"""
CON-TC026: Inactive User
1. Login with inactive user
Expected: System should restrict user's login & should show error message as
"This account is inactive. Please contact with administrator."
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC026"
ROUTE = "/login/"
EXPECTED_ERROR = "This account is inactive. Please contact with administrator."


def test_login_with_inactive_user(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("inactive_user")

    with session.step(f"Attempt login with inactive user '{profile.username}'"):
        err_msg = session.login_page.login_expect_error(
            session.base_url, profile.username, profile.password, EXPECTED_ERROR
        )

    return f"Inactive user '{profile.username}' login restricted. Error: '{err_msg[:180]}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_login_with_inactive_user, __doc__)
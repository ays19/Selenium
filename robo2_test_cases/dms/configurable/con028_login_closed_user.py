"""
CON-TC028: Closed User
1. Login with closed user
Expected: System should restrict user's login & should show error message as
"This account is closed. Please contact with administrator."
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC028"
ROUTE = "/login/"
EXPECTED_ERROR = "This account is closed. Please contact with administrator."


def test_login_with_closed_user(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("closed_user")

    with session.step(f"Attempt login with closed user '{profile.username}'"):
        err_msg = session.login_page.login_expect_error(
            session.base_url, profile.username, profile.password, EXPECTED_ERROR
        )

    return f"Closed user '{profile.username}' login restricted. Error: '{err_msg[:180]}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_login_with_closed_user, __doc__)
"""
CON-TC027: Blocked User
1. Login with blocked user
Expected: System should restrict user's login & should show error message as
"This account is blocked. Please contact with administrator."
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC027"
ROUTE = "/login/"
EXPECTED_ERROR = "This account is blocked. Please contact with administrator."


def test_login_with_blocked_user(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("blocked_user")

    with session.step(f"Attempt login with blocked user '{profile.username}'"):
        err_msg = session.login_page.login_expect_error(
            session.base_url, profile.username, profile.password, EXPECTED_ERROR
        )

    return f"Blocked user '{profile.username}' login restricted. Error: '{err_msg[:180]}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_login_with_blocked_user, __doc__)
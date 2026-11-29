"""
CON-TC029: Login with Microsoft
1. Go to https://ecmv6.robo2mation.com/
2. Click on "Login with Microsoft" button
Expected: System should allow user to login & redirect to dashboard
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC029"
ROUTE = "/login/"


def test_login_with_microsoft(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("ms_sso")

    with session.step(f"Click 'Login with Microsoft' and authenticate as '{profile.username}'"):
        session.login_page.login_with_microsoft(
            session.base_url, profile.username, profile.password
        )

    current_url = session.driver.current_url
    return f"Microsoft SSO login succeeded and redirected to '{current_url}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_login_with_microsoft, __doc__)
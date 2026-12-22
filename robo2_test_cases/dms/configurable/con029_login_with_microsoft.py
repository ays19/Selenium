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
    email = cfg.env_value("PROFILE_MS_SSO_USERNAME", default="")
    password = cfg.env_secret("CONFIGURABLE_PROFILE_MS_SSO_PASSWORD", default="")
    label = email or "existing Chrome Microsoft SSO session"

    with session.step(f"Click 'Login with Microsoft' ({label}) and verify authenticated dashboard"):
        session.login_page.login_with_microsoft(
            session.base_url, email=email, password=password
        )

    current_url = session.driver.current_url
    return f"Microsoft SSO login succeeded for '{label}' and loaded authenticated dashboard at '{current_url}'."


if __name__ == "__main__":
    c.run_configurable_test(
        TEST_CASE_ID,
        ROUTE,
        test_login_with_microsoft,
        __doc__,
        use_sso_profile=True,
    )

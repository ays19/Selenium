"""
CON-TC025: Locked User
1. Login with locked user
Expected: System should restrict user's login & should show error message as
"Your account is locked due to unsuccessful login attempts . Try again after 12.13 minute(s)."
(or locked-account status message if manually locked).
"""
import re

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC025"
ROUTE = "/login/"
EXPECTED_ATTEMPT_LOCK_PREFIX = "Your account is locked due to unsuccessful login attempts"
EXPECTED_STATUS_LOCK_MSG = "This account is locked. Please contact with administrator."
TIMER_PATTERN = re.compile(r"try again after\s+\d+(?:\.\d+)?\s+minute\(s\)", re.IGNORECASE)


def test_login_with_locked_user(session: c.ConfigurableSession) -> str:
    profile = cfg.get_profile("locked_user")

    with session.step(f"Attempt login with locked user '{profile.username}' on a fresh /login/ page"):
        err_msg = session.login_page.login_expect_error(
            session.base_url,
            profile.username,
            profile.password,
            (EXPECTED_ATTEMPT_LOCK_PREFIX, EXPECTED_STATUS_LOCK_MSG),
        )

    if EXPECTED_ATTEMPT_LOCK_PREFIX.casefold() in err_msg.casefold():
        with session.step("Verify remaining lockout duration ('Try again after <N> minute(s)') is displayed"):
            if not TIMER_PATTERN.search(err_msg):
                raise AssertionError(
                    f"Lockout message appeared, but missing 'Try again after <N> minute(s)': '{err_msg[:250]}'"
                )
        lock_type = "timed failed-attempt lockout"
    else:
        with session.step("Verify locked-account restriction message is displayed"):
            if EXPECTED_STATUS_LOCK_MSG.casefold() not in err_msg.casefold():
                raise AssertionError(
                    f"Expected locked-account message '{EXPECTED_STATUS_LOCK_MSG}', got: '{err_msg[:250]}'"
                )
        lock_type = "locked-status restriction"

    return f"Locked user '{profile.username}' login restricted ({lock_type}). Error: '{err_msg[:180]}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_login_with_locked_user, __doc__)

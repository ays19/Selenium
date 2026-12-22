"""
CON-TC024: Lock User
1. Go to login page
2. Try to login with wrong password 5 times
Expected: After 5 failed attempts system should lock that user.
"""
import re

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC024"
ROUTE = "/login/"
LOCKOUT_PATTERN = re.compile(
    r"your account is locked due to unsuccessful login attempts|this account is locked",
    re.IGNORECASE,
)


def test_lock_user_after_five_failed_attempts(session: c.ConfigurableSession) -> str:
    target_username = cfg.env_value("LOCK_TARGET_USERNAME")
    if not target_username:
        raise c.BlockedTest(
            "Set LOCK_TARGET_USERNAME in .env (use a dedicated disposable test account)."
        )
    target_valid_pass = cfg.env_secret(
        "CONFIGURABLE_LOCK_TARGET_PASSWORD", "LOCK_TARGET_PASSWORD", default=""
    )

    # Pre-unlock target account as Admin if locked from a prior run so 5-attempt boundary is repeatable
    unlocked_before = False
    try:
        session.login_as_role("admin")
        with session.step(f"Pre-check and unlock '{target_username}' if already locked"):
            unlocked_before = session.user_page.unlock_user_if_locked(
                session.base_url, cfg.USERS_ROUTE, target_username
            )
    finally:
        session.logout()

    with session.step(f"Submit exactly 5 wrong-password login attempts for '{target_username}' on fresh /login/ reloads"):
        attempt_msgs = session.login_page.trigger_lockout(
            session.base_url, target_username, attempts=5
        )

    with session.step("Verify attempts 1-4 did NOT lock prematurely and account IS locked after attempt 5"):
        for idx, msg in enumerate(attempt_msgs[:4], start=1):
            if LOCKOUT_PATTERN.search(msg):
                raise AssertionError(
                    f"Account '{target_username}' locked prematurely on attempt #{idx} (expected after 5 attempts): '{msg[:160]}'"
                )

        fifth_msg = attempt_msgs[4]
        if LOCKOUT_PATTERN.search(fifth_msg):
            lock_proof = f"Attempt 5 message: '{fifth_msg[:160]}'"
        elif target_valid_pass:
            # Verify valid password is now rejected as locked (proves 5 failed attempts already locked account without a 6th bad attempt)
            valid_err = session.login_page.login_expect_error(
                session.base_url,
                target_username,
                target_valid_pass,
                ("Your account is locked due to unsuccessful login attempts", "This account is locked"),
            )
            lock_proof = f"Verified locked on valid password immediately after 5th fail: '{valid_err[:140]}'"
        else:
            # Verify on Admin Users list that 'Unlock' option is now active right after the 5th failed attempt
            session.login_as_role("admin")
            session.open_route(cfg.USERS_ROUTE)
            session.user_page.search_table(target_username, verify_matches=True)
            session.user_page.select_row_by_text(target_username)
            session.user_page.assert_row_actions_present(["Unlock"])
            lock_proof = "Verified 'Unlock' option appeared on Users list immediately after 5th failed attempt"

    pre_note = " (unlocked before test)" if unlocked_before else ""
    return f"User '{target_username}' locked after exactly 5 failed attempts{pre_note}. {lock_proof}."


if __name__ == "__main__":
    c.run_configurable_test(
        TEST_CASE_ID, ROUTE, test_lock_user_after_five_failed_attempts, __doc__
    )

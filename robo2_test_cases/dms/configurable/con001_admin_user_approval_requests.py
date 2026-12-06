"""
CON-TC001: Admin - Users / User Approval Request
1. Login as User with "Admin" role
2. Go to /admin/user/role_list (and Users / User Approval Requests)
Expected:
i) Should see "Users" & "User Approval Requests" list
ii) Should be able to send User Approval Requests & approve/reject creation/update requests
iii) Search, sort & download should work accordingly
"""
from datetime import datetime

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC001"
ROUTE = cfg.ROLE_LIST_ROUTE


def test_admin_user_approval_requests(session: c.ConfigurableSession) -> str:
    session.login_as_role("admin")
    session.open_route(ROUTE)
    with session.step("Verify Users & User Approval Requests panels are visible"):
        session.user_page.assert_panels_visible()

    ts = datetime.now().strftime("%m%d%H%M%S")
    temp_user = f"con001_{ts}"
    session.open_route(cfg.APPROVAL_ROUTE)
    with session.step(f"Verify Admin can send and reject User Approval Request ('{temp_user}')"):
        create_msg = session.user_page.create_user_request(
            temp_user, "QaTest@1234", f"{temp_user}@example.com", first_name="Con001", last_name=f"Adm{ts}"
        )
        if "user-creation-requests" not in session.driver.current_url.casefold():
            session.open_route(cfg.APPROVAL_ROUTE)
        session.user_page.search_table(temp_user)
        session.user_page.select_pending_row_for(temp_user)
        action_msg = session.user_page.reject_selected_request("Admin self-check cleanup (CON-TC001)")

    session.open_route(cfg.USERS_ROUTE)
    with session.step("Verify Search, Sort, and Download on Users list"):
        session.user_page.search_table("admin")
        sorted_col = session.user_page.sort_first_sortable_column()
        session.user_page.download_export("Copy", session.download_dir)
        exported = session.user_page.download_export("CSV", session.download_dir)

    return (
        f"Admin verified panels, created ('{create_msg}') & rejected ('{action_msg}') request '{temp_user}', "
        f"and verified search, sort ('{sorted_col}'), and export ({exported})."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_admin_user_approval_requests, __doc__)

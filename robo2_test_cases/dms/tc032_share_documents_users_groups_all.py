"""
DMS-TC032
Share Documents (Users)
1. Go to "Pending Documents/Document View" page
2. Select single/multiple users
3. Click on "Share" button
Documents should be shared with selected users.

Share Documents (Groups)
1. Go to "Pending Documents/Document View" page
2. Select single/multiple groups
3. Click on "Share" button
Documents should be shared with selected group users.

Share Documents (All User)
1. Go to "Pending Documents/Document View" page
2. Select all user
3. Click on "Share" button
Documents should be shared with all users.
"""
import common as c

TEST_CASE_ID = "DMS-TC032"


def share_with(kind: str):
    def _scenario(session: c.DmsSession) -> tuple[bool, str]:
        main_tab = session.driver.current_window_handle
        info = session.upload_document("pdf", share=kind)
        name = info["name"]
        icons = session.explorer.explorer_doc_icons(info["doc_type"], name)
        session.explorer.open_document(name)
        persisted = session.document.shared_participants_values()
        session.document.close_extra_tabs(main_tab)

        if kind.lower() == "all users":
            target_ok = "all-2" in persisted
        else:
            target_ok = bool(persisted)

        passed = target_ok and icons["found"] and icons["shared"]
        return passed, (
            f"Document '{name}' shared with '{info['shared_with']}' "
            f"(persisted={persisted}, Explorer shared icon={'yes' if icons['shared'] else 'NO'})"
        )

    return _scenario


SCENARIOS = [
    ("Users", share_with("users")),
    ("Groups", share_with("groups")),
    ("All users", share_with("all users")),
]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__, multi_row=True)


if __name__ == "__main__":
    main()

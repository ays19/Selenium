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


def _has_distinct_other_user() -> bool:
    u1 = (c.cfg.USERNAME or "").strip().lower()
    u2 = (c.cfg.OTHER_USERNAME or "").strip().lower()
    return bool(u2 and c.cfg.OTHER_PASSWORD and u2 != u1)


def _matches_expected_share_type(kind: str, persisted: list[str]) -> bool:
    low = kind.lower()
    if low == "all users":
        return "all-2" in persisted
    if low == "users":
        return any(val.startswith("u-") for val in persisted)
    if low == "groups":
        return any(val.startswith("g-") for val in persisted)
    return bool(persisted)


def share_with(kind: str):
    def _scenario(session: c.DmsSession) -> tuple[bool, str]:
        main_tab = session.driver.current_window_handle
        info = session.new_document("pdf")
        name = info["name"]

        try:
            ok, share_msg, _ = session.document.share_on_document_view(kind)
            if not ok:
                return False, f"Document '{name}' share ({kind}) failed: {share_msg}"
            persisted = session.document.shared_participants_values()
        finally:
            session.document.close_extra_tabs(main_tab)

        type_ok = _matches_expected_share_type(kind, persisted)
        icons = session.explorer.explorer_doc_icons(info["doc_type"], name)

        other_ok = True
        other_note = ""
        if kind.lower() == "all users":
            if _has_distinct_other_user():
                other_ok = session.as_other_user(
                    lambda: session.explorer.search_finds(name, tries=2)
                )
                other_note = f", other user access={'yes' if other_ok else 'NO'}"
            else:
                other_note = ", other user access=skipped (no distinct OTHER_USERNAME in .env)"

        passed = type_ok and icons["found"] and icons["shared"] and other_ok
        return passed, (
            f"Document '{name}' shared via Document View Share button ({kind}): {share_msg} "
            f"(persisted={persisted}, Explorer shared icon={'yes' if icons['shared'] else 'NO'}{other_note})"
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
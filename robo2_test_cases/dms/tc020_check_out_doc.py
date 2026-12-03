"""
DMS-TC020
Check-Out Doc
1. Open a document
2. Click on check out
3. Click on "Yes" button
1. Document should be checked out with proper confirmation message.
2. A check-out icon should show in explorer view for admin & the user whom do the check out.
3. Checked-out document shouldn't show in explorer view for other permitted general user.
"""
import common as c

TEST_CASE_ID = "DMS-TC020"


def check_out(session: c.DmsSession) -> tuple[bool, str]:
    main_tab = session.driver.current_window_handle
    info = session.new_document()
    name = info["name"]
    ok, message = session.document.check_out()
    if not ok:
        return False, message
    session.document.close_extra_tabs(main_tab)

    in_list = session.document.is_in_checked_out_list(name)
    icons = session.explorer.explorer_doc_icons(info["doc_type"], name)
    other_hidden = True
    other_note = "skipped (no distinct general user in .env)"
    has_distinct_other = (
        bool(c.cfg.OTHER_USERNAME and c.cfg.OTHER_PASSWORD)
        and c.cfg.OTHER_USERNAME.strip().lower() != (c.cfg.USERNAME or "").strip().lower()
    )
    if has_distinct_other:
        other_sees = session.as_other_user(
            lambda: session.explorer.explorer_has(info["doc_type"], name, expect_present=False)
        )
        other_hidden = not other_sees
        other_note = "yes" if other_hidden else "NO (still visible to general user)"

    passed = in_list and icons["found"] and icons["locked"] and other_hidden
    return passed, (
        f"{message}. Shown in Checked Out Documents: {'yes' if in_list else 'NO'}. "
        f"Explorer checkout lock icon: {'yes' if icons['locked'] else 'NO'}. "
        f"Hidden from general user Explorer: {other_note}"
    )


SCENARIOS = [("Check-out", check_out)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()

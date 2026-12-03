"""
DMS-TC033
Share Documents (External Share)
1. Go to "Pending Documents/Document View" page
2. Select public
3. Click on "Share" button
Documents should be shared with all system users & anyone with the link can access those documents.
"""
import urllib.error
import urllib.request

import common as c

TEST_CASE_ID = "DMS-TC033"


def _check_public_url(url: str) -> tuple[bool, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            final_url = resp.geturl().lower()
            code = resp.getcode()
            body = resp.read(8192).decode("utf-8", errors="ignore").lower()
    except (urllib.error.URLError, OSError) as exc:
        return False, f"public URL request failed: {exc}"
    if code != 200 or "/login" in final_url:
        return False, f"public URL returned HTTP {code} at '{final_url}'"
    if any(err in body for err in ("permission denied", "403 forbidden", "page not found", "404 not found")):
        return False, f"public URL returned error page body (HTTP {code})"
    return True, f"public URL accessible without login (HTTP {code})"


def share_public(session: c.DmsSession) -> tuple[bool, str]:
    main_tab = session.driver.current_window_handle
    info = session.new_document("pdf")
    name = info["name"]
    ok, msg, share_url = session.document.share_on_document_view("public")
    if not ok:
        session.document.close_extra_tabs(main_tab)
        return False, msg
    if "/dms/document/public/view/" not in share_url:
        share_url = session.document.read_share_link_input()
    session.document.close_extra_tabs(main_tab)
    if "/dms/document/public/view/" not in share_url:
        return False, f"expected '/dms/document/public/view/' in share URL, got '{share_url}'"

    access_ok, access_msg = _check_public_url(share_url)
    icons = session.explorer.explorer_doc_icons(info["doc_type"], name)
    other_ok = True
    other_note = "not checked (OTHER_USERNAME not set)"
    if c.cfg.OTHER_USERNAME and c.cfg.OTHER_PASSWORD:
        other_ok = session.as_other_user(lambda: session.explorer.search_finds(name, tries=2))
        other_note = "yes" if other_ok else "NO"

    passed = access_ok and icons["found"] and icons["shared"] and other_ok
    return passed, (
        f"{msg}; {access_msg}; Explorer shared icon: {'yes' if icons['shared'] else 'NO'}; "
        f"Other system user access: {other_note}"
    )


SCENARIOS = [("Public share", share_public)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()

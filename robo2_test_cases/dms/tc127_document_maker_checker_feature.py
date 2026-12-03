"""
DMS-TC127
Document Maker-Checker feature
Document Review (Upload Document for review- Maker)
1. Go to https://ecmv6.robo2mation.com/dms/document/upload/standard_upload/
2. Select a checker group assigned document type
3. Select checker and fill the necessary fields
4. Upload Document
Document should be uploaded and should go to the checker.
If checker approves the document only then it should appear on the system search and in My Documents
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC127"


def maker_checker(session: c.DmsSession) -> tuple[bool, str]:
    doc_type = os.getenv("CHECKER_DOC_TYPE", "").strip()
    roles = c.cfg.maker_checker_roles()
    checker_name = str(roles["checker_name"]) or None
    maker_is_admin = bool(roles["maker_is_admin"])

    def _maker_uploads():
        info = session.upload_document(
            "pdf", doc_type=doc_type, require_checker=True, checker_name=checker_name
        )
        hidden_search = not session.explorer.search_finds(info["name"], tries=1, expect_present=False)
        hidden_explorer = not session.explorer.explorer_has(info["doc_type"], info["name"], expect_present=False)
        return info, (hidden_search and hidden_explorer)

    def _checker_approves(doc_name: str):
        return session.review.review_document(doc_name, "approve")

    if maker_is_admin:
        info, hidden_before = _maker_uploads()
        name = info["name"]
        ok, message = session.as_other_user(lambda: _checker_approves(name))
    else:
        info, hidden_before = session.as_other_user(_maker_uploads)
        name = info["name"]
        ok, message = _checker_approves(name)

    if not ok:
        return False, (
            f"Checker could not approve '{name}' ({message}). Doc type: '{info['doc_type']}'. "
            f"Hidden before approval: {'yes' if hidden_before else 'NO'}"
        )

    found_search = session.explorer.search_finds(name, tries=5)
    found_explorer = session.explorer.explorer_has(info["doc_type"], name)
    ok = hidden_before and found_search and found_explorer
    return ok, (
        f"Before approval hidden in search & Explorer: {'yes' if hidden_before else 'NO'}. "
        f"Checker approved ({message}). After approval Quick Search={'yes' if found_search else 'NO'}, "
        f"Explorer={'yes' if found_explorer else 'NO'}"
    )


SCENARIOS = [("Maker uploads, checker approves", maker_checker)]


def main() -> None:
    c.run_dms_test(
        TEST_CASE_ID,
        SCENARIOS,
        doc=__doc__,
        need_other_user=True,
        required_env=[
            ("CHECKER_DOC_TYPE", "(search text of a doc-type that has a checker group)")
        ],
    )


if __name__ == "__main__":
    main()

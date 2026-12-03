"""
DMS-TC131
Document Maker-Checker feature
Document approve/reject
For all the pending documents,
1. Approve the document and observe the results
2. Reject the documents and observe the results
Results should show accordingly
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC131"


def approve_reject(session: c.DmsSession) -> tuple[bool, str]:
    doc_type = os.getenv("CHECKER_DOC_TYPE", "").strip()
    roles = c.cfg.maker_checker_roles()
    checker_name = str(roles["checker_name"]) or None
    maker_is_admin = bool(roles["maker_is_admin"])

    def _maker_upload_pair():
        app_info = session.upload_document("pdf", doc_type=doc_type, require_checker=True, checker_name=checker_name)
        rej_info = session.upload_document("pdf", doc_type=doc_type, require_checker=True, checker_name=checker_name)
        return app_info, rej_info

    def _checker_review_pair(approved_name: str, rejected_name: str):
        ok_a, msg_a = session.review.review_document(approved_name, "approve")
        ok_r, msg_r = session.review.review_document(rejected_name, "reject")
        return ok_a, msg_a, ok_r, msg_r

    def _maker_verify_tabs(approved_name: str, rejected_name: str):
        app_tab = session.review.is_listed_in_requested_by_me("Approved", approved_name)
        rej_tab = session.review.is_listed_in_requested_by_me("Rejected", rejected_name, reuse_page=True)
        return app_tab, rej_tab

    if maker_is_admin:
        app_info, rej_info = _maker_upload_pair()
        approved, rejected = app_info["name"], rej_info["name"]
        ok_a, msg_a, ok_r, msg_r = session.as_other_user(lambda: _checker_review_pair(approved, rejected))
        if not (ok_a and ok_r):
            return False, f"Checker actions failed: approve=({ok_a}: {msg_a}), reject=({ok_r}: {msg_r})"
        approved_review_tab, rejected_review_tab = _maker_verify_tabs(approved, rejected)
    else:
        app_info, rej_info = session.as_other_user(_maker_upload_pair)
        approved, rejected = app_info["name"], rej_info["name"]
        ok_a, msg_a, ok_r, msg_r = _checker_review_pair(approved, rejected)
        if not (ok_a and ok_r):
            return False, f"Checker actions failed: approve=({ok_a}: {msg_a}), reject=({ok_r}: {msg_r})"
        approved_review_tab, rejected_review_tab = session.as_other_user(
            lambda: _maker_verify_tabs(approved, rejected)
        )

    approved_search = session.explorer.search_finds(approved, tries=5)
    approved_explorer = session.explorer.explorer_has(app_info["doc_type"], approved)

    rejected_search = session.explorer.search_finds(rejected, expect_present=False)
    rejected_explorer = session.explorer.explorer_has(rej_info["doc_type"], rejected, expect_present=False)

    ok = (
        approved_search
        and approved_explorer
        and approved_review_tab
        and not rejected_search
        and not rejected_explorer
        and rejected_review_tab
    )
    return ok, (
        f"Approve: {msg_a} (Search={approved_search}, Explorer={approved_explorer}, ReviewApproved={approved_review_tab}). "
        f"Reject: {msg_r} (Search={rejected_search}, Explorer={rejected_explorer}, ReviewRejected={rejected_review_tab})"
    )


SCENARIOS = [("Approve and reject", approve_reject)]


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

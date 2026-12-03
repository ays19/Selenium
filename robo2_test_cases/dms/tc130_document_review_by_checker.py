"""
DMS-TC130
Document Maker-Checker feature
Document Review by checker
1. Go to https://ecmv6.robo2mation.com/dms/document/pending-for-review/
2. By default, "Requested by others" is selected
3. Check the pending document list with option for approve/reject
4. Check the pending documents by "Select maker" filter
5. Apply "Upload date range" filter and check the document list
Results should show accordingly
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC130"


def checker_list(session: c.DmsSession) -> tuple[bool, str]:
    doc_type = os.getenv("CHECKER_DOC_TYPE", "").strip()
    roles = c.cfg.maker_checker_roles()
    checker_name = str(roles["checker_name"])
    maker_filter_term = str(roles["maker_name"])
    maker_is_admin = bool(roles["maker_is_admin"])

    def _maker_upload():
        return session.upload_document("pdf", doc_type=doc_type, require_checker=True, checker_name=checker_name)

    def _verify_checker_view(name: str):
        try:
            val, default_label = session.review.default_user_filter()
            default_is_others = (val == "1") and ("others" in default_label.lower())
            shown, approve, reject = session.review.has_checker_actions(name)

            session.review.search_table("")
            session.review.select_maker_filter(maker_filter_term)
            maker_hit = session.review.table_contains(name)

            today = session.review.today_ymd()
            session.review.apply_date_range("maker-date", today, today)
            today_hit = session.review.table_contains(name)
            session.review.apply_date_range("maker-date", "2020-01-01", "2020-01-02")
            past_miss = not session.review.table_contains(name, timeout=4, expect_present=False)
            session.review.clear_date_range("maker-date")

            return {
                "default_is_others": default_is_others,
                "default_label": default_label,
                "shown": shown,
                "approve": approve,
                "reject": reject,
                "maker_hit": maker_hit,
                "date_ok": today_hit and past_miss,
            }
        finally:
            # Reject inside the same checker session (eliminates a redundant login/logout cycle)
            try:
                session.review.review_document(name, "reject")
            except Exception:
                pass

    if maker_is_admin:
        info = _maker_upload()
        res = session.as_other_user(lambda: _verify_checker_view(info["name"]))
    else:
        info = session.as_other_user(_maker_upload)
        res = _verify_checker_view(info["name"])

    ok = (
        res["default_is_others"]
        and res["shown"]
        and res["approve"]
        and res["reject"]
        and res["maker_hit"]
        and res["date_ok"]
    )
    return ok, (
        f"Default filter='{res['default_label']}', listed={res['shown']}, "
        f"approve={res['approve']}, reject={res['reject']}, maker filter ({maker_filter_term})={res['maker_hit']}, "
        f"upload date filter={res['date_ok']}"
    )


SCENARIOS = [("Checker pending list", checker_list)]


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

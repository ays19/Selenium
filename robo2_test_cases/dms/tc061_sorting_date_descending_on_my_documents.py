"""
DMS-TC061
Sorting (Date Descending) on My Docments
1. Go to https://ecmv6.robo2mation.com/dms/document/explorer/
2. Select a doc-type which has document
1. Document should be shown as date wise descending
2. Sorting should work for page changes
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC061"


def sorting(session: c.DmsSession) -> tuple[bool, str]:
    doc_type = os.getenv("EXPLORER_DOC_TYPE", "").strip()
    # Switch away from default Date Descending first so re-selecting it proves the sort control works
    return session.explorer.verify_document_sorting(
        doc_type,
        order_label="Date (New to Old)",
        by="date",
        descending=True,
        label_desc="Date descending",
        pre_switch_label="Date (Old to New)",
    )


SCENARIOS = [("Date descending", sorting)]


def main() -> None:
    c.run_dms_test(
        TEST_CASE_ID,
        SCENARIOS,
        doc=__doc__,
        required_env=[("EXPLORER_DOC_TYPE", "(path like /LMG DocType/, with more than one page of documents)")],
    )


if __name__ == "__main__":
    main()

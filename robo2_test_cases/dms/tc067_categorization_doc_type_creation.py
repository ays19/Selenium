"""
DMS-TC067
Categorization/Doc-Type Creation
1. Go to https://ecmv6.robo2mation.com/dms/document/root
2. Click on "Add" button
3. Select category/doc-type
4. Give a tree wise unique category/doc-type name
5. Click on "Save" button
Category/doc-type should be created with proper confirmation message
"""
from datetime import datetime

import common as c

TEST_CASE_ID = "DMS-TC067"


def create_category(session: c.DmsSession) -> tuple[bool, str]:
    name = datetime.now().strftime("AUTO_CAT_%H%M%S%f")[:19]
    ok, msg = session.categorization.create_category(name, "category")
    return ok, f"{msg} ({name})"


def create_doc_type(session: c.DmsSession) -> tuple[bool, str]:
    return session.categorization.create_top_level_doc_type()


SCENARIOS = [
    ("Create category", create_category),
    ("Create doc-type", create_doc_type),
]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()

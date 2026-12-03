"""
DMS-TC081
Assign Access Group in Doc-Type
1. Go to https://ecmv6.robo2mation.com/dms/document/root
2. Select a doc-type
3. Click on "Assign Group" button
4. Select one or  multiple groups in "Access Groups" field
5. Click on "Save" button
1. Selected groups should be assigned in document type with confirmation message
2. Document type should be accessible for the user of assigned groups
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC081"


def assign(session: c.DmsSession) -> tuple[bool, str]:
    name = session.categorization.new_doc_type()
    preferred = os.getenv("ACCESS_GROUP_NAME", "").strip() or None
    ok, msg = session.categorization.assign_group(name, kind="access", preferred_group=preferred)
    if not ok:
        return False, msg
    if preferred and c.cfg.OTHER_USERNAME and c.cfg.OTHER_PASSWORD:
        ok_pub, msg_pub = session.categorization.publish_doc_type(name)
        if not ok_pub:
            return False, f"{msg}, but publish failed before access check ({msg_pub})"
        path = session.categorization.expected_full_path(name)
        visible = session.as_other_user(lambda: session.explorer.explorer_has_tree_path(path))
        return visible, f"{msg}. Assigned-group user sees '{path}': {'yes' if visible else 'NO'}"
    return True, msg


SCENARIOS = [("Assign access group", assign)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()

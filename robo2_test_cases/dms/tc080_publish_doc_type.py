"""
DMS-TC080
Publish Doc-Type
1. Go to https://ecmv6.robo2mation.com/dms/document/root
2. Select a doc-type
3. Click on "publish" button
4. Select "published"
5. Click on "Save" button
1. Document type should be published with confirmation message
2. Document type should be accessible from permitted general user
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC080"


def publish(session: c.DmsSession) -> tuple[bool, str]:
    name = session.categorization.new_doc_type()
    access_group = os.getenv("ACCESS_GROUP_NAME", "").strip()
    if access_group:
        session.categorization.assign_group(name, kind="access", preferred_group=access_group)
    ok, msg = session.categorization.publish_doc_type(name)
    if not ok:
        return False, msg

    if access_group and c.cfg.OTHER_USERNAME and c.cfg.OTHER_PASSWORD:
        path = session.categorization.expected_full_path(name)
        visible = session.as_other_user(lambda: session.explorer.explorer_has_tree_path(path))
        return visible, f"{msg}. Permitted general user sees '{path}': {'yes' if visible else 'NO'}"
    return True, msg


SCENARIOS = [("Publish doc-type", publish)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()

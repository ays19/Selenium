"""
DMS-TC051
My Documents
1. Go to https://ecmv6.robo2mation.com/dms/document/explorer/
Only permitted sub category/doc-type should be shown for general user
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC051"


def permitted_only(session: c.DmsSession) -> tuple[bool, str]:
    visible_type = os.getenv("OTHER_USER_VISIBLE_DOC_TYPE", "").strip()
    hidden_type = os.getenv("OTHER_USER_HIDDEN_DOC_TYPE", "").strip()

    # Logged in directly as OTHER_USERNAME via initial_user="other" (saves 2 extra login/logout cycles)
    sees_visible = session.explorer.explorer_has_tree_path(visible_type)
    sees_hidden = session.explorer.explorer_has_tree_path(hidden_type)
    ok = sees_visible and not sees_hidden
    return ok, (
        f"General user sees '{visible_type}': {'yes' if sees_visible else 'NO'}. "
        f"Sees '{hidden_type}': {'YES' if sees_hidden else 'no'}"
    )


SCENARIOS = [("Permitted doc-types only", permitted_only)]


def main() -> None:
    c.run_dms_test(
        TEST_CASE_ID,
        SCENARIOS,
        doc=__doc__,
        need_other_user=True,
        initial_user="other",
        required_env=[
            ("OTHER_USER_VISIBLE_DOC_TYPE", "(a doc-type or path the second user can see)"),
            ("OTHER_USER_HIDDEN_DOC_TYPE", "(a doc-type or path the second user can not see)"),
        ],
    )


if __name__ == "__main__":
    main()

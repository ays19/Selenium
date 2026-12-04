"""
WF-TC210: Uploaded Document
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Uploaded Document" page
Expected:
1. Uploaded documents should be shown
2. By clicking on attachments it should open in a new tab or download the file
"""
import common as c

TEST_CASE_ID = "WF-TC210"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Uploaded Document"


def test_uploaded_document(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_uploaded_document()
    found = res["checked"][0]
    opened = res["opened"] or {}
    if not opened.get("opened_tab") and not opened.get("downloaded_file"):
        raise AssertionError(
            f"Clicking uploaded attachment on App ID '{found['app_id']}' neither opened a new tab nor downloaded a file."
        )
    how = "opened in a new tab" if opened.get("opened_tab") else f"downloaded as '{opened.get('downloaded_file')}'"
    return (
        f"User '{approver}' opened Uploaded Document of App ID '{found['app_id']}' ({found['queue']}): "
        f"{len(found['items'])} document(s) shown; first attachment {how}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_uploaded_document,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )
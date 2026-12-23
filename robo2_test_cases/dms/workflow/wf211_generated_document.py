"""
WF-TC211: Generated Document
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Generated Document" tab
Expected:
1. Uploaded documents should be shown
2. By clicking on attachments it should open in a new tab
"""
import common as c

TEST_CASE_ID = "WF-TC211"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Generated Document"


def test_generated_document(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_summary_tab(
        "Generated Document",
        queue_keys=("participated", "inbox"),
        need_content=True,
        open_attachment=True,
    )
    found = res["checked"][0]
    opened = res["opened"] or {}
    if not opened.get("opened_tab"):
        raise AssertionError(
            f"Generated document '{opened.get('name') or found['items'][0]}' on App ID '{found['app_id']}' "
            "did not open in a new tab."
        )
    if opened.get("href") and (not opened.get("http_ok") or int(opened.get("size_bytes") or 0) <= 0):
        raise AssertionError(
            f"Generated document '{opened.get('name')}' failed payload check: "
            f"HTTP {opened.get('http_status')}, size={opened.get('size_bytes')} bytes."
        )
    if str(opened.get("href") or "").lower().endswith(".pdf") and not str(opened.get("header") or "").startswith("%PDF"):
        raise AssertionError(
            f"Generated PDF '{opened.get('name')}' does not have a valid %PDF header "
            f"(got {opened.get('header')!r})."
        )
    return (
        f"User '{approver}' opened Generated Document of App ID '{found['app_id']}' ({found['queue']}): "
        f"{found['items']}. Opened '{opened['name']}' in a new tab "
        f"(HTTP {opened['http_status']}, {opened['content_type']}, {opened.get('size_bytes', 0)} bytes)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_generated_document,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )
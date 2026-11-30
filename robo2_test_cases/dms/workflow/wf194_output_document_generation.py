"""
WF-TC194: Output Document
1. Go to https://ecmv6.robo2mation.com/workflow/case/new_case/
2. Initiate/approve/complete an application where output document is assigned
Expected: Application should be submitted & output document should be generated as per designed template
"""
import common as c

TEST_CASE_ID = "WF-TC194"
ROUTE = c.cfg.ROUTE_NEW_CASE
FEATURE = "Output Document"


def test_output_document_generation(session: c.WorkflowSession) -> str:
    res = session.verify_output_document_generation(process_key="output_doc", tag="WF194")
    doc_names = [e["name"] for e in res["entries"]]
    opened = res["opened"]
    approvals = res["approval_steps"]
    approval_note = (
        f" Approved through {len(approvals)} step(s)."
        if approvals
        else ""
    )
    return (
        f"Initiator '{res['initiator']}' submitted '{res['process_name']}' "
        f"(App ID: {res['app_id']}) ({res['init_message']}).{approval_note} "
        f"Generated output document(s): {doc_names} "
        f"(template contract: {res['expected_templates'] or 'discovered'}). "
        f"Opened '{opened['name']}' in new tab (HTTP {opened['http_status']}, "
        f"{opened['content_type']}, {opened['size_bytes']} bytes)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_output_document_generation,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="output_doc",
    )

from jira2markdown.exporter import build_workflow_mermaid, unique_attachment_name


def test_unique_attachment_name_adds_suffix_on_collision() -> None:
    used = set()
    assert unique_attachment_name("report.pdf", used) == "report.pdf"
    assert unique_attachment_name("report.pdf", used) == "report_1.pdf"
    assert unique_attachment_name("report.pdf", used) == "report_2.pdf"


def test_workflow_mermaid_has_category_classes() -> None:
    edges = {("To Do", "In Progress"), ("In Progress", "Done")}
    categories = {
        "To Do": "To Do",
        "In Progress": "In Progress",
        "Done": "Done",
    }
    rendered = build_workflow_mermaid(edges, categories)
    assert "classDef inprogress" in rendered
    assert "classDef done" in rendered
    assert "class s_done done;" in rendered

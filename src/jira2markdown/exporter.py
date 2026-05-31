from __future__ import annotations

import csv
import logging
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .adf import adf_to_markdown
from .client import JiraClient, JiraClientError
from .config import AppConfig
from .utils import format_jira_timestamp, sanitize_filename, write_json, yaml_frontmatter


LOGGER = logging.getLogger(__name__)
MAX_SUMMARY_FILENAME_LENGTH = 80


@dataclass
class ExportSummary:
    project_key: str
    total_issues_discovered: int = 0
    exported_issues: int = 0
    failed_issues: int = 0
    skipped_attachments: int = 0
    warnings: list[str] = field(default_factory=list)


def run_export(config: AppConfig) -> int:
    output_dir = config.output_root / "output" / config.project_key
    prepare_output_dir(output_dir, overwrite=config.overwrite, merge=config.merge)

    attachments_root = output_dir / "attachments"
    attachments_root.mkdir(parents=True, exist_ok=True)

    client = JiraClient(
        base_url=config.base_url,
        email=config.email,
        api_token=config.api_token,
        timeout_seconds=config.timeout_seconds,
    )

    summary = ExportSummary(project_key=config.project_key)

    try:
        me = client.get_myself()
        project = client.get_project(config.project_key)
        fields = client.get_fields()
        field_name_map = {
            item.get("id", ""): item.get("name", "") for item in fields if item.get("id")
        }
        if config.preflight_only:
            write_json(output_dir / "project.json", project)
            summary.warnings.append(
                f"Preflight successful as {me.get('displayName', me.get('accountId', 'unknown'))}."
            )
            write_json(output_dir / "export-summary.json", summary.__dict__)
            return 0

        issue_keys = client.search_issue_keys(config.project_key, config.jql, config.max_issues)
        summary.total_issues_discovered = len(issue_keys)

        workflow_edges: set[tuple[str, str]] = set()
        workflow_categories: dict[str, str] = {}
        raw_dir = output_dir / "raw"
        history_dir = output_dir / "history"
        raw_dir.mkdir(parents=True, exist_ok=True)
        history_dir.mkdir(parents=True, exist_ok=True)

        issue_records: list[dict[str, Any]] = []
        issue_filename_map: dict[str, str] = {}
        child_issue_map: dict[str, list[dict[str, Any]]] = {}

        for issue_key in issue_keys:
            issue = client.get_issue(issue_key)
            issue_records.append(issue)
            issue_filename_map[issue.get("key", issue_key)] = issue_markdown_stem(issue)
            register_parent_child_links(issue, child_issue_map)

        for issue in issue_records:
            try:
                issue_key = issue.get("key") or "UNKNOWN"
                changelog = issue.get("changelog", {})
                histories = changelog.get("histories", [])
                if changelog.get("total", len(histories)) > len(histories):
                    summary.failed_issues += 1
                    msg = (
                        f"{issue_key}: changelog appears truncated "
                        f"({len(histories)}/{changelog.get('total')}); issue export skipped."
                    )
                    summary.warnings.append(msg)
                    LOGGER.warning(msg)
                    continue

                issue_key = issue.get("key", issue_key)
                issue_key_stem = sanitize_filename(issue_key)
                issue_artifact_name = issue_markdown_stem(issue)
                write_json(raw_dir / f"{issue_key_stem}.json", issue)

                markdown, issue_links, render_warnings = build_issue_markdown(
                    issue,
                    issue_filename_map,
                    child_issue_map,
                )
                if render_warnings:
                    for warning in render_warnings:
                        summary.warnings.append(f"{issue_key}: {warning}")

                frontmatter = build_frontmatter(issue, issue_links, field_name_map)
                (output_dir / f"{issue_artifact_name}.md").write_text(
                    yaml_frontmatter(frontmatter) + "\n" + markdown,
                    encoding="utf-8",
                )

                write_history_csv(history_dir / f"{issue_key_stem}.csv", issue)
                skipped_count = write_attachment_zip(
                    client,
                    issue,
                    attachments_root / f"{issue_key_stem}.zip",
                )
                summary.skipped_attachments += skipped_count

                transitions = client.get_issue_transitions(issue_key)
                issue_edges, categories = collect_transition_edges(issue, transitions)
                workflow_edges.update(issue_edges)
                workflow_categories.update(categories)

                summary.exported_issues += 1
            except Exception as exc:  # noqa: BLE001
                summary.failed_issues += 1
                msg = f"{issue_key}: failed export: {exc}"
                summary.warnings.append(msg)
                LOGGER.exception(msg)

        workflow_text = build_workflow_mermaid(workflow_edges, workflow_categories)
        (output_dir / "workflow.mermaid").write_text(workflow_text, encoding="utf-8")
        write_json(output_dir / "project.json", project)
        write_json(output_dir / "export-summary.json", summary.__dict__)

        return 0
    except JiraClientError as exc:
        LOGGER.error("Jira API failure: %s", exc)
        return 2
    finally:
        client.close()


def prepare_output_dir(path: Path, overwrite: bool, merge: bool) -> None:
    if path.exists():
        if overwrite:
            shutil.rmtree(path)
            path.mkdir(parents=True, exist_ok=True)
            return
        if merge:
            path.mkdir(parents=True, exist_ok=True)
            return
        raise FileExistsError(
            f"Output directory already exists: {path}. Use --overwrite or --merge."
        )
    path.mkdir(parents=True, exist_ok=True)


def build_issue_markdown(
    issue: dict[str, Any],
    filename_map: dict[str, str],
    child_issue_map: dict[str, list[dict[str, Any]]],
) -> tuple[str, list[str], list[str]]:
    fields = issue.get("fields", {})

    description_doc = fields.get("description")
    description_render = adf_to_markdown(description_doc)

    connected_ticket_lines = render_connected_tickets(issue, filename_map, child_issue_map)
    attachment_lines = render_attachments(issue)
    comments_text, comment_links, warnings = render_comments(fields)

    all_external_links = sorted(
        set(description_render.links + comment_links)
    )
    all_warnings = description_render.warnings + warnings

    external_link_lines = [f"- external link: {url}" for url in all_external_links]

    section_title = frontmatter_title(issue)

    sections = [f"# {section_title}\n\n" + (description_render.markdown.strip() or "_No description_") + "\n"]

    if connected_ticket_lines:
        sections.append("# Connected Tickets\n\n" + "\n".join(connected_ticket_lines) + "\n")

    if attachment_lines:
        sections.append("# Attachments\n\n" + "\n".join(attachment_lines) + "\n")

    if external_link_lines:
        sections.append("# External Links\n\n" + "\n".join(external_link_lines) + "\n")

    if comments_text.strip():
        sections.append("# Comments\n\n" + comments_text.strip() + "\n")

    return "\n".join(sections), all_external_links, all_warnings


def render_connected_tickets(
    issue: dict[str, Any],
    filename_map: dict[str, str],
    child_issue_map: dict[str, list[dict[str, Any]]],
) -> list[str]:
    fields = issue.get("fields", {})
    lines: list[str] = []
    issue_key = issue.get("key")

    parent = fields.get("parent")
    if parent and parent.get("key"):
        lines.append(
            format_ticket_link(
                "parent",
                parent.get("key"),
                (parent.get("fields") or {}).get("summary"),
                filename_map,
            )
        )

    if is_epic_issue(fields):
        for child in sorted(child_issue_map.get(issue_key, []), key=lambda item: item.get("key") or ""):
            child_key = child.get("key")
            if child_key:
                lines.append(
                    format_ticket_link(
                        "child",
                        child_key,
                        (child.get("fields") or {}).get("summary"),
                        filename_map,
                    )
                )

    for subtask in fields.get("subtasks", []):
        key = subtask.get("key")
        if key:
            lines.append(
                format_ticket_link(
                    "subtask",
                    key,
                    (subtask.get("fields") or {}).get("summary"),
                    filename_map,
                )
            )

    for link in fields.get("issuelinks", []):
        link_type = (link.get("type") or {}).get("name", "related")
        inward = link.get("inwardIssue")
        outward = link.get("outwardIssue")
        if inward and inward.get("key"):
            lines.append(
                format_ticket_link(
                    f"{link_type} (inward)",
                    inward.get("key"),
                    (inward.get("fields") or {}).get("summary"),
                    filename_map,
                )
            )
        if outward and outward.get("key"):
            lines.append(
                format_ticket_link(
                    f"{link_type} (outward)",
                    outward.get("key"),
                    (outward.get("fields") or {}).get("summary"),
                    filename_map,
                )
            )

    lines = remove_duplicates_preserve_order(lines)

    return lines

def remove_duplicates_preserve_order(lines) -> list[str]:
    seen = set()
    result = []
    for line in lines:
        if line not in seen:
            seen.add(line)
            result.append(line)
    return result


def register_parent_child_links(issue: dict[str, Any], child_issue_map: dict[str, list[dict[str, Any]]]) -> None:
    fields = issue.get("fields", {})
    issue_key = issue.get("key")
    if not issue_key:
        return

    parent = fields.get("parent")
    parent_key = parent.get("key") if isinstance(parent, dict) else None
    if parent_key:
        child_issue_map.setdefault(parent_key, []).append(issue)

    epic_key = fields.get("customfield_10014")
    if isinstance(epic_key, str) and epic_key.strip():
        child_issue_map.setdefault(epic_key.strip(), []).append(issue)


def is_epic_issue(fields: dict[str, Any]) -> bool:
    issuetype = fields.get("issuetype") or {}
    name = issuetype.get("name")
    return isinstance(name, str) and name.strip().lower() == "epic"


def render_attachments(issue: dict[str, Any]) -> list[str]:
    fields = issue.get("fields", {})
    lines: list[str] = []
    attachments = fields.get("attachment", [])
    if not attachments:
        return lines

    issue_key = issue.get("key", "issue")
    zip_target = quote(f"attachments/{sanitize_filename(issue_key)}.zip", safe="/")
    lines.append(f"- [Attachments]({zip_target})")

    used_names: set[str] = set()
    for attachment in attachments:
        name = attachment.get("filename", "unnamed")
        entry_name = unique_attachment_name(name, used_names)
        lines.append(f"  - {entry_name}")

    return lines


def format_ticket_link(
    label: str,
    key: str | None,
    summary: str | None,
    filename_map: dict[str, str],
) -> str:
    if key:
        target = filename_map.get(key, sanitize_filename(key))
        display_text = key if not summary else f"{key} {summary}"
        encoded_target = quote(f"{target}.md", safe="/")
        return f"- {label}: [{display_text}]({encoded_target})"
    return f"- {label}: unknown"


def render_comments(fields: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    comment_payload = fields.get("comment") or {}
    comments = comment_payload.get("comments") or []
    comments_sorted = sorted(comments, key=lambda c: c.get("created", ""), reverse=True)

    blocks: list[str] = []
    links: list[str] = []
    warnings: list[str] = []

    for comment in comments_sorted:
        author = (comment.get("author") or {}).get("displayName", "Unknown")
        created = format_jira_timestamp(comment.get("created")) or comment.get("created")
        body_render = adf_to_markdown(comment.get("body"))
        links.extend(body_render.links)
        warnings.extend(body_render.warnings)
        blocks.append(f"## {author} - {created}\n\n{body_render.markdown.strip()}\n")

    if (comment_payload.get("total") or len(comments_sorted)) > len(comments_sorted):
        warnings.append("Comment list may be incomplete due to visibility or pagination limits.")

    if not blocks:
        return "", sorted(set(links)), warnings

    return "\n".join(blocks), sorted(set(links)), warnings


def build_frontmatter(
    issue: dict[str, Any],
    external_links: list[str],
    field_name_map: dict[str, str],
) -> dict[str, Any]:
    fields = issue.get("fields", {})
    summary = fields.get("summary")
    title = summary

    ordered_fields: list[tuple[str, Any]] = [
        ("issuetype", (fields.get("issuetype") or {}).get("name")),
        ("summary", summary),
        ("issue_key", issue.get("key")),
        ("issue_id", issue.get("id")),
        ("epic_link", fields.get("customfield_10014")),
        ("parent", format_parent(fields.get("parent"))),
        ("priority", (fields.get("priority") or {}).get("name")),
        ("status", (fields.get("status") or {}).get("name")),
        ("status_category", (fields.get("statusCategory") or {}).get("name")),
        ("resolution", (fields.get("resolution") or {}).get("name")),
    ]

    if title != summary:
        ordered_fields.append(("title", title))

    ordered_fields.extend(
        [
            ("created", format_jira_timestamp(fields.get("created"))),
            ("updated", format_jira_timestamp(fields.get("updated"))),
            ("assignee", (fields.get("assignee") or {}).get("displayName")),
            ("reporter", (fields.get("reporter") or {}).get("displayName")),
            ("creator", format_creator(fields.get("creator"))),
            ("project", (fields.get("project") or {}).get("name")),
            ("votes", format_count(fields.get("votes"), "votes")),
            ("watchers", format_count(fields.get("watches"), "watchCount")),
            ("worklog", format_worklog(fields.get("worklog"))),
            ("aggregateprogress", format_progress(fields.get("aggregateprogress"))),
            ("progress", format_progress(fields.get("progress"))),
            ("workratio", format_workratio(fields.get("workratio"))),
        ]
    )

    frontmatter: dict[str, Any] = {}
    for key, value in ordered_fields:
        if is_empty_value(value):
            continue
        frontmatter[key] = value

    used_keys = set(frontmatter.keys())

    for field_key, field_value in fields.items():
        if field_key in {"comment", "description", "attachment", "summary", "issue_key", "issue_id", "priority", "status", "statusCategory", "created", "updated", "assignee", "reporter", "creator", "project", "issuetype", "parent", "resolution", "votes", "watches", "worklog", "aggregateprogress", "progress", "workratio", "customfield_10014","external_links"}:
            continue

        output_key = field_key
        if field_key.startswith("customfield_"):
            output_key = normalize_frontmatter_key(field_name_map.get(field_key) or field_key)
            output_key = dedupe_key(output_key, used_keys)
            if output_key == "epic_status":
                field_value = format_epic_status(field_value)

        frontmatter[output_key] = field_value
        used_keys.add(output_key)

    return prune_empty_values(frontmatter)


def frontmatter_title(issue: dict[str, Any]) -> str:
    fields = issue.get("fields", {})
    issue_key = issue.get("key") or "UNKNOWN"
    summary = fields.get("summary") or ""
    if summary:
        return f"{issue_key}: {summary}"
    return str(issue_key)


def format_creator(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    display_name = value.get("displayName")
    email_address = value.get("emailAddress")
    if not display_name and not email_address:
        return None
    label = display_name or email_address or "Unknown"
    if email_address:
        return f"[{label} <{email_address}>](mailto:{email_address})"
    return label


def format_parent(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    key = value.get("key")
    summary = ((value.get("fields") or {}).get("summary"))
    if not key and not summary:
        return None
    return {"key": key, "summary": summary}


def format_count(value: Any, key: str) -> int | None:
    if not isinstance(value, dict):
        return None
    count = value.get(key)
    if isinstance(count, int):
        return count
    return None


def format_worklog(value: Any) -> int | None:
    if not isinstance(value, dict):
        return None
    total = value.get("total")
    if isinstance(total, int) and total > 0:
        return total
    return None


def format_progress(value: Any) -> Any | None:
    if not isinstance(value, dict):
        return None
    total = value.get("total")
    if isinstance(total, int) and total == 0:
        return None
    if not value:
        return None
    return value


def format_workratio(value: Any) -> Any | None:
    if value == -1:
        return None
    return value


def format_epic_status(value: Any) -> Any | None:
    if isinstance(value, dict):
        for key in ("value", "name", "status", "text"):
            candidate = value.get(key)
            if candidate not in (None, "", [], {}):
                return candidate
        return None
    return value


def normalize_frontmatter_key(raw_key: str) -> str:
    key = raw_key.strip().lower()
    key = re.sub(r"[^a-z0-9]+", "_", key)
    key = key.strip("_")
    return key or "custom_field"


def issue_markdown_stem(issue: dict[str, Any]) -> str:
    issue_key = issue.get("key") or "UNKNOWN"
    summary = ((issue.get("fields") or {}).get("summary") or "").strip()
    if not summary:
        return sanitize_filename(issue_key)

    summary_part = sanitize_summary_for_filename(summary, MAX_SUMMARY_FILENAME_LENGTH)
    if summary_part:
        return f"{sanitize_filename(issue_key)} {summary_part}"
    return sanitize_filename(issue_key)


def sanitize_summary_for_filename(summary: str, max_length: int) -> str:
    normalized = re.sub(r"\s+", " ", summary).strip()
    normalized = re.sub(r"[^A-Za-z0-9 .,_()\-]", "", normalized)
    normalized = normalized.strip(" .")
    if len(normalized) > max_length:
        normalized = normalized[:max_length].rstrip(" .")
    return normalized


def dedupe_key(base_key: str, existing_keys: set[str]) -> str:
    if base_key not in existing_keys:
        return base_key

    idx = 2
    while True:
        candidate = f"{base_key}_{idx}"
        if candidate not in existing_keys:
            return candidate
        idx += 1


def prune_empty_values(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, sub_value in value.items():
            pruned = prune_empty_values(sub_value)
            if is_empty_value(pruned):
                continue
            cleaned[key] = pruned
        return cleaned

    if isinstance(value, list):
        cleaned_list = [prune_empty_values(item) for item in value]
        return [item for item in cleaned_list if not is_empty_value(item)]

    return value


def is_empty_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    if isinstance(value, (list, dict)) and len(value) == 0:
        return True
    return False


def write_history_csv(path: Path, issue: dict[str, Any]) -> None:
    changelog = issue.get("changelog", {})
    histories = changelog.get("histories", [])

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp", "author_name", "author_account_id", "field", "from", "to", "history_id"])

        for history in histories:
            author = history.get("author") or {}
            timestamp = format_jira_timestamp(history.get("created")) or history.get("created")
            history_id = history.get("id")
            for item in history.get("items", []):
                writer.writerow(
                    [
                        timestamp,
                        author.get("displayName"),
                        author.get("accountId"),
                        item.get("field"),
                        item.get("fromString"),
                        item.get("toString"),
                        history_id,
                    ]
                )


def write_attachment_zip(client: JiraClient, issue: dict[str, Any], zip_path: Path) -> int:
    attachments = (issue.get("fields") or {}).get("attachment") or []
    skipped = 0

    if not attachments:
        if zip_path.exists():
            zip_path.unlink()
        return 0

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        used_names: set[str] = set()
        for attachment in attachments:
            raw_name = attachment.get("filename") or "attachment.bin"
            source_url = attachment.get("content")
            if not source_url:
                skipped += 1
                continue

            entry_name = unique_attachment_name(raw_name, used_names)
            try:
                payload = client.get_binary(source_url)
                archive.writestr(entry_name, payload)
            except JiraClientError:
                skipped += 1

    return skipped


def unique_attachment_name(name: str, used_names: set[str]) -> str:
    candidate = sanitize_filename(name)
    if candidate not in used_names:
        used_names.add(candidate)
        return candidate

    stem = candidate
    suffix = ""
    if "." in candidate:
        stem, suffix = candidate.rsplit(".", 1)
        suffix = "." + suffix

    index = 1
    while True:
        updated = f"{stem}_{index}{suffix}"
        if updated not in used_names:
            used_names.add(updated)
            return updated
        index += 1


def collect_transition_edges(
    issue: dict[str, Any],
    transitions_payload: dict[str, Any],
) -> tuple[set[tuple[str, str]], dict[str, str]]:
    fields = issue.get("fields", {})
    current_status = (fields.get("status") or {}).get("name")
    current_category = ((fields.get("status") or {}).get("statusCategory") or {}).get("name", "")

    edges: set[tuple[str, str]] = set()
    categories: dict[str, str] = {}

    if current_status:
        categories[current_status] = current_category

    for transition in transitions_payload.get("transitions", []):
        destination = transition.get("to") or {}
        destination_name = destination.get("name")
        if current_status and destination_name:
            edges.add((current_status, destination_name))
            categories[destination_name] = (destination.get("statusCategory") or {}).get("name", "")

    return edges, categories


def build_workflow_mermaid(
    edges: set[tuple[str, str]],
    categories: dict[str, str],
) -> str:
    lines = [
        "flowchart LR",
        "  classDef done fill:#b8f2c2,stroke:#2b9348,color:#103b1c;",
        "  classDef inprogress fill:#b9ddff,stroke:#2b6cb0,color:#102a43;",
        "  classDef neutral fill:#e5e7eb,stroke:#6b7280,color:#111827;",
    ]

    node_ids: dict[str, str] = {}

    def node_id(status_name: str) -> str:
        if status_name not in node_ids:
            node_ids[status_name] = "s_" + sanitize_filename(status_name).lower()
        return node_ids[status_name]

    all_statuses = set(categories.keys())
    for source, target in edges:
        all_statuses.add(source)
        all_statuses.add(target)

    for status in sorted(all_statuses):
        nid = node_id(status)
        lines.append(f'  {nid}["{status}"]')

    for source, target in sorted(edges):
        lines.append(f"  {node_id(source)} --> {node_id(target)}")

    for status in sorted(all_statuses):
        category = categories.get(status, "")
        lowered = category.lower()
        if lowered == "done":
            class_name = "done"
        elif lowered == "in progress":
            class_name = "inprogress"
        else:
            class_name = "neutral"
        lines.append(f"  class {node_id(status)} {class_name};")

    return "\n".join(lines) + "\n"

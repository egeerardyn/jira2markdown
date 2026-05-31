from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ADFRenderResult:
    markdown: str
    links: list[str]
    warnings: list[str]


def adf_to_markdown(document: Any) -> ADFRenderResult:
    links: list[str] = []
    warnings: list[str] = []

    def render_node(node: Any, depth: int = 0) -> str:
        if node is None:
            return ""
        if isinstance(node, str):
            return node
        if isinstance(node, list):
            return "".join(render_node(item, depth=depth) for item in node)
        if not isinstance(node, dict):
            warnings.append(f"Unsupported ADF node type: {type(node).__name__}")
            return str(node)

        node_type = node.get("type")
        content = node.get("content", [])
        attrs = node.get("attrs", {})

        if node_type == "doc":
            return "".join(render_node(item, depth=depth) for item in content)
        if node_type == "paragraph":
            return render_inline(content).strip() + "\n\n"
        if node_type == "heading":
            level = min(max(int(attrs.get("level", 1)), 1), 6)
            return ("#" * level) + " " + render_inline(content).strip() + "\n\n"
        if node_type == "bulletList":
            return "".join(render_list_item(item, depth, ordered=False) for item in content) + "\n"
        if node_type == "orderedList":
            return "".join(render_list_item(item, depth, ordered=True) for item in content) + "\n"
        if node_type == "listItem":
            return "".join(render_node(item, depth=depth + 1) for item in content)
        if node_type == "blockquote":
            raw = "".join(render_node(item, depth=depth) for item in content).strip().splitlines()
            return "\n".join(f"> {line}" if line else ">" for line in raw) + "\n\n"
        if node_type == "codeBlock":
            language = attrs.get("language", "")
            code = "".join(render_node(item, depth=depth) for item in content).rstrip("\n")
            return f"```{language}\n{code}\n```\n\n"
        if node_type == "hardBreak":
            return "\n"
        if node_type == "rule":
            return "\n---\n\n"
        if node_type == "table":
            return render_table(content)
        if node_type == "inlineCard":
            url = attrs.get("url")
            if url:
                links.append(url)
                return f"[{url}]({url})"
            return ""
        if node_type == "text":
            return render_text(node)

        warnings.append(f"Unsupported ADF node type: {node_type}")
        return "".join(render_node(item, depth=depth) for item in content)

    def render_text(node: dict[str, Any]) -> str:
        text = node.get("text", "")
        for mark in node.get("marks", []):
            mark_type = mark.get("type")
            if mark_type == "strong":
                text = f"**{text}**"
            elif mark_type == "em":
                text = f"*{text}*"
            elif mark_type == "strike":
                text = f"~~{text}~~"
            elif mark_type == "code":
                text = f"`{text}`"
            elif mark_type == "link":
                href = (mark.get("attrs") or {}).get("href")
                if href:
                    links.append(href)
                    text = f"[{text}]({href})"
            else:
                warnings.append(f"Unsupported ADF text mark: {mark_type}")
        return text

    def render_inline(items: list[dict[str, Any]]) -> str:
        return "".join(render_node(item) for item in items)

    def render_list_item(item: dict[str, Any], depth: int, ordered: bool) -> str:
        lines = "".join(render_node(c, depth=depth + 1) for c in item.get("content", [])).strip().splitlines()
        if not lines:
            return ""
        prefix = f"{depth + 1}. " if ordered else "- "
        output = ["  " * depth + prefix + lines[0]]
        output.extend("  " * (depth + 1) + line for line in lines[1:])
        return "\n".join(output) + "\n"

    def render_table(rows: list[dict[str, Any]]) -> str:
        parsed_rows: list[list[str]] = []
        for row in rows:
            if row.get("type") != "tableRow":
                continue
            parsed_cells: list[str] = []
            for cell in row.get("content", []):
                parsed_cells.append("".join(render_node(c).strip() for c in cell.get("content", [])) or " ")
            parsed_rows.append(parsed_cells)
        if not parsed_rows:
            return ""
        header = parsed_rows[0]
        lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * len(header)) + " |"]
        for row in parsed_rows[1:]:
            padded = row + [" "] * (len(header) - len(row))
            lines.append("| " + " | ".join(padded[: len(header)]) + " |")
        return "\n".join(lines) + "\n\n"

    markdown = render_node(document).strip() + "\n"
    return ADFRenderResult(markdown=markdown, links=sorted(set(links)), warnings=warnings)

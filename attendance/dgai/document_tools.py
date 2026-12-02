"""Confirmation-only DigiDoc document creation for Digi AI."""

import re

from django.urls import reverse

from attendance.digidoc import _clean_title, create_digidoc_document
from attendance.models import CompanyLetterhead

from .registry import CONFIRM, Tool, ToolResult, ToolValidationError, register_tool

MAX_TITLE_CHARS = 150
MAX_BLOCKS = 60
MAX_TEXT_FIELD_CHARS = 2000
MAX_DOCUMENT_TEXT_CHARS = 20000
MAX_TABLE_ROWS = 50
MAX_TABLE_COLUMNS = 8
DOCUMENT_TYPES = ("letter", "memo", "notice", "list_or_table", "general")
BLOCK_TYPES = ("paragraph", "heading", "bullet_list", "numbered_list", "table")
HTML_TAG_RE = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>|<!--|-->", re.IGNORECASE)
EXTERNAL_IMAGE_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>]*\.(?:png|jpe?g|gif|webp|svg)(?:[?#][^\s<>]*)?",
    re.IGNORECASE,
)


def _string_schema(max_length=MAX_TEXT_FIELD_CHARS):
    return {"type": "string", "maxLength": max_length}


def _array_schema(items, max_items, *, min_items=1):
    return {
        "type": "array",
        "items": items,
        "minItems": min_items,
        "maxItems": max_items,
    }


_BLOCK_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": list(BLOCK_TYPES)},
        "text": _string_schema(),
        "level": {"type": "integer", "minimum": 1, "maximum": 3},
        "items": _array_schema(_string_schema(), 50),
        "rows": _array_schema(
            _array_schema(_string_schema(), MAX_TABLE_COLUMNS),
            MAX_TABLE_ROWS,
        ),
    },
    "required": ["type"],
    "additionalProperties": False,
}


def _document_schema():
    return {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "minLength": 1,
                "maxLength": MAX_TITLE_CHARS,
            },
            "document_type": {
                "type": "string",
                "enum": list(DOCUMENT_TYPES),
            },
            "blocks": _array_schema(_BLOCK_SCHEMA, MAX_BLOCKS),
        },
        "required": ["title", "document_type", "blocks"],
        "additionalProperties": False,
    }


def _validate_text(value, total_chars):
    if not isinstance(value, str) or len(value) > MAX_TEXT_FIELD_CHARS:
        raise ToolValidationError("Document text is invalid or too long.")
    if HTML_TAG_RE.search(value) or EXTERNAL_IMAGE_URL_RE.search(value):
        raise ToolValidationError(
            "Document text cannot contain HTML or external image links."
        )
    if re.search(r"(?:javascript:|data:)", value, re.IGNORECASE):
        raise ToolValidationError("Document text cannot contain active content.")
    total_chars[0] += len(value)
    if total_chars[0] > MAX_DOCUMENT_TEXT_CHARS:
        raise ToolValidationError("The document text is too long.")
    return value


def _text_content(value):
    return [{"type": "text", "text": value}] if value else []


def _first_lines(blocks):
    lines = []
    for block in blocks:
        kind = block["type"]
        if kind in {"paragraph", "heading"}:
            values = [block["text"]]
        elif kind in {"bullet_list", "numbered_list"}:
            values = block["items"]
        else:
            values = [" | ".join(row) for row in block["rows"]]
        for value in values:
            for line in value.splitlines() or [value]:
                if line.strip():
                    lines.append(line[:200])
                    if len(lines) == 5:
                        return lines
    return lines


def _validated_draft(arguments, organization):
    title = arguments.get("title")
    document_type = arguments.get("document_type")
    blocks = arguments.get("blocks")
    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title) > MAX_TITLE_CHARS
        or document_type not in DOCUMENT_TYPES
        or not isinstance(blocks, list)
        or not 1 <= len(blocks) <= MAX_BLOCKS
    ):
        raise ToolValidationError("The document draft is invalid.")

    clean_blocks = []
    total_chars = [0]
    content = []
    for block in blocks:
        if not isinstance(block, dict):
            raise ToolValidationError("A document block is invalid.")
        kind = block.get("type")
        allowed_fields = {
            "paragraph": {"type", "text"},
            "heading": {"type", "text", "level"},
            "bullet_list": {"type", "items"},
            "numbered_list": {"type", "items"},
            "table": {"type", "rows"},
        }.get(kind)
        if allowed_fields is None or set(block) - allowed_fields:
            raise ToolValidationError("The document contains an unsupported block.")

        if kind in {"paragraph", "heading"}:
            if not isinstance(block.get("text"), str):
                raise ToolValidationError("A text block is missing its text.")
            text = _validate_text(block["text"], total_chars)
            if not text.strip():
                raise ToolValidationError("Text blocks cannot be empty.")
            clean_block = {"type": kind, "text": text}
            children = _text_content(text)
            if kind == "heading":
                level = block.get("level", 2)
                if type(level) is not int or level not in {1, 2, 3}:
                    raise ToolValidationError("A heading level is invalid.")
                clean_block["level"] = level
                content.append({
                    "type": "heading",
                    "level": level,
                    "content": children,
                })
            else:
                content.append({"type": "paragraph", "content": children})
        elif kind in {"bullet_list", "numbered_list"}:
            items = block.get("items")
            if not isinstance(items, list) or not 1 <= len(items) <= 50:
                raise ToolValidationError("A document list is invalid.")
            clean_items = []
            list_items = []
            for item in items:
                text = _validate_text(item, total_chars)
                if not text.strip():
                    raise ToolValidationError("List items cannot be empty.")
                clean_items.append(text)
                list_items.append({
                    "type": "listItem",
                    "content": [{
                        "type": "paragraph",
                        "content": _text_content(text),
                    }],
                })
            clean_block = {"type": kind, "items": clean_items}
            content.append({
                "type": "bulletList" if kind == "bullet_list" else "orderedList",
                "content": list_items,
            })
        else:
            rows = block.get("rows")
            if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_TABLE_ROWS:
                raise ToolValidationError("A document table is invalid.")
            if (
                not isinstance(rows[0], list)
                or not 1 <= len(rows[0]) <= MAX_TABLE_COLUMNS
                or any(
                    not isinstance(row, list) or len(row) != len(rows[0])
                    for row in rows
                )
            ):
                raise ToolValidationError("Table rows must use the same 1–8 columns.")
            clean_rows = []
            table_rows = []
            for row in rows:
                clean_row = []
                cells = []
                for cell in row:
                    text = _validate_text(cell, total_chars)
                    clean_row.append(text)
                    cells.append({
                        "type": "tableCell",
                        "content": _text_content(text),
                    })
                clean_rows.append(clean_row)
                table_rows.append({"type": "tableRow", "content": cells})
            clean_block = {"type": "table", "rows": clean_rows}
            content.append({"type": "table", "content": table_rows})
        clean_blocks.append(clean_block)

    document_json = {"type": "doc", "content": content}
    from attendance.digidoc import validate_document_json

    document_json = validate_document_json(document_json)
    company_letterhead = CompanyLetterhead.objects.filter(
        organization=organization,
    ).first()
    uses_letterhead = bool(company_letterhead and company_letterhead.image)
    preview = {
        "kind": "digidoc_document",
        "title": _clean_title(title),
        "document_type": document_type,
        "letterhead": "Company letterhead" if uses_letterhead else "None",
        "block_count": len(clean_blocks),
        "first_lines": _first_lines(clean_blocks),
    }
    return preview, document_json, clean_blocks


def _preview_document(context, arguments):
    preview, _document_json, _blocks = _validated_draft(
        arguments,
        context["organization"],
    )
    return preview


def _create_document(context, arguments):
    preview, document_json, blocks = _validated_draft(
        arguments,
        context["organization"],
    )
    document = create_digidoc_document(
        context["user"],
        context["organization"],
        title=preview["title"],
        content_json=document_json,
    )
    return ToolResult(
        {
            "title": document.title,
            "document_url": reverse(
                "digidoc_editor",
                args=[document.pk],
            ),
        },
        len(blocks),
    )


register_tool(Tool(
    name="create_document_draft",
    description=(
        "Prepare a DigiDoc DRAFT using only facts supplied by the user. "
        "Use plain text paragraph or heading blocks, bullet_list or "
        "numbered_list blocks with items, and table blocks with rows of equal "
        "length. No HTML, links, or images. Use placeholders for unknown "
        "facts. The user must confirm before anything is created."
    ),
    arguments=_document_schema(),
    risk=CONFIRM,
    allowed_roles=("owner", "hr_admin"),
    handler=_create_document,
    preview_handler=_preview_document,
))

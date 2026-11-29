"""Optional YAML frontmatter at the top of a note.

A note may begin with a `---` delimited block:

    ---
    title: Broadcasting
    tags: [numpy, shapes]
    collection: Study
    pinned: true
    prereqs: [NP-01, NP-02]
    ---

`title`, `tags`, `collection`, `pinned` and `archived` are the only keys the app
understands. Everything else is kept so a note can carry whatever structure it
likes without the app needing to know what it means. Notes without a block are
unaffected.
"""

import re

import yaml

DELIMITER = "---"
TRUE_STRINGS = {"true", "yes", "1"}

_LEADING_BLANK_LINES = re.compile(r"\A(?:[ \t]*\r?\n)+")


class _Dumper(yaml.SafeDumper):
    """One key per line, short lists inline: the `tags: [a, b]` style notes use.

    PyYAML's own "auto" flow style would write a block holding only scalars as
    `{collection: Work, pinned: true}`, which is unpleasant to hand-edit.
    """


def _represent_list(dumper: yaml.SafeDumper, value: list):
    flat = not any(isinstance(item, (list, dict)) for item in value)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", value, flow_style=flat)


_Dumper.add_representer(list, _represent_list)


def _normalize_tags(value) -> list[str]:
    """Accept either a YAML list or a comma-separated string."""
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, list):
        parts = value
    else:
        return []
    return [t for t in (str(p).strip() for p in parts) if t]


def _stringify(value) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _normalize_collection(value) -> str | None:
    if value is None:
        return None
    return _stringify(value).strip() or None


def _is_true(value) -> bool:
    """Strict on purpose: only an explicit yes pins or archives a note."""
    if isinstance(value, str):
        return value.strip().lower() in TRUE_STRINGS
    return value is True


def split_frontmatter(text: str) -> tuple[dict, str]:
    """Return (fields, body). Fields is empty and body is `text` unchanged when
    there is no well-formed frontmatter block."""
    if not text.startswith(DELIMITER):
        return {}, text

    lines = text.split("\n")
    if lines[0].strip() != DELIMITER:
        return {}, text

    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == DELIMITER:
            block, body = "\n".join(lines[1:i]), "\n".join(lines[i + 1 :])
            break
    else:
        return {}, text  # unterminated block: treat as ordinary content

    try:
        fields = yaml.safe_load(block)
    except Exception:
        # Not just YAMLError: an impossible date raises ValueError and deep
        # nesting raises RecursionError. One bad note must not stop indexing.
        return {}, text

    if not isinstance(fields, dict):
        return {}, text

    return fields, body.lstrip("\n")


def _trim_leading_blank_lines(body: str) -> str:
    # Whole blank lines only: stripping all whitespace would eat the indent of a
    # note that opens with an indented code block.
    return _LEADING_BLANK_LINES.sub("", body)


def dump(fields: dict, body: str) -> str:
    """Render `fields` as a frontmatter block above `body`."""
    block = yaml.dump(
        fields,
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()
    return f"{DELIMITER}\n{block}\n{DELIMITER}\n\n{_trim_leading_blank_lines(body)}"


def set_fields(text: str, updates: dict) -> str:
    """Return `text` with `updates` applied to its frontmatter.

    None, False and "" remove a key, so a note never accumulates `pinned: false`
    noise, and a block with nothing left in it is dropped altogether. YAML
    comments in an existing block are not preserved: it is re-dumped.
    """
    fields, body = split_frontmatter(text)
    removed = {k for k, v in updates.items() if v is None or v is False or v == ""}
    if not fields and len(removed) == len(updates):
        return text

    for key, value in updates.items():
        if key in removed:
            fields.pop(key, None)
        else:
            fields[key] = value

    return dump(fields, body) if fields else _trim_leading_blank_lines(body)


def parse(text: str, *, fallback_title: str) -> tuple[dict, str]:
    """Split `text` and shape the fields into the note metadata we store."""
    fields, body = split_frontmatter(text)

    title = fields.pop("title", None)
    tags = _normalize_tags(fields.pop("tags", None))
    collection = _normalize_collection(fields.pop("collection", None))
    pinned = _is_true(fields.pop("pinned", None))
    archived = _is_true(fields.pop("archived", None))
    extra = {str(k): _stringify(v) for k, v in fields.items() if v is not None}

    return {
        "title": (str(title).strip() if title else "") or fallback_title,
        "tags": tags,
        "meta": extra,
        "collection": collection,
        "pinned": pinned,
        "archived": archived,
    }, body

"""What the app reads out of a note file.

Shared by the routes and the index, which both need it.
"""

import frontmatter
import titles

ALLOWED_EXTENSIONS = (".md", ".html", ".htm")
MARKDOWN_EXTENSIONS = (".md",)


def is_markdown(filename: str) -> bool:
    return filename.lower().endswith(MARKDOWN_EXTENSIONS)


def note_fields(filename: str, text: str) -> dict:
    """The title/tags/meta/collection/pinned/archived we store for a note, read
    from its file contents. HTML has no frontmatter, so it can't declare the last
    three."""
    if is_markdown(filename):
        _, body = frontmatter.split_frontmatter(text)
        fields, _ = frontmatter.parse(
            text, fallback_title=titles.derive(filename, body)
        )
        return fields
    return {
        "title": titles.derive(filename, text),
        "tags": [],
        "meta": {},
        "collection": None,
        "pinned": False,
        "archived": False,
    }

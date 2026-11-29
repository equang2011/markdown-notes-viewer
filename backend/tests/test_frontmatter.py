import frontmatter
import pytest


def parsed(block: str) -> dict:
    return frontmatter.parse(f"---\n{block}\n---\n\nbody\n", fallback_title="F")[0]


@pytest.mark.parametrize("value", ["true", "yes", "'1'", "'TRUE'", "'Yes'"])
def test_pinned_values_that_pin(value):
    assert parsed(f"pinned: {value}")["pinned"] is True


@pytest.mark.parametrize("value", ["false", "1", "'no'", "maybe", "''", "[true]"])
def test_pinned_values_that_do_not(value):
    assert parsed(f"pinned: {value}")["pinned"] is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("yes", True),
        ("'1'", True),
        ("false", False),
        ("1", False),
        ("maybe", False),
        ("[true]", False),
    ],
)
def test_archived_takes_the_same_values_as_pinned(value, expected):
    fields = parsed(f"archived: {value}")
    assert fields["archived"] is expected
    assert "archived" not in fields["meta"]


def test_a_note_without_the_key_is_not_archived():
    assert parsed("title: x")["archived"] is False


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        ("collection: '  Work '", "Work"),
        ("collection: 2026", "2026"),
        ("collection:", None),
        ("collection: ''", None),
        ("title: x", None),
    ],
)
def test_collection_values(block, expected):
    fields = parsed(block)
    assert fields["collection"] == expected
    assert "collection" not in fields["meta"]


def test_set_fields_adds_a_block_and_removes_it_again():
    text = "    indented code\n\ntext\n"
    updated = frontmatter.set_fields(text, {"collection": "Work", "pinned": True})
    assert updated == f"---\ncollection: Work\npinned: true\n---\n\n{text}"
    removed = frontmatter.set_fields(updated, {"collection": None, "pinned": False})
    assert removed == text


def test_set_fields_keeps_other_keys_and_inline_lists():
    text = "---\ntitle: T\ntags: [a, b]\ndate: 2026-01-02\n---\n\nbody\n"
    assert frontmatter.set_fields(text, {"pinned": True}) == (
        "---\ntitle: T\ntags: [a, b]\ndate: 2026-01-02\npinned: true\n---\n\nbody\n"
    )


@pytest.mark.parametrize("empty", [None, False, ""])
def test_set_fields_with_only_removals_leaves_plain_text_alone(empty):
    text = "\n\n  plain\n"
    assert frontmatter.set_fields(text, {"collection": empty}) == text


@pytest.mark.parametrize("value", ["true", "123", "a: b", "# x", "Über", "[x]"])
def test_set_fields_round_trips_awkward_collection_names(value):
    text = frontmatter.set_fields("body\n", {"collection": value})
    assert frontmatter.parse(text, fallback_title="F")[0]["collection"] == value

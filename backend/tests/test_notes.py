"""Creating, reading, editing, organizing and deleting notes through the API."""

import hashlib

import pytest
from conftest import PASSWORD, tick


def listed(client, **params) -> list[str]:
    response = client.get("/notes", params=params)
    assert response.status_code == 200, response.text
    return [note["filename"] for note in response.json()]


def raw(client, filename: str) -> dict:
    return client.get(f"/notes/{filename}/raw").json()


def save(client, filename: str, content: str, base: str | None = None):
    """Save as the editor does: against the version it loaded (by default, the
    current one)."""
    if base is None:
        base = raw(client, filename)["hash"]
    return client.put(
        f"/notes/{filename}",
        json={"content": content, "base_hash": base},
    )


# --- upload and read ---------------------------------------------------------


def test_upload_is_listed_and_read_with_and_without_frontmatter(client, upload):
    text = "---\ntitle: Shapes\ntags: [numpy]\nminutes: 75\n---\n\nBody here.\n"
    note = upload("shapes.md", text)

    assert note["title"] == "Shapes"
    assert note["uploaded_at"] == note["created_at"]
    assert listed(client) == ["shapes.md"]

    served = client.get("/notes/shapes.md").json()
    assert served["content"] == "Body here.\n"
    assert served["meta"] == {"minutes": "75"}
    assert raw(client, "shapes.md") == {
        "filename": "shapes.md",
        "content": text,
        "hash": hashlib.sha256(text.encode()).hexdigest(),
    }


def test_collection_and_pinned_are_fields_not_meta(upload):
    note = upload("a.md", "---\ncollection: Work\npinned: true\n---\n\nx\n")
    assert note["collection"] == "Work"
    assert note["pinned"] is True
    assert note["meta"] == {}


def test_duplicate_tags_are_stored_once_in_order(upload):
    note = upload("a.md", "---\ntags: [b, a, b]\n---\n\nx\n")
    assert note["tags"] == ["b", "a"]


def test_same_upload_name_never_overwrites(client, upload, uploads):
    names = [upload("a.md", f"# Copy {i}\n")["filename"] for i in range(3)]
    assert len(set(names)) == 3
    assert [(uploads / n).read_text() for n in names] == [
        "# Copy 0\n",
        "# Copy 1\n",
        "# Copy 2\n",
    ]


def test_upload_filename_cannot_leave_the_uploads_dir(upload, uploads):
    note = upload("../../escape.md", "# x\n")
    assert note["filename"] == "escape.md"
    assert (uploads / "escape.md").exists()
    assert not (uploads.parent / "escape.md").exists()


@pytest.mark.parametrize("name", ["notes.txt", ".md", "notes.db"])
def test_upload_rejects_other_files(client, name):
    response = client.post("/notes", files={"file": (name, b"x")})
    assert response.status_code == 400


def test_non_utf8_note_is_readable_but_never_rewritten(client, upload, uploads):
    data = b"# Caf\xe9\n"
    upload("latin.md", data)

    assert client.get("/notes/latin.md").status_code == 200
    assert client.get("/notes/latin.md/raw").status_code == 400
    assert client.patch("/notes/latin.md", json={"pinned": True}).status_code == 400
    assert (uploads / "latin.md").read_bytes() == data


@pytest.mark.parametrize(
    "path",
    [
        "/notes/..%2Fsecret",
        "/notes/..%2Fsecret.md",
        "/notes/..%5Csecret.md",
        "/notes/..%2Fsecret.md/raw",
        "/notes/notes.db",
    ],
)
def test_only_indexed_names_reach_the_disk(client, uploads, path):
    (uploads.parent / "secret").write_text("secret")
    (uploads.parent / "secret.md").write_text("secret")
    assert client.get(path).status_code == 404
    body = {"content": "x", "base_hash": "x"}
    assert client.put(path, json=body).status_code in (404, 405)
    assert (uploads.parent / "secret.md").read_text() == "secret"


# --- compose -----------------------------------------------------------------


def test_compose_names_the_file_from_the_heading(client, uploads):
    body = {"content": "# Grocery list!\n\nEggs\n"}
    first = client.post("/notes/compose", json=body).json()
    second = client.post("/notes/compose", json=body).json()

    assert first["filename"] == "grocery-list.md"
    assert first["title"] == "Grocery list!"
    assert second["filename"] != first["filename"]
    assert second["filename"].startswith("grocery-list-")
    assert (uploads / "grocery-list.md").read_text() == body["content"]
    assert (uploads / second["filename"]).exists()


@pytest.mark.parametrize(
    ("content", "filename"),
    [
        ("no heading here", "untitled.md"),
        ("# !!!\n", "untitled.md"),
        ("# Café Über & more\n", "café-über-more.md"),
        ("# " + "word " * 40, ("word-" * 12)[:59] + ".md"),
        ("# ../../etc/passwd\n", "etc-passwd.md"),
    ],
)
def test_compose_slugs(client, content, filename):
    response = client.post("/notes/compose", json={"content": content})
    assert response.json()["filename"] == filename


def test_compose_with_a_collection_writes_frontmatter(client, uploads):
    note = client.post(
        "/notes/compose", json={"content": "# Plan\n", "collection": " Work "}
    ).json()
    assert note["collection"] == "Work"
    assert (uploads / "plan.md").read_text() == (
        "---\ncollection: Work\n---\n\n# Plan\n"
    )


@pytest.mark.parametrize("content", ["", "  \n\t "])
def test_compose_rejects_blank_content(client, uploads, content):
    response = client.post("/notes/compose", json={"content": content})
    assert response.status_code == 400
    assert list(uploads.glob("*.md")) == []


# --- tagging -----------------------------------------------------------------


@pytest.fixture
def tagger_returns(client, monkeypatch):
    """Replace the gateway call; returns the (body, vocabulary) of each call."""
    import tagger

    calls = []

    def install(result, during=None):
        def fake(body, known_tags):
            calls.append((body, known_tags))
            if during:
                during()
            return None if result is None else dict(result)

        monkeypatch.setattr(tagger, "suggest", fake)
        return calls

    return install


def test_upload_and_compose_autotag_untagged_markdown(client, upload, tagger_returns):
    calls = tagger_returns({"title": "From model", "tags": ["food"]})

    assert upload("a.md", "# A\n")["tags"] == ["food"]
    composed = client.post(
        "/notes/compose", json={"content": "# B\n", "collection": "Home"}
    ).json()
    assert (composed["tags"], composed["collection"]) == (["food"], "Home")
    assert composed["filename"] == "b.md"
    assert calls[-1][1] == ["food"]  # the vocabulary is fed back in

    upload("c.md", "---\ntags: [mine]\n---\n\nx\n")
    upload("d.html", "<h1>D</h1>")
    assert len(calls) == 2  # tagged and HTML notes are never sent


def create(client, how: str, content: str) -> dict:
    """A new note, by either of the two routes that auto-tag."""
    if how == "upload":
        response = client.post("/notes", files={"file": ("a.md", content.encode())})
    else:
        response = client.post("/notes/compose", json={"content": content})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("how", ["upload", "compose"])
def test_a_heading_wins_over_the_model_title(client, tagger_returns, uploads, how):
    tagger_returns({"title": "From model", "tags": ["food"]})

    note = create(client, how, "# Mine\n\nbody\n")

    assert (note["title"], note["tags"]) == ("Mine", ["food"])
    path = uploads / note["filename"]
    assert path.read_text() == "---\ntags: [food]\n---\n\n# Mine\n\nbody\n"
    # So the list keeps following the heading.
    save(client, note["filename"], path.read_text().replace("# Mine", "# Renamed"))
    assert client.get("/notes").json()[0]["title"] == "Renamed"


@pytest.mark.parametrize("how", ["upload", "compose"])
@pytest.mark.parametrize(
    "content",
    ["just a body\n", "## Only a subheading\n", "```\n# a shell comment\n```\n"],
)
def test_the_model_title_fills_in_without_a_heading(
    client, tagger_returns, how, content
):
    tagger_returns({"title": "From model", "tags": ["food"]})
    assert create(client, how, content)["title"] == "From model"


@pytest.mark.parametrize("how", ["upload", "compose"])
def test_a_title_only_suggestion_leaves_a_headed_note_alone(
    client, tagger_returns, uploads, how
):
    tagger_returns({"title": "From model", "tags": []})
    note = create(client, how, "# Mine\n")
    assert (uploads / note["filename"]).read_text() == "# Mine\n"


def test_tagging_failure_still_saves(client, upload, tagger_returns, uploads):
    tagger_returns(None)
    upload("a.md", "# A\n")
    client.post("/notes/compose", json={"content": "# B\n"})
    assert (uploads / "a.md").read_text() == "# A\n"
    assert (uploads / "b.md").read_text() == "# B\n"


def test_edit_does_not_autotag(client, upload, tagger_returns):
    calls = tagger_returns({"title": None, "tags": ["x"]})
    upload("a.md", "---\ntags: [mine]\n---\n\nx\n")
    note = save(client, "a.md", "# Untagged now\n").json()
    assert note["tags"] == []
    assert calls == []


def test_retag_requires_the_password(client, upload):
    upload("a.md", "# A\n")
    assert client.post("/notes/a.md/retag?password=nope").status_code == 401


def test_retag_replaces_tags(client, upload, tagger_returns):
    upload("other.md", "---\ntags: [shared, elsewhere]\n---\n\nx\n")
    upload("a.md", "---\ntags: [shared, old]\nowner: me\n---\n\nbody\n")
    calls = tagger_returns({"title": "T", "tags": ["new"]})

    note = client.post(f"/notes/a.md/retag?password={PASSWORD}").json()

    assert (note["tags"], note["title"], note["meta"]) == (
        ["new"],
        "T",
        {"owner": "me"},
    )
    # "shared" is this note's tag too, but another note uses it. "old" is only
    # here, so it isn't offered.
    assert calls[-1][1] == ["elsewhere", "shared"]


@pytest.mark.parametrize("block", ["", "---\ntags: [old]\n---\n\n"])
def test_retag_lets_a_heading_win_over_the_model_title(
    client, upload, tagger_returns, uploads, block
):
    upload("a.md", f"{block}# Mine\n\nbody\n")
    tagger_returns({"title": "From model", "tags": ["new"]})

    note = client.post(f"/notes/a.md/retag?password={PASSWORD}").json()

    assert (note["title"], note["tags"]) == ("Mine", ["new"])
    assert (uploads / "a.md").read_text() == (
        "---\ntags: [new]\n---\n\n# Mine\n\nbody\n"
    )


def test_retag_keeps_a_title_line_the_note_already_has(
    client, upload, tagger_returns
):
    upload("a.md", "---\ntitle: Chosen\n---\n\n# Heading\n")
    tagger_returns({"title": "From model", "tags": ["new"]})

    note = client.post(f"/notes/a.md/retag?password={PASSWORD}").json()

    assert note["title"] == "Chosen"


def test_retag_sees_a_heading_added_while_tagging(
    client, upload, tagger_returns, uploads
):
    upload("a.md", "no heading yet\n")
    tagger_returns(
        {"title": "From model", "tags": ["new"]},
        during=lambda: (uploads / "a.md").write_text("# Added\n"),
    )

    note = client.post(f"/notes/a.md/retag?password={PASSWORD}").json()

    assert note["title"] == "Added"


def test_retag_vocabulary_is_ordered_by_use_in_other_notes(
    client, upload, tagger_returns
):
    upload("x.md", "---\ntags: [once, twice]\n---\n\nx\n")
    upload("y.md", "---\ntags: [twice]\n---\n\nx\n")
    # Counting this note too would tie "once" with "twice".
    upload("a.md", "---\ntags: [once, mine]\n---\n\nx\n")
    calls = tagger_returns({"title": None, "tags": ["new"]})

    client.post(f"/notes/a.md/retag?password={PASSWORD}")

    assert calls[-1][1] == ["twice", "once"]


def test_retag_keeps_an_edit_made_while_tagging(
    client, upload, tagger_returns, uploads
):
    upload("a.md", "---\ntags: [old]\n---\n\nfirst draft\n")
    tagger_returns(
        {"title": None, "tags": ["new"]},
        during=lambda: (uploads / "a.md").write_text("second draft\n"),
    )

    assert client.post(f"/notes/a.md/retag?password={PASSWORD}").status_code == 200

    assert "second draft" in (uploads / "a.md").read_text()
    assert "first draft" not in (uploads / "a.md").read_text()


def test_retag_does_not_revive_a_note_deleted_while_tagging(
    client, upload, tagger_returns, uploads
):
    upload("a.md", "# A\n")
    import db

    def remove():
        (uploads / "a.md").unlink()
        db.delete("a.md")

    tagger_returns({"title": None, "tags": ["new"]}, during=remove)

    assert client.post(f"/notes/a.md/retag?password={PASSWORD}").status_code == 404
    assert not (uploads / "a.md").exists()
    assert listed(client) == []


# --- edit --------------------------------------------------------------------


def test_edit_updates_title_and_tags(client, upload, uploads):
    before = upload("a.md", "---\ntags: [old]\n---\n\n# Old title\n")
    tick()
    text = "---\ntags: [new]\n---\n\n# New title\n"

    response = save(client, "a.md", text)

    assert response.status_code == 200
    (after,) = client.get("/notes").json()
    assert (after["title"], after["tags"]) == ("New title", ["new"])
    assert after["created_at"] == before["created_at"]
    assert after["updated_at"] > before["updated_at"]
    assert (uploads / "a.md").read_bytes() == text.encode()
    assert client.get("/tags").json() == [{"tag": "new", "count": 1}]
    assert list(uploads.glob("*.tmp")) == []


def test_edit_is_markdown_only_and_needs_an_existing_note(client, upload):
    upload("a.html", "<p>x</p>")
    assert save(client, "a.html", "y").status_code == 400
    assert save(client, "new.md", "y", base="x").status_code == 404


def test_edit_with_unparseable_frontmatter_is_saved_as_text(client, upload):
    upload("a.md", "# A\n")
    response = save(client, "a.md", "---\ndate: 2026-13-45\n---\n\nx\n")
    assert response.status_code == 200


def test_each_save_returns_the_hash_to_save_against_next(client, upload, uploads):
    upload("a.md", "# A\n")

    first = save(client, "a.md", "# One\n").json()
    second = save(client, "a.md", "# Two\n", base=first["hash"])

    assert second.status_code == 200
    written = hashlib.sha256((uploads / "a.md").read_bytes()).hexdigest()
    assert second.json()["hash"] == raw(client, "a.md")["hash"] == written


def test_a_stale_save_is_refused_and_changes_nothing(client, upload, uploads):
    upload("a.md", "# A\n")
    opened = raw(client, "a.md")["hash"]
    save(client, "a.md", "# From the phone\n", base=opened)

    response = save(client, "a.md", "# From the laptop\n", base=opened)

    assert response.status_code == 409
    assert response.json() == {"detail": "This note changed since you opened it"}
    assert (uploads / "a.md").read_text() == "# From the phone\n"
    assert listed(client, q="phone") == ["a.md"]
    assert listed(client, q="laptop") == []


@pytest.mark.parametrize(
    ("block", "change"),
    [
        ("", {"pinned": True}),
        ("---\npinned: true\n---\n\n", {"pinned": False}),
        ("", {"collection": "Work"}),
        ("---\ncollection: Work\n---\n\n", {"collection": None}),
    ],
    ids=["pin", "unpin", "file", "unfile"],
)
def test_organizing_elsewhere_makes_an_open_editor_stale(
    client, upload, uploads, block, change
):
    upload("a.md", f"{block}# A\n")
    opened = raw(client, "a.md")["hash"]
    client.patch("/notes/a.md", json=change)
    organized = (uploads / "a.md").read_bytes()

    assert save(client, "a.md", "# Old copy\n", base=opened).status_code == 409
    assert (uploads / "a.md").read_bytes() == organized


def test_a_retag_makes_an_open_editor_stale(client, upload, tagger_returns, uploads):
    upload("a.md", "# A\n")
    opened = raw(client, "a.md")["hash"]
    tagger_returns({"title": None, "tags": ["new"]})
    client.post(f"/notes/a.md/retag?password={PASSWORD}")

    assert save(client, "a.md", "# Old copy\n", base=opened).status_code == 409
    assert "tags: [new]" in (uploads / "a.md").read_text()


def test_a_file_changed_by_hand_makes_an_open_editor_stale(client, upload, uploads):
    upload("a.md", "# A\n")
    opened = raw(client, "a.md")["hash"]
    (uploads / "a.md").write_text("# By hand\n")

    assert save(client, "a.md", "# Old copy\n", base=opened).status_code == 409
    assert (uploads / "a.md").read_text() == "# By hand\n"


def test_a_patch_that_changes_nothing_leaves_the_editor_current(client, upload):
    upload("a.md", "# A\n")
    opened = raw(client, "a.md")["hash"]
    client.patch("/notes/a.md", json={"pinned": False, "collection": None})

    assert save(client, "a.md", "# B\n", base=opened).status_code == 200


def test_a_note_with_windows_line_endings_can_be_saved(client, upload):
    # The editor is sent \n line endings, but the hash is of the file as stored.
    upload("a.md", b"# A\r\n\r\nbody\r\n")
    opened = raw(client, "a.md")

    assert opened["content"] == "# A\n\nbody\n"
    assert save(client, "a.md", "# B\n", base=opened["hash"]).status_code == 200


def test_a_save_must_say_which_version_it_edits(client, upload, uploads):
    upload("a.md", "# A\n")
    response = client.put("/notes/a.md", json={"content": "# B\n"})
    assert response.status_code == 422
    assert (uploads / "a.md").read_text() == "# A\n"


# --- collection and pin ------------------------------------------------------


def test_patch_markdown_writes_the_file(client, upload, uploads):
    upload("a.md", "---\ntags: [t]\n---\n\nbody\n")

    note = client.patch(
        "/notes/a.md", json={"collection": "Work", "pinned": True}
    ).json()

    assert (note["collection"], note["pinned"], note["tags"]) == ("Work", True, ["t"])
    text = (uploads / "a.md").read_text()
    assert "collection: Work\n" in text and "pinned: true\n" in text

    client.patch("/notes/a.md", json={"pinned": False})
    text = (uploads / "a.md").read_text()
    assert "pinned" not in text and "collection: Work" in text

    note = client.patch("/notes/a.md", json={"collection": None}).json()
    assert note["collection"] is None
    assert (uploads / "a.md").read_text() == "---\ntags: [t]\n---\n\nbody\n"


def test_patch_that_changes_nothing_leaves_the_file(client, upload, uploads):
    data = b"# A\r\n\r\nbody\r\n"
    upload("a.md", data)
    assert client.patch("/notes/a.md", json={}).status_code == 200
    assert client.patch("/notes/a.md", json={"pinned": False}).status_code == 200
    assert (uploads / "a.md").read_bytes() == data


def test_pinning_sorts_first_and_unpinning_restores_the_order(client, upload):
    first = upload("first.md", "# First\n")
    tick()
    upload("second.md", "# Second\n")
    assert listed(client) == ["second.md", "first.md"]
    tick()

    pinned = client.patch("/notes/first.md", json={"pinned": True}).json()
    assert listed(client) == ["first.md", "second.md"]
    assert pinned["updated_at"] == first["updated_at"]

    client.patch("/notes/first.md", json={"pinned": False})
    assert listed(client) == ["second.md", "first.md"]


def test_sort_options(client, upload):
    upload("b.md", "# banana\n")
    tick()
    upload("a.md", "# Cherry\n")
    tick()
    upload("c.md", "# apple\n")
    tick()
    save(client, "b.md", "# banana\n\nedited\n")

    assert listed(client, sort="updated") == ["b.md", "c.md", "a.md"]
    assert listed(client, sort="created") == ["c.md", "a.md", "b.md"]
    assert listed(client, sort="title") == ["c.md", "b.md", "a.md"]
    assert client.get("/notes", params={"sort": "size"}).status_code == 422


def test_patch_html_stays_in_the_index(client, upload, uploads):
    data = b"<h1>Page</h1><p>x</p>"
    upload("a.html", data)

    note = client.patch(
        "/notes/a.html", json={"collection": "Work", "pinned": True}
    ).json()

    assert (note["collection"], note["pinned"]) == ("Work", True)
    assert (uploads / "a.html").read_bytes() == data
    assert client.get("/notes/a.html").json()["pinned"] is True

    # Changing one leaves the other alone.
    note = client.patch("/notes/a.html", json={"pinned": False}).json()
    assert (note["collection"], note["pinned"]) == ("Work", False)


def test_collection_counts(client, upload):
    upload("a.md", "---\ncollection: work\n---\n\nx\n")
    upload("b.md", "---\ncollection: work\n---\n\nx\n")
    upload("c.md", "---\ncollection: Archive\n---\n\nx\n")
    upload("d.md", "x\n")

    assert client.get("/collections").json() == {
        "collections": [
            {"collection": "Archive", "count": 1},
            {"collection": "work", "count": 2},
        ],
        "unfiled": 1,
        "total": 4,
        "archived": 0,
    }
    assert listed(client, collection="__unfiled__") == ["d.md"]


def test_empty_library(client):
    assert client.get("/collections").json() == {
        "collections": [],
        "unfiled": 0,
        "total": 0,
        "archived": 0,
    }
    assert client.get("/tags").json() == []
    assert client.get("/notes", params={"q": "x"}).json() == []


# --- search ------------------------------------------------------------------


def test_search_matches_body_text_and_marks_it(client, upload):
    upload("a.md", "# A\n\nthe zebra crossed\n")
    upload("b.md", "# B\n\nnothing\n")

    (hit,) = client.get("/notes", params={"q": "zebra"}).json()

    assert hit["filename"] == "a.md"
    assert "<mark>zebra</mark>" in hit["snippet"]
    assert "snippet" not in client.get("/notes").json()[0]


def test_search_matches_word_prefixes(client, upload):
    upload("a.md", "# A\n\nbroadcasting shapes\n")
    assert listed(client, q="broadc shap") == ["a.md"]
    assert listed(client, q="broadc missing") == []


def test_title_hit_ranks_above_body_hit(client, upload):
    upload("body.md", "# Other\n\nkubernetes kubernetes in the body\n")
    upload("title.md", "# Kubernetes\n\nsomething else\n")
    upload("filler.md", "# Filler\n\nunrelated\n")
    # Pinning must not outrank relevance.
    client.patch("/notes/body.md", json={"pinned": True})

    assert listed(client, q="kubernetes") == ["title.md", "body.md"]


@pytest.mark.parametrize(
    "q",
    ['"foo AND -bar*:', '"', "-", "*", "a OR", "NEAR(", "col:x", "^", "()", "a\x00b",
     "word " * 500],
)
def test_search_never_errors_on_punctuation(client, upload, q):
    upload("a.md", "# A\n\nfoo bar\n")
    assert client.get("/notes", params={"q": q}).status_code == 200


def test_blank_search_is_no_search(client, upload):
    upload("a.md", "x\n")
    assert listed(client, q="   ") == ["a.md"]


def test_snippet_escapes_note_text(client, upload):
    upload("a.md", "# A\n\n<img src=x onerror=alert(1)> zebra List<T> & more\n")
    snippet = client.get("/notes", params={"q": "zebra"}).json()[0]["snippet"]
    assert "<img" not in snippet
    assert "&lt;img" in snippet and "List&lt;T&gt; &amp;" in snippet
    assert "<mark>zebra</mark>" in snippet


def test_html_search_sees_text_not_markup(client, upload):
    upload(
        "a.html",
        "<style>.margin { color: red }</style><script>var hidden = 1</script>"
        '<!-- comment --><p class="intro">caf&eacute; visible</p>',
    )
    assert listed(client, q="café visible") == ["a.html"]
    for word in ("margin", "hidden", "comment", "intro"):
        assert listed(client, q=word) == [], word


def test_filters_combine(client, upload):
    upload("hit.md", "---\ntags: [t]\ncollection: C\n---\n\nzebra\n")
    upload("no-tag.md", "---\ncollection: C\n---\n\nzebra\n")
    upload("no-collection.md", "---\ntags: [t]\n---\n\nzebra\n")
    upload("no-word.md", "---\ntags: [t]\ncollection: C\n---\n\nhorse\n")

    assert listed(client, tag="t", collection="C", q="zebra") == ["hit.md"]
    assert listed(client, tag="t", collection="__unfiled__", q="zebra") == [
        "no-collection.md"
    ]


# --- delete ------------------------------------------------------------------


def test_delete_removes_file_row_and_search_entry(client, upload, uploads):
    upload("a.md", "---\ntags: [t]\n---\n\nzebra\n")
    assert client.delete("/notes/a.md?password=nope").status_code == 401

    response = client.delete(f"/notes/a.md?password={PASSWORD}")

    assert response.json() == {"deleted": "a.md"}
    assert not (uploads / "a.md").exists()
    assert listed(client) == [] and listed(client, q="zebra") == []
    assert client.get("/tags").json() == []
    assert client.get("/collections").json()["total"] == 0
    assert client.get("/notes/a.md").status_code == 404


# --- site lock ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/notes"),
        ("get", "/tags"),
        ("get", "/collections"),
        ("get", "/notes?archived=only"),
        ("get", "/tags?archived=only"),
        ("get", "/collections?archived=include"),
        ("get", "/notes/a.md/raw"),
        ("post", "/notes/compose"),
        ("put", "/notes/a.md"),
        ("patch", "/notes/a.md"),
    ],
)
def test_site_lock_covers_data_routes(start, monkeypatch, method, path):
    monkeypatch.setenv("SITE_PASSWORD", "123456")
    client = start()

    response = client.request(method, path, json={})
    assert (response.status_code, response.json()) == (401, {"detail": "Locked"})

    assert client.post("/auth/login", json={"pin": "123456"}).status_code == 200
    assert client.get("/collections").status_code == 200

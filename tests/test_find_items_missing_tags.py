"""Tests for zotero_find_items_missing_tags.

Covers the core reason the tool exists: Zotero's native ``tag isNot`` /
``doesNotContain`` conditions are evaluated per individual tag, so an item
tagged ['foo', 'info:v'] wrongly satisfies 'tag isNot info:v'. This tool
filters in Python on the whole tag SET, so such an item is excluded. The
tests assert that disjoint-set behaviour plus the type filter, return
formats, pagination, and limit handling.
"""

import json

from conftest import DummyContext

from zotero_mcp import server


def _item(key, item_type="journalArticle", tags=None, title=None):
    return {
        "key": key,
        "data": {
            "itemType": item_type,
            "title": title or f"Title {key}",
            "date": "2024",
            "creators": [{"firstName": "Jane", "lastName": "Doe"}],
            "tags": [{"tag": t} for t in (tags or [])],
        },
    }


class FakeZotero:
    """pyzotero stub with start/limit pagination for items + collection_items."""

    def __init__(self, items, collection=None):
        self._items = items
        self._collection = collection

    def items(self, start=0, limit=100, **_kwargs):
        return self._items[start : start + limit]

    def collection(self, key):
        return self._collection

    def collection_items(self, key, start=0, limit=100, **_kwargs):
        return self._items[start : start + limit]


def _patch(monkeypatch, items, collection=None):
    monkeypatch.setattr(
        "zotero_mcp.client.get_zotero_client",
        lambda: FakeZotero(items, collection=collection),
    )


def test_excludes_item_sharing_any_tag(monkeypatch):
    """The disjoint-set fix: ['foo', 'info:v'] must NOT be returned for info:v."""
    items = [
        _item("AAA11111", tags=["foo", "info:v"]),  # has info:v → excluded
        _item("BBB22222", tags=["foo", "bar"]),     # no target tag → returned
        _item("CCC33333", tags=[]),                 # untagged → returned
    ]
    _patch(monkeypatch, items)

    result = server.find_items_missing_tags(
        tags=["info:v", "info:-", "info:x"],
        ctx=DummyContext(),
    )

    assert "Found 2 items missing all of" in result
    assert "AAA11111" not in result
    assert "BBB22222" in result
    assert "CCC33333" in result


def test_default_format_is_keys(monkeypatch):
    items = [_item("KEEP0001", tags=["other"])]
    _patch(monkeypatch, items)

    result = server.find_items_missing_tags(tags=["info:v"], ctx=DummyContext())

    # Keys format: header + bare key, no markdown headings or metadata.
    assert "KEEP0001" in result
    assert "## " not in result
    assert "**Type:**" not in result


def test_markdown_format(monkeypatch):
    items = [_item("MD000001", tags=["other"], title="A Lonely Paper")]
    _patch(monkeypatch, items)

    result = server.find_items_missing_tags(
        tags=["info:v"], return_format="markdown", ctx=DummyContext()
    )

    assert "# Found 1 items missing all of" in result
    assert "A Lonely Paper" in result
    assert "**Item Key:** MD000001" in result


def test_json_format_includes_count_and_data(monkeypatch):
    items = [
        _item("JSON0001", tags=["other"]),
        _item("JSON0002", tags=["info:v"]),  # excluded
    ]
    _patch(monkeypatch, items)

    result = server.find_items_missing_tags(
        tags=["info:v"], return_format="json", ctx=DummyContext()
    )
    payload = json.loads(result)

    assert payload["count"] == 1
    assert payload["returned"] == 1
    assert payload["tags"] == ["info:v"]
    assert payload["items"][0]["title"] == "Title JSON0001"


def test_item_type_filter_excludes_and_includes(monkeypatch):
    items = [
        _item("ART00001", item_type="journalArticle", tags=[]),
        _item("NOTE0001", item_type="note", tags=[]),
        _item("ATT00001", item_type="attachment", tags=[]),
        _item("BOOK0001", item_type="book", tags=[]),
    ]
    _patch(monkeypatch, items)

    # Exclude notes and attachments.
    excl = server.find_items_missing_tags(
        tags=["info:v"], item_types=["-note", "-attachment"], ctx=DummyContext()
    )
    assert "ART00001" in excl
    assert "BOOK0001" in excl
    assert "NOTE0001" not in excl
    assert "ATT00001" not in excl

    # Include only journalArticle.
    incl = server.find_items_missing_tags(
        tags=["info:v"], item_types=["journalArticle"], ctx=DummyContext()
    )
    assert "ART00001" in incl
    assert "BOOK0001" not in incl
    assert "NOTE0001" not in incl


def test_limit_truncates_but_count_is_total(monkeypatch):
    items = [_item(f"K{i:07d}", tags=[]) for i in range(10)]
    _patch(monkeypatch, items)

    result = server.find_items_missing_tags(
        tags=["info:v"], limit=3, ctx=DummyContext()
    )

    assert "Found 10 items missing all of" in result
    assert "(showing first 3)" in result
    keys = [ln for ln in result.splitlines() if ln.startswith("K0")]
    assert len(keys) == 3


def test_pagination_across_pages(monkeypatch):
    # 250 items forces three pages through the 100-item paginator.
    items = [_item(f"P{i:07d}", tags=[]) for i in range(250)]
    _patch(monkeypatch, items)

    result = server.find_items_missing_tags(
        tags=["info:v"], return_format="json", ctx=DummyContext()
    )
    payload = json.loads(result)
    assert payload["count"] == 250


def test_empty_tags_is_error(monkeypatch):
    _patch(monkeypatch, [])
    result = server.find_items_missing_tags(tags=[], ctx=DummyContext())
    assert "Error" in result and "tag" in result.lower()


def test_invalid_return_format(monkeypatch):
    _patch(monkeypatch, [])
    result = server.find_items_missing_tags(
        tags=["info:v"], return_format="xml", ctx=DummyContext()
    )
    assert "return_format" in result


def test_collection_scope_validates_key(monkeypatch):
    items = [_item("COLITEM1", tags=[])]
    # collection() returns None → key not found path.
    _patch(monkeypatch, items, collection=None)

    result = server.find_items_missing_tags(
        tags=["info:v"], collection_key="BADKEY12", ctx=DummyContext()
    )
    assert "Collection not found" in result


def test_collection_scope_happy_path(monkeypatch):
    items = [
        _item("COLITEM1", tags=["other"]),
        _item("COLITEM2", tags=["info:v"]),  # excluded
    ]
    _patch(monkeypatch, items, collection={"key": "GOODKEY1"})

    result = server.find_items_missing_tags(
        tags=["info:v"], collection_key="GOODKEY1", ctx=DummyContext()
    )
    assert "in collection GOODKEY1" in result
    assert "COLITEM1" in result
    assert "COLITEM2" not in result


def test_tags_accepts_string_and_json(monkeypatch):
    items = [_item("STR00001", tags=["keep"])]
    _patch(monkeypatch, items)

    # Comma-separated string.
    r1 = server.find_items_missing_tags(tags="info:v, info:x", ctx=DummyContext())
    assert "STR00001" in r1
    # JSON-string list.
    r2 = server.find_items_missing_tags(tags='["info:v"]', ctx=DummyContext())
    assert "STR00001" in r2

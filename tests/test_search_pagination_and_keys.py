"""Tests for Modif 2 (pagination beyond the old cap) and Modif 3
(return_format="keys"/"json") on zotero_advanced_search and
zotero_search_by_tag.

The fake pyzotero client paginates a list via start/limit; it does NOT
emulate Zotero's server-side tag matching (that is Zotero's job), so the
search_by_tag tests assert pagination + formatting, while advanced_search
filtering is exercised by its own client-side condition logic.
"""

import json

from conftest import DummyContext

from zotero_mcp import server


def _article(key, title=None, tags=None):
    return {
        "key": key,
        "data": {
            "itemType": "journalArticle",
            "title": title or f"Title {key}",
            "date": "2024",
            "creators": [{"firstName": "Jane", "lastName": "Doe"}],
            "tags": [{"tag": t} for t in (tags or [])],
        },
    }


class FakeZotero:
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


# --------------------------------------------------------------------------
# search_by_tag
# --------------------------------------------------------------------------

def test_search_by_tag_keys_format(monkeypatch):
    _patch(monkeypatch, [_article("TAGK0001"), _article("TAGK0002")])

    result = server.search_by_tag(
        tag=["to-read"], return_format="keys", ctx=DummyContext()
    )

    assert "Found 2 items with tag" in result
    assert "TAGK0001" in result
    assert "TAGK0002" in result
    assert "## " not in result  # no markdown headings


def test_search_by_tag_json_format(monkeypatch):
    _patch(monkeypatch, [_article("TAGJ0001", title="Tagged Paper")])

    result = server.search_by_tag(
        tag=["to-read"], return_format="json", ctx=DummyContext()
    )
    payload = json.loads(result)

    assert payload["count"] == 1
    assert payload["items"][0]["title"] == "Tagged Paper"


def test_search_by_tag_default_is_markdown(monkeypatch):
    _patch(monkeypatch, [_article("TAGM0001", title="Markdown Paper")])

    result = server.search_by_tag(tag=["to-read"], ctx=DummyContext())

    assert "# Search Results for Tag" in result
    assert "Markdown Paper" in result
    assert "**Item Key:** TAGM0001" in result


def test_search_by_tag_paginates_beyond_cap(monkeypatch):
    # 250 items + limit=None must return all (old path stopped at one request).
    items = [_article(f"P{i:07d}") for i in range(250)]
    _patch(monkeypatch, items)

    result = server.search_by_tag(
        tag=["to-read"], limit=None, return_format="json", ctx=DummyContext()
    )
    payload = json.loads(result)
    assert payload["count"] == 250


def test_search_by_tag_default_limit_still_caps(monkeypatch):
    items = [_article(f"D{i:07d}") for i in range(50)]
    _patch(monkeypatch, items)

    result = server.search_by_tag(
        tag=["to-read"], return_format="json", ctx=DummyContext()
    )
    payload = json.loads(result)
    assert payload["count"] == 10  # default limit unchanged


def test_search_by_tag_invalid_return_format(monkeypatch):
    _patch(monkeypatch, [])
    result = server.search_by_tag(
        tag=["x"], return_format="xml", ctx=DummyContext()
    )
    assert "return_format" in result


# --------------------------------------------------------------------------
# advanced_search
# --------------------------------------------------------------------------

_ALL_ARTICLES = [{"field": "itemType", "operation": "is", "value": "journalArticle"}]


def test_advanced_search_keys_format(monkeypatch):
    _patch(monkeypatch, [_article("ADVK0001"), _article("ADVK0002")])

    result = server.advanced_search(
        conditions=_ALL_ARTICLES, return_format="keys", ctx=DummyContext()
    )

    assert "Found 2 items matching the search criteria" in result
    assert "ADVK0001" in result
    assert "ADVK0002" in result
    assert "## " not in result


def test_advanced_search_json_format(monkeypatch):
    _patch(monkeypatch, [_article("ADVJ0001", title="Adv Paper")])

    result = server.advanced_search(
        conditions=_ALL_ARTICLES, return_format="json", ctx=DummyContext()
    )
    payload = json.loads(result)
    assert payload["count"] == 1
    assert payload["items"][0]["title"] == "Adv Paper"


def test_advanced_search_unlimited_passes_old_500_cap(monkeypatch):
    # 600 matching items + limit=None must all be returned (old max_val=500).
    items = [_article(f"B{i:07d}") for i in range(600)]
    _patch(monkeypatch, items)

    result = server.advanced_search(
        conditions=_ALL_ARTICLES, limit=None, return_format="json",
        ctx=DummyContext(),
    )
    payload = json.loads(result)
    assert payload["count"] == 600
    assert payload["returned"] == 600


def test_advanced_search_limit_truncates_but_total_is_full(monkeypatch):
    items = [_article(f"T{i:07d}") for i in range(600)]
    _patch(monkeypatch, items)

    # Explicit large limit above the old 500 cap.
    result = server.advanced_search(
        conditions=_ALL_ARTICLES, limit=550, return_format="json",
        ctx=DummyContext(),
    )
    payload = json.loads(result)
    assert payload["count"] == 600        # true total
    assert payload["returned"] == 550     # capped by limit, not by old 500


def test_advanced_search_default_limit_unchanged(monkeypatch):
    items = [_article(f"E{i:07d}") for i in range(120)]
    _patch(monkeypatch, items)

    result = server.advanced_search(
        conditions=_ALL_ARTICLES, return_format="keys", ctx=DummyContext()
    )
    keys = [ln for ln in result.splitlines() if ln.startswith("E0")]
    assert len(keys) == 50  # default limit still 50
    assert "Found 120 items" in result
    assert "(showing first 50)" in result


def test_advanced_search_markdown_still_default(monkeypatch):
    _patch(monkeypatch, [_article("ADVM0001", title="Default Markdown")])

    result = server.advanced_search(
        conditions=_ALL_ARTICLES, ctx=DummyContext()
    )
    assert "# Advanced Search Results" in result
    assert "Default Markdown" in result


def test_advanced_search_invalid_return_format(monkeypatch):
    _patch(monkeypatch, [])
    result = server.advanced_search(
        conditions=_ALL_ARTICLES, return_format="xml", ctx=DummyContext()
    )
    assert "return_format" in result

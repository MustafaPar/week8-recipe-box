from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_create_and_get_recipe():
    r = client.post(
        "/recipes",
        json={"title": "Pancakes", "ingredients": ["flour", "milk"], "tags": ["breakfast"]},
    )
    assert r.status_code == 200
    rid = r.json()["id"]
    r2 = client.get(f"/recipes/{rid}")
    assert r2.status_code == 200
    assert r2.json()["title"] == "Pancakes"
    assert r2.json()["tags"] == ["breakfast"]


def test_list_recipes():
    client.post("/recipes", json={"title": "Toast"})
    r = client.get("/recipes")
    assert r.status_code == 200
    assert any(rec["title"] == "Toast" for rec in r.json())


def test_unknown_recipe_404():
    r = client.get("/recipes/99999")
    assert r.status_code == 404


# --- Task 2: tag filter -------------------------------------------------------
import uuid


def _unique_tag(prefix: str) -> str:
    # The tests share one SQLite file, so give each test its own tags.
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_tag_filter_returns_only_matching_recipes():
    tag = _unique_tag("breakfast")
    other = _unique_tag("dinner")
    a = client.post("/recipes", json={"title": "Omelette", "tags": [tag, "quick"]}).json()
    b = client.post("/recipes", json={"title": "Porridge", "tags": [tag]}).json()
    client.post("/recipes", json={"title": "Stew", "tags": [other]})
    r = client.get("/recipes", params={"tag": tag})
    assert r.status_code == 200
    assert [rec["id"] for rec in r.json()] == [a["id"], b["id"]]
    assert all(tag in rec["tags"] for rec in r.json())


def test_tag_filter_is_case_insensitive():
    tag = _unique_tag("Brunch")
    rid = client.post("/recipes", json={"title": "Waffles", "tags": [tag]}).json()["id"]
    for query in (tag.lower(), tag.upper(), f"  {tag}  "):
        ids = [rec["id"] for rec in client.get("/recipes", params={"tag": query}).json()]
        assert ids == [rid], query


def test_tag_filter_matches_whole_tag_only():
    tag = _unique_tag("snack")
    client.post("/recipes", json={"title": "Crackers", "tags": [tag]})
    r = client.get("/recipes", params={"tag": tag[:-1]})
    assert r.status_code == 200
    assert r.json() == []


def test_tag_filter_unknown_tag_returns_empty_list():
    r = client.get("/recipes", params={"tag": _unique_tag("nope")})
    assert r.status_code == 200
    assert r.json() == []


def test_tag_filter_skips_recipes_without_tags():
    tag = _unique_tag("lunch")
    client.post("/recipes", json={"title": "Plain rice"})
    r = client.get("/recipes", params={"tag": tag})
    assert all(tag in [t.lower() for t in rec["tags"]] for rec in r.json())
    assert not any(rec["title"] == "Plain rice" for rec in r.json())


def test_no_tag_or_blank_tag_lists_all_recipes():
    client.post("/recipes", json={"title": "Untagged", "tags": []})
    client.post("/recipes", json={"title": "Tagged", "tags": [_unique_tag("x")]})
    everything = client.get("/recipes").json()
    assert len(everything) >= 2
    assert client.get("/recipes", params={"tag": ""}).json() == everything
    assert client.get("/recipes", params={"tag": "   "}).json() == everything
# --- end Task 2 ---------------------------------------------------------------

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


# --- Shopping list (Task 1) -------------------------------------------------

import pytest


def _make(title, ingredients):
    r = client.post("/recipes", json={"title": title, "ingredients": ingredients})
    return r.json()["id"]


def test_shopping_list_merges_and_dedups():
    a = _make("Pancakes", ["flour", "milk", "eggs"])
    b = _make("Omelette", ["eggs", " Milk ", "cheese"])
    r = client.get(f"/shopping-list?ids={a},{b}")
    assert r.status_code == 200
    body = r.json()
    assert body["recipe_ids"] == [a, b]
    # case/whitespace-insensitive de-dup, first occurrence wins, order preserved
    assert body["items"] == ["flour", "milk", "eggs", "cheese"]


def test_shopping_list_single_recipe_and_repeated_ids():
    a = _make("Toast", ["bread", "butter"])
    r = client.get(f"/shopping-list?ids={a}, {a}")
    assert r.status_code == 200
    assert r.json() == {"recipe_ids": [a], "items": ["bread", "butter"]}


def test_shopping_list_recipe_without_ingredients():
    a = _make("Water", [])
    r = client.get(f"/shopping-list?ids={a}")
    assert r.status_code == 200
    assert r.json()["items"] == []


def test_shopping_list_unknown_id_404():
    a = _make("Salad", ["lettuce"])
    r = client.get(f"/shopping-list?ids={a},99999")
    assert r.status_code == 404
    assert "99999" in r.json()["detail"]


def test_shopping_list_missing_param_422():
    assert client.get("/shopping-list").status_code == 422


@pytest.mark.parametrize("raw", ["", " ", "abc", "1,,2", "1,", ",1", "1.5", "0", "-3"])
def test_shopping_list_malformed_ids_422(raw):
    r = client.get("/shopping-list", params={"ids": raw})
    assert r.status_code == 422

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


# --- Task 3: ingredient scaling -----------------------------------------------
from main import scale_ingredient


def test_scaled_recipe_doubles_quantities():
    rid = _make("Bread", ["200 g flour", "1.5 cups milk", "salt to taste"])
    r = client.get(f"/recipes/{rid}/scaled", params={"factor": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == rid
    assert body["title"] == "Bread"
    assert body["factor"] == 2
    assert body["ingredients"] == ["400 g flour", "3 cups milk", "salt to taste"]


def test_scaled_recipe_does_not_change_stored_recipe():
    rid = _make("Cake", ["100 g sugar"])
    client.get(f"/recipes/{rid}/scaled", params={"factor": 3})
    assert client.get(f"/recipes/{rid}").json()["ingredients"] == ["100 g sugar"]


def test_scaled_recipe_fractional_factor():
    rid = _make("Half batch", ["3 eggs", "250 ml water"])
    r = client.get(f"/recipes/{rid}/scaled", params={"factor": 0.5})
    assert r.json()["ingredients"] == ["1.5 eggs", "125 ml water"]


@pytest.mark.parametrize(
    "ingredient, factor, expected",
    [
        ("200 g flour", 2, "400 g flour"),
        ("200g flour", 2, "400g flour"),
        ("1/2 tsp salt", 2, "1 tsp salt"),
        ("1 1/2 cups sugar", 2, "3 cups sugar"),
        ("1/2 cup oil", 3, "1.5 cup oil"),
        ("2-3 eggs", 2, "4-6 eggs"),
        ("2 - 3 eggs", 2, "4 - 6 eggs"),
        ("2–3 eggs", 2, "4–6 eggs"),
        ("1 egg", 1 / 3, "0.33 egg"),
        ("1 pinch salt", 0.001, "0.001 pinch salt"),
        ("  2 apples", 2, "  4 apples"),
        ("salt to taste", 2, "salt to taste"),
        ("eggs (2)", 2, "eggs (2)"),
        ("", 2, ""),
        ("1/0 cup nonsense", 2, "1/0 cup nonsense"),
        ("2.5.1 widgets", 2, "2.5.1 widgets"),
        # revision 1: US hyphenated mixed numbers are not ranges
        ("1-1/2 cups flour", 2, "3 cups flour"),
        ("2-1/4 cups flour", 4, "9 cups flour"),
        ("1-2 cups flour", 2, "2-4 cups flour"),
        ("1/2-1 cup flour", 2, "1-2 cup flour"),
        # ranges written with "to"
        ("2 to 3 eggs", 2, "4 to 6 eggs"),
        ("1/2 to 1 cup milk", 2, "1 to 2 cup milk"),
        ("2 to3 eggs", 2, "4 to6 eggs"),
        ("2 tomatoes", 2, "4 tomatoes"),
        ("2 to taste", 2, "4 to taste"),
        # Unicode fractions
        ("½ cup milk", 2, "1 cup milk"),
        ("1½ cups milk", 2, "3 cups milk"),
        ("1 ½ cups milk", 2, "3 cups milk"),
        ("¾ tsp salt", 2, "1.5 tsp salt"),
        ("⅓ cup oil", 3, "1 cup oil"),
        ("⅛ tsp pepper", 4, "0.5 tsp pepper"),
        ("1-½ cups", 2, "3 cups"),
        ("½-1 cup", 2, "1-2 cup"),
        # comma decimals (keep the comma)
        ("1,5 kg potatoes", 2, "3 kg potatoes"),
        ("1,25 kg potatoes", 2, "2,5 kg potatoes"),
        ("0,5 l milk", 3, "1,5 l milk"),
        # comma + exactly 3 digits is ambiguous (1250 or 1.25?): left unchanged
        ("1,000 g flour", 2, "1,000 g flour"),
        ("1,250 kg flour", 2, "1,250 kg flour"),
        ("12,500 g sugar", 2, "12,500 g sugar"),
        ("1,000.5 g flour", 2, "1,000.5 g flour"),
        ("1,5-1,250 kg flour", 2, "1,5-1,250 kg flour"),
        ("1,250-2 kg flour", 2, "1,250-2 kg flour"),
        ("2 to 1,250 g", 2, "2 to 1,250 g"),
        ("2-3.5.1 g", 2, "2-3.5.1 g"),
        ("1,5-2 kg flour", 2, "3-4 kg flour"),
        ("2, chopped onions", 2, "4, chopped onions"),
        # anything we cannot read fully is left alone, never half-scaled
        ("1,5,2 things", 2, "1,5,2 things"),
        ("1/2/3 cup", 2, "1/2/3 cup"),
        # formatting edge cases
        ("0 g salt", 2, "0 g salt"),
        ("1 g yeast", 1e-7, "0.0000001 g yeast"),
        ("9" * 400 + " g flour", 2, "9" * 400 + " g flour"),
    ],
)
def test_scale_ingredient(ingredient, factor, expected):
    assert scale_ingredient(ingredient, factor) == expected


def test_scaled_recipe_without_ingredients():
    rid = _make("Air", [])
    r = client.get(f"/recipes/{rid}/scaled", params={"factor": 2})
    assert r.status_code == 200
    assert r.json()["ingredients"] == []


def test_scaled_unknown_recipe_404():
    assert client.get("/recipes/99999/scaled", params={"factor": 2}).status_code == 404


def test_scaled_missing_factor_422():
    rid = _make("Soup", ["1 l stock"])
    assert client.get(f"/recipes/{rid}/scaled").status_code == 422


@pytest.mark.parametrize(
    "factor", ["0", "-1", "abc", "", "inf", "-inf", "nan", "Infinity", "1e308", "1000.5", "0.001"]
)
def test_scaled_invalid_factor_422(factor):
    rid = _make("Soup", ["1 l stock"])
    r = client.get(f"/recipes/{rid}/scaled", params={"factor": factor})
    assert r.status_code == 422


@pytest.mark.parametrize("factor, expected", [("0.01", "2 g flour"), ("1000", "200000 g flour")])
def test_scaled_factor_bounds_are_inclusive(factor, expected):
    rid = _make("Bounds", ["200 g flour"])
    r = client.get(f"/recipes/{rid}/scaled", params={"factor": factor})
    assert r.status_code == 200
    assert r.json()["ingredients"] == [expected]


def test_scaled_invalid_factor_uses_standard_422_format():
    rid = _make("Soup", ["1 l stock"])
    for factor in ("inf", "nan", "0", "abc"):
        detail = client.get(f"/recipes/{rid}/scaled", params={"factor": factor}).json()["detail"]
        assert isinstance(detail, list) and detail[0]["loc"] == ["query", "factor"], factor


def test_scaled_recipe_mixed_notations_via_api():
    rid = _make("Mixed", ["1-1/2 cups flour", "2 to 3 eggs", "1½ cups milk", "1,5 kg potatoes"])
    r = client.get(f"/recipes/{rid}/scaled", params={"factor": 2})
    assert r.json()["ingredients"] == ["3 cups flour", "4 to 6 eggs", "3 cups milk", "3 kg potatoes"]
# --- end Task 3 ---------------------------------------------------------------

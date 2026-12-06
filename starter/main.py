"""Recipe Box — starter app for Week 8.

A tiny FastAPI service for recipes and tags, with a static frontend. Use it as the
playground for concurrent multi-agent work and a generator-critic loop.

Run:
    pip install -r requirements.txt
    uvicorn main:app --reload
    # open http://localhost:8000/
Test:
    pytest
"""
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

BASE = Path(__file__).parent
DB_PATH = BASE / "recipes.db"

app = FastAPI(title="Recipe Box")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(get_db()) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS recipes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title       TEXT NOT NULL,
                ingredients TEXT NOT NULL,  -- JSON list of strings
                tags        TEXT NOT NULL   -- JSON list of strings
            )"""
        )
        conn.commit()


init_db()


class RecipeIn(BaseModel):
    title: str
    ingredients: list[str] = []
    tags: list[str] = []


def _row_to_recipe(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "ingredients": json.loads(row["ingredients"]),
        "tags": json.loads(row["tags"]),
    }


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


@app.post("/recipes")
def create_recipe(recipe: RecipeIn):
    with closing(get_db()) as conn:
        cur = conn.execute(
            "INSERT INTO recipes (title, ingredients, tags) VALUES (?, ?, ?)",
            (recipe.title, json.dumps(recipe.ingredients), json.dumps(recipe.tags)),
        )
        conn.commit()
        rid = cur.lastrowid
    return {"id": rid, **recipe.model_dump()}


@app.get("/recipes")
def list_recipes(tag: str | None = None):
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT * FROM recipes ORDER BY id").fetchall()
    recipes = [_row_to_recipe(r) for r in rows]
    return _filter_by_tag(recipes, tag)


# --- Task 2: tag filter -------------------------------------------------------
# GET /recipes?tag=breakfast keeps only recipes that carry that tag.
# Matching is case-insensitive and ignores surrounding whitespace, but must be a
# whole tag ("break" does not match "breakfast"). A missing or blank tag means
# "no filter", so GET /recipes behaves exactly as before.
def _filter_by_tag(recipes: list[dict], tag: str | None) -> list[dict]:
    if tag is None or not tag.strip():
        return recipes
    wanted = tag.strip().casefold()
    return [
        rec for rec in recipes
        if any(t.strip().casefold() == wanted for t in rec["tags"])
    ]
# --- end Task 2 ---------------------------------------------------------------


@app.get("/recipes/{recipe_id}")
def get_recipe(recipe_id: int):
    with closing(get_db()) as conn:
        row = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="unknown recipe")
    return _row_to_recipe(row)


# --- Shopping list (Task 1) -------------------------------------------------


def _parse_ids(raw: str) -> list[int]:
    """Parse "1,2,3" into [1, 2, 3]; raise 422 on empty or malformed input."""
    parts = [p.strip() for p in raw.split(",")]
    if not raw.strip() or any(p == "" for p in parts):
        raise HTTPException(status_code=422, detail="ids must be a comma-separated list of recipe ids")
    try:
        ids = [int(p) for p in parts]
    except ValueError:
        raise HTTPException(status_code=422, detail="ids must be a comma-separated list of recipe ids")
    if any(i <= 0 for i in ids):
        raise HTTPException(status_code=422, detail="ids must be positive integers")
    return list(dict.fromkeys(ids))  # drop repeated ids, keep order


@app.get("/shopping-list")
def shopping_list(ids: str):
    recipe_ids = _parse_ids(ids)
    placeholders = ",".join("?" * len(recipe_ids))
    with closing(get_db()) as conn:
        rows = conn.execute(
            f"SELECT * FROM recipes WHERE id IN ({placeholders})", recipe_ids
        ).fetchall()
    by_id = {r["id"]: _row_to_recipe(r) for r in rows}
    missing = [i for i in recipe_ids if i not in by_id]
    if missing:
        raise HTTPException(
            status_code=404,
            detail=f"unknown recipe id(s): {', '.join(map(str, missing))}",
        )
    items: list[str] = []
    seen: set[str] = set()
    for rid in recipe_ids:
        for ingredient in by_id[rid]["ingredients"]:
            name = ingredient.strip()
            key = name.casefold()
            if name and key not in seen:
                seen.add(key)
                items.append(name)
    return {"recipe_ids": recipe_ids, "items": items}


# --- Task 3: ingredient scaling -----------------------------------------------
# GET /recipes/{id}/scaled?factor=2 returns the recipe with each ingredient's
# leading quantity multiplied by `factor`. The stored recipe is never changed.
#
# Rules:
# - factor must be a number with 0.01 <= factor <= 1000 (inf/nan rejected),
#   otherwise 422; unknown recipe -> 404.
# - Only a quantity at the start of the ingredient is scaled. Recognised forms:
#     whole / decimal     "200 g flour", "200g flour", "1.5 cups milk"
#     comma decimal       "1,5 kg potatoes", "1,25 kg" (1-2 digits after the comma)
#     fraction            "1/2 tsp salt"
#     mixed number        "1 1/2 cups", "1-1/2 cups" (US style; NOT a range)
#     Unicode fraction    "½ cup", "1½", "1 ½", "1-½ cups" (½ ⅓ ⅔ ¼ ¾ ⅕-⅘ ⅙ ⅚ ⅛-⅞)
#     range               "2-3 eggs", "2 – 3 eggs", "2 to 3 eggs", "2to3" (both ends)
#   The rest of the text is kept exactly as written.
# - Ingredients with no leading quantity ("salt to taste") are left unchanged,
#   as are ones whose number runs into something we cannot read ("2.5.1 x",
#   "1/0 cup", a range whose second end is unreadable), so an amount is never
#   silently half-scaled.
# - A comma followed by exactly 3 digits ("1,250", "1,000", "12,500") is
#   ambiguous: a thousands separator in English (1250) but a decimal comma in
#   much of Europe (1.25). Guessing wrong is a silent 1000x error, so such
#   lines are left unchanged rather than scaled.
# - Results are plain decimals rounded to 2 places with trailing zeros dropped
#   ("1/2 cup" x 3 -> "1.5 cup"); a comma-decimal input keeps a comma
#   ("1,25 kg" x 2 -> "2,5 kg"). Tiny non-zero amounts keep 2 significant
#   digits instead of rounding to 0, and are never written in e-notation.
_UNICODE_FRACTIONS = {
    "½": 1 / 2, "⅓": 1 / 3, "⅔": 2 / 3, "¼": 1 / 4, "¾": 3 / 4,
    "⅕": 1 / 5, "⅖": 2 / 5, "⅗": 3 / 5, "⅘": 4 / 5, "⅙": 1 / 6, "⅚": 5 / 6,
    "⅛": 1 / 8, "⅜": 3 / 8, "⅝": 5 / 8, "⅞": 7 / 8,
}
_UF = "[" + "".join(_UNICODE_FRACTIONS) + "]"
# Order matters: longer / more specific forms first.
_QTY = (
    r"\d+(?:\s+|-)\d+/\d+"            # mixed: "1 1/2", "1-1/2"
    r"|\d+/\d+"                       # fraction: "1/2"
    rf"|\d+(?:\s*|-){_UF}"            # whole + unicode: "1½", "1 ½", "1-½"
    rf"|{_UF}"                        # unicode alone: "½"
    r"|\d+,\d{1,2}"                   # comma decimal: "1,5"
    r"|\d+(?:\.\d+)?"                 # whole / decimal: "200", "1.5"
)
# A quantity must not run straight into more number-like text.
_NOT_MORE_NUMBER = rf"(?![\d./]|,\d|\s*{_UF})"
# A range separator followed by something number-like that _QTY did not read.
_UNREAD_RANGE_END = re.compile(rf"(?:\s*[-–]\s*|\s*to\s*)(?:\d|{_UF})")
_LEADING_QTY = re.compile(
    rf"^(?P<lead>\s*)(?P<a>{_QTY}){_NOT_MORE_NUMBER}"
    rf"(?:(?P<sep>\s*[-–]\s*|\s*to\s*)(?P<b>{_QTY}){_NOT_MORE_NUMBER})?"
)


def _parse_qty(text: str) -> float | None:
    """Value of one quantity token matched by _QTY, or None if unreadable."""
    text = text.strip()
    if re.fullmatch(r"\d+,\d{1,2}", text):
        return float(text.replace(",", "."))
    total = 0.0
    for part in re.findall(rf"\d+/\d+|\d+(?:\.\d+)?|{_UF}", text):
        if part in _UNICODE_FRACTIONS:
            total += _UNICODE_FRACTIONS[part]
        elif "/" in part:
            num, den = part.split("/")
            if int(den) == 0:
                return None
            total += int(num) / int(den)
        else:
            total += float(part)
    return total


def _format_qty(value: float, comma: bool = False) -> str:
    rounded = round(value, 2)
    if rounded == 0 and value > 0:
        # keep tiny amounts visible: 2 significant digits, no e-notation
        places = min(1 - math.floor(math.log10(value)), 20)
        text = f"{value:.{places}f}"
    else:
        text = f"{rounded:.2f}"
    text = text.rstrip("0").rstrip(".") or "0"
    return text.replace(".", ",") if comma else text


def scale_ingredient(ingredient: str, factor: float) -> str:
    m = _LEADING_QTY.match(ingredient)
    if not m or (m["b"] is None and _UNREAD_RANGE_END.match(ingredient, m.end())):
        return ingredient
    tokens = [m["a"]] + ([m["b"]] if m["b"] else [])
    values = [_parse_qty(t) for t in tokens]
    if any(v is None or not math.isfinite(v * factor) for v in values):
        return ingredient
    out = [
        _format_qty(v * factor, comma=bool(re.fullmatch(r"\d+,\d{1,2}", t)))
        for t, v in zip(tokens, values)
    ]
    scaled = m["lead"] + out[0]
    if len(out) == 2:
        scaled += m["sep"] + out[1]
    return scaled + ingredient[m.end():]


@app.get("/recipes/{recipe_id}/scaled")
def get_scaled_recipe(
    recipe_id: int,
    factor: float = Query(..., ge=0.01, le=1000, allow_inf_nan=False),
):
    recipe = get_recipe(recipe_id)
    recipe["ingredients"] = [scale_ingredient(i, factor) for i in recipe["ingredients"]]
    recipe["factor"] = factor
    return recipe
# --- end Task 3 ---------------------------------------------------------------

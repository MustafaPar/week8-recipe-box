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
# - factor must be a finite number > 0, otherwise 422; unknown recipe -> 404.
# - Only a quantity at the start of the ingredient is scaled: "200 g flour",
#   "200g flour", "1.5 cups milk", "1/2 tsp salt", "1 1/2 cups sugar" and
#   ranges such as "2-3 eggs" (both ends scaled). The rest of the text is kept
#   exactly as written.
# - Ingredients with no leading quantity ("salt to taste") are left unchanged,
#   as are ones whose number runs into another number-like token ("2.5.1 x").
# - Results are written as plain decimals rounded to 2 places with trailing
#   zeros dropped ("1/2 cup" x 3 -> "1.5 cup", "200 g" x 1.5 -> "300 g").
_QTY = r"\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?"
_LEADING_QTY = re.compile(
    rf"^(?P<lead>\s*)(?P<a>{_QTY})(?:(?P<sep>\s*[-–]\s*)(?P<b>{_QTY}))?(?![\d./])"
)


def _parse_qty(text: str) -> float | None:
    parts = text.split()
    total = 0.0
    for part in parts:
        if "/" in part:
            num, den = part.split("/")
            if int(den) == 0:
                return None
            total += int(num) / int(den)
        else:
            total += float(part)
    return total


def _format_qty(value: float) -> str:
    rounded = round(value, 2)
    if rounded == 0 and value > 0:
        return f"{value:.2g}"  # keep tiny amounts visible instead of "0"
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def scale_ingredient(ingredient: str, factor: float) -> str:
    m = _LEADING_QTY.match(ingredient)
    if not m:
        return ingredient
    a = _parse_qty(m["a"])
    b = _parse_qty(m["b"]) if m["b"] else None
    if a is None or (m["b"] and b is None):
        return ingredient
    scaled = m["lead"] + _format_qty(a * factor)
    if b is not None:
        scaled += m["sep"] + _format_qty(b * factor)
    return scaled + ingredient[m.end():]


@app.get("/recipes/{recipe_id}/scaled")
def get_scaled_recipe(recipe_id: int, factor: float = Query(..., gt=0)):
    if not math.isfinite(factor):
        raise HTTPException(status_code=422, detail="factor must be a finite number > 0")
    recipe = get_recipe(recipe_id)
    recipe["ingredients"] = [scale_ingredient(i, factor) for i in recipe["ingredients"]]
    recipe["factor"] = factor
    return recipe
# --- end Task 3 ---------------------------------------------------------------

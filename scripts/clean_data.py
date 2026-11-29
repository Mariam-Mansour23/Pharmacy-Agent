"""
clean_data.py  
---------------
Reads the raw Egyptian drug JSON, cleans it, and loads it into a SQLite
database (data/pharmacy.db) as a table called `drugs`.

Run from the project root:
    python scripts/clean_data.py

Only the Python standard library is used (json, sqlite3, re, pathlib).
"""

import json                      # to read the raw .json file
import re                        # regular expressions, used for text cleaning
import sqlite3                   # built-in SQLite database
from pathlib import Path         # safe, cross-platform file paths

# ---------------------------------------------------------------------------
# 1. SETTINGS (change these here, not inside the code below)
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent      # project root = parent of the scripts/ folder
RAW_JSON = ROOT / "data" / "egyptian-drugs.json"   # input file: the raw dataset
DB_PATH = ROOT / "data" / "pharmacy.db"            # output file: the SQLite database

# Names containing these words are old, stopped or illegal products -> we drop them.
# "(N/A)" and "(N/A YET)" mean "not available in the market (yet)", so they are dropped too.
BAD_NAME_PATTERN = re.compile(r"CANCELLED|ILLEGAL|STOPPED|\(N/A", re.IGNORECASE)

# Rows whose route is UNKNOWN cannot be safely compared as "same form",
# so by default we drop them (safety rule G1). Set to False to keep them.
DROP_UNKNOWN_ROUTE = True


# ---------------------------------------------------------------------------
# 2. SMALL HELPER FUNCTIONS
# ---------------------------------------------------------------------------

def clean_text(value):
    """Turn a raw value into clean text, or None if it is empty."""
    if value is None:                           # JSON null -> missing
        return None
    text = str(value).strip()                   # remove spaces at both ends
    text = re.sub(r"\s+", " ", text)            # collapse repeated spaces/tabs into one space
    return text or None                         # empty string "" -> None (missing)


def make_ingredient_key(scientific_name):
    """
    Build a normalized 'ingredient_key' used to find drugs with the same active ingredient.
    Example: 'PARACETAMOL(ACETAMINOPHEN)+CAFFEINE'  ->  'CAFFEINE+PARACETAMOL'
    Steps: uppercase, remove (...) notes, split on '+', sort the parts, join again.
    Sorting means 'A+B' and 'B+A' get the same key.
    """
    text = scientific_name.upper()                       # same letter case everywhere
    text = re.sub(r"\([^)]*\)", "", text)                # delete anything inside parentheses
    parts = [p.strip() for p in text.split("+")]         # split combo drugs into single ingredients
    parts = [p for p in parts if p]                      # remove empty pieces
    return "+".join(sorted(parts))                       # sorted -> order no longer matters


# ---------------------------------------------------------------------------
# 3. LOAD THE RAW FILE
# ---------------------------------------------------------------------------

print(f"Reading {RAW_JSON} ...")
with open(RAW_JSON, encoding="utf-8") as f:     # utf-8 is required for the Arabic names
    raw_rows = json.load(f)                     # the file is one big list of dictionaries
print(f"Raw rows: {len(raw_rows)}")

# ---------------------------------------------------------------------------
# 4. CLEAN ROW BY ROW
# ---------------------------------------------------------------------------

# Counters so we can print a report of what was removed and why.
dropped = {"no_ingredient": 0, "bad_name": 0, "bad_price": 0, "unknown_route": 0, "duplicate": 0}

clean_rows = []        # the rows that survive cleaning
seen = set()           # remembers rows we already kept, to remove exact duplicates

for row in raw_rows:
    # --- read each field and clean it ---
    name_en = clean_text(row.get("commercial_name_en"))
    name_ar = clean_text(row.get("commercial_name_ar"))
    scientific = clean_text(row.get("scientific_name"))
    manufacturer = clean_text(row.get("manufacturer"))
    drug_class = clean_text(row.get("drug_class"))
    route = clean_text(row.get("route"))
    price = row.get("price_egp")

    # --- rule 1: we cannot find alternatives without an active ingredient ---
    if scientific is None or name_en is None:
        dropped["no_ingredient"] += 1
        continue                                  # skip to the next row

    # --- rule 2: remove cancelled / illegal-import products ---
    if BAD_NAME_PATTERN.search(name_en):
        dropped["bad_name"] += 1
        continue

    # --- rule 3: the price must be a positive number ---
    try:
        price = float(price)                      # convert to a number (may fail if None/text)
    except (TypeError, ValueError):
        dropped["bad_price"] += 1
        continue
    if price <= 0:
        dropped["bad_price"] += 1
        continue

    # --- rule 4: optionally drop rows with an unknown route (form) ---
    if route is None or (DROP_UNKNOWN_ROUTE and route.upper() == "UNKNOWN"):
        dropped["unknown_route"] += 1
        continue

    # --- rule 5: remove exact duplicates (same name, ingredient, maker, route, price) ---
    fingerprint = (name_en.upper(), scientific.upper(), manufacturer, route, price)
    if fingerprint in seen:
        dropped["duplicate"] += 1
        continue
    seen.add(fingerprint)

    # --- the row passed every rule: keep it and add the normalized key ---
    clean_rows.append((
        name_en,                                  # commercial_name_en
        name_ar,                                  # commercial_name_ar
        scientific,                               # scientific_name (original text)
        make_ingredient_key(scientific),          # ingredient_key (normalized, used for matching)
        manufacturer,                             # manufacturer (may be None)
        drug_class,                               # drug_class (may be None)
        route.upper(),                            # route, uppercase for consistent comparison
        price,                                    # price_egp
    ))

# ---------------------------------------------------------------------------
# 5. WRITE TO SQLITE
# ---------------------------------------------------------------------------

DB_PATH.parent.mkdir(parents=True, exist_ok=True)    # make sure the data/ folder exists
conn = sqlite3.connect(DB_PATH)                      # opens the file, or creates it if missing
cur = conn.cursor()                                  # cursor = object that runs SQL commands

cur.execute("DROP TABLE IF EXISTS drugs")            # start fresh so re-running the script is safe
cur.execute("""
    CREATE TABLE drugs (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,  -- unique number for each drug
        name_en         TEXT NOT NULL,                      -- English trade name (contains strength/pack)
        name_ar         TEXT,                               -- Arabic trade name (for search)
        scientific_name TEXT NOT NULL,                      -- active ingredient(s), original text
        ingredient_key  TEXT NOT NULL,                      -- normalized ingredient(s) for matching
        manufacturer    TEXT,                               -- company (may be empty)
        drug_class      TEXT,                               -- therapeutic class (may be empty)
        route           TEXT NOT NULL,                      -- form: ORAL.SOLID, INJECTION, ...
        price_egp       REAL NOT NULL                       -- price in Egyptian pounds
    )
""")

cur.executemany(                                     # insert all rows in one fast batch
    """INSERT INTO drugs
       (name_en, name_ar, scientific_name, ingredient_key, manufacturer, drug_class, route, price_egp)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",           # ? placeholders prevent SQL injection bugs
    clean_rows,
)

# Indexes make searches fast (find_alternatives will query these columns a lot).
cur.execute("CREATE INDEX idx_drugs_ingredient ON drugs(ingredient_key, route)")
cur.execute("CREATE INDEX idx_drugs_name_en ON drugs(name_en)")

conn.commit()                                        # save everything to the file

# ---------------------------------------------------------------------------
# 6. PRINT A SUMMARY REPORT (keep this output for your report!)
# ---------------------------------------------------------------------------

total = cur.execute("SELECT COUNT(*) FROM drugs").fetchone()[0]
groups = cur.execute("SELECT COUNT(DISTINCT ingredient_key) FROM drugs").fetchone()[0]
multi = cur.execute(
    "SELECT COUNT(*) FROM (SELECT ingredient_key FROM drugs GROUP BY ingredient_key HAVING COUNT(*) >= 3)"
).fetchone()[0]

print("\n=== CLEANING REPORT ===")
print(f"Raw rows            : {len(raw_rows)}")
for reason, count in dropped.items():                # one line per drop reason
    print(f"Dropped ({reason:<13}): {count}")
print(f"Kept rows           : {total}")
print(f"Ingredient groups   : {groups}")
print(f"Groups with 3+ drugs: {multi}")
print(f"Database saved to   : {DB_PATH}")

conn.close()                                         # always close the connection
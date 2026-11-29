"""
seed_sim.py  
-------------
The dataset has no stock, branches or customers, so we SIMULATE them.
This script creates (and fills) these tables inside data/pharmacy.db:

    branches, branch_distance, inventory, customers, customer_prefs,
    reservations (empty), audit_log (empty)

It also forces a few "demo shortage" cases so your demo always works, and
saves them to data/demo_cases.json (use them to write your test scenarios).

Run from the project root, AFTER clean_data.py and parse_strength.py:
    python scripts/seed_sim.py

The random seed is fixed, so every teammate gets exactly the same data.
Re-running is safe: the simulated tables are dropped and rebuilt, `drugs` is untouched.
"""

import json                      # to write demo_cases.json
import math                      # for the distance formula
import random                    # fake stock quantities
import sqlite3                   # built-in database
from pathlib import Path         # safe file paths

# ---------------------------------------------------------------------------
# 1. SETTINGS
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "pharmacy.db"
DEMO_PATH = ROOT / "data" / "demo_cases.json"

SEED = 42                        # fixed seed -> same "random" data for everyone
NUM_STOCKED_GROUPS = 150         # how many ingredient groups get simulated stock
IN_STOCK_CHANCE = 0.75           # chance that a stocked product exists at a branch
OUT_OF_STOCK_CHANCE = 0.20       # of those, chance that qty = 0 (a shortage!)

# Fake branches (real Cairo districts, approximate coordinates). Branch 1 = the "main" branch.
BRANCHES = [
    (1, "Nasr City Branch",  "Nasr City",  30.0561, 31.3301),
    (2, "Heliopolis Branch", "Heliopolis", 30.0910, 31.3225),
    (3, "Maadi Branch",      "Maadi",      29.9602, 31.2569),
    (4, "Dokki Branch",      "Dokki",      30.0383, 31.2109),
]

# Fake customers (invented names) and their remembered preferences (long-term memory demo).
CUSTOMERS = [
    (1, "Ahmed Hassan", "ar"), (2, "Mona Adel", "ar"), (3, "Omar Khaled", "en"),
    (4, "Sara Mostafa", "ar"), (5, "Youssef Ali", "ar"), (6, "Nour Ibrahim", "en"),
    (7, "Mariam Mansour", "ar"), (8, "Mohamed Sherif", "ar"), (9, "Mohamed Mahmoud", "ar"),
    (10, "Adham Samer", "en"),
]
PREFS = [  # (customer_id, key, value)
    (1, "price_preference", "cheapest"),
    (2, "price_preference", "cheapest"),
    (3, "preferred_branch", "2"),
    (5, "price_preference", "original_brand"),
    (7, "preferred_branch", "3"),
]

# Demo shortage cases. `pattern` is a SQL LIKE on the drug name.
#   A = original out of stock here, but in stock at ANOTHER branch, alternatives in stock here
#   B = original out everywhere, alternatives in stock here
#   C = original AND all alternatives out everywhere  (the "no solution" failure case)
DEMO_CASES = [
    ("AUGMENTIN 1 GM 14%", "A"),
    ("BRUFEN 400 MG 30%",  "A"),
    ("ZITHROMAX 500 MG 3 F.C.TABS%", "B"),
    ("GLUCOPHAGE 500 MG 50%", "B"),
    ("CONCOR 5 MG 30%",    "B"),
    ("CATAFLAM 50 MG 20%", "C"),
]

rng = random.Random(SEED)        # our own random generator with the fixed seed


# ---------------------------------------------------------------------------
# 2. HELPERS
# ---------------------------------------------------------------------------

def haversine_km(lat1, lon1, lat2, lon2):
    """Straight-line distance in km between two GPS points."""
    r = 6371.0                                             # earth radius in km
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def alternatives_of(cur, drug_id):
    """All OTHER drugs with the same ingredient + route + strength + form (the G1 safety rule)."""
    return [row[0] for row in cur.execute(
        """SELECT b.id FROM drugs a JOIN drugs b
             ON b.ingredient_key = a.ingredient_key AND b.route = a.route
            AND b.strength = a.strength AND b.form = a.form
           WHERE a.id = ? AND b.id != ? AND b.parse_ok = 1
           ORDER BY b.price_egp""", (drug_id, drug_id))]


def set_stock(cur, branch_id, drug_id, qty):
    """Insert or overwrite one inventory row."""
    cur.execute("INSERT OR REPLACE INTO inventory (branch_id, drug_id, qty) VALUES (?, ?, ?)",
                (branch_id, drug_id, qty))


# ---------------------------------------------------------------------------
# 3. CREATE THE TABLES
# ---------------------------------------------------------------------------

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

if not cur.execute("SELECT 1 FROM pragma_table_info('drugs') WHERE name='parse_ok'").fetchone():
    raise SystemExit("Run clean_data.py and parse_strength.py first (drugs.parse_ok is missing).")

for table in ["branches", "branch_distance", "inventory", "customers",
              "customer_prefs", "reservations", "audit_log"]:
    cur.execute(f"DROP TABLE IF EXISTS {table}")           # rebuild from scratch each run

cur.executescript("""
CREATE TABLE branches (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, district TEXT, lat REAL, lon REAL
);
CREATE TABLE branch_distance (          -- distance in km between every pair of branches
    from_branch INTEGER, to_branch INTEGER, km REAL,
    PRIMARY KEY (from_branch, to_branch)
);
CREATE TABLE inventory (                -- how many boxes of each drug each branch has
    branch_id INTEGER, drug_id INTEGER, qty INTEGER NOT NULL,
    PRIMARY KEY (branch_id, drug_id)
);
CREATE TABLE customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, language TEXT
);
CREATE TABLE customer_prefs (           -- long-term memory about customers
    customer_id INTEGER, pref_key TEXT, pref_value TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (customer_id, pref_key)
);
CREATE TABLE reservations (             -- written by reserve_item AFTER pharmacist approval
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER, drug_id INTEGER, branch_id INTEGER, qty INTEGER DEFAULT 1,
    status TEXT DEFAULT 'confirmed', approved_by TEXT, session_id TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE audit_log (                -- every tool call is logged here (for the evaluation)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT DEFAULT CURRENT_TIMESTAMP, session_id TEXT, tool TEXT,
    input_json TEXT, output_json TEXT
);
""")

# ---------------------------------------------------------------------------
# 4. FILL BRANCHES, DISTANCES, CUSTOMERS, PREFERENCES
# ---------------------------------------------------------------------------

cur.executemany("INSERT INTO branches VALUES (?, ?, ?, ?, ?)", BRANCHES)

for a in BRANCHES:                                          # every pair of branches
    for b in BRANCHES:
        km = 0.0 if a[0] == b[0] else round(haversine_km(a[3], a[4], b[3], b[4]), 1)
        cur.execute("INSERT INTO branch_distance VALUES (?, ?, ?)", (a[0], b[0], km))

cur.executemany("INSERT INTO customers VALUES (?, ?, ?)", CUSTOMERS)
cur.executemany("INSERT INTO customer_prefs (customer_id, pref_key, pref_value) VALUES (?, ?, ?)", PREFS)

# ---------------------------------------------------------------------------
# 5. RANDOM STOCK FOR A POOL OF INGREDIENT GROUPS
# ---------------------------------------------------------------------------

# A "group" = drugs that are safe substitutes for each other. We only stock groups
# with at least 4 products, so there are always alternatives to find.
groups = cur.execute(
    """SELECT ingredient_key, route, strength, form FROM drugs
       WHERE parse_ok = 1 AND route IN ('ORAL.SOLID', 'ORAL.LIQUID', 'INJECTION')
       GROUP BY ingredient_key, route, strength, form HAVING COUNT(*) >= 4
       ORDER BY ingredient_key, route, strength, form"""      # ORDER BY keeps the result deterministic
).fetchall()
chosen = rng.sample(groups, min(NUM_STOCKED_GROUPS, len(groups)))   # seeded random choice

stocked_products = 0
for key, route, strength, form in chosen:
    ids = [r[0] for r in cur.execute(
        "SELECT id FROM drugs WHERE ingredient_key=? AND route=? AND strength=? AND form=? AND parse_ok=1 ORDER BY id",
        (key, route, strength, form))]
    for drug_id in ids:
        stocked_products += 1
        for branch in BRANCHES:
            if rng.random() > IN_STOCK_CHANCE:             # this branch does not carry the product
                continue
            qty = 0 if rng.random() < OUT_OF_STOCK_CHANCE else rng.randint(1, 40)
            set_stock(cur, branch[0], drug_id, qty)

# ---------------------------------------------------------------------------
# 6. FORCE THE DEMO SHORTAGE CASES (these overwrite the random stock)
# ---------------------------------------------------------------------------

demo_out = []
for pattern, case in DEMO_CASES:
    row = cur.execute("SELECT id, name_en, price_egp FROM drugs WHERE name_en LIKE ? AND parse_ok = 1 ORDER BY id LIMIT 1",
                      (pattern,)).fetchone()
    if row is None:
        print(f"WARNING: no parsed drug found for pattern {pattern!r} - skipped")
        continue
    drug_id, name, price = row
    alts = alternatives_of(cur, drug_id)                   # safe substitutes, cheapest first

    set_stock(cur, 1, drug_id, 0)                          # the original is out of stock at branch 1
    if case == "A":
        set_stock(cur, 2, drug_id, rng.randint(5, 20))     # ...but available at branch 2
        for b in (3, 4):
            set_stock(cur, b, drug_id, 0)
    else:                                                  # B and C: original out everywhere
        for b in (2, 3, 4):
            set_stock(cur, b, drug_id, 0)

    for i, alt_id in enumerate(alts):
        if case == "C":                                    # nothing to offer anywhere
            for b in (1, 2, 3, 4):
                set_stock(cur, b, alt_id, 0)
        elif i < 4:                                        # first 4 (cheapest) alternatives in stock at branch 1
            set_stock(cur, 1, alt_id, rng.randint(5, 30))
        elif i < 8:                                        # next ones only at other branches
            set_stock(cur, rng.choice([2, 3, 4]), alt_id, rng.randint(3, 15))

    demo_out.append({"case": case, "drug_id": drug_id, "name": name, "price_egp": price,
                     "num_alternatives": len(alts), "alternative_ids": alts[:8]})

conn.commit()

# ---------------------------------------------------------------------------
# 7. SAVE DEMO CASES AND PRINT A REPORT
# ---------------------------------------------------------------------------

DEMO_PATH.write_text(json.dumps(demo_out, indent=2, ensure_ascii=False), encoding="utf-8")

count = lambda sql: cur.execute(sql).fetchone()[0]         # tiny helper for the report
print("=== SIMULATION REPORT ===")
print(f"Branches               : {count('SELECT COUNT(*) FROM branches')}")
print(f"Customers / prefs      : {count('SELECT COUNT(*) FROM customers')} / {count('SELECT COUNT(*) FROM customer_prefs')}")
print(f"Stocked groups/products: {len(chosen)} / {stocked_products}")
print(f"Inventory rows         : {count('SELECT COUNT(*) FROM inventory')}")
print(f"Out-of-stock rows      : {count('SELECT COUNT(*) FROM inventory WHERE qty = 0')}")
print("--- Demo cases ---")
for d in demo_out:
    in_stock_here = count(f"SELECT COUNT(*) FROM inventory WHERE branch_id=1 AND qty>0 AND drug_id IN ({','.join(map(str, d['alternative_ids'])) or 0})")
    print(f"[{d['case']}] {d['name']}: {d['num_alternatives']} alternatives, {in_stock_here} in stock at branch 1")
print(f"Demo cases saved to    : {DEMO_PATH}")
conn.close()
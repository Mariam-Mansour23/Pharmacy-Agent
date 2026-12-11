"""
api.py  
---------
The "hands" of the agent: a small FastAPI service that n8n (and Streamlit) call.
It reads and writes data/pharmacy.db.

Run from the project root:
    uvicorn api:app --host 0.0.0.0 --port 8000
Then open http://localhost:8000/docs to try every endpoint in the browser.

Agent tools (called by n8n):
    GET  /check_stock          find a drug by name + stock at a branch
    GET  /find_alternatives    safe substitutes (same ingredient + strength + form)
    GET  /get_customer_prefs   remembered preferences + past reservations
    POST /reserve_item         creates a PENDING reservation (never confirmed directly)
Pharmacist actions (called by Streamlit):
    GET  /reservations/pending
    POST /reservations/{id}/approve
    POST /reservations/{id}/reject
"""

import re                                   # to find numbers and words inside text
import sqlite3                              # built-in database
from pathlib import Path                    # safe file paths
from typing import Optional                 # optional parameters

from fastapi import FastAPI, HTTPException  # the web framework
from pydantic import BaseModel              # describes the JSON body of POST requests
from rapidfuzz import fuzz, process         # fuzzy text matching for drug names

# ---------------------------------------------------------------------------
# 1. SETTINGS AND SMALL HELPERS
# ---------------------------------------------------------------------------

DB_PATH = Path(__file__).resolve().parent / "data" / "pharmacy.db"   # tests override this
app = FastAPI(title="Pharmacy Agent API")

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")           # Arabic-Indic digits -> 0-9


def db():
    """Open a database connection whose rows can be read like dictionaries."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def error(code, message):
    """Errors are returned as normal JSON so the AI agent can read and react to them."""
    return {"error": code, "message": message}


_index = {}                                 # brand-word index, built once and reused

# Words that are NOT brand names (ignored when reading the customer's message).
STOP_WORDS = {"I", "NEED", "WANT", "DO", "YOU", "HAVE", "HAS", "IS", "ARE", "THERE", "ANY", "AVAILABLE",
              "AT", "IN", "THE", "A", "AN", "OF", "FOR", "PLEASE", "BRANCH", "STOCK", "CHECK", "ME",
              "MG", "GM", "G", "ML", "TAB", "TABS", "TABLET", "TABLETS", "CAP", "CAPS", "CAPSULE",
              "CAPSULES", "MCG", "IU", "AND", "GRAM", "GRAMS", "MILLIGRAM"}


def first_word(name):
    """Brand = first word of the drug name ('AUGMENTIN 1 GM 14 TABS' -> 'AUGMENTIN')."""
    parts = re.split(r"[\s\-/.()]+", name.strip())
    return parts[0] if parts and parts[0] else name


def load_index():
    """Build once: brand word -> list of drug ids (English and Arabic brand words)."""
    if not _index:
        brands = {}                                           # brand word -> set of drug ids
        with db() as conn:
            for r in conn.execute("SELECT id, name_en, name_ar FROM drugs"):
                brands.setdefault(first_word(r["name_en"].upper()), set()).add(r["id"])
                if r["name_ar"]:
                    brands.setdefault(first_word(r["name_ar"]), set()).add(r["id"])
        _index["brands"] = brands
        _index["words"] = list(brands)                        # list used for fuzzy matching
    return _index["brands"], _index["words"]


# ---------------------------------------------------------------------------
# 2. TOOL 1: check_stock
# ---------------------------------------------------------------------------

@app.get("/check_stock")
def check_stock(drug_name: str, branch_id: int = 1):
    """Find the best matching drugs for a name and say how many boxes this branch has."""
    query = drug_name.translate(ARABIC_DIGITS).upper().strip()        # normalize digits and case
    numbers = set(re.findall(r"\d+(?:\.\d+)?", query))                # strengths in the message (e.g. 400)
    tokens = [t for t in re.split(r"[^\w\u0600-\u06FF]+", query)       # words of the message
              if len(t) >= 3 and not t.isdigit() and t not in STOP_WORDS]

    brands, words = load_index()
    scored = {}                                                       # drug_id -> ranking score
    brand_best = {}                                                   # drug_id -> brand similarity (0-100)
    hits = {}                                                         # drug_id -> how many strengths matched
    for token in tokens:
        for word, brand_score, _ in process.extract(token, words, scorer=fuzz.ratio, limit=5):
            if brand_score < 80:                                      # not similar enough to a brand
                continue
            for drug_id in brands[word]:
                scored[drug_id] = max(scored.get(drug_id, 0), brand_score)
                brand_best[drug_id] = max(brand_best.get(drug_id, 0), brand_score)

    if numbers and scored:                                            # rank by strength match
        with db() as conn:
            for drug_id in list(scored):
                name = conn.execute("SELECT name_en FROM drugs WHERE id=?", (drug_id,)).fetchone()[0]
                hit = sum(1 for n in numbers if re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.])", name))
                hits[drug_id] = hit
                scored[drug_id] += 12 * hit
    best = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))[:3]   # top 3 distinct drugs

    if not best:
        return error("NOT_FOUND", f"No drug similar to '{drug_name}' in the catalog.")

    candidates = []
    with db() as conn:
        for drug_id, score in best:
            d = conn.execute("SELECT * FROM drugs WHERE id = ?", (drug_id,)).fetchone()
            inv = conn.execute("SELECT qty FROM inventory WHERE branch_id=? AND drug_id=?",
                               (branch_id, drug_id)).fetchone()
            # match_pct = how sure we are that this is the medicine the customer typed:
            # brand-name similarity, reduced when the typed strength is not found in the name.
            factor = (0.7 + 0.3 * hits.get(drug_id, 0) / len(numbers)) if numbers else 1.0
            match_pct = round(brand_best[drug_id] * factor)
            candidates.append({
                "drug_id": d["id"], "name_en": d["name_en"], "name_ar": d["name_ar"],
                "ingredient": d["scientific_name"], "strength": d["strength"], "form": d["form"],
                "price_egp": d["price_egp"], "match_score": round(score, 1), "match_pct": match_pct,
                "qty_at_branch": inv["qty"] if inv else 0,            # no row = branch does not carry it
            })
    return {"branch_id": branch_id, "candidates": candidates}


# ---------------------------------------------------------------------------
# 3. TOOL 2: find_alternatives  (the safety rule lives here, in SQL)
# ---------------------------------------------------------------------------

@app.get("/find_alternatives")
def find_alternatives(drug_id: int, branch_id: int = 1):
    """Safe substitutes: SAME ingredient + route + strength + form. Never anything else."""
    with db() as conn:
        orig = conn.execute("SELECT * FROM drugs WHERE id = ?", (drug_id,)).fetchone()
        if orig is None:
            return error("NOT_FOUND", f"drug_id {drug_id} does not exist.")
        if not orig["parse_ok"]:                                       # we cannot verify strength/form
            return error("PARSE_UNCERTAIN",
                         "Strength or form of this drug is unclear. Send to the pharmacist for a manual check.")

        # Is the original available at another branch? (nearest first)
        original_elsewhere = [dict(r) for r in conn.execute(
            """SELECT b.id AS branch_id, b.name AS branch, i.qty, bd.km
                 FROM inventory i JOIN branches b ON b.id = i.branch_id
                 JOIN branch_distance bd ON bd.from_branch = ? AND bd.to_branch = i.branch_id
                WHERE i.drug_id = ? AND i.qty > 0 AND i.branch_id != ?
                ORDER BY bd.km""", (branch_id, drug_id, branch_id))]

        # THE SAFETY RULE: the four columns below must be equal to the original's.
        same = """FROM drugs a JOIN drugs d
                    ON d.ingredient_key = a.ingredient_key AND d.route = a.route
                   AND d.strength = a.strength AND d.form = a.form
                   AND d.parse_ok = 1 AND d.id != a.id
                  JOIN inventory i ON i.drug_id = d.id AND i.qty > 0
                  JOIN branches b ON b.id = i.branch_id
                  JOIN branch_distance bd ON bd.from_branch = ? AND bd.to_branch = i.branch_id
                 WHERE a.id = ? """

        in_stock_here = [dict(r) for r in conn.execute(
            f"""SELECT d.id AS drug_id, d.name_en, d.pack, d.price_egp, i.qty,
                       ROUND(d.price_egp - a.price_egp, 2) AS price_diff_vs_original
                {same} AND i.branch_id = ? ORDER BY d.price_egp LIMIT 5""",
            (branch_id, drug_id, branch_id))]

        elsewhere = []                                                 # only needed if nothing here
        if not in_stock_here:
            elsewhere = [dict(r) for r in conn.execute(
                f"""SELECT d.id AS drug_id, d.name_en, d.price_egp, i.qty,
                           b.id AS branch_id, b.name AS branch, bd.km
                    {same} AND i.branch_id != ? ORDER BY bd.km, d.price_egp LIMIT 3""",
                (branch_id, drug_id, branch_id))]

    status = ("ALTERNATIVES_IN_STOCK_HERE" if in_stock_here
              else "ALTERNATIVES_AT_OTHER_BRANCH" if elsewhere else "NO_ALTERNATIVE_IN_STOCK")
    return {
        "status": status,
        "original": {"drug_id": orig["id"], "name_en": orig["name_en"], "price_egp": orig["price_egp"],
                     "strength": orig["strength"], "form": orig["form"]},
        "original_available_elsewhere": original_elsewhere,
        "alternatives_in_stock_here": in_stock_here,       # cheapest first; the agent picks using preferences
        "alternatives_at_other_branches": elsewhere,
    }


# ---------------------------------------------------------------------------
# 4. TOOL 3: get_customer_prefs  (long-term memory)
# ---------------------------------------------------------------------------

@app.get("/get_customer_prefs")
def get_customer_prefs(customer_id: int):
    """Stored preferences and the last 3 reservations of a customer."""
    with db() as conn:
        c = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if c is None:
            return error("NOT_FOUND", f"customer {customer_id} does not exist.")
        prefs = {r["pref_key"]: r["pref_value"] for r in conn.execute(
            "SELECT pref_key, pref_value FROM customer_prefs WHERE customer_id = ?", (customer_id,))}
        history = [dict(r) for r in conn.execute(
            """SELECT r.id, d.name_en, r.status, r.created_at FROM reservations r
                 JOIN drugs d ON d.id = r.drug_id WHERE r.customer_id = ?
                ORDER BY r.id DESC LIMIT 3""", (customer_id,))]
    return {"customer_id": customer_id, "name": c["name"], "language": c["language"],
            "preferences": prefs, "last_reservations": history}


# ---------------------------------------------------------------------------
# 5. TOOL 4: reserve_item  (creates a PENDING request only)
# ---------------------------------------------------------------------------

class ReserveRequest(BaseModel):
    drug_id: int
    branch_id: int
    customer_id: int
    qty: int = 1
    session_id: Optional[str] = None


@app.post("/reserve_item")
def reserve_item(req: ReserveRequest):
    """Create a PENDING reservation. It becomes 'confirmed' only when the pharmacist approves."""
    with db() as conn:
        inv = conn.execute("SELECT qty FROM inventory WHERE branch_id=? AND drug_id=?",
                           (req.branch_id, req.drug_id)).fetchone()
        if inv is None or inv["qty"] < req.qty:
            return error("OUT_OF_STOCK", "Not enough stock at that branch to reserve.")
        if conn.execute("SELECT 1 FROM customers WHERE id=?", (req.customer_id,)).fetchone() is None:
            return error("NOT_FOUND", f"customer {req.customer_id} does not exist.")
        cur = conn.execute(
            """INSERT INTO reservations (customer_id, drug_id, branch_id, qty, status, session_id)
               VALUES (?, ?, ?, ?, 'pending', ?)""",
            (req.customer_id, req.drug_id, req.branch_id, req.qty, req.session_id))
        conn.commit()
    return {"reservation_id": cur.lastrowid, "status": "pending",
            "message": "Reservation request sent. Waiting for pharmacist approval."}


# ---------------------------------------------------------------------------
# 6. PHARMACIST ENDPOINTS (used by the Streamlit page, not by the agent)
# ---------------------------------------------------------------------------

@app.get("/reservations/pending")
def pending_reservations():
    """All reservations waiting for the pharmacist."""
    with db() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT r.id, r.session_id, r.qty, d.name_en AS drug, d.price_egp, b.name AS branch,
                      c.name AS customer, r.created_at
                 FROM reservations r JOIN drugs d ON d.id = r.drug_id
                 JOIN branches b ON b.id = r.branch_id JOIN customers c ON c.id = r.customer_id
                WHERE r.status = 'pending' ORDER BY r.id""")]


def get_pending_or_fail(conn, reservation_id):
    """Fetch a reservation and make sure it is still pending."""
    r = conn.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "Reservation not found.")
    if r["status"] != "pending":
        raise HTTPException(409, f"Reservation is already {r['status']}.")
    return r


@app.post("/reservations/{reservation_id}/approve")
def approve(reservation_id: int, approved_by: str = "pharmacist"):
    """Pharmacist approves: status -> confirmed, and the stock goes down."""
    with db() as conn:
        r = get_pending_or_fail(conn, reservation_id)
        updated = conn.execute(                                   # decrement only if stock is still enough
            "UPDATE inventory SET qty = qty - ? WHERE branch_id=? AND drug_id=? AND qty >= ?",
            (r["qty"], r["branch_id"], r["drug_id"], r["qty"])).rowcount
        if updated == 0:
            raise HTTPException(409, "Stock is no longer available.")
        conn.execute("UPDATE reservations SET status='confirmed', approved_by=? WHERE id=?",
                     (approved_by, reservation_id))
        conn.commit()
    return {"reservation_id": reservation_id, "status": "confirmed"}


@app.post("/reservations/{reservation_id}/reject")
def reject(reservation_id: int, approved_by: str = "pharmacist"):
    """Pharmacist rejects: status -> rejected, stock unchanged."""
    with db() as conn:
        get_pending_or_fail(conn, reservation_id)
        conn.execute("UPDATE reservations SET status='rejected', approved_by=? WHERE id=?",
                     (approved_by, reservation_id))
        conn.commit()
    return {"reservation_id": reservation_id, "status": "rejected"}

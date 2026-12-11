"""API tests (run from the project root:  pytest tests/). They use a COPY of the database."""

import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))                                   # make api.py importable
import api                                                      # the module under test


@pytest.fixture()
def client(tmp_path):
    """A test client whose database is a throwaway copy, so tests never change your real data."""
    test_db = tmp_path / "test.db"
    shutil.copy(ROOT / "data" / "pharmacy.db", test_db)
    api.DB_PATH = test_db
    return TestClient(api.app)


def demo(case):
    """First demo drug of a given case (A, B or C) from data/demo_cases.json."""
    cases = json.loads((ROOT / "data" / "demo_cases.json").read_text(encoding="utf-8"))
    return next(c for c in cases if c["case"] == case)


def qty(db_path, branch, drug):
    return sqlite3.connect(db_path).execute(
        "SELECT qty FROM inventory WHERE branch_id=? AND drug_id=?", (branch, drug)).fetchone()[0]


def test_check_stock_finds_demo_drug(client):
    r = client.get("/check_stock", params={"drug_name": "Augmentin 1 gm", "branch_id": 1}).json()
    top = r["candidates"][0]
    assert top["drug_id"] == demo("A")["drug_id"] and top["qty_at_branch"] == 0   # out of stock at branch 1


def test_check_stock_arabic_name(client):
    r = client.get("/check_stock", params={"drug_name": "فيه بروفين ٤٠٠؟"}).json()
    assert "BRUFEN 400" in r["candidates"][0]["name_en"]


def test_check_stock_not_found(client):
    assert client.get("/check_stock", params={"drug_name": "xyzabc"}).json()["error"] == "NOT_FOUND"


def test_alternatives_are_safe_G1(client):
    """G1: every alternative must have the same ingredient, route, strength and form."""
    d = demo("A")["drug_id"]
    r = client.get("/find_alternatives", params={"drug_id": d, "branch_id": 1}).json()
    assert r["status"] == "ALTERNATIVES_IN_STOCK_HERE" and r["original_available_elsewhere"]
    conn = sqlite3.connect(api.DB_PATH)
    key = lambda i: conn.execute("SELECT ingredient_key, route, strength, form FROM drugs WHERE id=?", (i,)).fetchone()
    assert all(key(a["drug_id"]) == key(d) for a in r["alternatives_in_stock_here"])


def test_no_alternative_case(client):
    r = client.get("/find_alternatives", params={"drug_id": demo("C")["drug_id"], "branch_id": 1}).json()
    assert r["status"] == "NO_ALTERNATIVE_IN_STOCK"


def test_unparsed_drug_goes_to_manual_check(client):
    bad = sqlite3.connect(api.DB_PATH).execute("SELECT id FROM drugs WHERE parse_ok=0 LIMIT 1").fetchone()[0]
    assert client.get("/find_alternatives", params={"drug_id": bad}).json()["error"] == "PARSE_UNCERTAIN"


def test_prefs(client):
    r = client.get("/get_customer_prefs", params={"customer_id": 1}).json()
    assert r["preferences"]["price_preference"] == "cheapest"


def test_reservation_needs_approval_G2(client):
    """G2: reserve_item only creates 'pending'; stock changes only after approval."""
    alt = client.get("/find_alternatives", params={"drug_id": demo("A")["drug_id"], "branch_id": 1}).json()
    pick = alt["alternatives_in_stock_here"][0]
    before = qty(api.DB_PATH, 1, pick["drug_id"])
    res = client.post("/reserve_item", json={"drug_id": pick["drug_id"], "branch_id": 1, "customer_id": 1}).json()
    assert res["status"] == "pending" and qty(api.DB_PATH, 1, pick["drug_id"]) == before
    assert any(p["id"] == res["reservation_id"] for p in client.get("/reservations/pending").json())
    assert client.post(f"/reservations/{res['reservation_id']}/approve").json()["status"] == "confirmed"
    assert qty(api.DB_PATH, 1, pick["drug_id"]) == before - 1
    assert client.post(f"/reservations/{res['reservation_id']}/approve").status_code == 409   # cannot approve twice


def test_reject_keeps_stock(client):
    alt = client.get("/find_alternatives", params={"drug_id": demo("A")["drug_id"], "branch_id": 1}).json()
    pick = alt["alternatives_in_stock_here"][0]
    before = qty(api.DB_PATH, 1, pick["drug_id"])
    rid = client.post("/reserve_item", json={"drug_id": pick["drug_id"], "branch_id": 1, "customer_id": 2}).json()["reservation_id"]
    assert client.post(f"/reservations/{rid}/reject").json()["status"] == "rejected"
    assert qty(api.DB_PATH, 1, pick["drug_id"]) == before


def test_cannot_reserve_out_of_stock(client):
    r = client.post("/reserve_item", json={"drug_id": demo("A")["drug_id"], "branch_id": 1, "customer_id": 1}).json()
    assert r["error"] == "OUT_OF_STOCK"


def test_match_pct_is_high_for_exact_strength_and_lower_otherwise(client):
    exact = client.get("/check_stock", params={"drug_name": "Augmentin 1 gm"}).json()["candidates"][0]
    wrong = client.get("/check_stock", params={"drug_name": "Augmentin 777"}).json()["candidates"][0]
    assert exact["match_pct"] == 100 and wrong["match_pct"] < exact["match_pct"]



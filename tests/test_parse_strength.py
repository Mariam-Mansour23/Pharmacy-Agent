"""Unit tests for parse_strength(). Run from the project root:  pytest tests/"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))  # make scripts/ importable
from scripts.parse_strength import parse_strength

def test_grams_become_milligrams():
    r = parse_strength("AUGMENTIN 1 GM 14 F.C.TABS.", "ORAL.SOLID")
    assert (r["strength"], r["pack"], r["form"]) == ("1000MG", "14 TAB", "TAB")


def test_same_strength_different_spelling_matches():
    a = parse_strength("BRAND-A 1 GM 14 TABS.", "ORAL.SOLID")["strength"]
    b = parse_strength("BRAND-B 1000 MG 10 F.C.TABS.", "ORAL.SOLID")["strength"]
    assert a == b == "1000MG"


def test_concentration_is_normalized_per_ml():
    a = parse_strength("X 125MG/5ML SUSP. 60ML", "ORAL.LIQUID")["strength"]
    b = parse_strength("Y 250MG/10ML SUSP. 100 ML", "ORAL.LIQUID")["strength"]
    assert a == b == "25MG/ML"


def test_combo_strength_shorthand():
    assert parse_strength("ANCAVAZ 5/5 MG 20 TABS.", "ORAL.SOLID")["strength"] == "5MG+5MG"
    assert parse_strength("AUGMENTIN ADULTS 1GM/125MG 12 PWD. ORAL SUSP. SACHETS", "EFF")["strength"] == "1000MG+125MG"


def test_modified_release_is_a_different_form():
    normal = parse_strength("GLUCOPHAGE 1000 MG 30 F.C.TABS.", "ORAL.SOLID")["form"]
    xr = parse_strength("GLUCOPHAGE XR 1000 MG 30 TABS.", "ORAL.SOLID")["form"]
    assert normal == "TAB" and xr == "TAB_MR"


def test_international_units():
    assert parse_strength("ANGIKINASE 250 000 I.U. VIAL", "INJECTION")["strength"] == "250000IU"
    assert parse_strength("ROVAC 1.5 M.I.U. 10 F.C.TAB.", "ORAL.SOLID")["strength"] == "1500000IU"


def test_grams_in_cream_are_pack_size_not_strength():
    r = parse_strength("CODERM CREAM 30 GM", "TOPICAL")
    assert r["strength"] is None and r["pack"] == "30 G" and r["parse_ok"] == 0


def test_percent_strength():
    r = parse_strength("VOLTAREN 1% EMULGEL 100 GM", "TOPICAL")
    assert r["strength"] == "1%" and r["form"] == "GEL" and r["parse_ok"] == 1


def test_no_strength_means_not_ok():
    r = parse_strength("TRYPSALIN 20 TABS.", "ORAL.SOLID")
    assert r["strength"] is None and r["parse_ok"] == 0     # must go to manual check


def test_vial_pack_not_confused_with_strength():
    r = parse_strength("CEFAXONE 500MG I.M. VIAL", "INJECTION")
    assert r["strength"] == "500MG" and r["pack"] is None and r["form"] == "VIAL"


def test_syrup_abbreviation_and_infusion_forms():
    assert parse_strength("UNIPRIDOL FORTE 15MG/5ML SYP. 100 ML", "ORAL.LIQUID")["form"] == "SYRUP"
    assert parse_strength("LINEZOMENTIN 200MG/100ML I.V. INF. 100 ML", "INJECTION")["form"] == "INFUSION"


def test_dispersible_tablet_is_a_different_form():
    assert parse_strength("NEW-CLAV 1 GM 10 DISP. TABS.", "ORAL.SOLID")["form"] == "TAB_DISP"

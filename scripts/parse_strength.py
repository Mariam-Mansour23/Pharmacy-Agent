"""
parse_strength.py 
------------------
Turns the free-text drug name into structured fields, because the dataset has
no strength column. For example:

    "AUGMENTIN 1 GM 14 F.C.TABS."  ->  strength="1000MG", pack="14 TAB", form="TAB"

Two ways to use this file:
  1) As a script (run once, from the project root, after clean_data.py):
         python scripts/parse_strength.py
     It adds 4 columns to the `drugs` table: strength, pack, form, parse_ok.
  2) As a module (later, inside api.py):
         from scripts.parse_strength import parse_strength

SAFETY IDEA: if we are not sure about a strength or form, we return None and
parse_ok = 0. The API must then send the case to "manual check" and never
suggest that drug as an alternative. Wrong guesses are worse than no answer.
"""

import re                     # regular expressions for pattern matching
import sqlite3                # built-in SQLite database
from pathlib import Path      # safe file paths

# ---------------------------------------------------------------------------
# 1. SETTINGS
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent       # project root folder
DB_PATH = ROOT / "data" / "pharmacy.db"             # database created by clean_data.py

# In these routes "GM" / "G" in the name is a drug STRENGTH (e.g. "1 GM tablet").
# In every other route (creams, gels...) "30 GM" is the TUBE SIZE, i.e. the pack.
GRAM_IS_STRENGTH_ROUTES = {"ORAL.SOLID", "INJECTION", "EFF"}

# ---------------------------------------------------------------------------
# 2. REGULAR EXPRESSIONS (compiled once, reused for every row)
# ---------------------------------------------------------------------------

# "250 000 I.U." -> "250000 I.U."  (a space used as thousands separator)
RE_SPACE_THOUSANDS = re.compile(r"(\d+) (\d{3})(?= ?(?:I\.?U|M\.?I\.?U))")

# "250,000" -> "250000"  (comma as thousands separator)
RE_COMMA_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3})")

# Shorthand like "5/5 MG" or "500/125 MG" -> expanded to "5MG/5MG" / "500MG/125MG"
RE_SHORTHAND = re.compile(
    r"(\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)+)\s*(MG|MCG|GM|G)(?![A-Z])"
)

# One strength token, e.g. "625 MG", "1GM", "400 I.U.", "1%", "457MG/5ML", "10MG/ML"
#   group 1 = number, group 2 = unit,
#   group 3 = optional "per" amount (e.g. the 5 in /5ML), group 4 = optional "per" unit
RE_STRENGTH = re.compile(
    r"(\d+(?:\.\d+)?)\s*"                                    # the number
    r"(M\.I\.U\.?|MIU|MCG|MG|GM|G|I\.U\.?|IU|%)"             # the unit (longer ones first!)
    r"(?![A-Z])"                                             # unit must not be followed by a letter
    r"(?:\s*/\s*(\d+(?:\.\d+)?)?\s*(ML|GM|G)(?![A-Z]))?"     # optional "/5ML", "/ML", "/100GM"
)

# Pack with a count: "14 F.C.TABS.", "20 EXTENDED RELEASE F.C. TABS.", "12 PWD. ORAL SUSP. SACHETS"
RE_PACK_COUNT = re.compile(
    r"(\d+)\s*(?:[A-Z\.\-]+\s+){0,3}?[A-Z\.]*?"
    r"(TAB|CAP|AMP|VIAL|SACHET|SUPP|PIECE|LOZENGE|PATCH|SOFTGEL|STRIP|SYRINGE|PEN)S?(?![A-Z])"
)

# Pack with a volume/weight: "70 ML", "30 GM"
RE_PACK_VOLUME = re.compile(r"(\d+(?:\.\d+)?)\s*(ML|GM|G|L)(?![A-Z])")

# Modified-release markers (NOT interchangeable with normal tablets!)
RE_MODIFIED = re.compile(
    r"(?<![A-Z])(XR|XL|SR|MR|ER|CR|RETARD|DEPOT|PROLONGED|EXTENDED|SUSTAINED|MODIFIED|"
    r"CONTROLLED|X\.R\.?|S\.R\.?|M\.R\.?|E\.R\.?)(?![A-Z])"
)
RE_ENTERIC = re.compile(r"ENTERIC|(?<![A-Z])E\.C\.|DELAYED|GASTRO[- ]?RESIST")
RE_CHEWABLE = re.compile(r"CHEWABLE|(?<![A-Z])CHEW(?![A-Z])")
RE_DISPERSIBLE = re.compile(r"DISPERSIBLE|ORALLY DIS|(?<![A-Z])DISP(?![A-Z])|(?<![A-Z])ODT(?![A-Z])|MELT")

# Base dosage form: checked in this order, first match wins.
FORM_KEYWORDS = [
    ("SUSP",    r"SUSP"),                    # suspensions (also "PD. FOR ORAL SUSP.")
    ("SYRUP",   r"SYRUP|SYP\b|SYR\b|ELIXIR"),
    ("DROPS",   r"DROPS"),
    ("SOLUTION", r"SOLUTION|SOLN|LOTION"),
    ("SACHET",  r"SACHET"),
    ("SUPP",    r"SUPP"),
    ("PREFILLED", r"PREFILLED|PEN\b|SYRINGE|CARTRIDGE|PFS"),
    ("VIAL",    r"VIAL"),
    ("AMP",     r"AMP"),
    ("INFUSION", r"INFUSION|(?<![A-Z])INF(?![A-Z])"),   # I.V. infusion bags/bottles
    ("TAB",     r"TAB|CAPLET|LOZENGE"),
    ("CAP",     r"CAP"),
    ("CREAM",   r"CREAM"),
    ("OINT",    r"OINT"),
    ("GEL",     r"GEL"),
    ("SPRAY",   r"SPRAY"),
]


# ---------------------------------------------------------------------------
# 3. HELPER FUNCTIONS
# ---------------------------------------------------------------------------

def fmt(number):
    """Format a number without useless zeros: 1000.0 -> '1000', 62.5 -> '62.5'."""
    number = round(number, 4)                              # avoid ugly float noise
    return str(int(number)) if number == int(number) else str(number)


def canonical_strength(value, unit, per_value, per_unit):
    """
    Convert one strength token to one standard text, so different spellings match:
      1 GM        -> '1000MG'
      457 MG/5 ML -> '91.4MG/ML'   (always 'per 1 ML' or 'per 1 G')
      1.5 M.I.U.  -> '1500000IU'
    """
    value = float(value)
    unit = unit.replace(".", "")                           # 'I.U.' -> 'IU', 'M.I.U.' -> 'MIU'
    if unit in ("GM", "G"):                                # grams -> milligrams
        value, unit = value * 1000, "MG"
    elif unit == "MIU":                                    # million IU -> IU
        value, unit = value * 1_000_000, "IU"
    if per_unit:                                           # it is a concentration (X per ML / per G)
        per_unit = "G" if per_unit == "GM" else per_unit   # 'GM' -> 'G'
        divisor = float(per_value) if per_value else 1.0   # '/ML' means per 1 ML
        return f"{fmt(value / divisor)}{unit}/{per_unit}"  # e.g. '91.4MG/ML'
    return f"{fmt(value)}{unit}"                           # plain strength, e.g. '625MG', '1%'


def expand_shorthand(match):
    """'5/5 MG' -> '5MG/5MG' so each number gets its unit."""
    numbers = [n.strip() for n in match.group(1).split("/")]
    unit = match.group(2)
    return "/".join(f"{n}{unit}" for n in numbers) + " "


def detect_form(text):
    """Return the dosage form such as 'TAB', 'CAP_MR', 'SUSP' or None if unknown."""
    base = None
    for form, pattern in FORM_KEYWORDS:                    # try each keyword in order
        if re.search(pattern, text):
            base = form
            break
    if base is None:
        return None                                        # unknown form -> not safe to compare
    if RE_MODIFIED.search(text):                           # extended / sustained release
        base += "_MR"
    elif RE_ENTERIC.search(text):                          # enteric coated / delayed release
        base += "_EC"
    elif RE_CHEWABLE.search(text):                         # chewable
        base += "_CHEW"
    elif RE_DISPERSIBLE.search(text):                      # dispersible / orally disintegrating
        base += "_DISP"
    return base


# ---------------------------------------------------------------------------
# 4. THE MAIN FUNCTION
# ---------------------------------------------------------------------------

def parse_strength(name, route):
    """
    Parse a drug name. Returns a dict: {"strength", "pack", "form", "parse_ok"}.
    parse_ok is 1 only when BOTH strength and form were found.
    """
    text = name.upper()                                    # same letter case everywhere
    text = RE_SPACE_THOUSANDS.sub(r"\1\2", text)           # '250 000 I.U.' -> '250000 I.U.'
    text = RE_COMMA_THOUSANDS.sub("", text)                # '250,000' -> '250000'
    text = RE_SHORTHAND.sub(expand_shorthand, text)        # '5/5 MG' -> '5MG/5MG'

    gram_is_strength = route in GRAM_IS_STRENGTH_ROUTES    # see settings above
    strengths = []                                         # canonical strengths found, in order
    remainder = text                                       # text left after removing strengths

    for m in list(RE_STRENGTH.finditer(text)):             # look at every strength-like token
        value, unit, per_value, per_unit = m.groups()
        if unit in ("GM", "G") and not gram_is_strength:   # tube size, not a strength -> skip
            continue
        strengths.append(canonical_strength(value, unit, per_value, per_unit))
        remainder = remainder.replace(m.group(0), " ", 1)  # remove it so it is not read as a pack

    strength = "+".join(strengths) if strengths else None  # e.g. '1000MG+125MG'

    pack = None                                            # pack size text, e.g. '14 TAB' or '70 ML'
    m = RE_PACK_COUNT.search(remainder)                    # first try "14 TABS" style
    if m:
        pack = f"{m.group(1)} {m.group(2)}"
    else:
        volumes = RE_PACK_VOLUME.findall(remainder)        # then "70 ML" style (take the last one)
        if volumes:
            amount, unit = volumes[-1]
            pack = f"{amount} {'G' if unit == 'GM' else unit}"

    form = detect_form(text)                               # TAB, CAP, SUSP, VIAL, ... or None

    return {
        "strength": strength,
        "pack": pack,
        "form": form,
        "parse_ok": 1 if (strength and form) else 0,       # 1 = safe to use for matching
    }


# ---------------------------------------------------------------------------
# 5. SCRIPT MODE: add the columns to the drugs table
# ---------------------------------------------------------------------------

def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    existing = [row[1] for row in cur.execute("PRAGMA table_info(drugs)")]   # current column names
    for column, sql_type in [("strength", "TEXT"), ("pack", "TEXT"),
                             ("form", "TEXT"), ("parse_ok", "INTEGER")]:
        if column not in existing:                          # add each column only once
            cur.execute(f"ALTER TABLE drugs ADD COLUMN {column} {sql_type}")

    rows = cur.execute("SELECT id, name_en, route FROM drugs").fetchall()
    updates = []                                            # (strength, pack, form, parse_ok, id)
    for drug_id, name_en, route in rows:
        r = parse_strength(name_en, route)
        updates.append((r["strength"], r["pack"], r["form"], r["parse_ok"], drug_id))

    cur.executemany(
        "UPDATE drugs SET strength=?, pack=?, form=?, parse_ok=? WHERE id=?", updates
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_drugs_match "
                "ON drugs(ingredient_key, route, strength, form)")   # speeds up find_alternatives
    conn.commit()

    # --- report (keep it for your results/limitations slide) ---
    total = len(rows)
    ok = cur.execute("SELECT COUNT(*) FROM drugs WHERE parse_ok=1").fetchone()[0]
    no_strength = cur.execute("SELECT COUNT(*) FROM drugs WHERE strength IS NULL").fetchone()[0]
    no_form = cur.execute("SELECT COUNT(*) FROM drugs WHERE form IS NULL").fetchone()[0]
    print("=== PARSE REPORT ===")
    print(f"Total drugs      : {total}")
    print(f"parse_ok = 1     : {ok} ({ok / total:.1%})")
    print(f"No strength found: {no_strength}")
    print(f"No form found    : {no_form}")
    conn.close()


if __name__ == "__main__":                                  # runs only when executed as a script
    main()

"""The bioprocess knowledge graph: schema, seed data, and the seeding routine.

The graph encodes the four-chamber shear-flow reactor as a property graph:

    Feedstock --HYDROLYSES_TO{yield}--> Intermediate(VFA "currency")
    Intermediate --FEEDS{affinity}--> Consortium
    Consortium --PRODUCES{yield}--> Product
    Consortium --HOSTED_IN--> Chamber
    Chamber --MAINTAINED_BY--> Condition
    Sensor --MEASURES--> Intermediate

The whole point of the reactor: messy brewery/coffee waste is hydrolysed into a
shared pool of volatile fatty acids (VFAs) - the "currency" - in the acidogenesis
chamber, and three specialist chambers each convert that currency into a different
high-value product. A live VFA fingerprint plus product prices decide how the shear
boundaries route currency between chambers (see routing.py).

Numbers here are plausible order-of-magnitude values for a hackathon mockup, not
literature-calibrated parameters.
"""

from __future__ import annotations

# --- Node tables ------------------------------------------------------------

# Feedstocks. `fingerprint` is a stylised 4-channel intake electrochemical
# signature: [redox_peak, conductivity, lipid_index, polyphenol_index], each 0..1.
# This is what an inline voltammetric sensor would report at intake, and what the
# vector-search analogue in routing.py matches against.
FEEDSTOCKS = [
    # name,           sugar lipid protein nitrogen  fingerprint
    ("BSG",           0.55, 0.07, 0.25,   0.20,     [0.60, 0.50, 0.10, 0.20]),
    ("SCG",           0.30, 0.16, 0.13,   0.10,     [0.40, 0.30, 0.80, 0.70]),
    ("YeastSlurry",   0.20, 0.05, 0.45,   0.55,     [0.70, 0.80, 0.10, 0.10]),
    ("OatMilkWaste",  0.50, 0.10, 0.10,   0.08,     [0.50, 0.40, 0.20, 0.10]),
]

# The shared VFA currency.
INTERMEDIATES = ["Acetate", "Propionate", "Butyrate"]

# High-value outputs and their indicative market price (GBP / kg).
PRODUCTS = [
    ("PHA",          5.0),
    ("Biosurfactant", 15.0),
    ("SCP",          1.2),
    ("Biogas",       0.3),
]

# Reactor chambers. C0 makes the currency; C1..C3 spend it; methanogenesis is the
# fallback that at least extracts energy value from otherwise-unworkable currency.
CHAMBERS = [
    ("C0_Acidogenesis",    "produce_vfa_currency"),
    ("C1_PHA",             "accumulate_pha"),
    ("C2_Biosurfactant",   "secrete_rhamnolipid"),
    ("C3_Biomass",         "grow_scp"),
    ("C4_Methanogenesis",  "fallback_biogas"),
]

# Operating regime maintained in each chamber.
CONDITIONS = [
    # chamber,            o2,            ph,  cn_ratio note
    ("C0_Acidogenesis",   "anaerobic",   5.5, "high"),
    ("C1_PHA",            "aerobic",     7.0, "very_high"),   # N-limited feast/famine
    ("C2_Biosurfactant",  "microaerobic",6.8, "high"),
    ("C3_Biomass",        "aerobic",     7.0, "balanced"),
    ("C4_Methanogenesis", "anaerobic",   7.4, "low"),
]

# Microbial consortia: which chamber hosts them, what they make, yield (g product
# per g VFA consumed), and their per-VFA affinity (how readily they take up each
# currency species).
CONSORTIA = [
    # name,                 chamber,             product,         yield  aff_acetate aff_propionate aff_butyrate
    ("Cupriavidus",         "C1_PHA",            "PHA",           0.40,  0.30,       0.60,          0.90),
    ("Pseudomonas",         "C2_Biosurfactant",  "Biosurfactant", 0.15,  0.50,       0.30,          0.40),
    ("YeastConsortium",     "C3_Biomass",        "SCP",           0.50,  0.60,       0.60,          0.50),
    ("Methanogens",         "C4_Methanogenesis", "Biogas",        0.25,  0.40,       0.40,          0.40),
]

# Carbon flux split when each feedstock is hydrolysed in the acidogenesis chamber
# (fractions sum to ~1 across the three VFAs).
HYDROLYSIS_YIELDS = {
    "BSG":          {"Acetate": 0.50, "Propionate": 0.15, "Butyrate": 0.35},
    "SCG":          {"Acetate": 0.40, "Propionate": 0.15, "Butyrate": 0.45},
    "YeastSlurry":  {"Acetate": 0.60, "Propionate": 0.30, "Butyrate": 0.10},
    "OatMilkWaste": {"Acetate": 0.55, "Propionate": 0.15, "Butyrate": 0.30},
}

# Inline sensors and the currency species they resolve.
SENSORS = [
    ("S_VFA_FSCV",  ["Acetate", "Propionate", "Butyrate"]),  # fast-scan voltammetry
]


def _props(d: dict) -> str:
    """Render a dict as a Cypher property map literal."""
    parts = []
    for k, v in d.items():
        if isinstance(v, str):
            parts.append(f"{k}:'{v}'")
        elif isinstance(v, list):
            parts.append(f"{k}:'{','.join(map(str, v))}'")  # stored as CSV string
        else:
            parts.append(f"{k}:{v}")
    return "{" + ", ".join(parts) + "}"


def seed_graph(db) -> None:
    """Populate the graph from the tables above (idempotent).

    Nodes are created in one commit, edges in later commits, because a node
    created in a change is not visible to a MATCH in that same change.
    """
    db.clear()

    # --- commit 1: all nodes ---------------------------------------------
    node_qs = []
    for name, sugar, lipid, protein, nitrogen, fp in FEEDSTOCKS:
        node_qs.append(
            "CREATE (n:Feedstock " + _props({
                "name": name, "sugar": sugar, "lipid": lipid,
                "protein": protein, "nitrogen": nitrogen, "fingerprint": fp,
            }) + ")"
        )
    for name in INTERMEDIATES:
        node_qs.append(f"CREATE (n:Intermediate {{name:'{name}'}})")
    for name, price in PRODUCTS:
        node_qs.append(f"CREATE (n:Product {{name:'{name}', price:{price}}})")
    for name, role in CHAMBERS:
        node_qs.append(f"CREATE (n:Chamber {{name:'{name}', role:'{role}', shear_open:0.5}})")
    for chamber, o2, ph, cn in CONDITIONS:
        node_qs.append(
            "CREATE (n:Condition " + _props({
                "chamber": chamber, "o2": o2, "ph": ph, "cn": cn,
            }) + ")"
        )
    for name, chamber, product, yld, a_ac, a_pr, a_bu in CONSORTIA:
        node_qs.append(
            "CREATE (n:Consortium " + _props({
                "name": name, "chamber": chamber, "product": product, "yield": yld,
            }) + ")"
        )
    for name, _ in SENSORS:
        node_qs.append(f"CREATE (n:Sensor {{name:'{name}'}})")
    db.commit(node_qs)

    # --- commit 2: hydrolysis edges (Feedstock -> VFA) -------------------
    edge_qs = []
    for feedstock, yields in HYDROLYSIS_YIELDS.items():
        for vfa, y in yields.items():
            edge_qs.append(
                f"MATCH (f:Feedstock {{name:'{feedstock}'}}), (v:Intermediate {{name:'{vfa}'}}) "
                f"CREATE (f)-[:HYDROLYSES_TO {{yield:{y}}}]->(v)"
            )
    db.commit(edge_qs)

    # --- commit 3: feeding edges (VFA -> Consortium, with affinity) ------
    feed_qs = []
    for name, chamber, product, yld, a_ac, a_pr, a_bu in CONSORTIA:
        for vfa, aff in (("Acetate", a_ac), ("Propionate", a_pr), ("Butyrate", a_bu)):
            feed_qs.append(
                f"MATCH (v:Intermediate {{name:'{vfa}'}}), (c:Consortium {{name:'{name}'}}) "
                f"CREATE (v)-[:FEEDS {{affinity:{aff}}}]->(c)"
            )
    db.commit(feed_qs)

    # --- commit 4: production, hosting, condition, sensing edges ---------
    rel_qs = []
    for name, chamber, product, yld, *_ in CONSORTIA:
        rel_qs.append(
            f"MATCH (c:Consortium {{name:'{name}'}}), (p:Product {{name:'{product}'}}) "
            f"CREATE (c)-[:PRODUCES {{yield:{yld}}}]->(p)"
        )
        rel_qs.append(
            f"MATCH (c:Consortium {{name:'{name}'}}), (ch:Chamber {{name:'{chamber}'}}) "
            f"CREATE (c)-[:HOSTED_IN]->(ch)"
        )
    for chamber, *_ in CONDITIONS:
        rel_qs.append(
            f"MATCH (ch:Chamber {{name:'{chamber}'}}), (cond:Condition {{chamber:'{chamber}'}}) "
            f"CREATE (ch)-[:MAINTAINED_BY]->(cond)"
        )
    for sensor, species in SENSORS:
        for vfa in species:
            rel_qs.append(
                f"MATCH (s:Sensor {{name:'{sensor}'}}), (v:Intermediate {{name:'{vfa}'}}) "
                f"CREATE (s)-[:MEASURES]->(v)"
            )
    db.commit(rel_qs)

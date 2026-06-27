"""Smoke tests for the three pillars. Requires turingdb (Linux/macOS).

Run:  python -m pytest -q     (or simply: python tests/test_pillars.py)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from bioreactor import Database, seed_graph, queries, routing, scenarios


_DB = None


def _db():
    # one embedded engine per process; reseed it fresh for each test
    global _DB
    if _DB is None:
        _DB = Database(graph="bioprocess_test")
    seed_graph(_DB)
    return _DB


def test_seed_node_counts():
    db = _db()
    labels = db.read("MATCH (n) RETURN labels(n)").iloc[:, 0].value_counts()
    assert labels["Feedstock"] == 4
    assert labels["Product"] == 4
    assert labels["Consortium"] == 4
    assert labels["Intermediate"] == 3


def test_pillar1_routes_are_not_duplicated():
    db = _db()
    routes = queries.metabolic_routes(db, feedstock="SCG")
    # 3 VFAs x 4 consortia, exactly once each (no comma-join over-count)
    assert len(routes) == 12
    assert len(routes.drop_duplicates()) == 12
    top = queries.reachable_products(db, "SCG").iloc[0]
    assert top["product"] == "PHA"  # butyrate-favoured route wins for coffee


def test_pillar2_butyrate_pool_favours_pha():
    db = _db()
    nn = routing.identify_feedstock(db, [0.42, 0.33, 0.78, 0.66])
    assert nn.iloc[0]["feedstock"] == "SCG"  # lipid/polyphenol-rich -> coffee

    decision = routing.route_currency(db, {"Acetate": 4.0, "Propionate": 1.0, "Butyrate": 6.0})
    assert decision.iloc[0]["chamber"] == "C1_PHA"
    assert decision.iloc[0]["shear_open"] == 1.0


def test_pillar3_branches_are_isolated_from_main():
    db = _db()
    pool = {"Acetate": 4.0, "Propionate": 1.0, "Butyrate": 6.0}
    pha = scenarios.make_scenario(db, "pha", {
        "C1_PHA": 1.0, "C2_Biosurfactant": 0.3, "C3_Biomass": 0.3, "C4_Methanogenesis": 0.1})
    surf = scenarios.make_scenario(db, "surf", {
        "C1_PHA": 0.3, "C2_Biosurfactant": 1.0, "C3_Biomass": 0.3, "C4_Methanogenesis": 0.1})
    table = scenarios.compare(
        db, {"main": "main", "pha": pha, "surf": surf}, pool)

    # main is untouched (all chambers still at baseline 0.5)
    main_shear = db.read("MATCH (ch:Chamber) RETURN ch.shear_open").iloc[:, 0]
    assert set(round(float(x), 3) for x in main_shear) == {0.5}
    # branches really do shift the revenue mix
    assert table.loc["PHA", "pha"] > table.loc["PHA", "main"]
    assert table.loc["Biosurfactant", "surf"] > table.loc["Biosurfactant", "main"]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS  {name}")
    print("all tests passed")

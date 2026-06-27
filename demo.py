"""End-to-end demo: a bioprocess knowledge graph in TuringDB driving the
four-chamber shear-flow bioreactor.

Run:  python demo.py

It walks the three capabilities that map onto the three pitch pillars:

  Pillar 1  multi-hop metabolic routing      (TuringDB's fast graph traversal)
  Pillar 2  adaptive value-maximising control (live fingerprint -> shear routing)
  Pillar 3  versioned scenario comparison      (git-like branches/commits)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from bioreactor import Database, seed_graph, queries, routing, scenarios


def rule(title: str) -> None:
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def main() -> None:
    db = Database(graph="bioprocess")

    rule("Seeding bioprocess knowledge graph")
    seed_graph(db)
    labels = db.read("MATCH (n) RETURN labels(n)")
    counts = labels.iloc[:, 0].value_counts().rename_axis("label").reset_index(name="count")
    print(counts.to_string(index=False))

    # ------------------------------------------------------------------ #
    rule("PILLAR 1  Multi-hop metabolic routing  (what can SCG become?)")
    print("Path:  Feedstock -> VFA currency -> Consortium -> Product (+ Chamber)\n")
    routes = queries.metabolic_routes(db, feedstock="SCG")
    print(routes.to_string(index=False))
    print("\nReachable products from SCG, ranked by route value:")
    print(queries.reachable_products(db, "SCG").to_string(index=False))

    # ------------------------------------------------------------------ #
    rule("PILLAR 2  Adaptive control from live sensing")

    print("\n2a. Intake: identify feedstock from a live electrochemical fingerprint")
    live_fp = [0.42, 0.33, 0.78, 0.66]  # lipid/polyphenol-rich -> looks like coffee
    print(f"    live intake fingerprint = {live_fp}")
    nn = routing.identify_feedstock(db, live_fp)
    print(nn.to_string(index=False))
    print(f"    -> nearest match: {nn.iloc[0]['feedstock']}  "
          f"(prime its consortium / pre-set chamber regimes)")

    print("\n2b. In-reactor: route VFA currency from a live FSCV fingerprint")
    vfa_fp = {"Acetate": 4.0, "Propionate": 1.0, "Butyrate": 6.0}  # butyrate-rich
    print(f"    live VFA pool (g/L) = {vfa_fp}  (butyrate-rich -> favours PHA)")
    decision = routing.route_currency(db, vfa_fp)
    print(decision.to_string(index=False))
    best = decision.iloc[0]
    print(f"    -> open shear boundary to {best['chamber']} "
          f"(makes {best['product']}); throttle the rest")

    # ------------------------------------------------------------------ #
    rule("PILLAR 3  Versioned scenario comparison  (git-like branches)")
    vfa_pool = {"Acetate": 4.0, "Propionate": 1.0, "Butyrate": 6.0}

    pha = scenarios.make_scenario(db, "pha_priority", {
        "C1_PHA": 1.0, "C2_Biosurfactant": 0.3, "C3_Biomass": 0.3, "C4_Methanogenesis": 0.1,
    })
    surf = scenarios.make_scenario(db, "surfactant_priority", {
        "C1_PHA": 0.3, "C2_Biosurfactant": 1.0, "C3_Biomass": 0.3, "C4_Methanogenesis": 0.1,
    })
    print(f"created branch {pha} = 'pha_priority', branch {surf} = 'surfactant_priority'")
    print("(main is untouched: baseline shear_open = 0.5 everywhere)\n")

    print("Revenue (GBP) per product, same VFA pool, three strategies:")
    table = scenarios.compare(
        db,
        {"baseline(main)": "main", "pha_priority": pha, "surfactant_priority": surf},
        vfa_pool,
    )
    print(table.to_string())

    winner = table.loc["TOTAL"].idxmax()
    print(f"\n-> highest-value strategy for this pool: {winner}")
    print("   Each strategy is an auditable commit; the controller checks out the "
          "best one\n   and can diff/roll back at any time.")


if __name__ == "__main__":
    main()

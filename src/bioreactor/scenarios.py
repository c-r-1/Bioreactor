"""Pillar 3 - versioned scenario comparison.

Each operating strategy is a git-like branch off ``main``. A branch overrides the
``shear_open`` weights on the chambers (how the controller has decided to route the
VFA currency), commits that as an isolated change, and leaves ``main`` untouched.
We can then read each branch back, compute the resulting product mix and revenue,
and diff the strategies - an auditable record of "what if we ran it this way".
"""

from __future__ import annotations

import pandas as pd


def make_scenario(db, name: str, shear: dict[str, float]) -> int:
    """Create a scenario branch that sets chamber shear openings.

    Returns the change id, which acts as the branch handle for ``read``.
    """
    qs = [
        f"MATCH (ch:Chamber {{name:'{chamber}'}}) SET ch.shear_open = {open_frac}"
        for chamber, open_frac in shear.items()
    ]
    return db.branch(qs)


def evaluate(db, branch: int | str, vfa_pool: dict[str, float]) -> pd.DataFrame:
    """Compute product mix and revenue for a branch, given an available VFA pool.

    Currency routed to each chamber is proportional to its shear opening; revenue
    is that currency times production yield times product price.
    """
    q = (
        "MATCH (ch:Chamber)<-[:HOSTED_IN]-(c:Consortium)-[pr:PRODUCES]->(p:Product) "
        "RETURN ch.name, ch.shear_open, p.name, p.price, pr.yield"
    )
    df = db.read(q, on=branch)
    df.columns = ["chamber", "shear_open", "product", "price", "yield"]

    total_pool = float(sum(vfa_pool.values()))
    weight_sum = float(df["shear_open"].sum()) or 1.0
    df["currency"] = total_pool * df["shear_open"] / weight_sum
    df["product_kg"] = (df["currency"] * df["yield"]).round(3)
    df["revenue"] = (df["product_kg"] * df["price"]).round(2)
    return df[["chamber", "product", "shear_open", "product_kg", "price", "revenue"]]


def compare(
    db, scenarios: dict[str, int | str], vfa_pool: dict[str, float]
) -> pd.DataFrame:
    """Diff several branches side by side: revenue per product plus the total."""
    frames = {}
    for label, branch in scenarios.items():
        ev = evaluate(db, branch, vfa_pool).set_index("product")["revenue"]
        frames[label] = ev
    out = pd.DataFrame(frames).fillna(0.0)
    out.loc["TOTAL"] = out.sum()
    return out

"""Pillar 2 - the adaptive control loop.

Two decisions, both driven by live sensing and both backed by graph queries:

1. ``identify_feedstock`` - given a live intake electrochemical fingerprint, find
   the nearest known feedstock profile. This is the vector-search analogue: in
   production it is a nearest-neighbour lookup in TuringDB's Faiss-backed vector
   index; here we pull the stored fingerprints from the graph and do the
   Euclidean nearest-neighbour in numpy so the logic is fully inspectable.

2. ``route_currency`` - given a live VFA fingerprint (acetate/propionate/butyrate
   concentrations measured by the FSCV sensor) and current product prices, score
   every consumer chamber by the value it could extract, and turn those scores
   into shear-boundary openings. High score -> open the boundary and route
   currency to that chamber; low score -> hold it closed.

The chamber value model: for a consortium with per-VFA affinity a_i, production
yield Y and product price P, fed a currency pool with concentrations c_i,

    value = P * Y * sum_i (a_i * c_i)

i.e. price times how much product it makes from the currency it can actually take
up. All the affinities, yields and prices come from the knowledge graph.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

VFA_ORDER = ["Acetate", "Propionate", "Butyrate"]


def identify_feedstock(db, live_fingerprint: list[float]) -> pd.DataFrame:
    """Rank known feedstocks by distance to a live intake fingerprint."""
    df = db.read("MATCH (f:Feedstock) RETURN f.name, f.fingerprint")
    df.columns = ["feedstock", "fingerprint"]
    live = np.asarray(live_fingerprint, dtype=float)
    rows = []
    for _, r in df.iterrows():
        stored = np.asarray([float(x) for x in r["fingerprint"].split(",")])
        dist = float(np.linalg.norm(stored - live))
        rows.append((r["feedstock"], round(dist, 4)))
    out = pd.DataFrame(rows, columns=["feedstock", "distance"])
    return out.sort_values("distance").reset_index(drop=True)


def chamber_values(db, vfa_fingerprint: dict[str, float]) -> pd.DataFrame:
    """Score each consumer chamber by the value it can extract from the pool.

    `vfa_fingerprint` maps VFA name -> concentration (g/L), as the FSCV sensor
    would report it.
    """
    q = (
        "MATCH (v:Intermediate)-[fe:FEEDS]->(c:Consortium)-[pr:PRODUCES]->(p:Product) "
        "RETURN c.chamber, c.name, p.name, p.price, v.name, fe.affinity, pr.yield"
    )
    df = db.read(q)
    df.columns = ["chamber", "consortium", "product", "price", "vfa", "affinity", "yield"]

    df["conc"] = df["vfa"].map(vfa_fingerprint).fillna(0.0)
    df["uptake"] = df["affinity"] * df["conc"]

    grouped = df.groupby(
        ["chamber", "consortium", "product", "price", "yield"], as_index=False
    )["uptake"].sum()
    grouped["value"] = grouped["price"] * grouped["yield"] * grouped["uptake"]
    return grouped.sort_values("value", ascending=False).reset_index(drop=True)


def route_currency(
    db, vfa_fingerprint: dict[str, float], floor: float = 0.05
) -> pd.DataFrame:
    """Turn chamber value scores into shear-boundary openings (0..1).

    Openings are the value scores normalised to the most valuable chamber, with a
    small floor so no chamber is fully starved (keeps every community alive).
    """
    vals = chamber_values(db, vfa_fingerprint)
    top = vals["value"].max()
    if top <= 0:
        vals["shear_open"] = floor
    else:
        vals["shear_open"] = (vals["value"] / top).clip(lower=floor).round(3)
    return vals[["chamber", "product", "value", "shear_open"]]

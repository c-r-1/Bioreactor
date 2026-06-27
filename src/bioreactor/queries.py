"""Pillar 1 - multi-hop metabolic routing.

This is the traversal that TuringDB is built to be fast at: walk
Feedstock -> VFA -> Consortium -> Product (plus the Consortium -> Chamber hop)
to answer "what can I make from this waste, via which intermediate, in which
chamber, and what is it worth?".
"""

from __future__ import annotations

import pandas as pd


def metabolic_routes(db, feedstock: str | None = None) -> pd.DataFrame:
    """All product routes, optionally restricted to one feedstock.

    Returns one row per (feedstock, vfa, consortium, chamber, product) path with
    the hydrolysis yield, uptake affinity, production yield and product price.
    """
    where = f"WHERE f.name = '{feedstock}' " if feedstock else ""
    # Linear 4-hop traversal Feedstock -> VFA -> Consortium -> Product. The
    # hosting chamber is read from the consortium's `chamber` property rather than
    # a comma-joined (c)-[:HOSTED_IN]->(ch) pattern, which over-counts rows in this
    # Cypher subset.
    q = (
        "MATCH (f:Feedstock)-[h:HYDROLYSES_TO]->(v:Intermediate)"
        "-[fe:FEEDS]->(c:Consortium)-[pr:PRODUCES]->(p:Product) "
        + where +
        "RETURN f.name, v.name, c.name, c.chamber, p.name, p.price, "
        "h.yield, fe.affinity, pr.yield"
    )
    df = db.read(q)
    df.columns = [
        "feedstock", "vfa", "consortium", "chamber",
        "product", "price", "hydrolysis_yield", "affinity", "production_yield",
    ]
    return df


def reachable_products(db, feedstock: str) -> pd.DataFrame:
    """Which products are reachable from a feedstock, ranked by indicative value.

    `route_score` is a cheap path-value proxy: it multiplies the yields and
    affinity along the path by the product price, then sums across the VFA paths
    that reach each product.
    """
    routes = metabolic_routes(db, feedstock)
    routes = routes.copy()
    routes["route_score"] = (
        routes["hydrolysis_yield"]
        * routes["affinity"]
        * routes["production_yield"]
        * routes["price"]
    )
    out = (
        routes.groupby(["product", "chamber", "price"], as_index=False)["route_score"]
        .sum()
        .sort_values("route_score", ascending=False)
        .reset_index(drop=True)
    )
    return out

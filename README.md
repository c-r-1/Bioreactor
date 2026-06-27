# Bioreactor — adaptive four-chamber shear-flow reactor, backed by a TuringDB knowledge graph

A runnable mockup for a materials-science hackathon (Blue-Sky track: *adaptive
processes that turn inconsistent waste streams into high-value outputs*).

The reactor idea: brewery and coffee-shop waste is hydrolysed into a shared pool
of **volatile fatty acids (VFAs) — the "currency"** — in an acidogenesis chamber.
Three specialist chambers each spend that currency on a different high-value
product. The chambers are kept apart not by physical membranes (which foul
instantly in dirty feedstock) but by **shear-flow boundaries** whose openness the
controller dials in real time. Sensing decides how to route the currency to
maximise output value at all times.

This repository models that reactor as a **property graph in
[TuringDB](https://pypi.org/project/turingdb/)** — an in-memory, columnar graph
database with git-like versioning — and uses real graph queries to drive the
three things the pitch claims.

```
                     intake sensing (electrochemical fingerprint)
                                    │
        brewery + coffee waste ─────▼─────────────────────────────┐
                                                                   │
   ┌────────────────────────  C0  Acidogenesis  ──────────────────┘
   │   hydrolyses feedstock → VFA currency (acetate/propionate/butyrate)
   │                         │ shear boundaries (openness = control knob)
   │      ┌──────────────────┼───────────────────┬───────────────────┐
   ▼      ▼                  ▼                   ▼                   ▼
 C1 PHA            C2 Biosurfactant         C3 Biomass        C4 Methanogenesis
 (Cupriavidus)     (Pseudomonas)            (Yeast → SCP)     (fallback → biogas)
```

See [`docs/four_chamber_reactor.html`](docs/four_chamber_reactor.html) for the
schematic.

## Why a graph database, and why TuringDB

The reactor *is* a graph (feedstocks → intermediates → organisms → products →
chambers). Three TuringDB capabilities map almost one-to-one onto three pitch
pillars:

| TuringDB capability        | Used here for                                                                |
|----------------------------|------------------------------------------------------------------------------|
| Fast multi-hop traversal   | **Metabolic routing** — "what can this waste become, via which intermediate, in which chamber, and what's it worth?" |
| Git-like commits/branches  | **Scenario comparison** — each routing strategy is a branch you can evaluate, diff and roll back |
| Vector search (Faiss)      | **Intake matching** — embed a live electrochemical fingerprint, find the nearest known feedstock profile |

> The vector-search step is implemented here as an explicit nearest-neighbour in
> numpy over fingerprints stored in the graph, so the logic is fully inspectable.
> In production this is a lookup in TuringDB's Faiss-backed vector index — the
> data model is identical.

## The graph schema

```
Feedstock  --HYDROLYSES_TO {yield}-->  Intermediate (VFA currency)
Intermediate  --FEEDS {affinity}-->    Consortium
Consortium  --PRODUCES {yield}-->      Product
Consortium  --HOSTED_IN-->             Chamber       (Consortium also stores chamber as a property)
Chamber     --MAINTAINED_BY-->         Condition     (O2 / pH / C:N regime)
Sensor      --MEASURES-->              Intermediate
```

Nodes and seed data live in [`src/bioreactor/model.py`](src/bioreactor/model.py);
the numbers are plausible order-of-magnitude values for a mockup, not
literature-calibrated parameters.

## Requirements

- **Python 3.10–3.14**
- **OS: Linux (x86_64/aarch64) or macOS (Apple Silicon).**
  TuringDB ships no Windows wheel, so `pip install turingdb` fails on native
  Windows with *"Could not find a version that satisfies the requirement"*.
  On Windows, run inside **WSL2** (Ubuntu) — see below.

### Install

```bash
python -m pip install -r requirements.txt
```

### Windows users (WSL2)

```powershell
wsl --install -d Ubuntu        # one-time, then reopen the Ubuntu terminal
```
```bash
# inside Ubuntu:
sudo apt update && sudo apt install -y python3-pip
python3 -m pip install -r requirements.txt
python3 demo.py
```

## Run

```bash
python demo.py
```

This seeds the graph and walks all three pillars. Verified output:

```
PILLAR 1  Multi-hop metabolic routing  (what can SCG become?)
Reachable products from SCG, ranked by route value:
      product           chamber  price  route_score
          PHA            C1_PHA    5.0      1.23000
Biosurfactant  C2_Biosurfactant   15.0      0.95625
          SCP        C3_Biomass    1.2      0.33300
       Biogas C4_Methanogenesis    0.3      0.03000

PILLAR 2  Adaptive control from live sensing
2a. intake fingerprint [0.42, 0.33, 0.78, 0.66]  ->  nearest feedstock: SCG (0.057)
2b. live VFA pool {Acetate:4, Propionate:1, Butyrate:6}  (butyrate-rich)
          chamber       product  value  shear_open
           C1_PHA           PHA 14.400       1.000   <- open this boundary
 C2_Biosurfactant Biosurfactant 10.575       0.734
       C3_Biomass           SCP  3.600       0.250
C4_Methanogenesis        Biogas  0.330       0.050

PILLAR 3  Versioned scenario comparison  (git-like branches)
Revenue (GBP) per product, same VFA pool, three strategies:
               baseline(main)  pha_priority  surfactant_priority
Biogas                   0.21          0.05                 0.05
SCP                      1.65          1.17                 1.17
Biosurfactant            6.18          4.36                14.56
PHA                      5.50         12.94                 3.88
TOTAL                   13.54         18.52                19.66
-> highest-value strategy for this pool: surfactant_priority
```

## Project layout

```
demo.py                     end-to-end walkthrough of the three pillars
src/bioreactor/
  db.py                     Database wrapper hiding TuringDB's change/commit ceremony
  model.py                  schema + seed data + seed_graph()
  queries.py                pillar 1 — multi-hop metabolic routing
  routing.py                pillar 2 — fingerprint matching + value-maximising shear routing
  scenarios.py              pillar 3 — versioned scenario branches + diff
docs/four_chamber_reactor.html   the reactor schematic
```

## How the code uses TuringDB

`db.py` wraps the git-like write ceremony
(`new_change → CREATE/SET → COMMIT → CHANGE SUBMIT → checkout main`) behind three
methods:

- `commit(queries)` — writes merged into `main` (a normal commit).
- `branch(queries)` — writes committed but **not** merged: a side branch, used for
  scenarios. Returns the change id used as the branch handle.
- `read(query, on)` — read against `main` or a branch.

Two quirks of the embedded Cypher subset (turingdb 1.34.0) the code works around,
both verified:

1. A node created in a change isn't visible to a `MATCH` later in the *same*
   change — so `seed_graph` creates nodes in one commit and edges in the next.
2. A comma-joined extra pattern (`…, (c)-[:HOSTED_IN]->(ch)`) over-counts rows, and
   `RETURN DISTINCT` isn't supported — so traversals stay linear and read the
   chamber from the consortium's stored property.

## Honest caveats (worth saying in the pitch)

- True Turing-style patterning needs the activator/inhibitor species to diffuse at
  very different rates — easy in a structured/immobilised medium, hard in a
  well-mixed broth. The shear-boundary design helps because the shear layer *is*
  the steep gradient.
- Maintaining stable shear boundaries gets harder at scale; this argues for a
  numbered-up array of small modules rather than one large vessel.
- Aeration (needed in the PHA chamber) fights shear separation; you'd want gentle
  membrane aeration, not a turbulent sparger.
- VFA speciation by electrochemistry in a complex broth is a genuine unsolved
  selectivity problem — the interesting research bit, not something to overclaim.

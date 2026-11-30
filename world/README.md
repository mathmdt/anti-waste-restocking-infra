# The Popote world: the city and the business, shared by every lab

Everything here is **synthetic and seeded**: the same files every time, no real person. The data
files are committed, so nobody needs to run the generators; they are here so you can read how the
world was made (and change it if you want to).

| File | What | Made by |
| --- | --- | --- |
| `data/city.json` | the map: 490 crossings (`nodes`: x, y, district), 956 roads (`edges`: from, to, minutes, kind, crosses the river), a river with 7 bridges (plus the ring road crossing it twice), 13 districts, 3 dark stores | `make_city.py` |
| `data/sim_routes.json` | shortest-path trees from each store (for the simulation only) | `make_city.py` |
| `data/customers.json` | 2,000 customers with a year of history: 33,364 orders (promised 30 min vs actual), 1,112 complaints | `make_customers.py` |
| `data/products.json` | 400 products in 10 categories, with tags (vegan, gluten-free, lactose-free, organic...) | `make_products.py` |
| `data/couriers.json` | 30 couriers, 10 per store, on bikes, e-bikes and e-scooters | `make_customers.py` |
| `churn/model.json` | the churn model (XGBoost, 100 trees of depth 3, 97 KB): **test AUC 0.845**, 0.15 to 0.3 ms per customer on one core | `train_churn.py` |
| `churn/MODEL_CARD.md`, `churn/metadata.json` | what the model predicts, on which data, how good, its limits | `train_churn.py` |
| `features.py` | legacy answers -> profile -> model features, and the segments (`new`, `loyal`, `regular`, `at_risk`, `lost`) | |
| `data_access.py` | the customers as the legacy order system shows them | |
| `db/01_schema.sql`, `db/02_seed.sql` | the database of lab 2 on (Postgres): the tables, then the seed from `data/customers.json`, run once on an empty volume | |
| `sim.py` | the simulation that animates the Control Room (orders, couriers, notifications) | |

Units: the map is 1000 x 700 units, 1 unit = 10 metres. Road times are in minutes for a scooter
(14 km/h in streets, 20 on avenues, 32 on the ring road). The world's "today" is **Fri 6 Nov 2026**.

Two customers are written by hand for the labs: **C-0007 Karim Haddad** (loyal) and **C-0042 Ines
Moreau** (a good customer until a 28-minute-late delivery and a complaint on 22 Sep: "at risk").
Ines never orders in the simulation, so the stale-profile experiment of lab 1 stays clean.

## How the labs use it

Every lab's `docker-compose.yml` mounts this folder read-only: `./world:/world:ro`. Python code adds
`/world` to its path and imports what it needs:

```python
sys.path.insert(0, "/world")
from features import FEATURES, build_profile, segment   # the same features as in training
```

The simulation runs inside the hub; other services read it through the hub's world API
(`http://hub:8000/api/sim/...`, see `CONTRACTS.md`, section 8).

## The simulation in one paragraph

Popote time runs 15 times faster than real time (`SIM_SPEED`). Customers who ordered a lot lately
order more; each order is packed in 4 to 10 minutes, waits for a free courier of its store, rides the
shortest path (with traffic: heavier from 18:00 to 21:59), and is late after 30 minutes. At midnight
the sim jumps to 11:00 the next day, so a lab never sits in an empty city. Live orders are `L-0001`...

## Rebuild (not needed for the labs)

```bash
python world/make_city.py && python world/make_products.py && python world/make_customers.py
# the model needs xgboost: train it in a container, nothing to install on the laptop
docker run --rm -v "$PWD/world:/world" -w /world python:3.12-slim-bookworm sh -c \
  "apt-get update -qq && apt-get install -y -qq libgomp1 && pip install -q -r requirements.txt && python train_churn.py"
```

The generators need only Python 3 (no package). `train_churn.py` needs `requirements.txt`
(xgboost-cpu, numpy) and runs on Linux (the macOS wheel needs `brew install libomp`).

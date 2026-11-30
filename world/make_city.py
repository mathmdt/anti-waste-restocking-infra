"""Make the Popote city: a Paris-like street graph, a river with bridges, districts and 3 dark stores.

Run (any Python 3, nothing to install):   python world/make_city.py
Writes world/data/city.json (the map: what everyone may read) and world/data/sim_routes.json
(the shortest-path trees from each store, used only by the simulation that animates the hub).

Seeded: the same files every time. Units: the map is 1000 x 700 units, 1 unit = 10 metres,
so the city is about 10 km by 7 km (Paris inside its ring road is about 11 km by 9 km).
North is up (small y), like on a paper map.
"""
import heapq
import json
import math
import random
from pathlib import Path

SEED = 2026
W, H = 1000, 700
CX, CY, RX, RY = 500, 350, 470, 320   # the city is an ellipse, a bit wobbly
STEP = 30                              # distance between two crossings on the street grid
RIVER_HALF_WIDTH = 10
DATA = Path(__file__).parent / "data"

# Scooter speeds in town (km/h). Streets are slow (traffic lights), the ring road is fast.
SPEED_KMH = {"street": 14, "avenue": 20, "ring": 32, "bridge": 14}

DISTRICTS = [  # name, centre x, centre y (north bank first, then south bank)
    ("Batignolles", 300, 150), ("Montmartre", 470, 95), ("La Villette", 690, 120),
    ("Belleville", 790, 240), ("Opera", 430, 220), ("Marais", 590, 270), ("Bastille", 720, 320),
    ("Passy", 150, 300),
    ("Grenelle", 210, 470), ("Montparnasse", 400, 530), ("Quartier Latin", 540, 420),
    ("Butte-aux-Cailles", 630, 570), ("Bercy", 820, 480),
]
STORES = [("S1", "Popote Batignolles", "Batignolles"), ("S2", "Popote Bastille", "Bastille"),
          ("S3", "Popote Montparnasse", "Montparnasse")]
BRIDGE_X = [130, 250, 370, 470, 560, 660, 790]   # where the bridges cross the river


def river_y(x):
    """The river's centre line: enters in the east, arcs north through the centre, leaves in the west."""
    return 330 + 0.00055 * (x - 470) ** 2 + 14 * math.sin(x / 85)


def north_of_river(x, y):
    return y < river_y(x)


def inside_city(x, y):
    angle = math.atan2(y - CY, x - CX)
    wobble = 1 + 0.04 * math.sin(3 * angle) + 0.03 * math.cos(5 * angle)
    return ((x - CX) / RX) ** 2 + ((y - CY) / RY) ** 2 <= wobble ** 2


def ring_radius(x, y):
    return math.sqrt(((x - CX) / RX) ** 2 + ((y - CY) / RY) ** 2)


def minutes(length_units, kind, rng):
    """Travel time of one road, in minutes: length / speed, plus a random share of red lights."""
    metres = length_units * 10
    per_minute = SPEED_KMH[kind] * 1000 / 60
    lights = {"street": 0.35, "avenue": 0.2, "ring": 0.08, "bridge": 0.15}[kind]
    return round(metres / per_minute * (1 + rng.uniform(0, lights)), 2)


def make_grid(rng):
    """Crossings on a jittered grid, inside the city and not in the river."""
    grid = {}
    for i in range(W // STEP + 1):
        for j in range(H // STEP + 1):
            x = STEP / 2 + i * STEP + rng.uniform(-8, 8)
            y = STEP / 2 + j * STEP + rng.uniform(-8, 8)
            if inside_city(x, y) and abs(y - river_y(x)) > RIVER_HALF_WIDTH + 6:
                grid[(i, j)] = (round(x, 1), round(y, 1))
    return grid


def make_roads(grid, rng):
    """Roads between neighbouring crossings. Roads over the river are kept only where a bridge is."""
    roads, crossing = {}, []
    for (i, j), (x, y) in grid.items():
        neighbours = [(i + 1, j), (i, j + 1)]
        if (i, j + 1) not in grid:   # the river leaves a gap: the crossing on the other bank is 2 cells down
            neighbours.append((i, j + 2))
        if rng.random() < 0.18:
            neighbours.append((i + 1, j + rng.choice([-1, 1])))
        for n in neighbours:
            if n not in grid:
                continue
            x2, y2 = grid[n]
            if north_of_river(x, y) != north_of_river(x2, y2):
                crossing.append(((i, j), n))
                continue
            avenue = (i == n[0] and i % 6 == 3) or (j == n[1] and j % 5 == 2)
            if not avenue and rng.random() < 0.07:   # a few dead ends and one-block parks
                continue
            roads[((i, j), n)] = "avenue" if avenue else "street"
    for bx in BRIDGE_X:   # the crossing road closest to each planned bridge becomes a bridge
        best = min(crossing, key=lambda e: abs((grid[e[0]][0] + grid[e[1]][0]) / 2 - bx))
        roads[best] = "bridge"
        crossing.remove(best)
    return roads


def make_ring(grid, slices=64):
    """The ring road: the outermost crossing in each slice of angle, joined in a loop.
    It crosses the river twice (east and west): two more bridges."""
    outer = {}
    for k, (x, y) in grid.items():
        s = int((math.atan2(y - CY, x - CX) + math.pi) / (2 * math.pi) * slices) % slices
        if s not in outer or ring_radius(x, y) > ring_radius(*grid[outer[s]]):
            outer[s] = k
    loop = [outer[s] for s in sorted(outer)]
    ring = {}
    for a, b in zip(loop, loop[1:] + loop[:1]):
        if a != b and math.dist(grid[a], grid[b]) < 3 * STEP:
            ring[(a, b)] = "ring"
    return ring


def largest_component(nodes, edges):
    adj = {n: [] for n in nodes}
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    best = set()
    seen = set()
    for start in nodes:
        if start in seen:
            continue
        comp, todo = {start}, [start]
        while todo:
            for m in adj[todo.pop()]:
                if m not in comp:
                    comp.add(m)
                    todo.append(m)
        seen |= comp
        if len(comp) > len(best):
            best = comp
    return best


def shortest_tree(n_nodes, edges, source):
    """Dijkstra from one store to every crossing: minutes and the previous crossing on the way."""
    adj = [[] for _ in range(n_nodes)]
    for a, b, mins, _kind, _bridge in edges:
        adj[a].append((b, mins))
        adj[b].append((a, mins))
    dist = [math.inf] * n_nodes
    parent = [-1] * n_nodes
    dist[source] = 0.0
    heap = [(0.0, source)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            if d + w < dist[v]:
                dist[v], parent[v] = d + w, u
                heapq.heappush(heap, (d + w, v))
    return [round(d, 2) for d in dist], parent


def main():
    rng = random.Random(SEED)
    grid = make_grid(rng)
    roads = make_roads(grid, rng)
    roads.update(make_ring(grid))
    keep = largest_component(list(grid), list(roads))
    keys = sorted(keep)
    index = {k: n for n, k in enumerate(keys)}

    def district_of(x, y):
        bank = north_of_river(x, y)
        same_bank = [d for d in range(len(DISTRICTS))
                     if north_of_river(DISTRICTS[d][1], DISTRICTS[d][2]) == bank]
        return min(same_bank, key=lambda d: math.dist((x, y), DISTRICTS[d][1:]))

    nodes = [[*grid[k], district_of(*grid[k])] for k in keys]
    edges = []
    for (a, b), kind in sorted(roads.items()):
        if a in keep and b in keep:
            length = math.dist(grid[a], grid[b])
            over_river = north_of_river(*grid[a]) != north_of_river(*grid[b])
            edges.append([index[a], index[b], minutes(length, kind, rng), kind, int(over_river)])

    names = [d[0] for d in DISTRICTS]
    stores = []
    for sid, name, district in STORES:
        d = names.index(district)
        node = min((n for n in range(len(nodes)) if nodes[n][2] == d),
                   key=lambda n: math.dist(nodes[n][:2], DISTRICTS[d][1:]))
        stores.append({"id": sid, "name": name, "district": district, "node": node,
                       "x": nodes[node][0], "y": nodes[node][1]})

    river = [[x, round(river_y(x), 1)] for x in range(-20, W + 21, 10)]
    city = {
        "name": "Popote city (Paris-like, synthetic)", "seed": SEED, "width": W, "height": H,
        "metres_per_unit": 10, "speeds_kmh": SPEED_KMH, "river_half_width": RIVER_HALF_WIDTH,
        "about": "nodes: [x, y, district index]; edges: [from, to, minutes, kind, crosses the river 0/1]",
        "districts": [{"name": n, "x": x, "y": y, "bank": "north" if north_of_river(x, y) else "south"}
                      for n, x, y in DISTRICTS],
        "stores": stores, "river": river, "nodes": nodes, "edges": edges,
    }
    trees = {}
    for s in stores:
        dist, parent = shortest_tree(len(nodes), edges, s["node"])
        trees[s["id"]] = {"dist": dist, "parent": parent}

    DATA.mkdir(exist_ok=True)
    (DATA / "city.json").write_text(json.dumps(city, separators=(",", ":")))
    (DATA / "sim_routes.json").write_text(json.dumps(
        {"about": "for each store: minutes to every node and the previous node on the shortest way (sim only)",
         "trees": trees}, separators=(",", ":")))
    kinds = {k: sum(e[3] == k for e in edges) for k in SPEED_KMH}
    print(f"city.json: {len(nodes)} crossings, {len(edges)} roads {kinds}, "
          f"{sum(e[4] for e in edges)} river crossings, {len(stores)} stores")
    for s in stores:
        far = max(trees[s['id']]['dist'])
        print(f"  {s['name']:22} node {s['node']:4}  farthest crossing {far:.1f} min")


if __name__ == "__main__":
    main()

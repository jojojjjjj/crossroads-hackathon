"""Persistent cartographic addresses. Derived records are independent of the research ledger."""
from collections import defaultdict
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from heapq import nsmallest
import json
import math
from pathlib import Path
import sqlite3

CONFIG = Path(__file__).resolve().with_name("city_layout_config")
CACHE = CONFIG.parents[1] / "workspace" / "city-placements.sqlite3"
PER_BLOCK = 12
# Clusters grow out from the local square; an occupied lot or street never moves.
BLOCKS = sorted(((x, y) for y in range(-2, 3) for x in range(-2, 3)),
                key=lambda cell: (cell[0]**2 + cell[1]**2, cell[1], cell[0]))
PAGE_GAP = 940


@lru_cache
def _read(name):
    return json.loads((CONFIG / name).read_text())


def _number(key):
    return int.from_bytes(sha256(key.encode()).digest()[:8], "big")


def _subject(paper):
    path = paper.get("topicPath") or []
    return path[0]["key"] if path else "_catalog"


def _domain_default(key, seq, domains):
    if key in domains:
        return domains[key]
    base = list(domains.values())[seq % len(domains)]
    return {**base, "x": 1550 + seq * 420, "y": 350}


def build_addresses(papers, stored, domains):
    """Return only the absent identities, retaining retired lots in occupied groups."""
    last_lot = {}
    ordinal = defaultdict(int)
    for domain, street, block, lot, _asset in stored.values():
        group = domain, street
        last_lot[group] = max((block, lot), last_lot.get(group, (-1, -1)))
        ordinal[domain] = max(ordinal[domain], block + 1)
    new = {}
    for p in sorted(papers, key=lambda p: (p.get("reviewStatus") != "reviewed", _subject(p), p["id"])):
        pid = p["id"]
        if pid in stored or pid in new:
            continue
        domain, street = p["branchKey"], _subject(p)
        group = domain, street
        prior = last_lot.get(group)
        if prior is not None and prior[1] < PER_BLOCK - 1:
            block, lot = prior[0], prior[1] + 1
        else:
            block, lot = ordinal[domain], 0
            ordinal[domain] += 1
        last_lot[group] = block, lot
        style = domains[domain]
        seed = _number(pid)
        master = style["masters"][seed % len(style["masters"])]
        angle = (0, 90)[(seed >> 8) % 2]
        new[pid] = [domain, street, block, lot, f"{style['biomeId']}/{master}-{angle:03d}"]
    return new


def _addresses(papers, extra_domains):
    initial = _read("addresses.json")
    domains = dict(_read("domains.json"))
    if not CACHE.exists() and not extra_domains and all(p["id"] in initial for p in papers):
        return initial, domains
    CACHE.parent.mkdir(exist_ok=True, parents=True)
    # A second process may open a newer pack concurrently. Allocate under the same lock.
    with closing(sqlite3.connect(CACHE, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS city_domain (id TEXT PRIMARY KEY, ordinal INTEGER UNIQUE)")
        db.execute("CREATE TABLE IF NOT EXISTS city_lot (id TEXT PRIMARY KEY, address TEXT NOT NULL)")
        prior = dict(db.execute("SELECT id, ordinal FROM city_domain ORDER BY ordinal"))
        for name in sorted(extra_domains - prior.keys()):
            prior[name] = max(prior.values(), default=-1) + 1
            db.execute("INSERT INTO city_domain VALUES (?, ?)", (name, prior[name]))
        for name, seq in prior.items():
            domains[name] = _domain_default(name, seq, _read("domains.json"))
        records = {key: json.loads(value) for key, value in db.execute("SELECT id,address FROM city_lot")}
        records.update(initial)
        new = build_addresses(papers, records, domains)
        db.executemany("INSERT INTO city_lot VALUES (?, ?)", [(k, json.dumps(v)) for k, v in new.items()])
        records.update(new)
    return records, domains


def _position(domain, block, lot):
    page, index = divmod(block, len(BLOCKS))
    bx, by = BLOCKS[index]
    col, row = lot % 4, lot // 4
    # Oblique plots, separated by broad streets between blocks.
    x = (bx * 60 + by * 12) + (col - 1.5) * 12 - (row - 1) * 3
    y = (by * 31 + bx * 4) + (row - 1) * 7 + (col - 1.5) * 1.5
    return domain["x"] + x, domain["y"] + y + page * PAGE_GAP


def layout(world):
    raw_papers = world["papers"]
    records, styles = _addresses(raw_papers, {p["branchKey"] for p in raw_papers} - _read("domains.json").keys())
    frames = _read("frames.json")
    anchors = {}
    for domain, street, block, lot, _ in records.values():
        key = (domain, street)
        if key not in anchors or (block, lot) < anchors[key]:
            anchors[key] = (block, lot)
    papers = []
    by_domain, districts = defaultdict(list), defaultdict(dict)
    for paper in raw_papers:
        domain, street, block, lot, asset = records[paper["id"]]
        style = styles[domain]
        frame = frames.get(asset) or {"assetUrl": "", "anchor": [.5, .8], "orientation": None,
                                      "size": [1, 1], "hit": None}
        x, y = _position(style, block, lot)
        place = dict(x=x, y=y, domainId=domain, districtId=street, block=block, lot=lot, assetId=asset,
                     biomeId=style["biomeId"], assetVersion=style["commit"][:12], **{k: frame[k] for k in
                     ("assetUrl", "anchor", "orientation", "size", "hit")})
        row = {**paper, "placement": place}
        papers.append(row)
        by_domain[domain].append(place)
        path = paper.get("topicPath") or []
        label = next((t["label"] for t in path if t["key"] == street), None)
        ax, ay = _position(style, *anchors[domain, street])
        district = districts[domain].setdefault(street, {"id": street, "label": label, "count": 0, "x": ax, "y": ay})
        district["count"] += 1
    for group in by_domain.values():
        pages = defaultdict(list)
        for place in group:
            pages[place["block"] // len(BLOCKS)].append(place)
        for place in group:
            # A full page is narrower than the gap to the next page, so a pair
            # of same-page neighbors always takes priority across that gap.
            nearby = pages[place["block"] // len(BLOCKS)]
            def distance(other):
                return math.hypot(place["x"] - other["x"], place["y"] - other["y"])
            near = nsmallest(2, (p for p in (nearby if len(nearby) > 2 else group) if p is not place), key=distance)
            place["neighbors"] = [{"assetUrl": p["assetUrl"], "dx": p["x"] - place["x"],
                                   "dy": p["y"] - place["y"], "anchor": p["anchor"]} for p in near]
    labels = {d["id"]: d for d in world["domains"]}
    domains = []
    for key in styles:
        if key not in by_domain:
            continue
        style = styles[key]
        domains.append({**labels.get(key, {"id": key, "label": key}), "count": len(by_domain[key]),
                        **{k: style[k] for k in ("x", "y", "biomeId", "biomeName", "biomeNameEn", "color")},
                        "districts": sorted(districts[key].values(), key=lambda district: (district["id"] == "_catalog", district["id"]))})
    blocks = []
    for domain, block in sorted({(a[0], a[2]) for a in records.values() if a[0] in by_domain}):
        x, y = _position(styles[domain], block, 0)
        blocks.append({"domainId": domain, "block": block, "lot": 0, "x": x, "y": y})
    return {**world, "papers": papers, "domains": domains, "layoutVersion": 1,
            "mapLayout": {"blocks": blocks}}

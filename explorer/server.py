#!/usr/bin/env python3
"""浏览本地发布论文库、Relate 研究图谱及锁定原文。"""
import argparse
import gzip
from collections import defaultdict
from contextlib import ExitStack, closing, nullcontext
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
import logging
import mimetypes
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from threading import Lock
from urllib.parse import parse_qs, quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"
BIOMES = STATIC.parent / "assets"
BROWSER_EXTENSIONS = {".html", ".js", ".mjs", ".css", ".png", ".webp", ".svg", ".ico", ".jpg", ".json", ".woff2"}
sys.path.insert(0, str(ROOT / "research-transfer" / "scripts"))
from graph import read_graph
from presentation import UI, localize_atlas, localize_evidence, original_page, page
from route_evidence import source_url
from sources import digest, locate, match_excerpt, normalize

# 当通行简称没有出现在标题冒号之前时，为目录补充检索入口。
ALIASES = {
    "arxiv:2309.06180": "PagedAttention", "arxiv:2309.17453": "StreamingLLM",
    "arxiv:2403.09919": "Recurrent Drafter", "arxiv:2401.11181": "TetriInfer",
    "arxiv:1911.02150": "Multi-Query Attention", "arxiv:2305.05920": "FastServe",
    "arxiv:2403.02310": "Sarathi-Serve", "arxiv:2302.01318": "Speculative Sampling",
}
STATIC_FILES = {f"/{name}": name for name in ("atlas.css", "atlas.js", "mark.svg",
                                             "network.css", "network.js", "reader.css",
                                             "method-plate.js", "method-plate.css",
                                             "relation-plate.js", "relation-plate.css",
                                             "overview.css", "overview.js", "hierarchy.css", "hierarchy.js",
                                             "library.css", "library.js", "sync.js", "blender-preview.js",
                                             "vendor/three/three.module.min.js", "vendor/three/three.core.min.js",
                                             "vendor/three/addons/loaders/GLTFLoader.js",
                                             "vendor/three/addons/utils/BufferGeometryUtils.js")}
STATIC_FILES["/favicon.ico"] = "mark.svg"
WORLD_TREE_FORMS = ("attention", "speculation", "evaluation", "foundations", "serving", "cache")
WORLD_TREE_FILES = {
    **{f"/models/worldtree/{form}.{ext}": mime
       for form in WORLD_TREE_FORMS for ext, mime in (("glb", "model/gltf-binary"), ("json", "application/json"))},
    **{f"/models/worldtree/{name}.png": "image/png" for name in ("striations", "roughness", "inner-light", "crown-veins")},
    "/models/worldtree-preview.glb": "model/gltf-binary",
    "/worldtree-view.js": "text/javascript",
    "/worldtree-light.js": "text/javascript",
    "/worldtree-paths.mjs": "text/javascript",
    "/worldtree.css": "text/css",
}
EDITIONS = {"/": "zh", "/zh": "zh", "/zh/": "zh", "/en": "en", "/en/": "en"}
LIBRARY_EDITIONS = {f"/{edition}/library{suffix}": edition for edition in UI for suffix in ("", "/")}
LIVE_ENDPOINTS = {"/api/atlas", "/api/evidence", "/api/library", "/api/library/paper", "/api/library/draft-image",
                  "/api/sync", "/en/source/"}
DEFAULT_PACK = ROOT / "data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip"


def bibliography(path):
    with path.open(encoding="utf-8") as stream:
        return {p["paper_id"]: p for line in stream if line.strip() for p in [json.loads(line)]}


def array(value):
    return json.loads(value) if isinstance(value, str) else value or []


class Atlas:
    def __init__(self, nodes, edges, catalog):
        outgoing = defaultdict(lambda: defaultdict(list))
        owners = {}
        for source, kind, target, role in edges:
            outgoing[source][kind].append((target, role))
            if kind in {"DESCRIBES", "REPORTS", "HAS_DOCUMENT"}:
                owners[target] = source

        self.evidence = {}
        for key, item in nodes["evidence"].items():
            doc_id, _ = outgoing[key]["LOCATED_IN"][0]
            doc = nodes["documents"][doc_id]
            if doc_id.endswith(":jats"):
                url = source_url(doc["url"], "jats", anchor=item.get("anchor"), page=item.get("page"))
            else:
                fragment = item.get("anchor") or f"page={item.get('page')}"
                url = doc["url"] + "#" + quote(fragment, safe="=.:-_")
            self.evidence[key] = {**item, "paper": owners[doc_id], "version": doc["version"],
                                  "url": url, "document": doc}

        self.papers = {}
        for key, paper in nodes["papers"].items():
            documents = outgoing[key]["HAS_DOCUMENT"]
            if not documents:
                continue
            meta = catalog.get(key, {})
            methods = [nodes["methods"][i] for i, _ in outgoing[key]["DESCRIBES"]]
            findings = [nodes["findings"][i] for i, _ in outgoing[key]["REPORTS"]]
            doc_id, _ = documents[0]
            doc = nodes["documents"][doc_id]
            self.papers[key] = {
                "id": key, "title": paper["title"], "branch": paper["branch"],
                "name": ALIASES.get(key, paper["title"].split(":")[0]),
                "date": meta.get("first_public_date") or meta.get("publication_date") or str(meta.get("year") or ""),
                "authors": meta.get("authors") or [], "subbranch": meta.get("subbranch") or "",
                "primary_topic_path": meta.get("primary_topic_path"),
                "version": doc["version"], "url": doc["url"],
                "methods": [{**m, "evidence": [k for k, _ in outgoing[m["id"]]["SUPPORTED_BY"]],
                             "conditions": array(m.get("conditions")), "costs": array(m.get("costs"))} for m in methods],
                "findings": [{"claim": f["claim"], "evidence": [k for k, _ in outgoing[f["id"]]["SUPPORTED_BY"]]}
                             for f in findings], "unknowns": array(paper.get("unknowns")),
            }

        uses = defaultdict(list)
        relations = []
        for key, item in nodes["relations"].items():
            if item.get("review") != "verified":
                continue
            subject, _ = outgoing[key]["SUBJECT"][0]
            target, _ = outgoing[key]["OBJECT"][0]
            subject_paper = owners.get(subject, subject)
            target_paper = owners.get(target, target)
            if subject_paper not in self.papers or (item["kind"] != "USES_MECHANISM" and target_paper not in self.papers):
                continue
            evidence = [{"id": ev, "role": role} for ev, role in outgoing[key]["SUPPORTED_BY"]]
            record = {**item, "source": subject_paper, "target": target_paper,
                      "evidence": evidence, "sourceMethodId": subject if subject in nodes["methods"] else None,
                      "targetMethodId": target if target in nodes["methods"] else None,
                      "method": nodes["methods"].get(subject, {}).get("name")}
            if item["kind"] == "USES_MECHANISM":
                uses[target].append(record)
            else:
                record["targetMethod"] = nodes["methods"].get(target, {}).get("name")
                relations.append(record)

        # 共享机制来自两端各自的已复核断言，无方向，不将共同使用推为继承。
        for mechanism, assertions in uses.items():
            for left, right in combinations(sorted(assertions, key=lambda r: r["id"]), 2):
                if left["source"] == right["source"]:
                    continue
                relations.append({
                    "id": left["id"] + "/" + right["id"], "kind": "SHARED",
                    "source": left["source"], "target": right["source"],
                    "mechanism": nodes["mechanisms"][mechanism]["name"], "method": left["method"],
                    "targetMethod": right["method"], "scopes": [left["scope"], right["scope"]],
                    "evidence": left["evidence"] + right["evidence"],
                })
        self.data = {
            "papers": list(self.papers.values()), "relations": relations,
            "counts": {key: len(value) for key, value in nodes.items()},
        }


def excerpt(passage, needle):
    """在定位内截取原句；保留见证词的原始大小写及标点。"""
    if not match_excerpt(passage, needle):
        raise ValueError("锁定位置未匹配到图中的见证词")
    passage = " ".join(re.sub(r"(?<=\w)[-‐]\s*\n\s*(?=\w)", "", passage).split())
    # 常规见证词保持原始字符；Unicode 展开时以归一化映射找回原文偏移。
    folded, positions = [], []
    for index, char in enumerate(passage):
        normalized = normalize(char) if not char.isspace() else " "
        folded.append(normalized)
        positions.extend([index] * len(normalized))
    match = re.search(r"(?<!\w)" + re.escape(normalize(needle)) + r"(?!\w)", "".join(folded))
    if not match:
        raise ValueError("见证词已核对，无法确定原文字符范围")
    start, end = positions[match.start()], positions[match.end() - 1] + 1
    # 截在最近句界；较长的句子在词界截取，并标出省略。
    before, after = passage[:start], passage[end:]
    bounds = list(re.finditer(r"(?<=[.!?])\s+(?=[A-Z(])", before))
    first = bounds[-1].end() if bounds else 0
    boundary = re.search(r"[.!?](?=\s+[A-Z(]|$)", after)
    last = end + boundary.end() if boundary else len(passage)
    prefix = suffix = ""
    if start - first > 150:
        first = passage.find(" ", start - 150, start) + 1 or start - 150
        prefix = "… "
    if last - end > 190:
        last = passage.rfind(" ", end, end + 190)
        if last < end:
            last = end + 190
        suffix = " …"
    short = [prefix + passage[first:start], passage[start:end], passage[end:last] + suffix]
    left = max(0, start - 420)
    right = min(len(passage), end + 550)
    if left:
        boundary = passage.find(" ", left, start)
        if boundary != -1:
            left = boundary + 1
    if right < len(passage):
        boundary = passage.rfind(" ", end, right)
        if boundary != -1:
            right = boundary
    context = [("… " if left else "") + passage[left:start], passage[start:end],
               passage[end:right] + (" …" if right < len(passage) else "")]
    return short, context


class Library:
    def __init__(self, path, cli, catalog, witnesses=None):
        self.path, self.cli, self.catalog = path, cli, catalog
        self.witnesses = witnesses
        self.stamp = self.atlas = None
        self.lock = Lock()

    def catalog_ids(self):
        if not self.cli or not self.path.is_file():
            return set()
        try:
            return {key for key, paper in bibliography(self.catalog).items() if paper.get("version")}
        except (OSError, ValueError, KeyError):
            return set()

    def read(self):
        if not self.cli:
            raise RuntimeError("Relate CLI is unavailable")
        with self.lock:
            stat = self.path.stat()
            stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
            if stamp != self.stamp:
                try:
                    self.atlas = Atlas(*read_graph(self.cli, self.path), bibliography(self.catalog))
                except (KeyError, IndexError) as error:
                    raise ValueError("Incomplete graph or atlas bibliography") from error
                self.stamp = stamp
            return self.atlas

    def witness(self, item):
        doc = item["document"]
        payload = {k: v for k, v in item.items() if k != "document"}
        if self.witnesses is not None:
            ref = self.witnesses[item["id"]]
            payload["url"] = ref["source_url"]
            payload["excerpt"], payload["context"] = excerpt(ref["context"], item["needle"])
            return payload
        try:
            path = self.path.parent / "progress.sqlite3"
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                row = db.execute("SELECT source_data FROM job WHERE paper_id=?", (item["paper"],)).fetchone()
            if not row or not row[0]:
                raise ValueError("本机缺少该篇锁定版本的原文登记")
            info = json.loads(row[0])
            root = (self.path.parent / "sources").resolve()
            raw, index = [(root / info[k]).resolve() for k in ("raw", "index")]
            if any(root not in p.parents for p in (raw, index)):
                raise ValueError("原文登记路径无效")
            indexed = index.read_bytes()
            if (info["url"] != doc["url"] or digest(raw.read_bytes()) != doc["sha256"]
                    or digest(indexed) != info["index_sha256"]):
                raise ValueError("当前文件与锁定版本的原文指纹不符")
            passage = locate(json.loads(indexed), item)
            payload["excerpt"], payload["context"] = excerpt(passage, item["needle"])
        except (OSError, ValueError, KeyError, sqlite3.Error) as error:
            payload["issue"] = str(error) if isinstance(error, ValueError) else "本机原文或定位索引不可读"
        return payload


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content, media, *, state=None, encoding=None):
        commit = self.server.live.commit_response(state) if state is not None else nullcontext()
        with commit:
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(content)))
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
        self.wfile.write(content)

    def json(self, status, value, *, state=None):
        self.send_content(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                          state=state)

    def browser_file(self, base, name):
        path = (base / unquote(name)).resolve()
        if base not in path.parents or path.suffix not in BROWSER_EXTENSIONS or not path.is_file():
            self.json(404, {"error": "Resource unavailable"})
            return
        media = "text/javascript" if path.suffix in {".js", ".mjs"} else mimetypes.guess_type(path.name)[0]
        self.send_content(200, path.read_bytes(), media or "application/octet-stream")

    def biome_file(self, name):
        biome, _, relative = name.partition("/")
        base = BIOMES / biome
        if not re.fullmatch(r"[a-z]+(?:-[a-z]+)*", biome) or not (base / "preview/index.html").is_file():
            self.json(404, {"error": "Biome preview unavailable"})
            return
        self.browser_file(base, "preview/index.html" if relative == "preview/" else relative)

    def serve_city(self, path, params, lang, state):
        key = params.get("id", [""])[0]
        name = path.removeprefix("/api/city/")
        city = self.server.city
        if state is not None:
            graph = state.atlas_at(params.get("revision", [None])[0])
            if graph is None:
                self.json(409, {"error": UI[lang]["syncExpired"]})
                return
            with self.server.city_lock:
                cache = self.server.city_snapshots
                if graph.revision not in cache:
                    from city_data import CityData
                    data = CityData.from_snapshot(graph.records, state.catalog.version,
                                                  state.catalog.coverage["cutoff"], ALIASES, self.server.city_ai,
                                                  latest_only=state.catalog.latest_only)
                    cache[graph.revision] = ResearchCity(data, graph.revision)
                    active = self.server.live.active_state
                    for old in list(cache):
                        if active.atlas_at(old) is None and old != graph.revision:
                            del cache[old]
                city = cache[graph.revision]
        if name == "world":
            raw, compressed = city.world_response(lang)
            accepts_gzip = "gzip" in self.headers.get("Accept-Encoding", "")
            self.send_content(200, compressed if accepts_gzip else raw, "application/json; charset=utf-8",
                              encoding="gzip" if accepts_gzip else None, state=state)
            return
        if name in {"paper", "concept", "evidence"}:
            result = getattr(city.data, name)(key, lang)
            if name == "evidence" and result is not None:
                from city_source import pinned_passage
                result = {**result, "localPassage": pinned_passage(result, self.server.city_sources)}
            if name == "paper" and result is not None and state and key in state.catalog.draft_summaries:
                result["hasLocalDraft"] = True
        elif name == "results":
            result = city.results.listing(lang)
        elif name in {"route", "report"}:
            result = city.results.detail(name, key, lang)
        else:
            result = None
        if result is None:
            self.json(404, {"error": UI[lang]["notFound"]})
        else:
            self.json(200, result, state=state)

    def serve_evidence(self, original, params, edition, messages, state):
        snapshot = state.atlas_at(params.get("revision", [None])[0]) if state else None
        if state and snapshot is None:
            self.json(409, {"error": messages["syncExpired"]})
            return
        atlas = snapshot.atlas if snapshot else self.server.library.read()
        ids = params.get("id", [])
        if not ids or len(ids) > (1 if original else 100) or any(i not in atlas.evidence for i in ids):
            self.json(404, {"error": messages["missingSource"]})
            return
        rows = []
        for eid in dict.fromkeys(ids):
            item = atlas.evidence[eid]
            if snapshot:
                ref = snapshot.witnesses[eid]
                row = {k: v for k, v in item.items() if k != "document"}
                row.update(url=ref["source_url"], revision=snapshot.revision)
                row["excerpt"], row["context"] = excerpt(ref["context"], item["needle"])
            else:
                row = self.server.library.witness(item)
            rows.append(row)
        if original:
            row = rows[0]
            self.send_content(200, original_page(row, atlas.papers[row["paper"]]), "text/html; charset=utf-8", state=state)
        else:
            self.json(200, [localize_evidence(row, edition) for row in rows] if edition else rows, state=state)

    def serve_library_paper(self, params, edition, messages, state):
        catalog = state.catalog if state else self.server.paper_catalog
        paper_id = params.get("id", [""])[0]
        paper = catalog.paper(paper_id, edition)
        if paper is None:
            self.json(404, {"error": messages["notFound"]})
            return
        if state is not None:
            live = self.server.live
            draft, withdrawals = live.draft_reader(state.withdrawals).paper_snapshot(paper_id)
            live.require_draft_withdrawals(state.withdrawals, withdrawals)
            if draft:
                paper["draft"] = {key: value for key, value in draft.items() if key != "withdrawals"}
                paper["draftTag"] = draft["draft_tag"]
            else:
                paper.pop("draftTag", None)
        self.json(200, paper, state=state)

    def serve_draft_image(self, params, messages, state):
        paper_id = params.get("id", [""])[0]
        revision = params.get("revision", [""])[0]
        item = params.get("item", [""])[0]
        if state is not None and paper_id in state.catalog.papers and revision and item:
            live = self.server.live
            png, withdrawals = live.draft_reader(state.withdrawals).page_image_snapshot(paper_id, revision, item)
            live.require_draft_withdrawals(state.withdrawals, withdrawals)
            if png is not None:
                self.send_content(200, png, "image/png", state=state)
                return
        self.json(404, {"error": messages["notFound"]}, state=state)

    def do_GET(self):
        url = urlsplit(self.path)
        params = parse_qs(url.query)
        edition = params.get("lang", [None])[0]
        if edition not in UI:
            edition = None
        messages = UI[edition or ("en" if url.path.startswith("/en") else "zh")]
        port = self.server.server_port
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self.json(403, {"error": messages["localOnly"]})
            return
        try:
            live_request = url.path in LIVE_ENDPOINTS or url.path.startswith("/api/city/")
            state = self.server.live.active_state if self.server.live and live_request else None
            if url.path in {"/city", "/city/"} or (url.path == "/" and not (params.keys() - {"lang"})):
                self.browser_file(STATIC / "city", "index.html")
            elif url.path.startswith("/city/"):
                self.browser_file(STATIC / "city", url.path.removeprefix("/city/"))
            elif url.path.startswith("/biomes/"):
                self.biome_file(url.path.removeprefix("/biomes/"))
            elif url.path.startswith("/api/city/"):
                self.serve_city(url.path, params, edition or "en", state)
            elif url.path in EDITIONS:
                self.send_content(200, page(EDITIONS[url.path]), "text/html; charset=utf-8")
            elif url.path in LIBRARY_EDITIONS and (STATIC / "library.html").is_file():
                self.send_content(200, page(LIBRARY_EDITIONS[url.path], "library.html"), "text/html; charset=utf-8")
            elif url.path in {"/en/source/", "/api/evidence"}:
                self.serve_evidence(url.path == "/en/source/", params, edition, messages, state)
            elif url.path in {"/en/labels.js", "/zh/labels.js"}:
                labels = UI[url.path.split("/")[1]]
                script = "const messages = " + json.dumps(labels, ensure_ascii=False) + ";"
                self.send_content(200, script.encode(), "text/javascript; charset=utf-8")
            elif url.path in STATIC_FILES:
                name = STATIC_FILES[url.path]
                self.send_content(200, (STATIC / name).read_bytes(), mimetypes.guess_type(name)[0] + "; charset=utf-8")
            elif url.path in WORLD_TREE_FILES:
                self.send_content(200, (STATIC / url.path[1:]).read_bytes(), WORLD_TREE_FILES[url.path])
            elif url.path == "/api/atlas":
                data = ({**state.graph.atlas.data, "revision": state.graph.revision}
                        if state else self.server.library.read().data)
                self.json(200, localize_atlas(data, edition) if edition else data, state=state)
            elif url.path == "/api/library":
                catalog = state.catalog if state else self.server.paper_catalog
                self.json(200, catalog.listing(edition or "zh"), state=state)
            elif url.path == "/api/library/paper":
                self.serve_library_paper(params, edition or "zh", messages, state)
            elif url.path == "/api/library/draft-image":
                self.serve_draft_image(params, messages, state)
            elif url.path == "/api/sync":
                sync = {"library": state.catalog.revision, "atlas": state.graph.revision} if state else {}
                self.json(200, sync, state=state)
            else:
                self.json(404, {"error": messages["notFound"]})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
            self.log_error("%s", error)
            message = messages["dbError"]
            if url.path in {"/api/library", "/api/library/paper", "/api/library/draft-image"}:
                message = messages.get("libLoadError", message)
            self.json(503, {"error": message})


class ResearchCity:
    """The released catalog, stable city addresses, and existing local research outputs."""
    def __init__(self, data, revision=None):
        from city_results import CityResults

        self.revision = revision
        self.data = data
        self.results = CityResults(ROOT, self.data)
        self.worlds = {}
        self.lock = Lock()

    def world_response(self, lang):
        from city_layout import layout

        with self.lock:
            if lang not in self.worlds:
                world = layout(self.data.world(lang))
                if self.revision:
                    world["revision"] = self.revision
                raw = json.dumps(world, ensure_ascii=False, separators=(",", ":")).encode()
                self.worlds[lang] = raw, gzip.compress(raw, compresslevel=3)
            return self.worlds[lang]


class ExplorerServer(ThreadingHTTPServer):
    # Multiple tabs may request all styles, modules, and atlas art at once on first load.
    request_queue_size = 64


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="Use a separate Relate graph for the tree atlas")
    parser.add_argument("--catalog", type=Path, help="Bibliography for a separate tree atlas graph")
    catalog_source = parser.add_mutually_exclusive_group()
    catalog_source.add_argument("--pack", type=Path, default=DEFAULT_PACK, help="Published paper library ZIP or directory")
    catalog_source.add_argument("--offline-manifest", type=Path, help="Verified offline manifest for the paper library")
    parser.add_argument("--review-workspace", type=Path, action="append", default=[],
                        help="Read checked drafts and reviews live. Repeat in order of increasing priority.")
    parser.add_argument("--latest-review-only", action="store_true",
                        help="Display only verified papers from the last review workspace")
    parser.add_argument("--graph-interval", type=int, default=45,
                        help="Minimum seconds between live atlas rebuilds (default: 45)")
    parser.add_argument("--relate", default=os.environ.get("RELATE_BIN"))
    parser.add_argument("--city-ai", type=Path, help="Read offline, provenance-bearing topic similarities")
    parser.add_argument("--port", type=int, default=8741)
    args = parser.parse_args()
    cli = (shutil.which(args.relate) if args.relate else
           shutil.which("relate") or shutil.which(str(ROOT / "workspace/tools/relate")))
    if args.graph_interval < 1:
        parser.error("--graph-interval must be positive")
    if args.latest_review_only and not args.review_workspace:
        parser.error("--latest-review-only needs --review-workspace")
    if args.offline_manifest and (not args.review_workspace or args.latest_review_only):
        parser.error("--offline-manifest needs --review-workspace and the full library view")
    if any(not path.is_dir() for path in args.review_workspace):
        parser.error("Live library sync needs existing review workspace directories")
    if args.review_workspace and not args.offline_manifest and not cli:
        parser.error("Live sync of a published atlas needs Relate")
    mimetypes.init()
    with ExitStack() as stack:
        server = stack.enter_context(ExplorerServer(("127.0.0.1", args.port), Handler))
        server.city = None
        server.city_ai = args.city_ai
        server.city_sources = [path / "sources" for path in reversed(args.review_workspace)]
        server.city_snapshots = {}
        server.city_lock = Lock()
        server.live = None
        if args.review_workspace:
            from library import Library as ReleasedLibrary, open_release
            from live_sync import LiveSync
            from offline_archive import OfflineArchive

            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
            workspaces = [path.resolve() for path in args.review_workspace]
            base, archive = None, None
            if args.offline_manifest:
                archive = OfflineArchive(args.offline_manifest)
                if any(workspace.is_relative_to(archive.root) for workspace in workspaces):
                    parser.error("Keep review workspaces outside the offline library")
            else:
                directory, manifest = stack.enter_context(open_release(args.pack))
                base = ReleasedLibrary(directory, manifest, None)
            server.live = stack.enter_context(LiveSync(base, workspaces, cli, Atlas, ALIASES,
                                                        graph_seconds=args.graph_interval,
                                                        latest_only=args.latest_review_only, archive=archive))
        else:
            from city_data import CityData
            data = CityData(args.pack.resolve(), ALIASES, args.city_ai)
            server.city = ResearchCity(data)
            server.paper_catalog = data.catalog
            if cli and args.db is None and args.catalog is None:
                from library import open_release
                directory, _ = stack.enter_context(open_release(args.pack))
                server.library = Library(directory / "pilot.rl", cli, directory / "papers.jsonl", data.witnesses)
            else:
                graph = args.db or ROOT / "workspace/pilot/pilot.rl"
                catalog = args.catalog or ROOT / "data-packs/pilot/papers.jsonl"
                server.library = Library(graph.resolve(), cli, catalog)
                server.paper_catalog.atlas_ids = server.library.catalog_ids()
        print(f"Crossroads · 借径  http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Machine-checkable verification for the Hugging Face Nift migrations."""
from __future__ import annotations
import argparse, json, re, sys, time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, unquote
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

def norm_route(p: Path, base: Path = None) -> str:
    rel = p.relative_to(base or cfg.PUBLIC).as_posix()
    url = "/" + rel[:-5]
    if url == "/index":
        return "/"
    if url.endswith("/index"):
        url = url[:-6]
    return url

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--upstream-root", default="")
    ap.add_argument("--out", default=str(ROOT / "verification" / "report.json"))
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()
    t0 = time.perf_counter()
    manifest = json.loads((cfg.GENERATED / "state" / "manifest.json").read_text(encoding="utf-8"))
    pages = manifest.get("pages") or {}
    pub = cfg.PUBLIC
    html_pages = sorted(p for p in pub.rglob("*.html"))
    built_routes = {norm_route(p): p for p in html_pages}
    report = {"variant": cfg.VARIANT, "project": cfg.PROJECT, "nift": cfg.NIFT_VERSION, "checks": {}}
    issues = []

    # 1. route inventory and HTML presence
    def name_route(name: str) -> str:
        if name == "index":
            return "/"
        if name.endswith("/index"):
            return "/" + name[:-6]
        return "/" + name
    missing_html = []
    for name, pm in pages.items():
        if name_route(name) not in built_routes:
            missing_html.append(name)
    tracked = json.loads((ROOT / ".nift" / "tracked.json").read_text(encoding="utf-8")).get("tracked", [])
    expected_routes = {name_route(e["name"]) for e in tracked}
    extra = sorted(set(built_routes) - expected_routes)
    report["checks"]["routes"] = {
        "manifest_pages": len(pages), "tracked_items": len(tracked),
        "built_html": len(html_pages), "missing_html": len(missing_html),
        "untracked_html": len(extra),
    }
    if missing_html:
        issues.append(f"missing html: {len(missing_html)}")
    if extra:
        issues.append(f"untracked html: {len(extra)}")

    # 2. API JSON and search shard inventory
    api_dir = pub / "api"
    api_counts = {}
    api_page_issues = []
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            p = api_dir / f"{coll['key']}-{lang}.json"
            if not p.exists():
                continue
            d = json.loads(p.read_text(encoding="utf-8"))
            gkey = f"{coll['key']}-{lang}"
            if d.get("version") != 2:
                api_page_issues.append({"group": gkey, "issue": "index version"})
            page_sum = 0
            sym_sum = 0
            for pg in d.get("pages") or []:
                page_sum += 1
                sym_sum += pg.get("symbol_count", 0)
                ap = pub / (pg.get("api") or "").lstrip("/")
                if not pg.get("api") or not ap.is_file():
                    api_page_issues.append({"group": gkey, "issue": "missing page api", "path": pg.get("api")})
                    continue
                try:
                    pl = json.loads(ap.read_text(encoding="utf-8"))
                except Exception as e:
                    api_page_issues.append({"group": gkey, "issue": "bad page api", "path": pg.get("api"), "error": str(e)})
                    continue
                if pl.get("version") != 2 or len(pl.get("symbols") or []) != pg.get("symbol_count"):
                    api_page_issues.append({"group": gkey, "issue": "page symbol count", "path": pg.get("api"),
                                            "expected": pg.get("symbol_count"), "actual": len(pl.get("symbols") or [])})
            if page_sum != d.get("page_count") or sym_sum != d.get("symbol_count"):
                api_page_issues.append({"group": gkey, "issue": "index totals", "page_sum": page_sum,
                                        "symbol_sum": sym_sum, "page_count": d.get("page_count"),
                                        "symbol_count": d.get("symbol_count")})
            api_counts[gkey] = {"pages": d.get("page_count"), "symbols": d.get("symbol_count")}
    manifest_syms = Counter()
    for name, pm in pages.items():
        meta_p = cfg.GENERATED / "meta" / (name + ".json")
        if meta_p.exists():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
            manifest_syms[f"{pm.get('collection')}-{pm.get('lang')}"] += len(meta.get("symbols") or [])
    api_mismatch = []
    for k, v in manifest_syms.items():
        if api_counts.get(k, {}).get("symbols") != v:
            api_mismatch.append((k, v, api_counts.get(k)))
    report["checks"]["api"] = {"indexes": api_counts, "manifest_symbols": dict(manifest_syms),
                               "mismatches": api_mismatch, "page_issues": api_page_issues[:50],
                               "page_issue_count": len(api_page_issues)}
    if api_mismatch:
        issues.append(f"api symbol mismatch: {api_mismatch}")
    if api_page_issues:
        issues.append(f"api page issues: {len(api_page_issues)}")

    search_counts = {}
    search_issues = []
    sm = pub / "search" / "manifest.json"
    if sm.exists():
        sd = json.loads(sm.read_text(encoding="utf-8"))
        for c in sd.get("collections", []):
            for l in c.get("languages", []):
                gkey = l.get("key") or f"{c['key']}-{l['lang']}"
                search_counts[gkey] = l.get("count")
                shards = l.get("shards") or []
                if sum(x.get("count", 0) for x in shards) != l.get("count"):
                    search_issues.append({"group": gkey, "issue": "manifest shard sum", "shards_sum": sum(x.get("count", 0) for x in shards), "count": l.get("count")})
                total_records = 0
                for sh in shards:
                    jp = pub / (sh.get("json_url") or "").lstrip("/")
                    gp = pub / (sh.get("url") or "").lstrip("/")
                    if not jp.is_file() or not gp.is_file():
                        search_issues.append({"group": gkey, "issue": "missing shard file", "shard": sh.get("i")})
                        continue
                    try:
                        import gzip
                        raw = jp.read_bytes()
                        gz = gzip.decompress(gp.read_bytes())
                        if raw != gz:
                            search_issues.append({"group": gkey, "issue": "gzip mismatch", "shard": sh.get("i")})
                        payload = json.loads(raw.decode("utf-8"))
                        nrec = len(payload.get("records") or [])
                        total_records += nrec
                        if nrec != sh.get("count"):
                            search_issues.append({"group": gkey, "issue": "record count", "shard": sh.get("i"), "expected": sh.get("count"), "actual": nrec})
                    except Exception as e:
                        search_issues.append({"group": gkey, "issue": "bad shard", "shard": sh.get("i"), "error": str(e)})
                if total_records != l.get("count"):
                    search_issues.append({"group": gkey, "issue": "total record count", "expected": l.get("count"), "actual": total_records})
    manifest_counts = Counter()
    for name, pm in pages.items():
        manifest_counts[f"{pm.get('collection')}-{pm.get('lang')}"] += 1
    search_mismatch = [(k, v, search_counts.get(k)) for k, v in manifest_counts.items() if search_counts.get(k) != v]
    report["checks"]["search"] = {"counts": search_counts, "mismatches": search_mismatch,
                                  "shard_issues": search_issues[:50], "shard_issue_count": len(search_issues)}
    if search_mismatch:
        issues.append(f"search count mismatch: {search_mismatch}")
    if search_issues:
        issues.append(f"search shard issues: {len(search_issues)}")

    # 3. HTML sanity, page-level anchors and MDX docstring coverage
    token_leaks = Counter(); token_samples = {}
    doc_missing = []; no_h1 = []
    all_ids = {}
    all_links = 0
    for url, p in built_routes.items():
        txt = p.read_text(encoding="utf-8", errors="replace")
        for pat in ("NIFTCMP", "NIFTPROT", "NIFTMATH", "NIFTANCHOR", "<Docstring", "<hfoptions", "<hfoption", "<frameworkcontent", "<ExampleCodeBlock", "<Tip", "<InferenceSnippet", "<PipelineTag", "<CopyLLMTxtMenu"):
            if pat in txt:
                token_leaks[pat] += 1; token_samples.setdefault(pat, url)
        soup = BeautifulSoup(txt, "html.parser")
        all_ids[url] = {t.get("id") for t in soup.find_all(id=True)} | {t.get("name") for t in soup.find_all(attrs={"name": True})}
        if not soup.find("title"):
            no_h1.append(url)
        elif not soup.find("h1"):
            no_h1.append(url)
        all_links += sum(1 for a in soup.find_all("a", href=True))
    report["checks"]["html"] = {
        "token_leaks": dict(token_leaks), "leak_samples": token_samples,
        "pages_without_h1": len([u for u in no_h1 if u not in set()]),
        "h1_absent_pages": len(no_h1), "h1_absent_samples": no_h1[:20],
        "total_anchor_links": all_links,
    }
    if token_leaks:
        issues.append(f"token/component leaks: {dict(token_leaks)}")


    # 4. MDX docstring symbol coverage vs generated metadata/HTML ids
    cache = cfg.GENERATED / "cache" / "mdx"
    mdx_mismatch = []
    hidden_comment_pages = []
    for name, pm in pages.items():
        rel = pm.get("rel")
        key = pm.get("collection"); lang = pm.get("lang")
        mdx_p = cache / key / lang / (rel + ".mdx")
        if not mdx_p.exists():
            continue
        raw = mdx_p.read_text(encoding="utf-8", errors="replace")
        stripped = re.sub(r"<!--[\s\S]*?-->", "", raw)
        exp = len(re.findall(r"<Docstring\b", stripped))
        expected_names = re.findall(r'<Docstring\s+name=\{"?(?:class )?([^"}]+)"?\}', stripped)
        mp = cfg.GENERATED / "meta" / (name + ".json")
        meta = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
        syms = meta.get("symbols") or []
        if exp != len(syms):
            mdx_mismatch.append({"page": name, "mdx": exp, "parsed": len(syms)})
        ids = all_ids.get("/" + name) or set()
        missing_ids = [s.get("anchor") for s in syms if s.get("anchor") and s.get("anchor") not in ids]
        if missing_ids:
            doc_missing.append({"page": name, "missing": missing_ids[:5], "count": len(missing_ids)})
    report["checks"]["docstrings"] = {
        "mdx_count_mismatches": mdx_mismatch[:50], "mdx_mismatch_count": len(mdx_mismatch),
        "doc_anchor_missing": doc_missing[:20], "doc_anchor_missing_count": len(doc_missing),
    }
    if mdx_mismatch:
        issues.append(f"mdx/docstring count mismatches: {len(mdx_mismatch)}")
    if doc_missing:
        issues.append(f"missing docstring anchors: {len(doc_missing)}")

    # 5. internal link + fragment integrity
    def target_for(path):
        q = unquote(path); clean = q.lstrip("/")
        if not clean:
            return pub / "index.html", "/"
        cands = [pub / clean / "index.html"] if q.endswith("/") else [pub / (clean + ".html"), pub / clean / "index.html", pub / clean]
        for c in cands:
            if c.exists():
                rel = c.relative_to(pub).as_posix()
                u = "/" + rel[:-5]
                if u == "/index": u = "/"
                elif u.endswith("/index"): u = u[:-6]
                return c, u
        return None, None
    broken = Counter(); frag_bad = Counter(); samples_b = {}; samples_f = {}
    redirects = {}
    try:
        redirects = json.loads((pub / "redirects.json").read_text(encoding="utf-8"))
    except Exception:
        redirects = {}
    redirect_valid = 0
    redirect_issues = []
    for src_path, dst in redirects.items():
        sp2 = urlsplit(dst)
        t2, turl2 = target_for(sp2.path)
        if t2 is None:
            redirect_issues.append({"from": src_path, "to": dst, "issue": "target missing"})
        else:
            redirect_valid += 1
    report["checks"]["redirects"] = {"count": len(redirects), "valid_targets": redirect_valid,
                                     "issues": redirect_issues[:30], "issue_count": len(redirect_issues)}
    if redirect_issues:
        issues.append(f"redirect target issues: {len(redirect_issues)}")
    redirected_links = 0
    internal = 0
    for url, p in built_routes.items():
        soup = BeautifulSoup(p.read_text(encoding="utf-8", errors="replace"), "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith(("http://", "https://", "//", "mailto:", "tel:", "javascript:", "data:")):
                continue
            sp = urlsplit(href); path = sp.path
            if not path:
                if sp.fragment and unquote(sp.fragment) not in all_ids.get(url, set()):
                    key = ("", sp.fragment)
                    frag_bad[key] += 1; samples_f.setdefault(key, (url, href))
                continue
            if not path.startswith("/"):
                base = url.rsplit("/", 1)[0]; parts = []
                for seg in (base + "/" + path).split("/"):
                    if seg == "..":
                        if parts: parts.pop()
                    elif seg and seg != ".": parts.append(seg)
                path = "/" + "/".join(parts)
            internal += 1
            t, turl = target_for(path)
            if t is None and path in redirects:
                rp = urlsplit(redirects[path])
                t, turl = target_for(rp.path)
                if t is not None:
                    redirected_links += 1
                    if not sp.fragment and rp.fragment:
                        sp = sp._replace(fragment=rp.fragment)
            if t is None:
                broken[path] += 1; samples_b.setdefault(path, (url, href))
            elif sp.fragment and unquote(sp.fragment) not in all_ids.get(turl, set()):
                if turl not in all_ids:
                    soup2 = BeautifulSoup(t.read_text(encoding="utf-8", errors="replace"), "html.parser")
                    all_ids[turl] = {x.get("id") for x in soup2.find_all(id=True)} | {x.get("name") for x in soup2.find_all(attrs={"name": True})}
                if unquote(sp.fragment) not in all_ids.get(turl, set()):
                    key = (path, sp.fragment)
                    frag_bad[key] += 1; samples_f.setdefault(key, (url, href))
    report["checks"]["links"] = {
        "internal_links": internal, "broken_path_occurrences": sum(broken.values()), "broken_unique_targets": len(broken),
        "broken_top": [{"target": k, "count": v, "sample_from": samples_b[k][0]} for k, v in broken.most_common(30)],
        "missing_fragment_occurrences": sum(frag_bad.values()), "missing_fragment_unique_targets": len(frag_bad),
        "missing_fragment_top": [{"target": ((k[0] + "#") if k[0] else "#") + k[1], "count": v, "sample_from": samples_f[k][0]} for k, v in frag_bad.most_common(30)],
        "redirected_links": redirected_links,
    }
    if sum(broken.values()):
        issues.append(f"broken internal links: {sum(broken.values())}")
    if sum(frag_bad.values()):
        issues.append(f"missing fragments: {sum(frag_bad.values())}")

    # 6. optional upstream HTML reference comparison
    if args.upstream_root:
        root = Path(args.upstream_root)
        ref = {"collections": {}, "routes_upstream": 0, "routes_missing_in_nift": 0, "routes_extra_in_nift": 0,
               "ids_upstream_total": 0, "ids_matched": 0}
        for coll in cfg.COLLECTIONS:
            key = coll["key"]; pkg = coll["site_package"]
            cand_dirs = list(root.glob(f"*/{coll['package']}/{coll['version']}/en")) + [root / key / pkg / coll["version"] / "en", root / pkg / coll["version"] / "en"]
            updir = next((d for d in cand_dirs if d.is_dir()), None)
            if not updir:
                continue
            up_pages = {norm_route(p, updir): p for p in updir.rglob("*.html") if "_app" not in p.parts}
            our_pages = {cfg.route_for_page(coll, "en", rel).rstrip("/") or "/": rel for rel in manifest.get("collection_pages", {}).get(f"{key}-en", {})}
            up_norm = {k.rstrip("/") or "/": v for k, v in up_pages.items()}
            # upstream route paths already include /docs/<pkg>/... ?
            up_routes = set()
            for p in up_pages.values():
                rel = p.relative_to(updir).as_posix()[:-5]
                if rel == "index":
                    route = f"/docs/{pkg}/{coll['version']}/en/"
                elif rel.endswith("/index"):
                    route = f"/docs/{pkg}/{coll['version']}/en/{rel[:-6]}/"
                else:
                    route = f"/docs/{pkg}/{coll['version']}/en/{rel}"
                up_routes.add(route)
            our_routes = {cfg.route_for_page(coll, "en", rel) for rel in manifest.get("collection_pages", {}).get(f"{key}-en", {})}
            missing = sorted(up_routes - our_routes)
            extra = sorted(our_routes - up_routes)
            id_total = 0; id_match = 0; id_samples = []
            for p in up_pages.values():
                rel = p.relative_to(updir).as_posix()[:-5]
                route = f"/docs/{pkg}/{coll['version']}/en/" + ("" if rel == "index" else rel)
                if rel.endswith("/index"): route = f"/docs/{pkg}/{coll['version']}/en/{rel[:-6]}/"
                nift_route = route[:-1] if route.endswith("/") and route != f"/docs/{pkg}/{coll['version']}/en/" else route
                # find our built page by URL normalized
                our_id_set = None
                if nift_route in all_ids: our_id_set = all_ids[nift_route]
                elif route in all_ids: our_id_set = all_ids[route]
                elif nift_route.rstrip("/") in all_ids: our_id_set = all_ids[nift_route.rstrip("/")]
                if our_id_set is None: continue
                utxt = p.read_text(encoding="utf-8", errors="replace")
                up_ids = set(re.findall(r'\bid="([^"]+)"', utxt))
                # only compare substantive ids (docstring/anchor/heading style); ignore generated app ids
                substantive = {i for i in up_ids if ("." in i or len(i) > 3) and not i.startswith(("svelte-", "headlessui", "radix"))}
                id_total += len(substantive)
                # normalize some upstream prefix variations
                matched = sum(1 for i in substantive if unquote(i) in our_id_set or i in our_id_set)
                id_match += matched
                if matched < len(substantive) and len(id_samples) < 8:
                    miss = sorted(substantive - our_id_set)[:5]
                    id_samples.append({"page": route, "missing": miss})
            ref["collections"][key] = {"upstream_pages": len(up_routes), "nift_pages": len(our_routes),
                                       "route_coverage_pct": round(100.0 * len(up_routes & our_routes) / max(1, len(up_routes)), 2),
                                       "missing": missing[:10], "missing_count": len(missing), "extra": extra[:10], "extra_count": len(extra),
                                       "ids_total": id_total, "ids_matched": id_match,
                                       "id_coverage_pct": round(100.0 * id_match / max(1, id_total), 2), "id_missing_samples": id_samples}
            ref["routes_upstream"] += len(up_routes); ref["routes_missing_in_nift"] += len(missing); ref["routes_extra_in_nift"] += len(extra)
            ref["ids_upstream_total"] += id_total; ref["ids_matched"] += id_match
        report["checks"]["upstream_reference"] = ref

    report["issues"] = issues
    report["seconds"] = round(time.perf_counter() - t0, 3)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: report["checks"][k] for k in ("routes", "html", "docstrings", "links")}, indent=2)[:4000])
    print("issues:", len(issues), issues[:10])
    if args.strict and issues:
        raise SystemExit(1)

if __name__ == "__main__":
    main()

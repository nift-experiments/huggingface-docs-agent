#!/usr/bin/env python3
"""Structured API v2 verification: symbol coverage, anchor consistency and field shape."""
from __future__ import annotations
import argparse, json, re, sys
from collections import Counter
from pathlib import Path
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "verification" / "api-report.json"))
    args = ap.parse_args()
    pub = cfg.PUBLIC
    manifest = json.loads((cfg.GENERATED / "state" / "manifest.json").read_text(encoding="utf-8"))
    pages = manifest.get("pages") or {}
    index = json.loads((pub / "api" / "index.json").read_text(encoding="utf-8"))
    issues = []
    if index.get("version") != 2:
        issues.append(f"api/index.json version={index.get('version')}")
    expected_groups = Counter(f"{pm.get('collection')}-{pm.get('lang')}" for pm in pages.values())
    indexes = {}
    for ent in index.get("indexes") or []:
        gkey = f"{ent.get('collection')}-{ent.get('language')}"
        p = pub / "api" / f"{gkey}.json"
        if not p.is_file():
            issues.append(f"missing api index {gkey}")
            continue
        idx = json.loads(p.read_text(encoding="utf-8"))
        if idx.get("version") != 2:
            issues.append(f"{gkey}: index version {idx.get('version')}")
        page_entries = idx.get("pages") or []
        symbols = idx.get("symbols") or {}
        if idx.get("page_count") != len(page_entries):
            issues.append(f"{gkey}: page_count {idx.get('page_count')} != {len(page_entries)}")
        if idx.get("symbol_count") != sum(pg.get("symbol_count", 0) for pg in page_entries):
            issues.append(f"{gkey}: symbol_count mismatch")
        indexes[gkey] = {"pages": len(page_entries), "symbol_count": idx.get("symbol_count"),
                         "index_symbols": len(symbols), "api_pages": 0, "checked_symbols": 0,
                         "params": 0, "returns": 0, "raises": 0, "sources": 0,
                         "anchor_ok": 0, "anchor_missing": 0}
        ids_cache = {}
        seen_symbol_names = set()
        sym_occ = {}
        for pg in page_entries:
            route = pg.get("route") or ""
            api_path = pub / (pg.get("api") or "").lstrip("/")
            if not api_path.is_file():
                issues.append(f"{gkey}: missing page api {pg.get('api')}")
                continue
            payload = json.loads(api_path.read_text(encoding="utf-8"))
            indexes[gkey]["api_pages"] += 1
            if payload.get("version") != 2:
                issues.append(f"{gkey}: {pg.get('api')} version={payload.get('version')}")
            syms = payload.get("symbols") or []
            if len(syms) != pg.get("symbol_count"):
                issues.append(f"{gkey}: {pg.get('api')} symbol count {len(syms)} != {pg.get('symbol_count')}")
            if route not in ids_cache:
                htmlp = pub / (route.lstrip("/") + ".html") if route else None
                if not htmlp or not htmlp.is_file():
                    # resolve via route -> possible index path
                    safe = route.strip("/")
                    cands = [pub / (safe + ".html"), pub / safe / "index.html"]
                    htmlp = next((c for c in cands if c.is_file()), None)
                if htmlp:
                    soup = BeautifulSoup(htmlp.read_text(encoding="utf-8", errors="replace"), "html.parser")
                    ids_cache[route] = {x.get("id") for x in soup.find_all(id=True)}
                else:
                    ids_cache[route] = set()
                    issues.append(f"{gkey}: missing html for page {route}")
            page_ids = ids_cache[route]
            for s in syms:
                indexes[gkey]["checked_symbols"] += 1
                name = s.get("name") or ""
                if not name:
                    issues.append(f"{gkey}: symbol without name in {pg.get('api')}")
                for field in ("anchor", "kind", "signature", "parameters", "parameter_descriptions", "return_type", "raises"):
                    if field not in s:
                        issues.append(f"{gkey}: symbol {name} missing field {field}")
                anchor = s.get("anchor") or ""
                if not anchor:
                    issues.append(f"{gkey}: symbol {name} empty anchor")
                elif anchor in page_ids:
                    indexes[gkey]["anchor_ok"] += 1
                else:
                    indexes[gkey]["anchor_missing"] += 1
                    issues.append(f"{gkey}: page {route} missing anchor {anchor} for {name}")
                src = s.get("source")
                if src:
                    indexes[gkey]["sources"] += 1
                    if not str(src).startswith("https://github.com/"):
                        issues.append(f"{gkey}: symbol {name} source not github: {src}")
                indexes[gkey]["params"] += len(s.get("parameters") or [])
                if s.get("return_type"):
                    indexes[gkey]["returns"] += 1
                if s.get("raises"):
                    indexes[gkey]["raises"] += 1
                sym_occ.setdefault(name, []).append((route, anchor))
                if name in seen_symbol_names:
                    indexes[gkey]["duplicate_symbol_names"] = indexes[gkey].get("duplicate_symbol_names", 0) + 1
                seen_symbol_names.add(name)
        for sname, isym in symbols.items():
            occ = sym_occ.get(sname) or []
            if not occ:
                issues.append(f"{gkey}: index symbol {sname} missing from page payloads")
            elif not any(route == isym.get("page") and anchor == isym.get("anchor") for route, anchor in occ):
                issues.append(f"{gkey}: group index mismatch for {sname}")
        api_expected = sum(1 for pm in pages.values() if f"{pm.get('collection')}-{pm.get('lang')}" == gkey)
        indexes[gkey]["manifest_pages"] = api_expected
    # Verify every API page listed in indexes exists and every symbol count matches manifest metadata
    for gkey, ent in ([(f"{e.get('collection')}-{e.get('language')}", e) for e in (index.get("indexes") or [])]):
        meta_syms = 0
        for name, pm in pages.items():
            if f"{pm.get('collection')}-{pm.get('lang')}" != gkey:
                continue
            mp = cfg.GENERATED / "meta" / (name + ".json")
            if mp.is_file():
                meta = json.loads(mp.read_text(encoding="utf-8"))
                meta_syms += len(meta.get("symbols") or [])
        if indexes.get(gkey, {}).get("symbol_count") != meta_syms:
            issues.append(f"{gkey}: index symbols {indexes.get(gkey, {}).get('symbol_count')} != manifest {meta_syms}")
    # Known public symbols sanity spot checks
    spot = {}
    spot_targets = {
        "transformers-en": ["AutoTokenizer", "BertModel"],
        "huggingface_hub-en": ["HfApi"],
        "diffusers-en": ["DiffusionPipeline"],
        "datasets-en": ["Dataset"],
    }
    for gkey, names in spot_targets.items():
        p = pub / "api" / f"{gkey}.json"
        if not p.is_file():
            issues.append(f"missing spot-check index {gkey}")
            continue
        syms = json.loads(p.read_text(encoding="utf-8")).get("symbols") or {}
        def has_symbol(short):
            return any(k == short or k.endswith("." + short) or k.endswith(" " + short) for k in syms)
        spot[gkey] = {n: has_symbol(n) for n in names}
        for n, ok in spot[gkey].items():
            if not ok:
                issues.append(f"{gkey}: spot-check symbol {n} missing")
    report = {"variant": cfg.VARIANT, "groups": indexes, "spot_checks": spot,
              "issue_count": len(issues), "issues": issues[:100]}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"groups": indexes, "spot_checks": spot, "issue_count": len(issues), "sample_issues": issues[:10]}, indent=2))
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env bash
set -euo pipefail
MODE=${1:-warmup}   # warmup | bench
RUN=${2:-0}
BASE=/root/bench/r3/${MODE}
OUT=/root/out/r3
mkdir -p "$OUT" "$BASE"
names=(transformers diffusers hub hfhub datasets)
for name in "${names[@]}"; do
  case "$name" in
    transformers) pkg=transformers; repo=/root/src/transformers; env=/root/env/transformers; docs=docs/source/en; extra=(--version main); envv=(NODE_OPTIONS=--max-old-space-size=16384);;
    diffusers) pkg=diffusers; repo=/root/src/diffusers; env=/root/env/diffusers; docs=docs/source/en; extra=(--version main); envv=();;
    hub) pkg=hub-docs; repo=/root/src/hub-docs; env=/root/env/hub; docs=docs/hub; extra=(--not_python_module --version main); envv=();;
    hfhub) pkg=huggingface_hub; repo=/root/src/huggingface_hub; env=/root/env/hfhub; docs=docs/source/en; extra=(--version main); envv=();;
    datasets) pkg=datasets; repo=/root/src/datasets; env=/root/env/datasets; docs=docs/source; extra=(--version main); envv=();;
  esac
  bdir="$BASE/${name}-run${RUN}"
  if [ "$MODE" = "warmup" ]; then
    rm -rf "$bdir"; mkdir -p "$bdir"
    echo "WARMUP_START $name $(date -u +%FT%TZ)" >> "$OUT/progress.log"
    (cd "$repo" && env "${envv[@]}" "$env/bin/doc-builder" build "$pkg" "$docs" --build_dir "$bdir" "${extra[@]}" --html) > "$OUT/warmup-${name}.log" 2>&1 || { echo "WARMUP_FAIL $name"; tail -40 "$OUT/warmup-${name}.log"; exit 1; }
    if [ "$name" = "diffusers" ] && [ "${WARMUP_LANGS:-1}" = "1" ]; then
      for lang in ja ko pt zh; do
        lbdir="$BASE/${name}-${lang}-run${RUN}"
        rm -rf "$lbdir"; mkdir -p "$lbdir"
        echo "WARMUP_START diffusers-$lang $(date -u +%FT%TZ)" >> "$OUT/progress.log"
        (cd "$repo" && "$env/bin/doc-builder" build "$pkg" "docs/source/$lang" --language "$lang" --build_dir "$lbdir" "${extra[@]}" --html) > "$OUT/warmup-${name}-${lang}.log" 2>&1 || { echo "WARMUP_FAIL diffusers-$lang"; tail -40 "$OUT/warmup-${name}-${lang}.log"; exit 1; }
        echo "WARMUP_DONE diffusers-$lang $(date -u +%FT%TZ)" >> "$OUT/progress.log"
      done
    fi
    echo "WARMUP_DONE $name $(date -u +%FT%TZ)" >> "$OUT/progress.log"
  else
    rm -rf "$bdir"; mkdir -p "$bdir"
    echo "BENCH_START upstream_run${RUN}_${name} $(date -u +%FT%TZ)" >> "$OUT/progress.log"
    extra_args=()
    if [ "$name" = "transformers" ]; then extra_args+=(--env "NODE_OPTIONS=--max-old-space-size=16384"); fi
    (cd "$repo" && /root/bin/measure.py --label "r3-upstream-run${RUN}-${name}" --out "$OUT/upstream-run${RUN}-${name}.json" --log "$OUT/upstream-run${RUN}-${name}.log" "${extra_args[@]}" -- "${env}/bin/doc-builder" build "$pkg" "$docs" --build_dir "$bdir" "${extra[@]}" --html) 2>/dev/null || true
    if [ "$name" = "diffusers" ]; then
      for lang in ja ko pt zh; do
        lbdir="$BASE/${name}-${lang}-run${RUN}"
        rm -rf "$lbdir"; mkdir -p "$lbdir"
        echo "BENCH_START upstream_run${RUN}_diffusers-${lang} $(date -u +%FT%TZ)" >> "$OUT/progress.log"
        (cd "$repo" && /root/bin/measure.py --label "r3-upstream-run${RUN}-diffusers-${lang}" --out "$OUT/upstream-run${RUN}-diffusers-${lang}.json" --log "$OUT/upstream-run${RUN}-diffusers-${lang}.log" -- "${env}/bin/doc-builder" build "$pkg" "docs/source/$lang" --language "$lang" --build_dir "$lbdir" "${extra[@]}" --html) 2>/dev/null || true
        echo "BENCH_DONE upstream_run${RUN}_diffusers-${lang} $(date -u +%FT%TZ)" >> "$OUT/progress.log"
      done
    fi
    echo "BENCH_DONE upstream_run${RUN}_${name} $(date -u +%FT%TZ)" >> "$OUT/progress.log"
  fi
done
# print per-run summary counts
python3 - "$MODE" "$RUN" <<'PY'
import json,glob,os,sys
mode,run=sys.argv[1],sys.argv[2]
if mode=='bench':
    vals=[]
    for n in ['transformers','diffusers','hub','hfhub','datasets']:
        p=f'/root/out/r3/upstream-run{run}-{n}.json'
        if os.path.exists(p):
            d=json.load(open(p)); vals.append((n,d.get('label'),d.get('rc'),d.get('wall_s'),d.get('user_s'),d.get('max_rss_kib'),d.get('cg_peak_anon_mib')))
    print(json.dumps({'mode':mode,'run':run,'collections':vals,'sum_wall_s':sum(v[3] or 0 for v in vals)}))
PY

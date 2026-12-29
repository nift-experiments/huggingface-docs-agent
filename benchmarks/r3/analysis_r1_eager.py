#!/usr/bin/env python3
import json, os, shutil, subprocess, time, hashlib, statistics, sys
from pathlib import Path
OUT=Path('/root/out/r3'); OUT.mkdir(parents=True,exist_ok=True)
REPOS={'faithful':Path('/root/projects/faithful'),'agent':Path('/root/projects/agent')}
R1={'faithful':Path('/root/projects/faithful-r1'),'agent':Path('/root/projects/agent-r1')}
RES=OUT/'analysis-results.json'
PROG=OUT/'progress_analysis.jsonl'

def log(msg,**kw):
    rec={'ts':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'msg':msg}; rec.update(kw)
    with PROG.open('a') as f: f.write(json.dumps(rec)+'\n')
    print(json.dumps(rec),flush=True)

def load():
    try: return json.loads(RES.read_text())
    except Exception: return {}

def save(r): RES.write_text(json.dumps(r,indent=2)+'\n')

def measure(label,cmd,cwd,env_extra=None,timeout=1200):
    out=OUT/f'{label}.json'; logf=OUT/f'{label}.log'
    argv=['/root/bin/measure.py','--label',label,'--out',str(out),'--log',str(logf),'--cwd',str(cwd)]
    for k,v in (env_extra or {}).items(): argv+=['--env',f'{k}={v}']
    argv+=['--',*cmd]
    p=subprocess.run(argv,capture_output=True,text=True,timeout=timeout)
    rec=json.loads(out.read_text()) if out.exists() else {'label':label,'rc':p.returncode,'error':(p.stdout+p.stderr)[-1500:]}
    rec['cmd']=cmd; rec['cwd']=str(cwd); return rec

def kill_daemons():
    subprocess.run("pkill -f '[e]xtract_daemon.py' || true; rm -f /tmp/hf-extract-*.sock*",shell=True,capture_output=True)

def clean_nift(repo: Path):
    nift=repo/'.nift'
    for name in ('public','generated','identity-stage1'):
        p=nift/name
        if p.exists(): shutil.rmtree(p)
    for p in nift.glob('*'):
        if p.name in ('config.json','tracked.json'): continue
        if p.is_dir(): shutil.rmtree(p,ignore_errors=True)
        else:
            try:p.unlink()
            except OSError:pass
    try: tracked=json.loads((nift/'tracked.json').read_text()).get('tracked',[])
    except Exception: tracked=[]
    for e in tracked:
        name=e['name']
        cands=[repo/'public'/(name.rstrip('/')+'.html')] if name!='/' else [repo/'public/index.html']
        cands.append(repo/'public'/name/'index.html')
        for c in cands:
            if c.exists() and c.is_file():
                try:c.unlink()
                except OSError:pass

def html_hash(repo: Path):
    h=hashlib.sha256(); n=0; b=0
    for p in sorted((repo/'public').rglob('*.html')):
        rel=p.relative_to(repo/'public').as_posix(); data=p.read_bytes(); n+=1; b+=len(data)
        h.update(rel.encode()+b'\0'+hashlib.sha256(data).digest()+b'\n')
    return {'sha256':h.hexdigest(),'files':n,'bytes':b}

def nift_run(repo: Path,label:str,env_extra=None):
    env={'HF_SRC_ROOT':'/root/src','HF_ENV_ROOT':'/root/env','NIFT_SKIP_PREPARE':'1'}
    env.update(env_extra or {})
    rec=measure(label,['/root/bin/nift-4.24.0','build','--all'],repo,env,timeout=300)
    rec['html']=html_hash(repo)
    return rec

def template_stats(template: Path):
    txt=template.read_text()
    return {'bytes':len(txt.encode()),'lines':len(txt.splitlines()),
            'has_nav_inject':'nav := inject' in txt or 'nav := inject(d.nav' in txt,
            'has_nav_loop':'@for(item : nav.items)' in txt,
            'has_nav_url':'nav_url' in txt}

def context_stats(repo: Path):
    base=repo/'generated'/'data'/'routes'
    if not base.is_dir():
        cands=list((repo/'generated').rglob('routes'))
        base=cands[0] if cands else None
    if base is None: return {'error':'routes missing'}
    files=sorted(base.rglob('*.json'))
    sizes=[p.stat().st_size for p in files]
    navdir=repo/'generated'/'nav'
    navs=list(navdir.glob('*.json')) if navdir.is_dir() else []
    bodies=list((repo/'generated'/'bodies').rglob('*.html')) if (repo/'generated'/'bodies').is_dir() else []
    return {'route_dir':str(base),'route_files':len(files),'route_total_bytes':sum(sizes),
            'route_avg_bytes':round(sum(sizes)/len(sizes),2) if sizes else None,
            'route_median_bytes':statistics.median(sizes) if sizes else None,
            'route_max_bytes':max(sizes) if sizes else None,
            'route_min_bytes':min(sizes) if sizes else None,
            'nav_files':len(navs),'nav_total_bytes':sum(p.stat().st_size for p in navs),
            'body_files':len(bodies),'body_total_bytes':sum(p.stat().st_size for p in bodies),
            'public_html': html_hash(repo)}

def eager_template(template: Path):
    s=template.read_text()
    marker='$[ui := d.ui]'
    assert marker in s, 'missing ui binding marker'
    s=s.replace(marker,'$[ui := d.ui]$[nav := inject(d.nav_file)]',1)
    old_start=s.index('<nav class="sidebar-nav" id="sidebar-nav"')
    old_end=s.index('</nav>',old_start)+len('</nav>')
    new='''<nav class="sidebar-nav" aria-label="$[attr_escape(d.collection_title)]">
@for(item : nav.items){@if(item.kind == "group"){<div class="nav-group" style="--depth: $[item.depth]">$[html_escape(item.title)]</div>} else {@if(item.href == d.href){<a class="nav-link active" aria-current="page" style="--depth: $[item.depth]" href="$[attr_escape(item.href)]">$[html_escape(item.title)]</a>} else {<a class="nav-link" style="--depth: $[item.depth]" href="$[attr_escape(item.href)]">$[html_escape(item.title)]</a>}}}
    </nav>'''
    return s[:old_start]+new+s[old_end:]

def main():
    res=load()
    res['controlled_round1']={}; res['eager_nav']={}; res['template_engine']={}; res['sizes']={}
    # 1. Prepare Round One worktrees and run baseline prepare + Nift render
    for name in ('faithful','agent'):
        repo=R1[name]
        log('r1_prepare_start',name=name)
        kill_daemons()
        rec=measure(f'r3-r1-prepare-{name}',[str(REPOS[name]/'.venv/bin/python'),'scripts/build.py','--cold','--skip-search','--skip-exports','--profile'],repo,
                    {'HF_SRC_ROOT':'/root/src','HF_ENV_ROOT':'/root/env','NIFT_BIN':'/root/bin/nift-4.24.0'},timeout=1200)
        res['controlled_round1'][name]={'prepare_build':rec,'sizes':context_stats(repo),'template':template_stats(repo/'templates/page.html')}
        save(res); log('r1_prepare_done',name=name,wall=rec.get('wall_s'),rc=rec.get('rc'))
        # Nift-only 5 runs Round One
        runs=[]
        for i in range(1,6):
            kill_daemons(); clean_nift(repo)
            rec=nift_run(repo,f'r3-r1-niftonly-{name}-r{i}')
            runs.append(rec)
            log('r1_niftonly',name=name,run=i,wall=rec.get('wall_s'),rc=rec.get('rc'),html=rec['html']['sha256'][:12])
        res['controlled_round1'][name]['nift_only']=runs; res['controlled_round1'][name]['final_html']=runs[-1]['html']
        save(res)
    # 2. Round Two sizes + eager-nav paired
    for name in ('faithful','agent'):
        repo=REPOS[name]
        res['sizes'][name]={'contexts':context_stats(repo),'template':template_stats(repo/'templates/page.html')}
        tpl=repo/'templates/page.html'; orig=tpl.read_bytes()
        try:
            tpl.write_text(eager_template(tpl))
            # sanity build once (unmeasured) to catch nav schema issues
            kill_daemons(); clean_nift(repo)
            rec=nift_run(repo,f'r3-eager-nav-{name}-warm')
            log('eager_warm',name=name,wall=rec.get('wall_s'),rc=rec.get('rc'),html=rec['html']['sha256'][:12])
            runs=[]
            for i in range(1,6):
                kill_daemons(); clean_nift(repo)
                rec=nift_run(repo,f'r3-eager-nav-{name}-r{i}')
                runs.append(rec)
                log('eager_run',name=name,run=i,wall=rec.get('wall_s'),rc=rec.get('rc'))
            res['eager_nav'][name]={'runs':runs,'html':runs[-1]['html'],'template':template_stats(tpl)}
            save(res)
        finally:
            tpl.write_bytes(orig)
            # restore lazy built state (not measured)
            kill_daemons(); clean_nift(repo)
            rec=nift_run(repo,f'r3-restore-lazy-{name}')
            log('restore_lazy',name=name,wall=rec.get('wall_s'),rc=rec.get('rc'))
    # 3. Paired legacy vs VM-strict on both Round Two architectures (5 pairs)
    for name in ('faithful','agent'):
        repo=REPOS[name]; pairs=[]; all_equal=True
        for i in range(1,6):
            kill_daemons(); clean_nift(repo)
            leg=nift_run(repo,f'r3-engine-legacy-{name}-r{i}')
            kill_daemons(); clean_nift(repo)
            vm_stats=OUT/f'vm-stats-{name}-r{i}.jsonl'
            if vm_stats.exists(): vm_stats.unlink()
            vm=nift_run(repo,f'r3-engine-vm-{name}-r{i}',{'NIFT_VM_TEMPLATES':'1','NIFT_TEMPLATE_STATS':str(vm_stats)})
            equal=leg['html']['sha256']==vm['html']['sha256'] and leg['html']['files']==vm['html']['files']
            all_equal=all_equal and equal
            stats=[]
            if vm_stats.exists():
                for line in vm_stats.read_text().splitlines():
                    try: stats.append(json.loads(line))
                    except Exception: pass
            pairs.append({'pair':i,'legacy':leg,'vm':vm,'equal':equal,'vm_stats_records':len(stats),
                          'vm_fallbacks':sum(1 for x in stats if x.get('fallback')),
                          'vm_errors':sum(1 for x in stats if x.get('ok') is False)})
            log('engine_pair',name=name,pair=i,legacy=leg.get('wall_s'),vm=vm.get('wall_s'),equal=equal,vm_rc=vm.get('rc'),rc_len=len(stats))
        res['template_engine'][name]={'pairs':pairs,'all_equal':all_equal}
        save(res)
    log('analysis_done')

if __name__=='__main__': main()

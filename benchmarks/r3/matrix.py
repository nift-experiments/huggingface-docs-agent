#!/usr/bin/env python3
import json, os, shutil, subprocess, sys, time, hashlib, socket, re
from pathlib import Path
OUT=Path('/root/out/r3'); OUT.mkdir(parents=True,exist_ok=True)
REPOS={'faithful':Path('/root/projects/faithful'),'agent':Path('/root/projects/agent')}
PROGRESS=OUT/'progress_matrix.jsonl'
RES=OUT/'matrix-results.json'

def log(msg, **kw):
    rec={'ts':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'msg':msg,'host':socket.gethostname()}
    rec.update(kw)
    with PROGRESS.open('a') as f: f.write(json.dumps(rec)+'\n')
    print(json.dumps(rec), flush=True)

def load():
    try: return json.loads(RES.read_text())
    except Exception: return {'upstream_runs':{},'cold':{'faithful':[],'agent':[]},'noop':{'faithful':[],'agent':[]},'nift_only':{'faithful':[],'agent':[]}}

def save(res):
    RES.write_text(json.dumps(res,indent=2)+'\n')

def run_measure(label, cmd, cwd, env_extra=None, timeout=3600):
    out=OUT/f'{label}.json'; logf=OUT/f'{label}.log'
    argv=['/root/bin/measure.py','--label',label,'--out',str(out),'--log',str(logf),'--cwd',str(cwd)]
    for k,v in (env_extra or {}).items(): argv += ['--env',f'{k}={v}']
    argv += ['--',*cmd]
    t0=time.time()
    p=subprocess.run(argv,capture_output=True,text=True,timeout=timeout)
    rec=json.loads(out.read_text()) if out.exists() else {'label':label,'rc':p.returncode,'error':(p.stdout+p.stderr)[-1500:]}
    rec['runner_rc']=p.returncode
    rec['started_epoch']=t0
    rec['finished_epoch']=time.time()
    rec['cmd']=cmd; rec['cwd']=str(cwd)
    return rec

def kill_daemons():
    subprocess.run("pkill -f '[e]xtract_daemon.py' || true; rm -f /tmp/hf-extract-*.sock*", shell=True, capture_output=True)

def manifest_hash(root: Path):
    root=Path(root)
    h=hashlib.sha256(); count=0; total=0; files=[]; html=0
    for p in sorted(root.rglob('*')):
        if not p.is_file(): continue
        rel=p.relative_to(root).as_posix()
        data=p.read_bytes(); count+=1; total+=len(data)
        if rel.endswith('.html'): html+=1
        h.update(rel.encode()+b'\0'+hashlib.sha256(data).digest()+b'\n')
    return {'sha256':h.hexdigest(), 'files':count, 'bytes':total, 'html':html}

def clean_nift(repo: Path):
    nift=repo/'.nift'
    for name in ('public','generated','identity-stage1'):
        p=nift/name
        if p.exists(): shutil.rmtree(p)
    for p in nift.glob('*'):
        if p.name in ('config.json','tracked.json'): continue
        if p.is_dir(): shutil.rmtree(p, ignore_errors=True)
        else:
            try: p.unlink()
            except OSError: pass
    try:
        tracked=json.loads((nift/'tracked.json').read_text()).get('tracked',[])
    except Exception:
        tracked=[]
    for e in tracked:
        name=e['name']
        # public/<name>.html is output; tracked name may end with slash
        hp=repo/'public'/(name.rstrip('/')+'.html') if name!='/' else repo/'public/index.html'
        for c in (hp, repo/'public'/name/'index.html'):
            if c.exists() and c.is_file():
                try: c.unlink()
                except OSError: pass

def cold_nift_run(name, run):
    repo=REPOS[name]
    kill_daemons()
    label=f'r3-cold-{name}-r{run}'
    log('cold_start',name=name,run=run)
    rec=run_measure(label,[str(repo/'.venv/bin/python'),'scripts/build.py','--cold','--profile'],repo,
                    {'HF_SRC_ROOT':'/root/src','HF_ENV_ROOT':'/root/env','NIFT_BIN':'/root/bin/nift-4.24.0'},timeout=1200)
    try:
        rep=json.loads((repo/'generated/build-report.json').read_text())
        (OUT/f'{label}-build-report.json').write_text(json.dumps(rep,indent=2)+'\n')
        rec['build_report']=rep
    except Exception as e: rec['build_report_error']=str(e)
    rec['manifest']=manifest_hash(repo/'public')
    (OUT/f'{label}-manifest.json').write_text(json.dumps(rec['manifest'],indent=2)+'\n')
    log('cold_done',name=name,run=run,wall=rec.get('wall_s'),rc=rec.get('rc'),manifest=rec['manifest']['sha256'][:16])
    return rec

def noop_run(name, run):
    repo=REPOS[name]; label=f'r3-noop-{name}-r{run}'
    log('noop_start',name=name,run=run)
    rec=run_measure(label,[str(repo/'.venv/bin/python'),'scripts/build.py'],repo,
                    {'HF_SRC_ROOT':'/root/src','HF_ENV_ROOT':'/root/env','NIFT_BIN':'/root/bin/nift-4.24.0'},timeout=300)
    rec['manifest']=manifest_hash(repo/'public')
    log('noop_done',name=name,run=run,wall=rec.get('wall_s'),rc=rec.get('rc'),manifest=rec['manifest']['sha256'][:16])
    return rec

def nift_only_run(name, run, engine='legacy'):
    repo=REPOS[name]; kill_daemons(); clean_nift(repo)
    label=f'r3-niftonly-{engine}-{name}-r{run}'
    env={'HF_SRC_ROOT':'/root/src','HF_ENV_ROOT':'/root/env','NIFT_SKIP_PREPARE':'1'}
    if engine!='legacy':
        env['NIFT_VM_TEMPLATES']='1'
    log('niftonly_start',name=name,run=run,engine=engine)
    rec=run_measure(label,['/root/bin/nift-4.24.0','build','--all'],repo,env,timeout=300)
    rec['html_manifest']=manifest_hash(repo/'public')
    # hash only html+assets? full public includes other files unchanged; store html hash separately
    hh=hashlib.sha256(); nhtml=0; hbytes=0
    for p in sorted((repo/'public').rglob('*.html')):
        rel=p.relative_to(repo/'public').as_posix(); data=p.read_bytes(); nhtml+=1; hbytes+=len(data)
        hh.update(rel.encode()+b'\0'+hashlib.sha256(data).digest()+b'\n')
    rec['html_only']={'sha256':hh.hexdigest(),'files':nhtml,'bytes':hbytes}
    log('niftonly_done',name=name,run=run,engine=engine,wall=rec.get('wall_s'),rc=rec.get('rc'),html=rec['html_only']['sha256'][:16])
    return rec

def upstream_run(run):
    log('upstream_start',run=run)
    p=subprocess.run(['bash','/root/r3_upstream.sh','bench',str(run)],capture_output=True,text=True,timeout=3600)
    cols={}
    for jf in sorted(OUT.glob(f'upstream-run{run}-*.json')):
        key=jf.stem[len(f'upstream-run{run}-'):]
        cols[key]=json.loads(jf.read_text())
    if not cols:
        cols={'error':{'label':f'upstream-run{run}','rc':None,'error':p.stdout[-500:]+p.stderr[-500:]}}
    res={'run':run,'collections':cols,
         'sum_wall_s':round(sum((v.get('wall_s') or 0) for v in cols.values()),4),
         'sum_user_s':round(sum((v.get('user_s') or 0) for v in cols.values()),4),
         'sum_system_s':round(sum((v.get('system_s') or 0) for v in cols.values()),4),
         'max_rss_kib':max((v.get('max_rss_kib') or 0) for v in cols.values()),
         'max_cg_peak_anon_mib':max((v.get('cg_peak_anon_mib') or 0) for v in cols.values()),
         'max_cg_peak_current_mib':max((v.get('cg_peak_current_mib') or 0) for v in cols.values()),
         'all_rc0':all(v.get('rc')==0 for v in cols.values())}
    log('upstream_done',run=run,sum_wall=res['sum_wall_s'],all_rc0=res['all_rc0'])
    return res

def main():
    res=load()
    res['host']={'uname':list(map(str,os.uname())), 'started':time.time()}
    try: res['host']['machine']=Path('/root/out/machine.txt').read_text()
    except Exception: pass
    try:
        for k,repo in REPOS.items():
            res.setdefault('commits',{})[k]=subprocess.run(['git','-C',str(repo),'rev-parse','HEAD'],capture_output=True,text=True).stdout.strip()
    except Exception: pass
    save(res)
    # Interleaved cold matrix
    for run in (1,2,3):
        res['upstream_runs'][f'run{run}']=upstream_run(run); save(res)
        for name in ('faithful','agent'):
            res['cold'][name].append(cold_nift_run(name,run)); save(res)
    for run in (4,5):
        for name in ('faithful','agent'):
            res['cold'][name].append(cold_nift_run(name,run)); save(res)
    # No-op 5 each, interleaved
    for run in range(1,6):
        for name in ('faithful','agent'):
            res['noop'][name].append(noop_run(name,run)); save(res)
    # Nift-only legacy 5 each interleaved
    for run in range(1,6):
        for name in ('faithful','agent'):
            res['nift_only'][name].append(nift_only_run(name,run,'legacy')); save(res)
    log('matrix_done')

if __name__=='__main__':
    main()

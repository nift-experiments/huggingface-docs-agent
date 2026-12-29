#!/usr/bin/env python3
import json, shutil, subprocess, time, hashlib
from pathlib import Path
OUT=Path('/root/out/r3'); REPOS={'faithful':Path('/root/projects/faithful'),'agent':Path('/root/projects/agent')}
RES=OUT/'analysis-results.json'; PROG=OUT/'progress_analysis.jsonl'
def log(msg,**kw):
 rec={'ts':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'msg':msg}; rec.update(kw)
 with PROG.open('a') as f: f.write(json.dumps(rec)+'\n')
 print(json.dumps(rec),flush=True)
def load():
 try:return json.loads(RES.read_text())
 except Exception:return {}
def save(r):RES.write_text(json.dumps(r,indent=2)+'\n')
def measure(label,cmd,cwd,env_extra=None,timeout=1200):
 out=OUT/f'{label}.json'; logf=OUT/f'{label}.log'
 argv=['/root/bin/measure.py','--label',label,'--out',str(out),'--log',str(logf),'--cwd',str(cwd)]
 for k,v in (env_extra or {}).items(): argv+=['--env',f'{k}={v}']
 argv+=['--',*cmd]
 p=subprocess.run(argv,capture_output=True,text=True,timeout=timeout)
 return json.loads(out.read_text()) if out.exists() else {'label':label,'rc':p.returncode,'error':(p.stdout+p.stderr)[-1500:]}
def kill(): subprocess.run("pkill -f '[e]xtract_daemon.py' || true; rm -f /tmp/hf-extract-*.sock*",shell=True,capture_output=True)
def clean(repo):
 nift=repo/'.nift'
 for name in ('public','generated','identity-stage1'):
  p=nift/name
  if p.exists():shutil.rmtree(p)
 for p in nift.glob('*'):
  if p.name in ('config.json','tracked.json'):continue
  if p.is_dir():shutil.rmtree(p,ignore_errors=True)
  else:
   try:p.unlink()
   except OSError:pass
 try:tracked=json.loads((nift/'tracked.json').read_text()).get('tracked',[])
 except Exception:tracked=[]
 for e in tracked:
  nm=e['name']; cands=[repo/'public'/(nm.rstrip('/')+'.html')] if nm!='/' else [repo/'public/index.html']; cands.append(repo/'public'/nm/'index.html')
  for c in cands:
   if c.exists() and c.is_file():
    try:c.unlink()
    except OSError:pass
def html_hash(repo):
 h=hashlib.sha256(); n=0; b=0
 for p in sorted((repo/'public').rglob('*.html')):
  rel=p.relative_to(repo/'public').as_posix(); data=p.read_bytes(); n+=1; b+=len(data)
  h.update(rel.encode()+b'\0'+hashlib.sha256(data).digest()+b'\n')
 return {'sha256':h.hexdigest(),'files':n,'bytes':b}
def nift_run(repo,label,env_extra=None):
 env={'HF_SRC_ROOT':'/root/src','HF_ENV_ROOT':'/root/env','NIFT_SKIP_PREPARE':'1'}; env.update(env_extra or {})
 rec=measure(label,['/root/bin/nift-4.24.0','build','--all'],repo,env,300); rec['html']=html_hash(repo); return rec
def eager_template(tpl:Path):
 s=tpl.read_text(); marker='$[ui := d.ui]'; assert marker in s
 s=s.replace(marker,'$[ui := d.ui]$[nav := inject(d.nav_file)]',1)
 if '<nav class="sidebar-nav" id="sidebar-nav"' in s:
  st=s.index('<nav class="sidebar-nav" id="sidebar-nav"'); en=s.index('</nav>',st)+6
  new='''<nav class="sidebar-nav" aria-label="$[attr_escape(d.collection_title)]">
@for(item : nav.items){@if(item.kind == "group"){<div class="nav-group" style="--depth: $[item.depth]">$[html_escape(item.title)]</div>} else {@if(item.href == d.href){<a class="nav-link active" aria-current="page" style="--depth: $[item.depth]" href="$[attr_escape(item.href)]">$[html_escape(item.title)]</a>} else {<a class="nav-link" style="--depth: $[item.depth]" href="$[attr_escape(item.href)]">$[html_escape(item.title)]</a>}}}
    </nav>'''
 else:
  st=s.index('<div class="sidebar-nav" id="sidebar-nav"'); en=s.index('</div>',st)+6
  new='''<div class="sidebar-nav" id="sidebar-nav">
@for(item : nav.items){@if(item.kind == "group"){<div class="grp" style="--d:$[item.depth]">$[html_escape(item.title)]</div>} else {@if(item.href == d.href){<a class="lnk on" aria-current="page" style="--d:$[item.depth]" href="$[attr_escape(item.href)]">$[html_escape(item.title)]</a>} else {<a class="lnk" style="--d:$[item.depth]" href="$[attr_escape(item.href)]">$[html_escape(item.title)]</a>}}}
    </div>'''
 return s[:st]+new+s[en:]
def template_stats(tpl):
 t=tpl.read_text(); return {'bytes':len(t.encode()),'lines':len(t.splitlines()),'has_nav_inject':'nav := inject' in t,'has_nav_loop':'@for(item : nav.items)' in t,'has_nav_url':'nav_url' in t}
def main():
 res=load()
 # finish agent eager
 if 'agent' not in res.get('eager_nav',{}):
  repo=REPOS['agent']; tpl=repo/'templates/page.html'; orig=tpl.read_bytes()
  try:
   tpl.write_text(eager_template(tpl))
   kill();clean(repo);w=nift_run(repo,'r3-eager-nav-agent-warm');log('eager_warm',name='agent',wall=w.get('wall_s'),rc=w.get('rc'))
   runs=[]
   for i in range(1,6):
    kill();clean(repo);r=nift_run(repo,f'r3-eager-nav-agent-r{i}'); runs.append(r); log('eager_run',name='agent',run=i,wall=r.get('wall_s'),rc=r.get('rc'))
   res.setdefault('eager_nav',{})['agent']={'runs':runs,'html':runs[-1]['html'],'template':template_stats(tpl)}
   save(res)
  finally:
   tpl.write_bytes(orig); kill();clean(repo); r=nift_run(repo,'r3-restore-lazy-agent'); log('restore_lazy',name='agent',wall=r.get('wall_s'),rc=r.get('rc'))
 # VM paired for both
 res.setdefault('template_engine',{})
 for name in ('faithful','agent'):
  repo=REPOS[name]; pairs=[]; all_equal=True
  for i in range(1,6):
   kill();clean(repo); leg=nift_run(repo,f'r3-engine-legacy-{name}-r{i}')
   kill();clean(repo); vs=OUT/f'vm-stats-{name}-r{i}.jsonl'
   if vs.exists():vs.unlink()
   vm=nift_run(repo,f'r3-engine-vm-{name}-r{i}',{'NIFT_VM_TEMPLATES':'1','NIFT_TEMPLATE_STATS':str(vs)})
   equal=leg['html']['sha256']==vm['html']['sha256'] and leg['html']['files']==vm['html']['files']; all_equal=all_equal and equal
   stats=[]
   if vs.exists():
    for line in vs.read_text().splitlines():
     try:stats.append(json.loads(line))
     except Exception:pass
   pairs.append({'pair':i,'legacy':leg,'vm':vm,'equal':equal,'vm_stats_records':len(stats),'vm_fallbacks':sum(1 for x in stats if x.get('fallback')),'vm_errors':sum(1 for x in stats if x.get('ok') is False)})
   log('engine_pair',name=name,pair=i,legacy=leg.get('wall_s'),vm=vm.get('wall_s'),equal=equal,vm_rc=vm.get('rc'),stats_len=len(stats))
  res['template_engine'][name]={'pairs':pairs,'all_equal':all_equal}; save(res)
 # restore lazy built state for both
 for name in ('faithful','agent'):
  repo=REPOS[name]; kill(); clean(repo); r=nift_run(repo,f'r3-restore-final-{name}'); log('restore_final',name=name,wall=r.get('wall_s'),rc=r.get('rc'))
 log('part2_done')
if __name__=='__main__':main()

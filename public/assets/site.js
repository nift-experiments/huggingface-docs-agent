(function(){
  "use strict";
  const html=document.documentElement;
  const storeKey="hf-docs-theme";
  try{const saved=localStorage.getItem(storeKey); if(saved){html.setAttribute("data-theme",saved);}}catch(e){}
  function enhanceA11y(){
    document.querySelectorAll('.prose img:not([alt])').forEach(img=>img.setAttribute('alt',''));
    document.querySelectorAll('.prose pre, .prose table, .math-display, .mermaid-diagram').forEach(el=>{
      if(!el.hasAttribute('tabindex')) el.setAttribute('tabindex','0');
    });
  }
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',enhanceA11y); else enhanceA11y();
  document.addEventListener("click",function(ev){
    const t=ev.target.closest("[data-copy-code]");
    if(t){const block=t.closest(".code-block")||t.closest(".highlight"); const pre=block&&block.querySelector("pre"); if(pre&&navigator.clipboard){navigator.clipboard.writeText(pre.innerText).then(()=>{const old=t.textContent;t.textContent="Copied";setTimeout(()=>t.textContent=old,1200);});} return;}
    const cp=ev.target.closest("[data-copy-page]");
    if(cp){const link=document.querySelector("a[data-markdown-link]"); const href=link?link.href:(location.href.split("#")[0]+".md"); fetch(href).then(r=>r.ok?r.text():Promise.reject()).then(txt=>{if(navigator.clipboard) return navigator.clipboard.writeText(txt);}).then(()=>{const old=cp.textContent;cp.textContent="Copied";setTimeout(()=>cp.textContent=old,1200);}).catch(()=>{}); return;}
  });


  // Navigation shell: rendered from compact shared JSON so navigation changes do not invalidate pages.
  const navRoot = document.getElementById("sidebar-nav");
  if (navRoot && navRoot.dataset.navUrl) {
    const agentNav = navRoot.dataset.variant === "agent" || document.body.classList.contains("variant-agent");
    const curHref = navRoot.dataset.currentHref || "";
    fetch(navRoot.dataset.navUrl).then(r => r.ok ? r.json() : null).then(nav => {
      if (!nav || !Array.isArray(nav.items)) return;
      const frag = document.createDocumentFragment();
      nav.items.forEach(item => {
        if (item.kind === "group") {
          const el = document.createElement("div");
          el.className = agentNav ? "grp" : "nav-group";
          el.style.setProperty(agentNav ? "--d" : "--depth", String(item.depth || 0));
          el.textContent = item.title || "";
          frag.appendChild(el);
        } else {
          const a = document.createElement("a");
          const active = item.href === curHref;
          a.className = agentNav ? ("lnk" + (active ? " on" : "")) : ("nav-link" + (active ? " active" : ""));
          a.style.setProperty(agentNav ? "--d" : "--depth", String(item.depth || 0));
          a.href = item.href || "#";
          a.textContent = item.title || "";
          if (active) a.setAttribute("aria-current", "page");
          frag.appendChild(a);
        }
      });
      navRoot.appendChild(frag);
      const activeNav = navRoot.querySelector(agentNav ? ".lnk.on" : ".nav-link.active");
      const sidebarEl = document.getElementById("sidebar");
      if (activeNav && sidebarEl && !window.matchMedia("(max-width: 860px)").matches) {
        const top = activeNav.offsetTop;
        if (sidebarEl.scrollHeight > sidebarEl.clientHeight) sidebarEl.scrollTop = Math.max(0, top - sidebarEl.clientHeight / 3);
      }
    }).catch(() => {});
  }

  // Theme toggle
  document.querySelectorAll(".theme-toggle").forEach(btn=>{
    btn.addEventListener("click",()=>{
      const cur=html.getAttribute("data-theme")||"auto";
      const next=cur==="dark"?"light":"dark";
      html.setAttribute("data-theme",next);
      try{localStorage.setItem(storeKey,next);}catch(e){}
    });
  });

  // Mobile sidebar
  const navToggle=document.querySelector(".nav-toggle");
  const sidebar=document.getElementById("sidebar");
  if(navToggle&&sidebar){
    navToggle.addEventListener("click",()=>{
      const open=sidebar.classList.toggle("open");
      navToggle.setAttribute("aria-expanded",open?"true":"false");
    });
  }
  const activeNav=document.querySelector(".nav-link.active");
  if(activeNav&&sidebar&&!window.matchMedia("(max-width: 860px)").matches){
    const top=activeNav.offsetTop; const sh=sidebar.scrollHeight;
    if(sh>sidebar.clientHeight){sidebar.scrollTop=Math.max(0,top-sidebar.clientHeight/3);}
  }

  // hfoptions tabs (groups with same id sync)
  function applyOption(id,label){
    document.querySelectorAll('[data-hf-options="'+CSS.escape(id)+'"]').forEach(g=>{
      g.querySelectorAll(".hf-tab").forEach(b=>b.setAttribute("aria-selected",b.dataset.option===label?"true":"false"));
      g.querySelectorAll(".hf-option").forEach(p=>{p.hidden=p.dataset.option!==label;});
    });
    try{const u=new URL(location.href); u.searchParams.set(id,label); history.replaceState(null,"",u);}catch(e){}
  }
  document.querySelectorAll(".hf-options").forEach(g=>{
    const id=g.dataset.hfOptions; const tabs=[...g.querySelectorAll(".hf-tab")];
    if(!tabs.length) return;
    let initial=tabs[0].dataset.option;
    try{const q=new URL(location.href).searchParams.get(id); if(q&&tabs.some(t=>t.dataset.option===q)) initial=q;}catch(e){}
    applyOption(id,initial);
    tabs.forEach(btn=>btn.addEventListener("click",()=>applyOption(id,btn.dataset.option)));
    g.querySelector(".hf-tabs").addEventListener("keydown",ev=>{
      const cur=document.activeElement; if(!cur.classList.contains("hf-tab")) return;
      const i=tabs.indexOf(cur); let ni=i;
      if(ev.key==="ArrowRight") ni=(i+1)%tabs.length; else if(ev.key==="ArrowLeft") ni=(i-1+tabs.length)%tabs.length; else if(ev.key==="Home") ni=0; else if(ev.key==="End") ni=tabs.length-1; else return;
      ev.preventDefault(); tabs[ni].focus(); tabs[ni].click();
    });
  });

  // Framework content (PyTorch / TensorFlow / JAX), controlled by ?fw=
  const fwGroups=[...document.querySelectorAll(".framework-content")];
  if(fwGroups.length){
    const names=["pt","tf","jax"]; const labels={pt:"PyTorch",tf:"TensorFlow",jax:"JAX"};
    function fwValue(){try{return new URL(location.href).searchParams.get("fw")||"pt";}catch(e){return "pt";}}
    function setFw(v){
      document.querySelectorAll(".fw-block").forEach(b=>{b.hidden=b.dataset.framework!==v;});
      fwGroups.forEach(g=>g.querySelectorAll(".fw-controls button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.fw===v?"true":"false")));
    }
    fwGroups.forEach(g=>{
      const avail=["pt","tf","jax"].filter(n=>g.querySelector('.fw-block[data-framework="'+n+'"]'));
      if(avail.length>1){
        const ctrl=document.createElement("div"); ctrl.className="fw-controls";
        avail.forEach(n=>{const b=document.createElement("button"); b.type="button"; b.dataset.fw=n; b.textContent=labels[n]; b.addEventListener("click",()=>setFw(n)); ctrl.appendChild(b);});
        g.insertBefore(ctrl,g.firstChild);
      }
    });
    setFw(fwValue());
  }
  // split code blocks local tabs
  document.querySelectorAll(".split-code-group").forEach(g=>{
    const blocks=[...g.querySelectorAll(".split-code")];
    if(blocks.length<2) return;
    const ctrl=document.createElement("div"); ctrl.className="split-controls";
    blocks.forEach((b,i)=>{
      const btn=document.createElement("button"); btn.type="button"; btn.textContent=b.querySelector(".split-label").textContent;
      btn.addEventListener("click",()=>{blocks.forEach(x=>x.hidden=true); b.hidden=false; ctrl.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed","false")); btn.setAttribute("aria-pressed","true");});
      if(i===0) btn.setAttribute("aria-pressed","true");
      ctrl.appendChild(btn);
    });
    g.insertBefore(ctrl,g.firstChild);
  });

  // Math
  if(window.katex){
    document.querySelectorAll(".math-inline,.math-display").forEach(el=>{
      const tex=el.getAttribute("data-tex")||el.textContent;
      try{katex.render(tex,el,{displayMode:el.classList.contains("math-display"),throwOnError:false});}catch(e){}
    });
  }
  // Mermaid
  if(window.mermaid){
    try{mermaid.initialize({startOnLoad:true,securityLevel:"strict"});}catch(e){}
  }

  // Search
  const dialog=document.getElementById("search-dialog");
  if(dialog){
    const input=document.getElementById("search-input");
    const results=document.getElementById("search-results");
    const colSel=document.getElementById("search-collection");
    const langSel=document.getElementById("search-language");
    const scopeBox=document.getElementById("search-scope-current");
    const base=dialog.dataset.base||"";
    const current=window.HF_DOCS_CURRENT||{};
    let manifest=null; const cache=new Map(); let timer=null;
    function esc(s){return s;}
    async function loadManifest(){
      if(manifest) return manifest;
      const r=await fetch(dialog.dataset.manifest); manifest=await r.json();
      colSel.innerHTML='<option value="">All collections</option>';
      manifest.collections.forEach(c=>{const o=document.createElement("option"); o.value=c.key; o.textContent=c.title; colSel.appendChild(o);});
      return manifest;
    }
    function populateLangs(){
      const c=manifest&&manifest.collections.find(x=>x.key===colSel.value);
      langSel.innerHTML='<option value="">All languages</option>';
      const langs=c?c.languages:[]; const seen=new Set();
      langs.forEach(l=>{if(seen.has(l.lang)) return; seen.add(l.lang); const o=document.createElement("option"); o.value=l.lang; o.textContent=l.label; langSel.appendChild(o);});
      if(c&&current.language) langSel.value=current.language;
    }
    function indexesFor(){
      const out=[];
      if(!manifest) return out;
      manifest.collections.forEach(c=>{
        if(colSel.value&&c.key!==colSel.value) return;
        c.languages.forEach(l=>{ if(langSel.value&&l.lang!==langSel.value) return; out.push(l); });
      });
      return out;
    }
    async function fetchJsonMaybeGz(s){
      if(s.url && s.url.endsWith(".gz") && typeof DecompressionStream !== "undefined"){
        try{
          const r=await fetch(base+s.url);
          if(r.ok && r.body){
            const text=await new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).text();
            return JSON.parse(text);
          }
        }catch(e){}
      }
      const r=await fetch(base+(s.json_url||s.url));
      return await r.json();
    }
    async function loadIndex(l){
      const key=l.key||l.url;
      if(cache.has(key)) return cache.get(key);
      const shards=(l.shards && l.shards.length)?l.shards:[l];
      const results=await Promise.all(shards.map(fetchJsonMaybeGz));
      const merged={records:[]};
      for(const j of results){ if(j && Array.isArray(j.records)) merged.records.push(...j.records); }
      cache.set(key,merged); return merged;
    }
    function terms(q){return q.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").split(/[^a-z0-9_.#-]+/).filter(x=>x.length>1);}
    function scoreRecord(rec,ts,q){
      const t=(rec[0]||""); const u=(rec[1]||""); const hs=rec[2]||[]; const as=rec[3]||[]; const x=(rec[4]||"");
      const tl=t.toLowerCase(), ul=u.toLowerCase(), hl=hs.join(" ").toLowerCase(), al=as.join(" ").toLowerCase(), xl=x.toLowerCase();
      let score=0;
      if(tl.includes(q)) score+=30;
      if(al.includes(q)) score+=16;
      if(hl.includes(q)) score+=8;
      for(const term of ts){
        let hit=0;
        if(tl.includes(term)) {score+=8;hit++;}
        if(al.includes(term)) {score+=5;hit++;}
        if(hl.includes(term)) {score+=3;hit++;}
        if(xl.includes(term)) {score+=1;hit++;}
        if(!hit) return -1;
      }
      return score;
    }
    function snippet(x,q){const i=x.toLowerCase().indexOf(q); if(i<0) return x.slice(0,160); const a=Math.max(0,i-70); return (a?"…":"")+x.slice(a,i+150)+(i+150<x.length?"…":"");}
    async function runSearch(){
      if(!manifest) await loadManifest();
      const q=input.value.trim(); results.innerHTML="";
      if(q.length<1){results.innerHTML='<p class="search-empty">Type to search titles, API symbols, headings and page text.</p>'; return;}
      const ts=terms(q); if(!ts.length) return;
      const ql=q.toLowerCase();
      const idxs=indexesFor(); if(!idxs.length){results.innerHTML='<p class="search-empty">No indexes selected.</p>'; return;}
      const all=[];
      for(const l of idxs){
        let j; try{j=await loadIndex(l);}catch(e){continue;}
        for(const rec of (j.records||[])){const s=scoreRecord(rec,ts,ql); if(s>=0) all.push([s,rec,l]);}
      }
      all.sort((a,b)=>b[0]-a[0]);
      const top=all.slice(0,50);
      if(!top.length){results.innerHTML='<p class="search-empty">'+dialog.dataset.empty+'</p>'; return;}
      top.forEach(([s,rec,l])=>{
        const a=document.createElement("a"); a.className="search-result"; a.href=base+rec[1];
        a.setAttribute("role","option");
        const strong=document.createElement("strong"); strong.textContent=rec[0]||rec[1];
        const small=document.createElement("small"); small.textContent=(l.collection_title||l.collection)+" · "+l.lang+" · "+rec[1];
        const p=document.createElement("p"); p.textContent=snippet(rec[4]||"",ql);
        a.append(strong,small,p); results.appendChild(a);
      });
    }
    function schedule(){if(timer) clearTimeout(timer); timer=setTimeout(runSearch,90);}
    async function openSearch(){
      dialog.hidden=false; await loadManifest();
      colSel.innerHTML='<option value="">All collections</option>';
      manifest.collections.forEach(c=>{const o=document.createElement("option"); o.value=c.key; o.textContent=c.title; colSel.appendChild(o);});
      if(current.collection){colSel.value=current.collection;}
      populateLangs(); if(current.language) langSel.value=current.language;
      scopeBox.checked=true;
      input.value=""; input.focus(); results.innerHTML='<p class="search-empty">Type to search titles, API symbols, headings and page text.</p>';
    }
    function closeSearch(){dialog.hidden=true; input.blur();}
    document.querySelectorAll(".search-open").forEach(b=>b.addEventListener("click",ev=>{ev.preventDefault(); openSearch();}));
    dialog.querySelector(".search-close").addEventListener("click",closeSearch);
    dialog.addEventListener("click",ev=>{if(ev.target===dialog) closeSearch();});
    document.addEventListener("keydown",ev=>{
      if(ev.key==="/"&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)){ev.preventDefault(); openSearch();}
      if(ev.key==="Escape"&&!dialog.hidden){closeSearch();}
    });
    input.addEventListener("input",schedule);
    colSel.addEventListener("change",()=>{populateLangs(); runSearch();});
    langSel.addEventListener("change",()=>runSearch());
    scopeBox.addEventListener("change",()=>{ if(scopeBox.checked){colSel.value=current.collection||""; populateLangs(); if(current.language) langSel.value=current.language;} else {colSel.value=""; populateLangs(); langSel.value="";} runSearch();});
  }
})();

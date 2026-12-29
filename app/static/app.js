const $=id=>document.getElementById(id);let selected=new Map();let currentJob=null;
function updateSelection(){ $("selectionCount").textContent=selected.size+" repositories selected";$("exportBtn").disabled=selected.size===0;}
function renderResults(items){const root=$("results");root.innerHTML="";if(!items.length){root.innerHTML='<div class="empty">No repositories found. Try a broader search term.</div>';return;}for(const r of items){const key=r.platform+":"+r.full_name;const el=document.createElement("article");el.className="card";const check=document.createElement("input");check.type="checkbox";check.checked=selected.has(key);check.addEventListener("change",()=>{if(check.checked)selected.set(key,r);else selected.delete(key);updateSelection();});const body=document.createElement("div");const title=document.createElement("h3");const a=document.createElement("a");a.href=r.url;a.target="_blank";a.rel="noopener";a.textContent=r.full_name;a.append(document.createTextNode(" ↗"));title.append(a);const desc=document.createElement("p");desc.textContent=r.description||"No description provided.";const meta=document.createElement("div");meta.className="meta";meta.textContent=r.platform.toUpperCase()+" · "+(r.kind||"repository")+" · "+(r.language||"Unknown")+" · ★ "+(r.stars||0);body.append(title,desc,meta);el.append(check,body);root.append(el);}}
$("searchBtn").addEventListener("click",async()=>{const query=$("query").value.trim();if(query.length<2)return;const btn=$("searchBtn");btn.disabled=true;btn.textContent="Searching…";$("resultCount").textContent="Searching connected platforms";try{const platforms=[...document.querySelectorAll(".sources input:checked")].map(x=>x.value);const res=await fetch("/api/search",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({query,language:$("language").value,limit:10,platforms})});const data=await res.json();if(!res.ok)throw new Error(data.detail||"Search failed");$("resultCount").textContent=data.count+" results";renderResults(data.results);}catch(e){$("results").textContent=e.message;}finally{btn.disabled=false;btn.textContent="Search";}});
$("query").addEventListener("keydown",e=>{if(e.key==="Enter")$("searchBtn").click();});
$("exportBtn").addEventListener("click",async()=>{const btn=$("exportBtn");btn.disabled=true;btn.textContent="Starting…";$("jobPanel").classList.remove("hidden");$("jobStatus").textContent="Starting repository mirroring…";try{const res=await fetch("/api/exports",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({repositories:[...selected.values()],batch_size:Number($("batchSize").value)})});const data=await res.json();if(!res.ok)throw new Error(data.detail||"Could not start export");currentJob=data.id;pollJob();}catch(e){$("jobStatus").textContent=e.message;btn.disabled=false;}});
async function pollJob(){if(!currentJob)return;try{const r=await fetch("/api/exports/"+currentJob);const j=await r.json();$("jobStatus").textContent="Status: "+j.status+" · "+(j.total_entries||0)+" source files · "+(j.total_pdfs||0)+" PDFs";$("warnings").textContent=(j.warnings||[]).join(" · ");if(j.status==="completed"){$("downloadLink").href="/api/exports/"+currentJob+"/download";$("downloadLink").classList.remove("hidden");$("exportBtn").disabled=false;$("exportBtn").textContent="Mirror selected → PDFs";return;}if(j.status==="failed"){$("jobStatus").textContent+=" · "+j.error;$("exportBtn").disabled=false;$("exportBtn").textContent="Retry export";return;}setTimeout(pollJob,1800);}catch(e){$("jobStatus").textContent="Unable to read job status: "+e.message;}}
updateSelection();

async function loadHistory(){
 const root=$("exportHistory"); if(!root)return;
 try{
  const response=await fetch("/api/exports?limit=20");const data=await response.json();
  if(!response.ok)throw new Error(data.detail||"History unavailable");
  root.innerHTML="";
  if(!data.jobs.length){root.textContent="No exports yet.";return;}
  for(const job of data.jobs){
   const row=document.createElement("div");row.className="historyRow";
   const label=document.createElement("span");
   const created=job.created_at?new Date(job.created_at).toLocaleString():"";
   label.textContent=created+" · "+job.status+" · "+job.total_entries+" entries · "+job.total_pdfs+" PDFs";
   row.append(label);
   if(job.has_archive){const a=document.createElement("a");a.href="/api/exports/"+job.id+"/download";a.textContent="Download ZIP";a.className="historyDownload";row.append(a);}
   root.append(row);
  }
 }catch(e){root.textContent="Could not load export history: "+e.message;}
}
$("refreshHistory")?.addEventListener("click",loadHistory);
loadHistory();

import os, tempfile, zipfile, shutil, uuid, asyncio\nimport httpx
from pathlib import Path
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .providers import search_all
from .mirror import download_source_files
from .pdf_export import compile_batches\nfrom .config import settings
from . import db

app=FastAPI(title="CodeVault",version="0.1.0",description="Federated open-source source-code discovery and automatic 50-entry PDF archiver.")
app.mount("/static",StaticFiles(directory="app/static"),name="static")
JOBS={}

class SearchRequest(BaseModel):
    query:str=Field(min_length=2,max_length=180)
    language:str="All"
    limit:int=Field(default=10,ge=1,le=30)
    platforms:list[str]|None=None
class ExportRequest(BaseModel):
    repositories:list[dict]=Field(min_length=1,max_length=20)
    batch_size:int=Field(default=50,ge=1,le=500)

@app.on_event("startup")
async def startup():
    try:
        await db.connect()
    except Exception as exc:
        # The app remains usable for discovery; health reports database degradation.
        app.state.db_error=type(exc).__name__

@app.on_event("shutdown")
async def shutdown():
    await db.close()

\nasync def _sync_outbox_loop():\n    async with httpx.AsyncClient(timeout=15) as client:\n        while True:\n            try:\n                events=await db.pending_outbox(100)\n                if events:\n                    ids=[e["id"] for e in events]\n                    payload=[{k:v for k,v in e.items() if k!="id"}|{"id":e["id"]} for e in events]\n                    response=await client.post(settings.d1_worker_url.rstrip("/")+"/internal/sync",json={"events":payload},headers={"Authorization":"Bearer "+settings.sync_secret})\n                    response.raise_for_status()\n                    await db.mark_outbox_delivered(ids)\n            except asyncio.CancelledError: raise\n            except Exception as exc:\n                try:\n                    if "ids" in locals(): await db.mark_outbox_failed(ids,type(exc).__name__)\n                except Exception: pass\n            await asyncio.sleep(15)\n\n@app.get("/",response_class=HTMLResponse)
async def home():
    return Path("app/static/index.html").read_text(encoding="utf-8")

@app.get("/health")
async def health():
    return {"status":"ok","service":"codevault","version":"0.1.0","database":"connected" if db.pool() else ("unavailable" if getattr(app.state,"db_error",None) else "not_configured")}

@app.post("/api/search")
async def search(req:SearchRequest):
    try:
        results=await search_all(req.query,req.language,req.limit,req.platforms)
        await db.save_repositories(results)
        return {"query":req.query,"count":len(results),"results":results}
    except Exception as exc:
        raise HTTPException(502,f"Federated search failed: {type(exc).__name__}")

async def _run_export(job_id,req):
    workdir=tempfile.mkdtemp(prefix="codevault-")
    try:
        JOBS[job_id]["status"]="mirroring"
        await db.update_job(job_id,status="mirroring")
        entries=[]
        for repo in req.repositories:
            try:
                entries.extend(await download_source_files(repo))
            except Exception as exc:
                JOBS[job_id]["warnings"].append(f"{repo.get('full_name','repository')}: {type(exc).__name__}")
        if not entries: raise ValueError("No supported text source files were found in the selected repositories.")
        JOBS[job_id]["status"]="compiling"; JOBS[job_id]["total_entries"]=len(entries)
        await db.update_job(job_id,status="compiling",total_entries=len(entries))
        pdfs=compile_batches(entries,workdir,req.batch_size)
        zip_path=os.path.join(workdir,"CodeVault_Source_Archives.zip")
        with zipfile.ZipFile(zip_path,"w",zipfile.ZIP_DEFLATED) as z:
            for p in pdfs: z.write(p,arcname=os.path.basename(p))
        await db.save_export_entries(job_id,entries,pdfs,req.batch_size)
        await db.update_job(job_id,status="completed",total_entries=len(entries),total_pdfs=len(pdfs),processed_entries=len(entries),completed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc))
        JOBS[job_id].update({"status":"completed","total_pdfs":len(pdfs),"total_entries":len(entries),"zip_path":zip_path,"pdfs":[os.path.basename(p) for p in pdfs],"workdir":workdir})
    except Exception as exc:
        JOBS[job_id].update({"status":"failed","error":str(exc)[:500]})
        await db.update_job(job_id,status="failed",error=str(exc)[:500])
        shutil.rmtree(workdir,ignore_errors=True)

@app.post("/api/exports",status_code=202)
async def create_export(req:ExportRequest,background:BackgroundTasks):
    if len(req.repositories)>20: raise HTTPException(400,"Maximum 20 repositories per export.")
    job_id=str(uuid.uuid4())
    JOBS[job_id]={"id":job_id,"status":"queued","total_entries":0,"total_pdfs":0,"warnings":[]}
    await db.create_job(job_id,req.batch_size,{"repositories":[r.get("full_name") for r in req.repositories]})
    background.add_task(_run_export,job_id,req)
    return JOBS[job_id]

@app.get("/api/exports/{job_id}")
async def export_status(job_id):
    job=JOBS.get(job_id)
    if not job: raise HTTPException(404,"Export job not found in this process. Persistent history is available in the primary database.")
    return {k:v for k,v in job.items() if k not in {"zip_path","workdir"}}

@app.get("/api/exports/{job_id}/download")
async def download_export(job_id):
    job=JOBS.get(job_id)
    if not job or job.get("status")!="completed": raise HTTPException(404,"Completed export not found or temporary download has expired.")
    return FileResponse(job["zip_path"],filename="CodeVault_Source_Archives.zip",media_type="application/zip")

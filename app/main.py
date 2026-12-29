import os, tempfile, zipfile, shutil, uuid, asyncio, hashlib, base64, hmac
import httpx
from pathlib import Path
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from .providers import search_all
from .mirror import download_source_files
from .pdf_export import compile_batches
from .config import settings
from . import db

app=FastAPI(title="CodeVault API",version="0.1.0",description="Android application API.",docs_url=None,redoc_url=None,openapi_url=None)
JOBS={}
_sync_task=None

@app.middleware("http")
async def require_personal_access(request,call_next):
    if request.url.path=="/health" or settings.app_env.lower()!="production":
        return await call_next(request)
    if not settings.app_access_password:
        return JSONResponse({"detail":"Set APP_ACCESS_PASSWORD in Render before using this personal dashboard."},status_code=503)
    header=request.headers.get("authorization","")
    try:
        scheme,encoded=header.split(" ",1)
        username,password=base64.b64decode(encoded).decode("utf-8").split(":",1)
        valid=(scheme.lower()=="basic" and hmac.compare_digest(username,settings.app_access_username) and hmac.compare_digest(password,settings.app_access_password))
    except Exception:
        valid=False
    if not valid:
        return JSONResponse({"detail":"CodeVault login was rejected. Check the username and app password, then try again."},status_code=401,headers={"WWW-Authenticate":'Basic realm="CodeVault"'})
    return await call_next(request)

class SearchRequest(BaseModel):
    query:str=Field(min_length=2,max_length=180)
    language:str="All"
    limit:int=Field(default=10,ge=1,le=30)
    platforms:list[str]|None=None
class ExportRequest(BaseModel):
    repositories:list[dict]=Field(min_length=1,max_length=20)
    batch_size:int=Field(default=50,ge=1,le=500)

async def _sync_outbox_loop():
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            ids=[]
            try:
                events=await db.pending_outbox(100)
                if events:
                    ids=[e["id"] for e in events]
                    payload=[{"id":e["id"],"entity_type":e["entity_type"],"entity_id":e["entity_id"],"operation":e["operation"],"payload":e["payload"]} for e in events]
                    response=await client.post(settings.d1_worker_url.rstrip("/")+"/internal/sync",json={"events":payload},headers={"Authorization":"Bearer "+settings.sync_secret})
                    response.raise_for_status()
                    await db.mark_outbox_delivered(ids)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if ids:
                    try: await db.mark_outbox_failed(ids,type(exc).__name__)
                    except Exception: pass
            await asyncio.sleep(15)

@app.on_event("startup")
async def startup():
    global _sync_task
    try:
        await db.connect()
    except Exception as exc:
        app.state.db_error=type(exc).__name__
    if settings.d1_worker_url and settings.sync_secret and db.pool():
        _sync_task=asyncio.create_task(_sync_outbox_loop())

@app.on_event("shutdown")
async def shutdown():
    global _sync_task
    if _sync_task:
        _sync_task.cancel()
        try: await _sync_task
        except asyncio.CancelledError: pass
    await db.close()

@app.get("/")
async def home():
    return {"service":"CodeVault API","client":"Android","docs":"/docs"}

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
        entries=[]; total_bytes=0
        for repo in req.repositories:
            try:
                found=await download_source_files(repo)
                for item in found:
                    total_bytes += int(item.get("size",0))
                    if total_bytes > settings.max_total_download_bytes: break
                    entries.append(item)
                if total_bytes > settings.max_total_download_bytes: break
            except Exception as exc:
                JOBS[job_id]["warnings"].append(f"{repo.get('full_name','repository')}: {type(exc).__name__}")
        if not entries: raise ValueError("No supported text source files or dataset code samples were found.")
        unique=[]; seen=set()
        for item in entries:
            digest=hashlib.sha256(item.get("content","").encode("utf-8",errors="replace")).hexdigest()
            if digest not in seen:
                seen.add(digest); unique.append(item)
        entries=unique
        JOBS[job_id]["status"]="compiling"
        JOBS[job_id]["total_entries"]=len(entries)
        await db.update_job(job_id,status="compiling",total_entries=len(entries))
        pdfs=compile_batches(entries,workdir,req.batch_size)
        zip_path=os.path.join(workdir,"CodeVault_Source_Archives.zip")
        with zipfile.ZipFile(zip_path,"w",zipfile.ZIP_DEFLATED) as z:
            for p in pdfs: z.write(p,arcname=os.path.basename(p))
        await db.save_export_entries(job_id,entries,pdfs,req.batch_size)
        with open(zip_path,"rb") as archive_file:
            archive_bytes=archive_file.read()
        await db.save_export_archive(job_id,archive_bytes,JOBS[job_id]["warnings"])
        await db.update_job(job_id,status="completed",total_entries=len(entries),total_pdfs=len(pdfs),processed_entries=len(entries),completed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc))
        JOBS[job_id].update({"status":"completed","total_pdfs":len(pdfs),"total_entries":len(entries),"zip_path":zip_path,"pdfs":[os.path.basename(p) for p in pdfs],"workdir":workdir})
    except Exception as exc:
        JOBS[job_id].update({"status":"failed","error":str(exc)[:500]})
        await db.update_job(job_id,status="failed",error=str(exc)[:500])
        shutil.rmtree(workdir,ignore_errors=True)

@app.post("/api/exports",status_code=202)
async def create_export(req:ExportRequest,background:BackgroundTasks):
    job_id=str(uuid.uuid4())
    JOBS[job_id]={"id":job_id,"status":"queued","total_entries":0,"total_pdfs":0,"warnings":[]}
    await db.create_job(job_id,req.batch_size,{"repositories":[r.get("full_name") for r in req.repositories]})
    background.add_task(_run_export,job_id,req)
    return JOBS[job_id]

@app.get("/api/exports")
async def export_history(limit:int=50):
    return {"jobs":await db.list_jobs(limit)}

@app.get("/api/exports/{job_id}")
async def export_status(job_id):
    job=JOBS.get(job_id)
    if not job:
        job=await db.get_job(job_id)
        if not job: raise HTTPException(404,"Export job not found.")
    return {k:v for k,v in job.items() if k not in {"zip_path","workdir","archive_bytes"}}

@app.get("/api/exports/{job_id}/download")
async def download_export(job_id):
    job=JOBS.get(job_id)
    if job and job.get("status")=="completed" and job.get("zip_path") and os.path.exists(job["zip_path"]):
        return FileResponse(job["zip_path"],filename="CodeVault_Source_Archives.zip",media_type="application/zip")
    archive=await db.get_export_archive(job_id)
    if archive:
        return Response(content=bytes(archive),media_type="application/zip",
                        headers={"Content-Disposition":'attachment; filename="CodeVault_Source_Archives.zip"'})
    raise HTTPException(404,"Completed export archive is unavailable.")


class SnippetInput(BaseModel):
    title: str = Field(min_length=1,max_length=160)
    language: str = Field(default="Other",max_length=60)
    tags: list[str] = Field(default_factory=list,max_length=30)
    code: str = Field(min_length=1,max_length=2_000_000)

@app.get("/api/snippets")
async def get_snippets(q:str=""):
    if not db.pool():
        raise HTTPException(503,"CodeVault database is not connected.")
    try:
        return {"snippets":await db.list_snippets(q[:160])}
    except Exception as exc:
        raise HTTPException(503,f"Snippet storage unavailable: {type(exc).__name__}")

@app.post("/api/snippets",status_code=201)
async def create_snippet(item:SnippetInput):
    if not db.pool():
        raise HTTPException(503,"CodeVault database is not connected.")
    try:
        saved=await db.save_snippet(item.title.strip(),item.language.strip() or "Other",
                                    [t.strip()[:60] for t in item.tags if t.strip()][:30],item.code)
        return saved
    except Exception as exc:
        raise HTTPException(503,f"Could not save snippet: {type(exc).__name__}")

@app.put("/api/snippets/{snippet_id}")
async def update_snippet(snippet_id:str,item:SnippetInput):
    if not db.pool():
        raise HTTPException(503,"CodeVault database is not connected.")
    try:
        saved=await db.save_snippet(item.title.strip(),item.language.strip() or "Other",
                                    [t.strip()[:60] for t in item.tags if t.strip()][:30],item.code,snippet_id)
        if not saved: raise HTTPException(404,"Snippet not found.")
        return saved
    except HTTPException: raise
    except Exception as exc:
        raise HTTPException(400,f"Could not update snippet: {type(exc).__name__}")

@app.delete("/api/snippets/{snippet_id}")
async def remove_snippet(snippet_id:str):
    if not db.pool():
        raise HTTPException(503,"CodeVault database is not connected.")
    try:
        if not await db.delete_snippet(snippet_id):
            raise HTTPException(404,"Snippet not found.")
        return {"deleted":True,"id":snippet_id}
    except HTTPException: raise
    except Exception as exc:
        raise HTTPException(400,f"Could not delete snippet: {type(exc).__name__}")


@app.get("/api/catalog")
async def catalog_mirror(q:str=""):
    """Read-only mirror feed from Neon plus the Cloudflare D1 projection."""
    if not db.pool():
        raise HTTPException(503,"Neon database is not connected.")
    try:
        neon=await db.list_catalog(q[:120])
    except Exception as exc:
        raise HTTPException(503,f"Neon catalog unavailable: {type(exc).__name__}")
    edge={"repositories":[],"sync_events":[],"available":False,"error":"D1_WORKER_URL is not configured"}
    if settings.d1_worker_url:
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                response=await client.get(settings.d1_worker_url.rstrip("/")+"/api/edge/mirror",
                                           params={"q":q[:120]})
                response.raise_for_status()
                payload=response.json()
                edge={"repositories":payload.get("repositories",[]),"sync_events":payload.get("sync_events",[]),"available":True}
        except Exception as exc:
            edge={"repositories":[],"sync_events":[],"available":False,"error":type(exc).__name__}
    return {
        "neon":neon,
        "cloudflare_d1":edge,
        "databases":{"app":"local SQLite on this Android device","server_primary":"Neon PostgreSQL",
                     "server_edge":"Cloudflare D1"}
    }

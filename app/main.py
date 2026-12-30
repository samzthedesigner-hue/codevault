import os, tempfile, zipfile, shutil, uuid, hashlib, hmac
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from .mirror import download_source_files
from .pdf_export import compile_batches
from .config import settings
from . import db

# Render is deliberately a PDF worker only. Authentication, repository discovery,
# snippets, and all normal application APIs are owned by the Cloudflare Worker.
app = FastAPI(
    title="CodeVault PDF Processor",
    version="1.0.0",
    description="PDF compilation, composition, branding and archive delivery only.",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
JOBS = {}

@app.middleware("http")
async def pdf_service_only(request, call_next):
    path = request.url.path
    if path == "/health":
        return await call_next(request)
    if path.startswith("/api/exports"):
        supplied = request.headers.get("x-codevault-pdf-gateway", "")
        expected = settings.app_access_password
        if not expected or not hmac.compare_digest(supplied, expected):
            return JSONResponse({"detail": "Requests must pass through the authenticated Cloudflare gateway."}, status_code=401)
        return await call_next(request)
    return JSONResponse(
        {"detail": "PDF processing only. Use the Cloudflare CodeVault gateway for application features."},
        status_code=404,
    )

class ExportRequest(BaseModel):
    repositories: list[dict] = Field(min_length=1, max_length=50)
    batch_size: int = Field(default=50, ge=1, le=500)

@app.on_event("startup")
async def startup():
    try:
        await db.connect()
    except Exception as exc:
        app.state.db_error = type(exc).__name__

@app.on_event("shutdown")
async def shutdown():
    await db.close()

@app.get("/health")
async def health():
    connected = bool(db.pool())
    payload = {
        "status": "ok" if connected else "degraded",
        "service": "codevault-pdf-processor",
        "database": "connected" if connected else "unavailable",
        "scope": "pdf-only",
    }
    return payload if connected else JSONResponse(payload, status_code=503)

async def _run_export(job_id: str, req: ExportRequest):
    workdir = tempfile.mkdtemp(prefix="codevault-pdf-")
    try:
        JOBS[job_id]["status"] = "mirroring"
        await db.update_job(job_id, status="mirroring")
        entries = []
        total_bytes = 0
        limit_reached = False
        for repo in req.repositories:
            try:
                found = await download_source_files(repo)
                for item in found:
                    content = item.get("content", "") or ""
                    size = len(content.encode("utf-8", errors="replace"))
                    if size == 0:
                        size = int(item.get("size", 0))
                    if size > settings.max_file_bytes:
                        JOBS[job_id]["warnings"].append(
                            f"{item.get('path', 'source file')}: file exceeded the per-file safety limit and was skipped."
                        )
                        continue
                    if total_bytes + size > settings.max_total_download_bytes:
                        JOBS[job_id]["warnings"].append("Download safety limit reached; remaining files were skipped.")
                        limit_reached = True
                        break
                    item["size"] = size
                    total_bytes += size
                    entries.append(item)
                if limit_reached:
                    break
            except Exception as exc:
                JOBS[job_id]["warnings"].append(
                    f"{repo.get('full_name', 'repository')}: {type(exc).__name__}"
                )
        if not entries:
            raise ValueError("No supported text source files or code-bearing dataset samples were found.")

        unique, seen = [], set()
        for item in entries:
            digest = hashlib.sha256(
                item.get("content", "").encode("utf-8", errors="replace")
            ).hexdigest()
            if digest not in seen:
                seen.add(digest)
                unique.append(item)
        entries = unique

        JOBS[job_id]["status"] = "compiling"
        JOBS[job_id]["total_entries"] = len(entries)
        await db.update_job(job_id, status="compiling", total_entries=len(entries))
        pdfs = compile_batches(entries, workdir, req.batch_size)

        zip_path = os.path.join(workdir, "CodeVault_Source_Archives.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in pdfs:
                archive.write(path, arcname=os.path.basename(path))

        await db.save_export_entries(job_id, entries, pdfs, req.batch_size)
        with open(zip_path, "rb") as archive_file:
            await db.save_export_archive(job_id, archive_file.read(), JOBS[job_id]["warnings"])
        await db.update_job(
            job_id,
            status="completed",
            total_entries=len(entries),
            total_pdfs=len(pdfs),
            processed_entries=len(entries),
            completed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        )
        JOBS[job_id].update({
            "status": "completed",
            "total_pdfs": len(pdfs),
            "total_entries": len(entries),
        })
        # The ZIP is already persisted in Neon; keep Render's free instance
        # memory and ephemeral disk available for the next archive.
        shutil.rmtree(workdir, ignore_errors=True)
        JOBS.pop(job_id, None)
    except Exception as exc:
        JOBS[job_id].update({"status": "failed", "error": str(exc)[:500]})
        await db.update_job(job_id, status="failed", error=str(exc)[:500])
        shutil.rmtree(workdir, ignore_errors=True)
        JOBS.pop(job_id, None)

@app.post("/api/exports", status_code=202)
async def create_export(req: ExportRequest, background: BackgroundTasks):
    if not db.pool():
        raise HTTPException(503, "PDF archive storage is unavailable; Neon database is not connected.")
    if any(job.get("status") in {"queued", "mirroring", "compiling"} for job in JOBS.values()):
        raise HTTPException(429, "A PDF archive is already being processed on the Render Free instance. Check export history and retry when it completes.")
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {
        "id": job_id, "status": "queued", "total_entries": 0,
        "total_pdfs": 0, "warnings": [],
    }
    await db.create_job(job_id, req.batch_size, {
        "repositories": [repo.get("full_name") for repo in req.repositories]
    })
    background.add_task(_run_export, job_id, req)
    return JOBS[job_id]

@app.get("/api/exports")
async def export_history(limit: int = 50):
    if not db.pool():
        raise HTTPException(503, "PDF archive history is unavailable.")
    return {"jobs": await db.list_jobs(max(1, min(limit, 100)))}

@app.get("/api/exports/{job_id}")
async def export_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        job = await db.get_job(job_id)
        if not job:
            raise HTTPException(404, "Export job not found.")
    return {
        key: value for key, value in job.items()
        if key not in {"zip_path", "workdir", "archive_bytes"}
    }

@app.get("/api/exports/{job_id}/download")
async def download_export(job_id: str):
    job = JOBS.get(job_id)
    if job and job.get("status") == "completed" and job.get("zip_path") and os.path.exists(job["zip_path"]):
        return FileResponse(
            job["zip_path"],
            filename="CodeVault_Source_Archives.zip",
            media_type="application/zip",
        )
    archive = await db.get_export_archive(job_id)
    if archive:
        return Response(
            content=bytes(archive),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="CodeVault_Source_Archives.zip"'},
        )
    raise HTTPException(404, "Completed export archive is unavailable.")

import os, tempfile, zipfile, shutil, uuid, hashlib, asyncio, logging
from fastapi import FastAPI, HTTPException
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
logger = logging.getLogger("codevault.exports")

@app.middleware("http")
async def pdf_service_only(request, call_next):
    path = request.url.path
    if path == "/health":
        return await call_next(request)
    if path.startswith("/api/exports"):
        # Cloudflare is the sole application authentication gateway.
        # Render is a PDF-only processor; normal app requests never reach this service.
        return await call_next(request)
    return JSONResponse(
        {"detail": "PDF processing only. Use the Cloudflare CodeVault gateway for application features."},
        status_code=404,
    )

class ExportRequest(BaseModel):
    repositories: list[dict] = Field(min_length=1, max_length=50)
    batch_size: int = Field(default=50, ge=1, le=500)

def _normalize_resumed_repository(repo):
    if isinstance(repo, str):
        full_name = repo.strip()
        return {
            "platform": "github", "full_name": full_name,
            "name": full_name.rsplit("/", 1)[-1],
            "url": "https://github.com/" + full_name,
            "default_branch": "main", "kind": "repository",
        }
    if not isinstance(repo, dict):
        return None
    normalized = dict(repo)
    full_name = normalized.get("full_name") or normalized.get("name")
    if not full_name:
        return None
    normalized.setdefault("platform", "github")
    normalized.setdefault("full_name", full_name)
    normalized.setdefault("name", str(full_name).rsplit("/", 1)[-1])
    normalized.setdefault("url", "https://github.com/" + str(full_name))
    normalized.setdefault("default_branch", "main")
    normalized.setdefault("kind", "repository")
    return normalized

@app.on_event("startup")
async def startup():
    try:
        await db.connect()
        resumable = await db.get_resumable_jobs()
        for row in resumable:
            job_id = row["id"]
            raw_repositories = (row.get("options") or {}).get("repositories") or []
            repositories = [
                normalized for normalized in
                (_normalize_resumed_repository(item) for item in raw_repositories)
                if normalized
            ]
            if not repositories:
                await db.update_job(
                    job_id, status="failed",
                    error="The saved export request contains no usable repository records.",
                    progress_message="Could not resume: repository selection is missing",
                    completed_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                )
                continue
            request = ExportRequest(repositories=repositories, batch_size=int(row.get("batch_size") or 50))
            JOBS[job_id] = {
                "id": job_id, "status": "queued", "total_entries": 0, "total_pdfs": 0,
                "processed_repositories": 0, "total_repositories": len(repositories),
                "progress_message": "Resuming interrupted PDF archive", "warnings": [],
            }
            asyncio.create_task(_run_export(job_id, request))
            logger.warning("Resumed interrupted PDF export %s with %s repositories", job_id, len(repositories))
    except Exception as exc:
        app.state.db_error = type(exc).__name__
        logger.exception("PDF export database startup failed")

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
    lock_conn = None
    while lock_conn is None:
        try:
            lock_conn = await db.acquire_job_lock(job_id)
        except Exception:
            logger.exception("Export %s could not check its database worker lock", job_id)
        if lock_conn is None:
            await asyncio.sleep(5)
    workdir = tempfile.mkdtemp(prefix="codevault-pdf-")
    try:
        current = await db.get_job(job_id)
        if current and current.get("status") == "completed":
            JOBS.pop(job_id, None)
            logger.info("Export %s was already completed by the previous Render instance", job_id)
            return
        await db.mark_job_resumed(job_id)
        JOBS[job_id]["status"] = "mirroring"
        JOBS[job_id]["progress_message"] = "Starting repository discovery"
        await db.update_job(job_id, status="mirroring", started_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc), processed_repositories=0, total_repositories=len(req.repositories), progress_message="Starting repository discovery")
        logger.info("Export %s started: %s repositories, batch size %s", job_id, len(req.repositories), req.batch_size)
        entries = []
        total_bytes = 0
        limit_reached = False
        processed_repositories = 0
        for repo in req.repositories:
            label = repo.get("full_name") or repo.get("name") or "repository"
            try:
                JOBS[job_id]["progress_message"] = f"Reading {label} ({processed_repositories + 1}/{len(req.repositories)})"
                await db.update_job(job_id, progress_message=JOBS[job_id]["progress_message"])
                logger.info("Export %s: reading repository %s (%s/%s)", job_id, label, processed_repositories + 1, len(req.repositories))
                found = await asyncio.wait_for(download_source_files(repo), timeout=90)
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
            except asyncio.TimeoutError:
                JOBS[job_id]["warnings"].append(f"{label}: timed out after 90 seconds and was skipped.")
                logger.warning("Export %s: repository %s timed out", job_id, label)
            except Exception as exc:
                JOBS[job_id]["warnings"].append(f"{label}: {type(exc).__name__}")
                logger.exception("Export %s: repository %s failed", job_id, label)
            finally:
                processed_repositories += 1
                JOBS[job_id]["processed_repositories"] = processed_repositories
                JOBS[job_id]["progress_message"] = f"Read {processed_repositories} of {len(req.repositories)} repositories"
                await db.update_job(job_id, processed_repositories=processed_repositories, progress_message=JOBS[job_id]["progress_message"])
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
        JOBS[job_id]["progress_message"] = f"Compiling {len(entries)} unique source files into PDF batches"
        await db.update_job(job_id, status="compiling", total_entries=len(entries), progress_message=JOBS[job_id]["progress_message"])
        logger.info("Export %s: compiling %s unique source files", job_id, len(entries))
        compile_task = asyncio.create_task(asyncio.to_thread(compile_batches, entries, workdir, req.batch_size))
        while not compile_task.done():
            await asyncio.sleep(60)
            if not compile_task.done():
                await db.update_job(job_id, progress_message="Compiling PDF batches; this step is still active")
        pdfs = await compile_task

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
            "progress_message": "PDF archive is ready",
        })
        logger.info("Export %s completed: %s entries, %s PDFs", job_id, len(entries), len(pdfs))
        # The ZIP is already persisted in Neon; keep Render's free instance
        # memory and ephemeral disk available for the next archive.
        shutil.rmtree(workdir, ignore_errors=True)
        JOBS.pop(job_id, None)
    except Exception as exc:
        logger.exception("Export %s failed", job_id)
        JOBS[job_id].update({"status": "failed", "error": str(exc)[:500], "progress_message": "PDF archive failed"})
        await db.update_job(job_id, status="failed", error=str(exc)[:500], progress_message="PDF archive failed")
        shutil.rmtree(workdir, ignore_errors=True)
        JOBS.pop(job_id, None)
    finally:
        await db.release_job_lock(lock_conn, job_id)

@app.post("/api/exports", status_code=202)
async def create_export(req: ExportRequest):
    if not db.pool():
        raise HTTPException(503, "PDF archive storage is unavailable; Neon database is not connected.")
    if any(job.get("status") in {"queued", "mirroring", "compiling"} for job in JOBS.values()):
        raise HTTPException(429, "A PDF archive is already being processed on the Render Free instance. Check export history and retry when it completes.")
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {
        "id": job_id, "status": "queued", "total_entries": 0,
        "total_pdfs": 0, "processed_repositories": 0,
        "total_repositories": len(req.repositories),
        "progress_message": "Queued for processing", "warnings": [],
    }
    await db.create_job(job_id, req.batch_size, {
        "repositories": req.repositories
    })
    asyncio.create_task(_run_export(job_id, req))
    logger.info("Accepted PDF export %s with %s repositories", job_id, len(req.repositories))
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

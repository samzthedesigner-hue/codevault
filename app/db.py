import asyncpg
import json
import os
from pathlib import PurePosixPath
from .config import settings

# Render's database adapter is intentionally limited to durable PDF export records.
_pool = None

async def connect():
    global _pool
    if not settings.database_url:
        return
    _pool = await asyncpg.create_pool(
        settings.database_url, ssl="require", min_size=1, max_size=5, command_timeout=30
    )
    async with _pool.acquire() as conn:
        await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS archive_bytes BYTEA")
        await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS warnings JSONB NOT NULL DEFAULT '[]'::jsonb")
        await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS processed_repositories INTEGER NOT NULL DEFAULT 0")
        await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS total_repositories INTEGER NOT NULL DEFAULT 0")
        await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS progress_message TEXT NOT NULL DEFAULT 'Queued for processing'")
        await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS last_progress_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
        await conn.execute("UPDATE export_jobs SET last_progress_at=created_at WHERE last_progress_at IS NULL")
        await conn.execute("ALTER TABLE source_files ADD COLUMN IF NOT EXISTS content_text TEXT")

async def close():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None

def pool():
    return _pool

async def acquire_job_lock(job_id):
    if not _pool:
        raise RuntimeError("Neon database is not connected")
    conn = await _pool.acquire()
    try:
        acquired = await conn.fetchval(
            "SELECT pg_try_advisory_lock(hashtextextended($1, 0))", str(job_id)
        )
        if not acquired:
            await _pool.release(conn)
            return None
        return conn
    except Exception:
        await _pool.release(conn)
        raise

async def release_job_lock(conn, job_id):
    if conn is None or not _pool:
        return
    try:
        await conn.fetchval(
            "SELECT pg_advisory_unlock(hashtextextended($1, 0))", str(job_id)
        )
    finally:
        await _pool.release(conn)

async def get_resumable_jobs():
    """Return jobs interrupted by a restart so the PDF worker can resume them."""
    if not _pool:
        return []
    async with _pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id::text,batch_size,options,status
               FROM export_jobs
               WHERE status IN ('queued','mirroring','compiling')
                  OR (status='failed' AND error LIKE 'Processing was interrupted%')
                  OR (status='failed' AND error LIKE 'No supported text source files%')
               ORDER BY created_at ASC"""
        )
    jobs = []
    for row in rows:
        item = dict(row)
        options = item.get("options") or {}
        if isinstance(options, str):
            try:
                options = json.loads(options)
            except (TypeError, ValueError):
                options = {}
        item["options"] = options
        jobs.append(item)
    return jobs

async def mark_job_resumed(job_id):
    if not _pool:
        return
    async with _pool.acquire() as conn:
        await conn.execute(
            """UPDATE export_jobs SET status='queued', error=NULL, started_at=NULL,
               completed_at=NULL, processed_repositories=0, processed_entries=0,
               total_entries=0, total_pdfs=0, progress_message='Resuming after Render restart',
               last_progress_at=NOW() WHERE id=$1::uuid""",
            job_id,
        )

async def create_job(job_id, batch_size, options):
    if not _pool:
        raise RuntimeError("Neon database is not connected")
    async with _pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO export_jobs(id,batch_size,options,total_repositories,progress_message,last_progress_at) VALUES($1::uuid,$2,$3::jsonb,$4,$5,NOW())",
            job_id, batch_size, json.dumps(options), len(options.get("repositories", [])), "Queued for processing",
        )

async def update_job(job_id, **fields):
    if not _pool:
        return
    allowed = {"status", "total_entries", "total_pdfs", "processed_entries", "processed_repositories", "total_repositories", "progress_message", "error", "started_at", "completed_at"}
    fields = {key: value for key, value in fields.items() if key in allowed}
    if fields:
        fields["last_progress_at"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    if not fields:
        return
    setters, values = [], [job_id]
    for key, value in fields.items():
        values.append(value)
        setters.append(f"{key}=${len(values)}")
    async with _pool.acquire() as conn:
        await conn.execute(
            "UPDATE export_jobs SET " + ", ".join(setters) + " WHERE id=$1::uuid", *values
        )

async def save_export_entries(job_id, entries, pdfs, batch_size=50):
    if not _pool:
        raise RuntimeError("Neon database is not connected")
    async with _pool.acquire() as conn:
        async with conn.transaction():
            for item in entries:
                repository_id = await conn.fetchval(
                    "SELECT id FROM repositories WHERE platform=$1 AND full_name=$2",
                    item["platform"], item["repository"],
                )
                source_row = await conn.fetchrow(
                    """INSERT INTO source_files(
                        repository_id,platform,repository_name,path,filename,language,extension,size_bytes,sha,raw_url,source_url,record_kind,content_preview,content_text)
                    VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                    ON CONFLICT(platform,repository_name,path,record_kind) DO UPDATE SET
                    size_bytes=EXCLUDED.size_bytes,sha=EXCLUDED.sha,source_url=EXCLUDED.source_url,
                    content_preview=EXCLUDED.content_preview,content_text=EXCLUDED.content_text
                    RETURNING id::text""",
                    repository_id, item["platform"], item["repository"], item["path"],
                    item["path"].split("/")[-1], item["language"], PurePosixPath(item["path"]).suffix,
                    item.get("size", 0), item.get("sha"), item.get("raw_url"), item.get("source_url"),
                    item.get("record_kind", "file"), item.get("content", "")[:1000], item.get("content", ""),
                )
                if source_row:
                    source_content = item.get("content", "") or ""
                    projection = {
                        "id": source_row["id"], "platform": item["platform"],
                        "repository_name": item["repository"], "path": item["path"],
                        "filename": item["path"].split("/")[-1], "language": item["language"],
                        "extension": PurePosixPath(item["path"]).suffix,
                        "size_bytes": int(item.get("size", 0)), "sha": item.get("sha"),
                        "raw_url": item.get("raw_url"), "source_url": item.get("source_url"),
                        "content": source_content[:8000],
                        "content_size": len(source_content.encode("utf-8", errors="replace")),
                    }
                    await conn.execute(
                        "INSERT INTO sync_outbox(entity_type,entity_id,operation,payload) VALUES('source_file',$1,'upsert',$2::jsonb)",
                        source_row["id"], json.dumps(projection),
                    )
            for index, path in enumerate(pdfs, 1):
                await conn.execute(
                    "INSERT INTO export_files(job_id,batch_number,entry_start,entry_end,file_name,file_size) VALUES($1::uuid,$2,$3,$4,$5,$6)",
                    job_id, index, (index - 1) * batch_size + 1, min(index * batch_size, len(entries)),
                    os.path.basename(path), os.path.getsize(path),
                )

async def save_export_archive(job_id, archive_bytes, warnings=None):
    if not _pool:
        raise RuntimeError("Neon database is not connected")
    async with _pool.acquire() as conn:
        await conn.execute(
            "UPDATE export_jobs SET archive_bytes=$2, warnings=$3::jsonb WHERE id=$1::uuid",
            job_id, archive_bytes, json.dumps(warnings or []),
        )

def _serialize_job(row):
    if not row:
        return None
    result = dict(row)
    if not isinstance(result.get("warnings"), list):
        result["warnings"] = json.loads(result.get("warnings") or "[]")
    for key in ("created_at", "started_at", "completed_at", "last_progress_at"):
        if result.get(key):
            result[key] = result[key].isoformat()
    return result

async def get_job(job_id):
    if not _pool:
        return None
    async with _pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id::text,status,batch_size,total_entries,total_pdfs,processed_entries,
            processed_repositories,total_repositories,progress_message,error,warnings,
            created_at,started_at,completed_at,last_progress_at,(archive_bytes IS NOT NULL) AS has_archive 
            FROM export_jobs WHERE id=$1::uuid""",
            job_id,
        )
    return _serialize_job(row)

async def list_jobs(limit=50):
    if not _pool:
        return []
    async with _pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id::text,status,batch_size,total_entries,total_pdfs,processed_entries,
            processed_repositories,total_repositories,progress_message,error,warnings,
            created_at,started_at,completed_at,last_progress_at,(archive_bytes IS NOT NULL) AS has_archive 
            FROM export_jobs ORDER BY created_at DESC LIMIT $1""",
            max(1, min(int(limit), 100)),
        )
    return [_serialize_job(row) for row in rows]

async def get_export_archive(job_id):
    if not _pool:
        return None
    async with _pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT archive_bytes FROM export_jobs WHERE id=$1::uuid", job_id
        )

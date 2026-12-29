import asyncpg
from .config import settings

_pool=None
async def connect():
    global _pool
    if settings.database_url:
        _pool=await asyncpg.create_pool(settings.database_url,ssl="require",min_size=1,max_size=5,command_timeout=30)
        async with _pool.acquire() as conn:
            await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS archive_bytes BYTEA")
            await conn.execute("ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS warnings JSONB NOT NULL DEFAULT '[]'::jsonb")
async def close():
    global _pool
    if _pool:
        await _pool.close()
        _pool=None
def pool(): return _pool

async def save_repositories(items):
    if not _pool: return
    import json
    async with _pool.acquire() as conn:
        for x in items:
            row=await conn.fetchrow("""
                INSERT INTO repositories(platform,external_id,full_name,name,description,html_url,clone_url,default_branch,primary_language,stars,license_spdx,metadata)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12::jsonb)
                ON CONFLICT(platform,full_name) DO UPDATE SET description=EXCLUDED.description,html_url=EXCLUDED.html_url,
                clone_url=EXCLUDED.clone_url,default_branch=EXCLUDED.default_branch,primary_language=EXCLUDED.primary_language,
                stars=EXCLUDED.stars,license_spdx=EXCLUDED.license_spdx,updated_at=now()
                RETURNING id,platform,full_name,name,description,html_url,primary_language,stars
            """,x["platform"],str(x.get("id","")),x["full_name"],x["name"],x.get("description",""),x["url"],x.get("clone_url"),x.get("default_branch"),x.get("language"),int(x.get("stars") or 0),x.get("license"),json.dumps({"kind":x.get("kind","repository")}))
            await conn.execute("INSERT INTO sync_outbox(entity_type,entity_id,operation,payload) VALUES('repository',$1,'upsert',$2::jsonb)",str(row["id"]),json.dumps({**dict(row),"id":str(row["id"])}))

async def create_job(job_id,batch_size,options):
    if not _pool: return
    import json
    async with _pool.acquire() as conn:
        await conn.execute("INSERT INTO export_jobs(id,batch_size,options) VALUES($1::uuid,$2,$3::jsonb)",job_id,batch_size,json.dumps(options))

async def update_job(job_id,**fields):
    if not _pool: return
    allowed={"status","total_entries","total_pdfs","processed_entries","error","started_at","completed_at"}
    fields={k:v for k,v in fields.items() if k in allowed}
    if not fields: return
    setters=[]; values=[job_id]
    for key,value in fields.items():
        values.append(value); setters.append(f"{key}=$"+str(len(values)))
    async with _pool.acquire() as conn:
        await conn.execute("UPDATE export_jobs SET "+", ".join(setters)+" WHERE id=$1::uuid",*values)

async def save_export_entries(job_id,entries,pdfs,batch_size=50):
    if not _pool: return
    import os
    from pathlib import PurePosixPath
    async with _pool.acquire() as conn:
        for item in entries:
            repo=await conn.fetchval("SELECT id FROM repositories WHERE platform=$1 AND full_name=$2",item["platform"],item["repository"])
            await conn.execute("""
                INSERT INTO source_files(repository_id,platform,repository_name,path,filename,language,extension,size_bytes,sha,raw_url,source_url,record_kind,content_preview)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
                ON CONFLICT(platform,repository_name,path,record_kind) DO UPDATE SET size_bytes=EXCLUDED.size_bytes,sha=EXCLUDED.sha,source_url=EXCLUDED.source_url
            """,repo,item["platform"],item["repository"],item["path"],item["path"].split("/")[-1],item["language"],PurePosixPath(item["path"]).suffix,item.get("size",0),item.get("sha"),item.get("raw_url"),item.get("source_url"),item.get("record_kind","file"),item.get("content","")[:1000])
        for index,path in enumerate(pdfs,1):
            await conn.execute("INSERT INTO export_files(job_id,batch_number,entry_start,entry_end,file_name,file_size) VALUES($1::uuid,$2,$3,$4,$5,$6)",job_id,index,(index-1)*batch_size+1,min(index*batch_size,len(entries)),os.path.basename(path),os.path.getsize(path))

async def pending_outbox(limit=100):
    if not _pool: return []
    async with _pool.acquire() as conn:
        rows=await conn.fetch("SELECT id,entity_type,entity_id,operation,payload FROM sync_outbox WHERE delivered_at IS NULL ORDER BY id LIMIT $1",limit)
        return [{"id":r["id"],"entity_type":r["entity_type"],"entity_id":r["entity_id"],"operation":r["operation"],"payload":r["payload"] if isinstance(r["payload"],dict) else __import__("json").loads(r["payload"])} for r in rows]

async def mark_outbox_delivered(ids):
    if not _pool or not ids: return
    async with _pool.acquire() as conn:
        await conn.execute("UPDATE sync_outbox SET delivered_at=now(),attempts=attempts+1,last_error=NULL WHERE id=ANY($1::bigint[])",ids)

async def mark_outbox_failed(ids,error):
    if not _pool or not ids: return
    async with _pool.acquire() as conn:
        await conn.execute("UPDATE sync_outbox SET attempts=attempts+1,last_error=$2 WHERE id=ANY($1::bigint[])",ids,str(error)[:500])


async def save_export_archive(job_id, archive_bytes, warnings=None):
    if not _pool: return
    import json
    async with _pool.acquire() as conn:
        await conn.execute(
            "UPDATE export_jobs SET archive_bytes=$2, warnings=$3::jsonb WHERE id=$1::uuid",
            job_id, archive_bytes, json.dumps(warnings or [])
        )

async def get_job(job_id):
    if not _pool: return None
    async with _pool.acquire() as conn:
        row=await conn.fetchrow("""
            SELECT id::text,status,batch_size,total_entries,total_pdfs,processed_entries,
                   error,warnings,created_at,started_at,completed_at,
                   (archive_bytes IS NOT NULL) AS has_archive
            FROM export_jobs WHERE id=$1::uuid
        """,job_id)
    if not row: return None
    result=dict(row)
    if not isinstance(result.get("warnings"),list):
        result["warnings"]=__import__("json").loads(result["warnings"] or "[]")
    for key in ("created_at","started_at","completed_at"):
        if result.get(key): result[key]=result[key].isoformat()
    return result

async def list_jobs(limit=50):
    if not _pool: return []
    async with _pool.acquire() as conn:
        rows=await conn.fetch("""
            SELECT id::text,status,batch_size,total_entries,total_pdfs,processed_entries,
                   error,warnings,created_at,started_at,completed_at,
                   (archive_bytes IS NOT NULL) AS has_archive
            FROM export_jobs ORDER BY created_at DESC LIMIT $1
        """,max(1,min(int(limit),100)))
    output=[]
    for row in rows:
        item=dict(row)
        if not isinstance(item.get("warnings"),list):
            item["warnings"]=__import__("json").loads(item["warnings"] or "[]")
        for key in ("created_at","started_at","completed_at"):
            if item.get(key): item[key]=item[key].isoformat()
        output.append(item)
    return output

async def get_export_archive(job_id):
    if not _pool: return None
    async with _pool.acquire() as conn:
        return await conn.fetchval("SELECT archive_bytes FROM export_jobs WHERE id=$1::uuid",job_id)

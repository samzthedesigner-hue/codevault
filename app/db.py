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
            await conn.execute("ALTER TABLE source_files ADD COLUMN IF NOT EXISTS content_text TEXT")
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS code_snippets (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 160),
                    language TEXT NOT NULL DEFAULT 'Other',
                    tags TEXT[] NOT NULL DEFAULT '{}',
                    code TEXT NOT NULL CHECK (length(code) BETWEEN 1 AND 2000000),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)
            await conn.execute("CREATE INDEX IF NOT EXISTS code_snippets_updated_idx ON code_snippets(updated_at DESC)")
async def close():
    global _pool
    if _pool:
        await _pool.close()
        _pool=None
def pool(): return _pool

async def list_snippets(query=""):
    if not _pool: raise RuntimeError("Database is not connected")
    async with _pool.acquire() as conn:
        rows=await conn.fetch("""
            SELECT id::text,title,language,tags,LEFT(code,1200) AS code,length(code) AS code_size,(length(code)>1200) AS code_truncated,created_at,updated_at
            FROM code_snippets
            WHERE $1='' OR title ILIKE '%'||$1||'%' OR language ILIKE '%'||$1||'%'
               OR EXISTS (SELECT 1 FROM unnest(tags) t WHERE t ILIKE '%'||$1||'%')
            ORDER BY updated_at DESC LIMIT 500
        """,query.strip())
    return [dict(r) | {"created_at":r["created_at"].isoformat(),"updated_at":r["updated_at"].isoformat()} for r in rows]

async def get_snippet(snippet_id):
    if not _pool: raise RuntimeError("Database is not connected")
    async with _pool.acquire() as conn:
        row=await conn.fetchrow("SELECT id::text,title,language,tags,code,created_at,updated_at FROM code_snippets WHERE id=$1::uuid",snippet_id)
    if not row: return None
    result=dict(row) | {"created_at":row["created_at"].isoformat(),"updated_at":row["updated_at"].isoformat()}
    import json
    async with _pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO sync_outbox(entity_type,entity_id,operation,payload) VALUES('code_snippet',$1,'upsert',$2::jsonb)",
            str(result["id"]), json.dumps(result)
        )
    return result

async def save_snippet(title,language,tags,code,snippet_id=None):
    if not _pool: raise RuntimeError("Database is not connected")
    import json
    async with _pool.acquire() as conn:
        if snippet_id:
            row=await conn.fetchrow("""
                UPDATE code_snippets SET title=$2,language=$3,tags=$4,code=$5,updated_at=now()
                WHERE id=$1::uuid RETURNING id::text,title,language,tags,code,created_at,updated_at
            """,snippet_id,title,language,tags,code)
        else:
            row=await conn.fetchrow("""
                INSERT INTO code_snippets(title,language,tags,code)
                VALUES($1,$2,$3,$4) RETURNING id::text,title,language,tags,code,created_at,updated_at
            """,title,language,tags,code)
        if not row: return None
        result=dict(row) | {"created_at":row["created_at"].isoformat(),"updated_at":row["updated_at"].isoformat()}
        await conn.execute(
            "INSERT INTO sync_outbox(entity_type,entity_id,operation,payload) VALUES('code_snippet',$1,'upsert',$2::jsonb)",
            str(result["id"]), json.dumps(result)
        )
    return result

async def delete_snippet(snippet_id):
    if not _pool: raise RuntimeError("Database is not connected")
    import json
    async with _pool.acquire() as conn:
        async with conn.transaction():
            exists=await conn.fetchval("SELECT id::text FROM code_snippets WHERE id=$1::uuid",snippet_id)
            if not exists: return False
            await conn.execute("INSERT INTO sync_outbox(entity_type,entity_id,operation,payload) VALUES('code_snippet',$1,'delete',$2::jsonb)",snippet_id,json.dumps({"id":snippet_id}))
            await conn.execute("DELETE FROM code_snippets WHERE id=$1::uuid",snippet_id)
    return True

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
                INSERT INTO source_files(repository_id,platform,repository_name,path,filename,language,extension,size_bytes,sha,raw_url,source_url,record_kind,content_preview,content_text)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                ON CONFLICT(platform,repository_name,path,record_kind) DO UPDATE SET size_bytes=EXCLUDED.size_bytes,sha=EXCLUDED.sha,source_url=EXCLUDED.source_url,content_preview=EXCLUDED.content_preview,content_text=EXCLUDED.content_text
            """,repo,item["platform"],item["repository"],item["path"],item["path"].split("/")[-1],item["language"],PurePosixPath(item["path"]).suffix,item.get("size",0),item.get("sha"),item.get("raw_url"),item.get("source_url"),item.get("record_kind","file"),item.get("content","")[:1000],item.get("content",""))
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
        await conn.execute("UPDATE export_jobs SET archive_bytes=$2, warnings=$3::jsonb WHERE id=$1::uuid",job_id,archive_bytes,json.dumps(warnings or []))

async def get_job(job_id):
    if not _pool: return None
    async with _pool.acquire() as conn:
        row=await conn.fetchrow("""SELECT id::text,status,batch_size,total_entries,total_pdfs,processed_entries,error,warnings,created_at,started_at,completed_at,(archive_bytes IS NOT NULL) AS has_archive FROM export_jobs WHERE id=$1::uuid""",job_id)
    if not row: return None
    result=dict(row)
    if not isinstance(result.get("warnings"),list): result["warnings"]=__import__("json").loads(result["warnings"] or "[]")
    for key in ("created_at","started_at","completed_at"):
        if result.get(key): result[key]=result[key].isoformat()
    return result

async def list_jobs(limit=50):
    if not _pool: return []
    async with _pool.acquire() as conn:
        rows=await conn.fetch("""SELECT id::text,status,batch_size,total_entries,total_pdfs,processed_entries,error,warnings,created_at,started_at,completed_at,(archive_bytes IS NOT NULL) AS has_archive FROM export_jobs ORDER BY created_at DESC LIMIT $1""",max(1,min(int(limit),100)))
    output=[]
    for row in rows:
        item=dict(row)
        if not isinstance(item.get("warnings"),list): item["warnings"]=__import__("json").loads(item["warnings"] or "[]")
        for key in ("created_at","started_at","completed_at"):
            if item.get(key): item[key]=item[key].isoformat()
        output.append(item)
    return output

async def get_export_archive(job_id):
    if not _pool: return None
    async with _pool.acquire() as conn:
        return await conn.fetchval("SELECT archive_bytes FROM export_jobs WHERE id=$1::uuid",job_id)


async def list_catalog(query="", limit=100):
    if not _pool: raise RuntimeError("Database is not connected")
    q=query.strip()
    limit=max(1,min(int(limit),200))
    async with _pool.acquire() as conn:
        repos=await conn.fetch("""
            SELECT id::text,platform,full_name,name,description,html_url,primary_language,stars,license_spdx
            FROM repositories
            WHERE $1='' OR full_name ILIKE '%'||$1||'%' OR description ILIKE '%'||$1||'%'
               OR COALESCE(primary_language,'') ILIKE '%'||$1||'%'
            ORDER BY updated_at DESC LIMIT $2
        """,q,limit)
        files=await conn.fetch("""
            SELECT id::text,platform,repository_name,path,filename,language,extension,size_bytes,sha,
                   raw_url,source_url,record_kind,LEFT(COALESCE(content_preview,''),500) AS content_preview,discovered_at
            FROM source_files
            WHERE $1='' OR repository_name ILIKE '%'||$1||'%' OR path ILIKE '%'||$1||'%'
               OR language ILIKE '%'||$1||'%'
            ORDER BY discovered_at DESC LIMIT $2
        """,q,limit)
        collections=await conn.fetch("SELECT id::text,name,status,created_at,updated_at FROM collections WHERE $1='' OR name ILIKE '%'||$1||'%' ORDER BY updated_at DESC LIMIT $2",q,limit)
        collection_items=await conn.fetch("""
            SELECT id::text,collection_id::text,source_file_id::text,platform,repository_name,path,language,
                   source_url,raw_url,record_kind,position,created_at
            FROM collection_items WHERE $1='' OR repository_name ILIKE '%'||$1||'%' OR path ILIKE '%'||$1||'%'
               OR language ILIKE '%'||$1||'%'
            ORDER BY created_at DESC LIMIT $2
        """,q,limit)
        export_jobs=await conn.fetch("""
            SELECT id::text,collection_id::text,status,batch_size,total_entries,total_pdfs,processed_entries,
                   error,options,warnings,created_at,started_at,completed_at,(archive_bytes IS NOT NULL) AS has_archive
            FROM export_jobs WHERE $1='' OR status ILIKE '%'||$1||'%' OR id::text ILIKE '%'||$1||'%'
            ORDER BY created_at DESC LIMIT $2
        """,q,limit)
        export_files=await conn.fetch("""
            SELECT id::text,job_id::text,batch_number,entry_start,entry_end,file_name,storage_key,file_size,sha256,created_at
            FROM export_files WHERE $1='' OR file_name ILIKE '%'||$1||'%' OR job_id::text ILIKE '%'||$1||'%'
            ORDER BY created_at DESC LIMIT $2
        """,q,limit)
        app_meta=await conn.fetch("SELECT key,value,updated_at FROM app_meta WHERE $1='' OR key ILIKE '%'||$1||'%' ORDER BY updated_at DESC LIMIT 100",q)
        code_snippets=await conn.fetch("""
            SELECT id::text,title,language,tags,LEFT(code,1200) AS code,length(code) AS code_size,(length(code)>1200) AS code_truncated,created_at,updated_at
            FROM code_snippets WHERE $1='' OR title ILIKE '%'||$1||'%' OR language ILIKE '%'||$1||'%'
               OR code ILIKE '%'||$1||'%'
            ORDER BY updated_at DESC LIMIT $2
        """,q,limit)
        sync_outbox=await conn.fetch("""
            SELECT id::text,entity_type,entity_id,operation,LEFT(payload::text,500) AS payload_preview,created_at,delivered_at,attempts,last_error
            FROM sync_outbox WHERE $1='' OR entity_type ILIKE '%'||$1||'%' OR entity_id ILIKE '%'||$1||'%'
               OR operation ILIKE '%'||$1||'%' OR payload::text ILIKE '%'||$1||'%'
            ORDER BY created_at DESC LIMIT $2
        """,q,limit)
    def serialize(rows):
        output=[]
        for row in rows:
            item=dict(row)
            for key,value in item.items():
                if hasattr(value,"isoformat"): item[key]=value.isoformat()
            output.append(item)
        return output
    return {
        "repositories":serialize(repos),
        "source_files":serialize(files),
        "collections":serialize(collections),
        "collection_items":serialize(collection_items),
        "export_jobs":serialize(export_jobs),
        "export_files":serialize(export_files),
        "app_meta":serialize(app_meta),
        "code_snippets":serialize(code_snippets),
        "sync_outbox":serialize(sync_outbox)
    }


async def clear_snippets():
    """Delete all notebook snippets and enqueue tombstones for the D1 mirror."""
    if not _pool: raise RuntimeError("Database is not connected")
    import json
    async with _pool.acquire() as conn:
        async with conn.transaction():
            rows=await conn.fetch("SELECT id::text FROM code_snippets")
            for row in rows:
                await conn.execute(
                    "INSERT INTO sync_outbox(entity_type,entity_id,operation,payload) VALUES('code_snippet',$1,'delete',$2::jsonb)",
                    row["id"], json.dumps({"id":row["id"]})
                )
            await conn.execute("DELETE FROM code_snippets")
    return len(rows)

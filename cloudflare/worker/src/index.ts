export interface Env { DB?: D1Database; APP_API_ORIGIN?: string; APP_ACCESS_USERNAME?: string; APP_ACCESS_PASSWORD?: string; }
type SyncEvent = { id?: number; entity_type: string; entity_id: string; operation: string; payload: Record<string, unknown> };
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json; charset=utf-8","cache-control":"no-store"}});
const authorized=(request:Request,env:Env)=>{
 const header=request.headers.get("authorization")||"";
 if(!header.startsWith("Basic ")||!env.APP_ACCESS_USERNAME||!env.APP_ACCESS_PASSWORD)return false;
 try{const decoded=atob(header.slice(6));const split=decoded.indexOf(":");return split>=0&&decoded.slice(0,split)===env.APP_ACCESS_USERNAME&&decoded.slice(split+1)===env.APP_ACCESS_PASSWORD;}catch{return false;}
};
export default {
  async fetch(request:Request,env:Env):Promise<Response>{
    const url=new URL(request.url);
    if(request.method==="GET"&&url.pathname==="/health")return json({status:"ok",edge:"cloudflare",database:!!env.DB});
    if(url.pathname!=="/health"&&!authorized(request,env))return json({detail:"CodeVault login was rejected."},401);
    if(request.method==="POST"&&url.pathname==="/internal/sync"){
      
      if(!env.DB)return json({error:"D1 binding is not configured"},503);
      const body=await request.json<{events:SyncEvent[]}>();
      const events=Array.isArray(body.events)?body.events.slice(0,100):[];
      const statements:D1PreparedStatement[]=[];
      for(const e of events){
        statements.push(env.DB.prepare("INSERT INTO sync_events(event_id,entity_type,entity_id,operation,payload,created_at) VALUES(?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(event_id) DO NOTHING").bind(e.id??null,e.entity_type,e.entity_id,e.operation,JSON.stringify(e.payload)));
        if(e.entity_type==="repository"&&e.operation==="upsert"){
          const p=e.payload;
          statements.push(env.DB.prepare("INSERT INTO repository_projection(id,platform,full_name,name,description,html_url,primary_language,stars,updated_at) VALUES(?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(id) DO UPDATE SET description=excluded.description,html_url=excluded.html_url,primary_language=excluded.primary_language,stars=excluded.stars,updated_at=CURRENT_TIMESTAMP").bind(String(p.id??e.entity_id),String(p.platform??""),String(p.full_name??""),String(p.name??""),String(p.description??""),String(p.html_url??""),String(p.primary_language??"Unknown"),Number(p.stars??0)));
        }
        if(e.entity_type==="code_snippet"&&e.operation==="delete"){ statements.push(env.DB.prepare("DELETE FROM code_snippet_projection WHERE id=?").bind(String(e.entity_id))); }
        if(e.entity_type==="code_snippet"&&e.operation==="upsert"){
          const p=e.payload;
          statements.push(env.DB.prepare("INSERT INTO code_snippet_projection(id,title,language,tags,code,updated_at) VALUES(?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(id) DO UPDATE SET title=excluded.title,language=excluded.language,tags=excluded.tags,code=excluded.code,updated_at=CURRENT_TIMESTAMP").bind(String(p.id??e.entity_id),String(p.title??"Saved code"),String(p.language??"Other"),JSON.stringify(p.tags??[]),String(p.code??"")));
        }
      }
      if(statements.length)await env.DB.batch(statements);
      return json({accepted:events.length});
    }
    if(request.method==="GET"&&url.pathname==="/api/edge/mirror"){
      if(!env.DB)return json({error:"D1 binding is not configured"},503);
      const q=(url.searchParams.get("q")||"").slice(0,120);
      const repositories=await env.DB.prepare("SELECT * FROM repository_projection WHERE (?='' OR full_name LIKE '%'||?||'%' OR description LIKE '%'||?||'%') ORDER BY updated_at DESC LIMIT 100").bind(q,q,q).all();
      const events=await env.DB.prepare("SELECT event_id,entity_type,entity_id,operation,substr(payload,1,500) AS payload_preview,created_at FROM sync_events WHERE (?='' OR entity_type LIKE '%'||?||'%' OR entity_id LIKE '%'||?||'%' OR payload LIKE '%'||?||'%') ORDER BY created_at DESC LIMIT 100").bind(q,q,q,q).all();
      const code_snippets=await env.DB.prepare("SELECT id,title,language,tags,substr(code,1,1200) AS code, length(code) AS code_size, length(code)>1200 AS code_truncated, updated_at FROM code_snippet_projection WHERE (?='' OR title LIKE '%'||?||'%' OR language LIKE '%'||?||'%' OR code LIKE '%'||?||'%') ORDER BY updated_at DESC LIMIT 100").bind(q,q,q,q).all();
      return json({repositories:repositories.results,sync_events:events.results,code_snippets:code_snippets.results});
    }
    if(request.method==="GET"&&url.pathname==="/api/edge/repositories"){
      if(!env.DB)return json({error:"D1 binding is not configured"},503);
      const q=(url.searchParams.get("q")||"").slice(0,120);
      const language=(url.searchParams.get("language")||"").slice(0,60);
      const rows=await env.DB.prepare("SELECT * FROM repository_projection WHERE (?='' OR full_name LIKE '%'||?||'%' OR description LIKE '%'||?||'%') AND (?='' OR primary_language=?) ORDER BY stars DESC LIMIT 50").bind(q,q,q,language,language).all();
      return json({count:rows.results.length,results:rows.results});
    }
    if(request.method==="GET"&&url.pathname==="/api/edge/status")return json({d1:!!env.DB,mode:"read-model"});
    return json({error:"not_found"},404);
  }
};

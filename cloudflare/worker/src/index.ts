export interface Env {
  DB?: D1Database;
  APP_API_ORIGIN?: string;
  SYNC_SECRET?: string;
}
type SyncEvent = { id?: number; entity_type: string; entity_id: string; operation: string; payload: Record<string, unknown> };
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json; charset=utf-8","cache-control":"no-store"}});
export default {
  async fetch(request:Request,env:Env):Promise<Response>{
    const url=new URL(request.url);
    if(request.method==="GET"&&url.pathname==="/health")return json({status:"ok",edge:"cloudflare",database:!!env.DB});
    if(request.method==="POST"&&url.pathname==="/internal/sync"){
      if(!env.SYNC_SECRET||request.headers.get("authorization")!==`Bearer ${env.SYNC_SECRET}`)return json({error:"unauthorized"},401);
      if(!env.DB)return json({error:"D1 binding is not configured"},503);
      const body=await request.json<{events:SyncEvent[]}>();
      const events=Array.isArray(body.events)?body.events.slice(0,100):[];
      const statements=events.map(e=>env.DB!.prepare("INSERT INTO sync_events(event_id,entity_type,entity_id,operation,payload,created_at) VALUES(?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(event_id) DO NOTHING").bind(e.id??null,e.entity_type,e.entity_id,e.operation,JSON.stringify(e.payload)));
      if(statements.length)await env.DB.batch(statements);
      return json({accepted:events.length});
    }
    if(request.method==="GET"&&url.pathname==="/api/edge/status")return json({d1:!!env.DB,mode:"read-model"});
    return json({error:"not_found"},404);
  }
};

import asyncio
from urllib.parse import quote
import httpx
from .config import settings
from .languages import language_for_path, should_ignore

SKIP_NAMES={"LICENSE","NOTICE","COPYING","PATENTS","CODE_OF_CONDUCT","CONTRIBUTING"}
async def list_repository_files(repo):
    platform=repo["platform"]; full=repo["full_name"]; branch=repo.get("default_branch") or "main"
    async with httpx.AsyncClient(timeout=25,follow_redirects=True) as c:
        if platform=="github":
            owner,name=full.split("/",1)
            headers={"Authorization":f"Bearer {settings.github_token}"} if settings.github_token else {}
            r=await c.get(f"https://api.github.com/repos/{owner}/{name}/git/trees/{quote(branch,safe='')}",params={"recursive":"1"},headers=headers)
            r.raise_for_status(); data=r.json()
            return [{"path":x["path"],"size":x.get("size",0),"sha":x.get("sha"),"raw_url":f"https://raw.githubusercontent.com/{full}/{quote(branch,safe='')}/{quote(x['path'],safe='/')}","source_url":f"{repo['url']}/blob/{branch}/{x['path']}"} for x in data.get("tree",[]) if x.get("type")=="blob"]
        if platform=="gitlab":
            project=quote(full,safe="")
            headers={"PRIVATE-TOKEN":settings.gitlab_token} if settings.gitlab_token else {}
            r=await c.get(f"https://gitlab.com/api/v4/projects/{project}/repository/tree",params={"ref":branch,"recursive":"true","per_page":100},headers=headers)
            r.raise_for_status(); items=r.json()
            return [{"path":x["path"],"size":0,"sha":x.get("id"),"raw_url":f"https://gitlab.com/{full}/-/raw/{branch}/{quote(x['path'],safe='/')}","source_url":f"https://gitlab.com/{full}/-/blob/{branch}/{x['path']}"} for x in items if x.get("type")=="blob"]
        if platform=="codeberg":
            owner,name=full.split("/",1)
            r=await c.get(f"https://codeberg.org/api/v1/repos/{owner}/{name}/git/trees/{quote(branch,safe='')}",params={"recursive":"true"})
            r.raise_for_status()
            return [{"path":x["path"],"size":x.get("size",0),"sha":x.get("sha"),"raw_url":f"https://codeberg.org/{full}/raw/branch/{branch}/{quote(x['path'],safe='/')}","source_url":f"https://codeberg.org/{full}/src/branch/{branch}/{x['path']}"} for x in r.json().get("tree",[]) if x.get("type")=="blob"]
        if platform=="huggingface":
            kind=repo.get("kind","dataset"); prefix="datasets/" if kind=="dataset" else ""
            r=await c.get(f"https://huggingface.co/api/{prefix}{full}/tree/{branch}",params={"recursive":"true","expand":"true"})
            r.raise_for_status()
            return [{"path":x["path"],"size":x.get("size",0),"sha":x.get("oid"),"raw_url":f"https://huggingface.co/{prefix}{full}/resolve/{branch}/{quote(x['path'],safe='/')}","source_url":f"https://huggingface.co/{prefix}{full}/blob/{branch}/{x['path']}"} for x in r.json() if x.get("type")=="file"]
    raise ValueError(f"File listing is not implemented for {platform}")

async def download_source_files(repo):
    entries=await list_repository_files(repo)
    candidates=[]
    for f in entries:
        lang=language_for_path(f["path"])
        if not lang or should_ignore(f["path"]): continue
        if f["path"].split("/")[-1].upper() in SKIP_NAMES: continue
        if f.get("size",0)>settings.max_file_bytes: continue
        candidates.append({**f,"language":lang,"repository":repo["full_name"],"application":repo.get("name",repo["full_name"]),"platform":repo["platform"],"repository_url":repo["url"],"license":repo.get("license")})
        if len(candidates)>=settings.max_files_per_repository: break
    total=0; collected=[]
    async with httpx.AsyncClient(timeout=20,follow_redirects=True) as c:
        sem=asyncio.Semaphore(8)
        async def fetch(item):
            async with sem:
                try:
                    r=await c.get(item["raw_url"])
                    if r.status_code!=200: return None
                    raw=r.content
                    if len(raw)>settings.max_file_bytes: return None
                    return {**item,"content":raw.decode("utf-8",errors="replace"),"size":len(raw)}
                except httpx.HTTPError: return None
        for item in await asyncio.gather(*(fetch(x) for x in candidates)):
            if item:
                total+=item["size"]
                if total>settings.max_total_download_bytes: break
                collected.append(item)
    return collected

import asyncio
from urllib.parse import quote
import httpx
from .config import settings
from .languages import language_for_path, should_ignore

SKIP_NAMES={"LICENSE","NOTICE","COPYING","PATENTS","CODE_OF_CONDUCT","CONTRIBUTING","README"}
DOCUMENTATION_EXTENSIONS={".md",".mdx",".rst",".txt",".adoc"}

def is_source_candidate(path):
    from pathlib import PurePosixPath
    name=PurePosixPath(path).name
    return bool(language_for_path(path)) and not should_ignore(path) and PurePosixPath(path).suffix.lower() not in DOCUMENTATION_EXTENSIONS and name.upper().split(".")[0] not in SKIP_NAMES
LANG_HINTS={"python":"Python","py":"Python","javascript":"JavaScript","js":"JavaScript","typescript":"TypeScript","ts":"TypeScript","java":"Java","kotlin":"Kotlin","kt":"Kotlin","c++":"C++","cpp":"C++","c":"C","go":"Go","golang":"Go","rust":"Rust","rs":"Rust","php":"PHP","ruby":"Ruby","swift":"Swift","c#":"C#","csharp":"C#"}

def infer_sample_language(row,code):
    for key,value in row.items():
        if any(word in key.lower() for word in ("language","lang")) and isinstance(value,str):
            if value.lower() in LANG_HINTS: return LANG_HINTS[value.lower()]
    text=code[:12000]
    rules=[
        ("Python",("def ","import ","from ","if __name__","print(")),
        ("JavaScript",("const ","let ","function ","=>","console.log(")),
        ("TypeScript",("interface ","type ",": string",": number","export const")),
        ("Java",("public class ","public static void main","System.out.println","package ")),
        ("Kotlin",("fun main(","val ","var ","data class ")),
        ("C++",("#include <iostream>","std::","int main(")),
        ("C",("#include <stdio.h>","printf(","int main(")),
        ("Go",("package main","func main(","fmt.Println")),
        ("Rust",("fn main()","println!","use std::")),
        ("PHP",("<?php","echo ","$this->")),
        ("Ruby",("def ","puts ","require ")),
        ("Swift",("import Swift","func main(","print(")),
    ]
    for lang,needles in rules:
        if any(n in text for n in needles): return lang
    return "Unknown"

async def download_hf_dataset_samples(repo):
    dataset=repo["full_name"]
    headers={"Authorization":f"Bearer {settings.hf_token}"} if settings.hf_token else {}
    entries=[]
    async with httpx.AsyncClient(timeout=30,follow_redirects=True) as client:
        split_response=await client.get("https://datasets-server.huggingface.co/splits",params={"dataset":dataset},headers=headers)
        split_response.raise_for_status()
        splits=split_response.json().get("splits",[])
        # Inspect multiple configurations/splits instead of silently taking only train.
        seen_splits=set()
        for split_info in splits:
            config=split_info.get("config"); split_name=split_info.get("split")
            if not config or not split_name or (config,split_name) in seen_splits: continue
            seen_splits.add((config,split_name))
            offset=0
            while offset<500 and len(entries)<500:
                response=await client.get("https://datasets-server.huggingface.co/rows",
                    params={"dataset":dataset,"config":config,"split":split_name,"offset":offset,"length":100},headers=headers)
                if response.status_code in (400,404): break
                response.raise_for_status()
                rows=response.json().get("rows",[])
                if not rows: break
                for item in rows:
                    row=item.get("row",{})
                    for key,code in row.items():
                        if not isinstance(code,str) or len(code.strip())<30: continue
                        if not any(k in key.lower() for k in ("code","source","content","program","solution","completion","text")): continue
                        lang=infer_sample_language(row,code)
                        if lang=="Unknown": continue
                        row_idx=item.get("row_idx",offset)
                        path=f"dataset:{config}/{split_name}/row-{row_idx}/{key}"
                        entries.append({"path":path,"language":lang,"repository":dataset,"application":repo.get("name",dataset),"platform":"huggingface","repository_url":repo["url"],"source_url":f"https://huggingface.co/datasets/{dataset}/viewer/{config}/{split_name}?row={row_idx}","raw_url":None,"content":code[:settings.max_file_bytes],"size":min(len(code.encode('utf-8')),settings.max_file_bytes),"sha":None,"license":repo.get("license"),"record_kind":"dataset_sample"})
                        if len(entries)>=500: return entries
                offset+=len(rows)
                if len(rows)<100: break
    return entries

async def list_repository_files(repo):
    platform=repo["platform"]; full=repo["full_name"]; branch=repo.get("default_branch") or "main"
    headers = {}
    if platform == "github" and settings.github_token:
        headers = {"Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json"}
    async with httpx.AsyncClient(timeout=25,follow_redirects=True,headers=headers) as c:
        if platform=="github":
            owner,name=full.split("/",1)
            tree_url=f"https://api.github.com/repos/{owner}/{name}/git/trees/{quote(branch,safe='')}"
            r=await c.get(tree_url,params={"recursive":"1"})
            if r.status_code == 404:
                # Search results may omit the repository's actual default branch.
                # Resolve it from repository metadata before treating the repo as missing.
                metadata=await c.get(f"https://api.github.com/repos/{owner}/{name}")
                if metadata.status_code == 200:
                    default_branch=metadata.json().get("default_branch") or "main"
                    if default_branch != branch:
                        branch=default_branch
                        repo["default_branch"]=branch
                        tree_url=f"https://api.github.com/repos/{owner}/{name}/git/trees/{quote(branch,safe='')}"
                        r=await c.get(tree_url,params={"recursive":"1"})
            r.raise_for_status(); data=r.json()
            tree=data.get("tree",[])
            if data.get("truncated"):
                # GitHub truncates very large recursive trees. Walk directory contents to avoid
                # silently omitting source files from large repositories.
                tree=[]; pending=[""]; visited=0
                while pending and visited<20000:
                    current=pending.pop(0); endpoint=f"https://api.github.com/repos/{owner}/{name}/contents"
                    if current: endpoint+="/"+quote(current,safe="/")
                    page=await c.get(endpoint,params={"ref":branch})
                    if page.status_code==403: break
                    page.raise_for_status(); nodes=page.json()
                    if not isinstance(nodes,list): nodes=[nodes]
                    for node in nodes:
                        visited+=1
                        if node.get("type")=="dir": pending.append(node["path"])
                        elif node.get("type")=="file":
                            tree.append({"type":"blob","path":node["path"],"size":node.get("size",0),"sha":node.get("sha")})
                        if visited>=20000: break
            return [{"path":x["path"],"size":x.get("size",0),"sha":x.get("sha"),"raw_url":f"https://raw.githubusercontent.com/{full}/{quote(branch,safe='')}/{quote(x['path'],safe='/')}","source_url":f"{repo['url']}/blob/{quote(branch,safe='')}/{quote(x['path'],safe='/')}"} for x in tree if x.get("type")=="blob"]
        if platform=="gitlab":
            project=quote(full,safe="")
            items=[]; page=1
            while page<=100:
                r=await c.get(f"https://gitlab.com/api/v4/projects/{project}/repository/tree",params={"ref":branch,"recursive":"true","per_page":100,"page":page})
                r.raise_for_status(); batch=r.json()
                if not batch: break
                items.extend(batch)
                next_page=r.headers.get("X-Next-Page","")
                if not next_page: break
                page=int(next_page)
            return [{"path":x["path"],"size":0,"sha":x.get("id"),"raw_url":f"https://gitlab.com/{full}/-/raw/{quote(branch,safe='')}/{quote(x['path'],safe='/')}","source_url":f"https://gitlab.com/{full}/-/blob/{quote(branch,safe='')}/{quote(x['path'],safe='/')}"} for x in items if x.get("type")=="blob"]
        if platform=="codeberg":
            owner,name=full.split("/",1)
            r=await c.get(f"https://codeberg.org/api/v1/repos/{owner}/{name}/git/trees/{quote(branch,safe='')}",params={"recursive":"true"})
            r.raise_for_status()
            return [{"path":x["path"],"size":x.get("size",0),"sha":x.get("sha"),"raw_url":f"https://codeberg.org/{full}/raw/branch/{branch}/{quote(x['path'],safe='/')}","source_url":f"https://codeberg.org/{full}/src/branch/{branch}/{x['path']}"} for x in r.json().get("tree",[]) if x.get("type")=="blob"]
        if platform=="huggingface":
            kind=repo.get("kind","model"); prefix="datasets/" if kind=="dataset" else "spaces/" if kind=="space" else ""
            next_url=f"https://huggingface.co/api/{prefix}{full}/tree/{quote(branch,safe='')}"
            params={"recursive":"true","expand":"true","limit":1000}
            files=[]; pages=0
            while next_url and pages<100:
                r=await c.get(next_url,params=params)
                r.raise_for_status()
                batch=r.json()
                if not isinstance(batch,list): break
                files.extend(batch)
                next_url=r.links.get("next",{}).get("url")
                params=None
                pages+=1
            return [{"path":x["path"],"size":x.get("size",0),"sha":x.get("oid"),"raw_url":f"https://huggingface.co/{prefix}{full}/resolve/{quote(branch,safe='')}/{quote(x['path'],safe='/')}","source_url":f"https://huggingface.co/{prefix}{full}/blob/{quote(branch,safe='')}/{quote(x['path'],safe='/')}"} for x in files if x.get("type")=="file"]
    raise ValueError(f"File listing is not implemented for {platform}")

async def download_software_heritage(repo):
    origin=repo.get("origin_url") or repo.get("url") or repo.get("full_name")
    api="https://archive.softwareheritage.org/api/1"
    headers={"User-Agent":"CodeVault-OpenSource-Discovery/0.1"}
    async with httpx.AsyncClient(timeout=30,follow_redirects=True,headers=headers) as client:
        visits_response=await client.get(f"{api}/origin/{quote(origin,safe='')}/visits/")
        visits_response.raise_for_status()
        visits=visits_response.json()
        visit=next((v for v in reversed(visits) if v.get("snapshot")),None)
        if not visit: return []
        snap_response=await client.get(f"{api}/snapshot/{visit['snapshot']}/")
        snap_response.raise_for_status()
        branches=snap_response.json().get("branches") or {}
        branch=next((v for v in branches.values() if v and v.get("target_type")=="revision"),None)
        if not branch: return []
        revision_response=await client.get(f"{api}/revision/{branch['target']}/")
        revision_response.raise_for_status()
        root=revision_response.json().get("directory")
        if not root: return []
        pending=[("",root)]; files=[]; seen=set()
        while pending and len(files)<settings.max_files_per_repository:
            parent,directory=pending.pop()
            if directory in seen: continue
            seen.add(directory)
            response=await client.get(f"{api}/directory/{directory}/")
            response.raise_for_status()
            for entry in response.json():
                path=f"{parent}/{entry['name']}".lstrip("/")
                if entry.get("type")=="dir": pending.append((path,entry["target"]))
                elif entry.get("type")=="file":
                    lang=language_for_path(path)
                    if not is_source_candidate(path) or entry.get("length",0)>settings.max_file_bytes: continue
                    files.append({"path":path,"language":lang,"repository":origin,"application":repo.get("name",origin),"platform":"software_heritage","repository_url":repo.get("url",origin),"source_url":f"https://archive.softwareheritage.org/browse/content/{entry['target']}/","raw_url":f"{api}/content/{entry['target']}/raw/","sha":entry.get("target"),"size":entry.get("length",0),"license":None,"record_kind":"file"})
                    if len(files)>=settings.max_files_per_repository: break
        sem=asyncio.Semaphore(6)
        async def fetch(item):
            async with sem:
                try:
                    response=await client.get(item["raw_url"])
                    if response.status_code!=200 or len(response.content)>settings.max_file_bytes:return None
                    return {**item,"content":response.content.decode("utf-8",errors="replace"),"size":len(response.content)}
                except httpx.HTTPError:return None
        return [item for item in await asyncio.gather(*(fetch(item) for item in files)) if item]

def extract_notebook_source(raw):
    import json
    notebook=json.loads(raw.decode("utf-8",errors="replace"))
    metadata=notebook.get("metadata") or {}
    kernelspec=metadata.get("kernelspec") or {}
    language=(kernelspec.get("language") or (metadata.get("language_info") or {}).get("name") or "python").lower()
    language=LANG_HINTS.get(language,language.title())
    chunks=[]
    for number,cell in enumerate(notebook.get("cells",[]),1):
        if cell.get("cell_type")!="code": continue
        source=cell.get("source","")
        if isinstance(source,list): source="".join(source)
        if source.strip(): chunks.append(f"# Cell {number}\\n{source}")
    return language,"\\n\\n".join(chunks) if chunks else "# Notebook contains no code cells."

async def download_source_files(repo):
    if repo["platform"]=="software_heritage":
        return await download_software_heritage(repo)
    if repo["platform"]=="huggingface" and repo.get("kind")=="dataset":
        raise ValueError("Hugging Face datasets are not source-code repositories and are excluded from PDF archives.")
    entries=await list_repository_files(repo)
    candidates=[]
    for f in entries:
        lang=language_for_path(f["path"])
        if not is_source_candidate(f["path"]): continue
        if f.get("size",0)>settings.max_file_bytes: continue
        candidates.append({**f,"language":lang,"repository":repo["full_name"],"application":repo.get("name",repo["full_name"]),"platform":repo["platform"],"repository_url":repo["url"],"license":repo.get("license"),"record_kind":"file"})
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
                    content=raw.decode("utf-8",errors="replace")
                    language=item["language"]
                    if item["path"].lower().endswith(".ipynb"):
                        try: language,content=extract_notebook_source(raw)
                        except (ValueError,TypeError): return None
                    return {**item,"language":language,"content":content,"size":len(raw)}
                except httpx.HTTPError: return None
        for item in await asyncio.gather(*(fetch(x) for x in candidates)):
            if item:
                total+=item["size"]
                if total>settings.max_total_download_bytes: break
                collected.append(item)
    return collected

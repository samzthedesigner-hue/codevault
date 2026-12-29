import asyncio
from urllib.parse import quote
import httpx
from .config import settings

TIMEOUT = httpx.Timeout(18.0, connect=8.0)
HEADERS = {"User-Agent":"CodeVault-OpenSource-Discovery/0.1", "Accept":"application/json"}

async def _get_json(client, url, headers=None, params=None):
    try:
        response = await client.get(url, headers={**HEADERS, **(headers or {})}, params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        return None

LANGUAGE_NAMES = {
    "python":"Python","javascript":"JavaScript","typescript":"TypeScript","java":"Java",
    "kotlin":"Kotlin","c":"C","c++":"C++","c#":"C#","go":"Go","rust":"Rust",
    "php":"PHP","ruby":"Ruby","swift":"Swift","dart":"Dart","scala":"Scala",
    "shell":"Shell","html":"HTML","css":"CSS","r":"R","lua":"Lua","perl":"Perl",
    "elixir":"Elixir","haskell":"Haskell","objective-c":"Objective-C"
}

def _language_filter(query, language):
    if language and language != "All":
        return query.strip(), LANGUAGE_NAMES.get(language.lower(), language)
    detected=LANGUAGE_NAMES.get(query.strip().lower())
    return (("",detected) if detected else (query.strip(),"All"))

async def search_github(client, query, language, limit, page=1):
    term,lang=_language_filter(query,language)
    q = term + (f" language:{lang}" if lang and lang != "All" else "")
    data = await _get_json(client, "https://api.github.com/search/repositories", None, {"q":q,"per_page":limit,"page":page,"sort":"stars"})
    return [{"platform":"github","kind":"repository","id":str(x["id"]),"name":x["name"],"full_name":x["full_name"],"description":x.get("description") or "","url":x["html_url"],"clone_url":x["clone_url"],"default_branch":x.get("default_branch","main"),"language":x.get("language") or "Unknown","stars":x.get("stargazers_count",0),"license":(x.get("license") or {}).get("spdx_id")} for x in (data or {}).get("items",[])]

async def search_gitlab(client, query, language, limit, page=1):
    term,lang=_language_filter(query,language)
    params={"visibility":"public","simple":"true","per_page":limit,"page":page,"order_by":"star_count"}
    if term: params["search"]=term
    if lang!="All": params["with_programming_language"]=lang
    data = await _get_json(client, "https://gitlab.com/api/v4/projects", None, params)
    return [{"platform":"gitlab","kind":"repository","id":str(x["id"]),"name":x["name"],"full_name":x["path_with_namespace"],"description":x.get("description") or "","url":x["web_url"],"clone_url":x.get("http_url_to_repo"),"default_branch":x.get("default_branch") or "main","language":x.get("programming_language") or lang if lang!="All" else x.get("programming_language") or "Unknown","stars":x.get("star_count",0),"license":None} for x in (data or [])]

async def search_huggingface(client, query, language, limit, page=1):
    headers = {"Authorization":f"Bearer {settings.hf_token}"} if settings.hf_token else {}
    datasets, models = await asyncio.gather(
        _get_json(client,"https://huggingface.co/api/datasets",headers,{"search":query,"limit":limit,"skip":(page-1)*limit,"sort":"downloads","direction":-1}),
        _get_json(client,"https://huggingface.co/api/models",headers,{"search":query,"limit":max(1,limit//2),"skip":(page-1)*max(1,limit//2),"sort":"downloads","direction":-1})
    )
    out=[]
    for x in datasets or []:
        ident=x.get("id") or x.get("modelId")
        if ident: out.append({"platform":"huggingface","kind":"dataset","id":ident,"name":ident.split("/")[-1],"full_name":ident,"description":"Hugging Face dataset","url":f"https://huggingface.co/datasets/{ident}","clone_url":None,"default_branch":"main","language":"Dataset","stars":x.get("downloads",0),"license":None})
    for x in models or []:
        ident=x.get("id") or x.get("modelId")
        if ident: out.append({"platform":"huggingface","kind":"model","id":ident,"name":ident.split("/")[-1],"full_name":ident,"description":"Hugging Face model repository; inspect its files for code and configuration.","url":f"https://huggingface.co/{ident}","clone_url":None,"default_branch":"main","language":"Mixed","stars":x.get("downloads",0),"license":None})
    return out[:limit]

async def search_codeberg(client, query, language, limit, page=1):
    term,lang=_language_filter(query,language)
    data=await _get_json(client,"https://codeberg.org/api/v1/repos/search",None,{"q":term or lang,"limit":min(limit*3,100),"page":page})
    rows=(data or {}).get("data",[])
    if lang!="All":
        rows=[x for x in rows if (x.get("language") or "").lower()==lang.lower()]
    return [{"platform":"codeberg","kind":"repository","id":str(x.get("id")),"name":x["name"],"full_name":x["full_name"],"description":x.get("description") or "","url":x["html_url"],"clone_url":x.get("clone_url"),"default_branch":x.get("default_branch") or "main","language":x.get("language") or "Unknown","stars":x.get("stars_count",0),"license":None} for x in rows[:limit]]

async def search_software_heritage(client, query, language, limit):
    data=await _get_json(client,f"https://archive.softwareheritage.org/api/1/origin/search/{quote(query)}/",None,{"limit":limit})
    return [{"platform":"software_heritage","kind":"archive","id":x.get("url",""),"name":x.get("url","").rstrip("/").split("/")[-1],"full_name":x.get("url",""),"description":"Archived source origin","url":x.get("url",""),"clone_url":x.get("url"),"default_branch":"unknown","language":"Unknown","stars":0,"license":None} for x in (data or [])]

async def search_all(query, language="All", limit=10, platforms=None, page=1):
    selected=set(platforms or ["github","gitlab","huggingface","codeberg","software_heritage"])
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        tasks=[]
        if "github" in selected: tasks.append(search_github(client,query,language,limit,page))
        if "gitlab" in selected: tasks.append(search_gitlab(client,query,language,limit,page))
        term,lang=_language_filter(query,language)
        if "huggingface" in selected: tasks.append(search_huggingface(client,term or lang,lang,limit,page))
        if "codeberg" in selected: tasks.append(search_codeberg(client,term,lang,limit,page))
        if "software_heritage" in selected and term: tasks.append(search_software_heritage(client,term,lang,limit))
        results=await asyncio.gather(*tasks,return_exceptions=True)
    merged=[]
    for group in results:
        if isinstance(group,list): merged.extend(group)
    merged.sort(key=lambda x:(x["stars"],x["platform"]=="github"),reverse=True)
    return merged

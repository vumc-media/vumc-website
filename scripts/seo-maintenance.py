import os, json, re, subprocess, datetime, urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from html.parser import HTMLParser
import xml.etree.ElementTree as ET

BASE = "https://versaillesumc.org/"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
ET.register_namespace("", NS)
tree = ET.parse("sitemap.xml")
entries = tree.getroot().findall(f"{{{NS}}}url")
def norm(url):
    u = urlsplit(url)
    return u.path.rstrip("/") or "/"
def local(url):
    p = norm(url).lstrip("/")
    return next((x for x in (Path(p)/"index.html", Path(p), Path(p+".html")) if x.is_file()), None)
class Page(HTMLParser):
    def __init__(self):
        super().__init__(); self.links=[]; self.meta={}; self.schemas=[]; self.ld=False; self.buf=""; self.title=False
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="a" and a.get("href"): self.links.append(a["href"])
        if tag=="meta": self.meta[a.get("property",a.get("name",""))]=a.get("content","")
        if tag=="title": self.title=True
        if tag=="script" and a.get("type")=="application/ld+json": self.ld=True; self.buf=""
    def handle_data(self,data):
        if self.ld: self.buf+=data
    def handle_endtag(self,tag):
        if tag=="script" and self.ld:
            self.ld=False
            try: self.schemas.append(json.loads(self.buf))
            except ValueError: self.schemas.append(None)
def nodes(x):
    if isinstance(x,dict):
        yield x
        for v in x.values(): yield from nodes(v)
    elif isinstance(x,list):
        for v in x: yield from nodes(v)
issues=[]; incoming=set(); pages={}; changed=[]
before=os.getenv("BEFORE","")
if before and not re.fullmatch("0+",before):
    result=subprocess.run(["git","diff","--name-only",before,"HEAD"],capture_output=True,text=True)
    changed=result.stdout.splitlines() if result.returncode==0 else []
for e in entries:
    url=e.findtext(f"{{{NS}}}loc"); p=local(url)
    if not p:
        issues.append([url,"Sitemap target not resolved locally"]); continue
    page=Page(); page.feed(p.read_text(encoding="utf-8",errors="replace")); pages[norm(url)]=(url,page)
    for href in page.links:
        target=urlsplit(urljoin(url,href))
        if target.netloc in ("versaillesumc.org","www.versaillesumc.org") and norm(target.geturl())!=norm(url):
            incoming.add(norm(target.geturl()))
            if not local(target.geturl()) and not Path(target.path.lstrip("/")).is_file():
                issues.append([url,"Review unresolved internal link: "+target.geturl()])
    if not page.title: issues.append([url,"Missing title"])
    for field in ("description","og:title","og:description","og:image","twitter:card"):
        if not page.meta.get(field): issues.append([url,"Missing "+field])
    if None in page.schemas: issues.append([url,"Invalid JSON-LD"])
    for n in nodes(page.schemas):
        types=n.get("@type",[])
        if isinstance(types,str): types=[types]
        if set(types)&{"Article","BlogPosting","NewsArticle"}:
            for field in ("datePublished","dateModified"):
                if not n.get(field): issues.append([url,"Article missing "+field])
    if str(p) in changed:
        date=subprocess.check_output(["git","log","-1","--format=%cs","--",str(p)],text=True).strip()
        if date:
            lm=e.find(f"{{{NS}}}lastmod")
            if lm is None: lm=ET.SubElement(e,f"{{{NS}}}lastmod")
            lm.text=date
for path,(url,page) in pages.items():
    if path!="/" and path not in incoming: issues.append([url,"Potential orphan (sitemap-page scan)"])
if changed:
    ET.indent(tree,space="  "); tree.write("sitemap.xml",encoding="UTF-8",xml_declaration=True)
Path("seo-report.json").write_text(json.dumps({"date":datetime.date.today().isoformat(),"issues":issues},indent=2))
summary=os.getenv("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary,"a") as f:
        f.write("# VUMC SEO audit\n\n"+str(len(issues))+" findings (local static scan; not Ahrefs).\n\n")
        for url,issue in issues: f.write("- "+url+" — "+issue+"\n")

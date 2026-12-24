"""Read-only repository exploration, evidence retrieval, triage, and PR inspection.

The public explorer cannot make GitHub writes and never uses GITHUB_TOKEN.
All source and issue text is untrusted. No repository code is imported or run.
"""
from __future__ import annotations
import ast
import base64
import collections
import math
import re
import urllib.parse
import time
from concurrent.futures import ThreadPoolExecutor
from engine import (AgentError, GitHub, request_json, repo_name, rank_files,
                    MAX_FILE, MAX_TOTAL, MAX_FILES, SECRET, safe_path, validate)
from safe_checks import check_average_patch

class PublicGitHub(GitHub):
    def __init__(self, token=None, transport=request_json):
        self.transport = transport
        self.deadline = time.monotonic()+75
        self.headers = {"Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "AI-Repository-Copilot/2.0"}
        if token:
            self.headers["Authorization"] = "Bearer " + token

    def call(self, method, path, data=None):
        if method != "GET" or data is not None or not path.startswith("/repos/"):
            raise AgentError("Public explorer is strictly read-only.")
        remaining = self.deadline-time.monotonic()
        if remaining<=0:raise AgentError("Public GitHub read budget expired; retry with a smaller repository.")
        return self.transport("https://api.github.com" + path, method,
                              self.headers, None, timeout=min(18,remaining))

    def publish(self, job):
        raise AgentError("Public explorer cannot publish.")

    def meta(self, repo):
        result = super().meta(repo)
        if result.get("private") is not False or result.get("visibility", "public") != "public":
            raise AgentError("The public explorer cannot access private repositories.")
        return result

    def snapshot(self, repo, issue, branch):
        repo = repo_name(repo)
        # A commit-pinned tree avoids mixing evidence from multiple revisions.
        base = self.call("GET", f"/repos/{repo}/commits/{urllib.parse.quote(branch, safe='')}")
        sha = base["sha"]
        tree = base["commit"]["tree"]["sha"]
        rows = self.call("GET", f"/repos/{repo}/git/trees/{tree}?recursive=1")
        if rows.get("truncated"):
            raise AgentError("Repository tree is too large for the bounded scanner.")
        evidence = {}
        total = 0
        # Fetch at most 10 pathname-ranked candidates concurrently (three reads
        # at once); failures are surfaced as limitations rather than invented evidence.
        candidates=rank_files(issue, rows.get("tree", []))[:10]
        def fetch(row):
            try:
                d=self.call("GET",f"/repos/{repo}/git/blobs/{row['sha']}")
                if d.get("encoding")!="base64":return row,None
                content=base64.b64decode(d["content"]).decode("utf-8")
                if not 0<len(content.encode())<=MAX_FILE or SECRET.search(content):return row,None
                return row,content
            except (AgentError,ValueError,UnicodeDecodeError,KeyError):
                return row,None
        skipped=0
        with ThreadPoolExecutor(max_workers=3) as pool:
            for row,content in pool.map(fetch,candidates):
                if content is None or total+len(content.encode())>MAX_TOTAL:
                    skipped+=1
                    continue
                evidence[row["path"]]={"text":content,"sha":row["sha"],"mode":row["mode"]}
                total+=len(content.encode())
        if not evidence:
            raise AgentError("No eligible, secret-filtered source files were found.")
        matches = retrieve(issue, evidence)
        paths = list(dict.fromkeys(x["path"] for x in matches))[:MAX_FILES]
        if not paths:
            paths = list(evidence)[:MAX_FILES]
        return {"repo": repo, "base_branch": branch, "base_sha": sha,
                "tree_sha": tree, "evidence": {p: evidence[p] for p in paths},
                "matches": matches,"scan_note":f"{len(evidence)} of {len(candidates)} candidate files retrieved; {skipped} skipped or unavailable."}

    def pulls(self, repo):
        rows = self.call("GET", f"/repos/{repo_name(repo)}/pulls?state=all&per_page=20&sort=updated&direction=desc")
        return [{"number": p["number"], "title": str(p["title"])[:240],
                 "state": p["state"], "draft": p.get("draft", False),
                 "updated_at": p.get("updated_at"),
                 "url": f"https://github.com/{repo}/pull/{p['number']}"}
                for p in rows[:20]]

    def pull_status(self, repo, number):
        repo = repo_name(repo)
        p = self.call("GET", f"/repos/{repo}/pulls/{number}")
        sha = p["head"]["sha"]
        reviews = self.call("GET", f"/repos/{repo}/pulls/{number}/reviews?per_page=100")
        latest = {}
        for review in reviews:
            name = (review.get("user") or {}).get("login")
            state = review.get("state")
            if name and state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                latest[name] = state
        checks = self.call("GET", f"/repos/{repo}/commits/{sha}/check-runs?per_page=50")
        combined = self.call("GET", f"/repos/{repo}/commits/{sha}/status?per_page=50")
        return {"number": number, "state": "merged" if p.get("merged") else p["state"],
                "draft": p.get("draft", False), "mergeable": p.get("mergeable"),
                "sha": sha, "reviews": latest,
                "requested_reviewers": [u["login"] for u in p.get("requested_reviewers", [])],
                "checks": [{"name": x["name"], "status": x["status"], "conclusion": x.get("conclusion")}
                           for x in checks.get("check_runs", [])],
                "combined_status": combined.get("state"),
                "status_count": combined.get("total_count", 0),
                "check_count": checks.get("total_count", 0),
                "url": f"https://github.com/{repo}/pull/{number}",
                "note": "GitHub-reported checks for the PR head SHA; not tests run by this app. Review and check pages are bounded."}

STOP = set("the and with this from for not when should error bug issue is it in on to of a an be are code".split())

def tokens(value):
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return [x for x in re.findall(r"[a-z0-9]+", value.lower())
            if len(x) > 2 and x not in STOP]

def retrieve(issue, evidence, limit=8):
    """Sparse TF-IDF vectors and cosine similarity, local and ephemeral."""
    chunks = []
    for path, row in evidence.items():
        lines = row["text"].splitlines()
        for start in range(0, len(lines), 45):
            chunk = "\n".join(lines[start:start+60])
            chunks.append((path, start+1, min(start+60, len(lines)), collections.Counter(tokens(path.replace("_", " ")+" "+chunk))))
    query = collections.Counter(tokens(issue["title"]+" "+issue["body"].replace("_", " ")))
    if not query or not chunks:
        return []
    df = collections.Counter(term for _, _, _, counts in chunks for term in counts)
    idf = {term: math.log((len(chunks)+1)/(df.get(term, 0)+1))+1 for term in query}
    qnorm = math.sqrt(sum((n*idf[k])**2 for k,n in query.items()))
    results = []
    for path, start, end, counts in chunks:
        weights = {k: (1+math.log(n))*(math.log((len(chunks)+1)/(df[k]+1))+1) for k,n in counts.items()}
        norm = math.sqrt(sum(n*n for n in weights.values()))
        score = sum(query[k]*idf[k]*weights.get(k,0) for k in query)/(norm*qnorm) if norm else 0
        if score > 0:
            results.append({"path":path, "start":start, "end":end, "score":round(score,4)})
    return sorted(results,key=lambda x:(-x["score"],x["path"],x["start"]))[:limit]

def dependency_hints(evidence):
    """Extract declared imports only; do not resolve or execute dependencies."""
    results=[]
    for path,row in evidence.items():
        names=set()
        if path.endswith(".py"):
            try:
                tree=ast.parse(row["text"])
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    names.update(n.name for n in node.names)
                elif isinstance(node,ast.ImportFrom):
                    names.add("."*node.level+(node.module or ""))
        if path.endswith((".js",".jsx",".ts",".tsx")):
            names.update(re.findall(r"""(?:from\s+|import\s*\(\s*|require\s*\(\s*|import\s+)['"]([^'"\n]{1,100})['"]""",row["text"]))
        if names:
            results.append({"path":path,"imports":sorted(names)[:12]})
    return results[:7]

def triage(issue):
    title = issue["title"].lower()
    desc = (title + " " + issue.get("body", "")).lower()
    if re.search(r"\b(security|vulnerability|credential leak|data breach|data loss)\b", desc):
        category, severity, priority, size = "security / data risk", "potential high", "urgent review", "unknown"
    elif re.search(r"\b(crash(?:es|ed|ing)?|exception|traceback|regression|broken|fail(?:s|ed|ure)?|[a-z]*error|bug)\b", desc):
        category, severity, priority, size = "bug", "potential medium", "normal", "unknown"
    elif re.search(r"\b(docs?|documentation|typo|readme)\b", desc):
        category, severity, priority, size = "documentation", "low", "normal", "likely small"
    elif re.search(r"\b(feature|enhancement|support|request|add)\b", title):
        category, severity, priority, size = "enhancement", "not applicable", "normal", "unknown"
    else:
        category, severity, priority, size = "question / investigation", "unknown", "triage", "unknown"
    return {"category":category, "severity":severity,"priority":priority,"complexity":size,
            "suggested_labels":[{"security / data risk":"security","bug":"bug","documentation":"documentation","enhancement":"enhancement","question / investigation":"question"}[category]],
            "basis":"Heuristic suggestions from reported text; not verified severity or existing repository labels."}

def evidence_links(snapshot):
    repo = snapshot["repo"]
    sha = snapshot["base_sha"]
    return [{**m,"url":f"https://github.com/{repo}/blob/{sha}/{urllib.parse.quote(m['path'],safe='/')}#L{m['start']}-L{m['end']}"}
            for m in snapshot.get("matches", [])]

def discussion_text(title, body):
    if not isinstance(title,str) or not isinstance(body,str) or not title.strip() or not body.strip() or len(title)>240 or len(body)>6000:
        raise AgentError("Enter a title (up to 240 characters) and question (up to 6000 characters).")
    if SECRET.search(title+" "+body):
        raise AgentError("Potential credential detected; remove it before analysis.")
    return {"title":title,"body":body,"number":None}

def draft_reply(issue, proposal, refs):
    # This is a draft composed from the model/rules result, not a post.
    if proposal["confidence"]=="low":
        paragraph = ("Thanks for sharing this. I couldn't establish a safe fix from the available evidence. "
                     "Could you share a minimal reproduction, exact version, and expected versus actual behavior?")
    else:
        paragraph = "A possible explanation from the available evidence is: " + proposal["summary"]
    links = "\n".join(f"- {x['path']} (lines {x['start']}–{x['end']})" + (": " + x["url"] if x["url"] else " (bundled fixture)") for x in refs[:3])
    tests = "\n".join("- "+x for x in proposal["test_plan"][:4])
    return paragraph + ("\n\nRelevant source to inspect:\n"+links if links else "") + ("\n\nSuggested verification (not yet run):\n"+tests if tests else "") + "\n\nPlease review the evidence before posting; this is an AI-assisted or rules-based draft."

def json_text(values):
    return " ".join(values)

def inspect(repo, issue, gh, provider, model, consent, demo_snapshot=None, metadata=None):
    if SECRET.search(issue["title"]+" "+issue["body"]):
        raise AgentError("Potential credential detected; analysis blocked.")
    if demo_snapshot:
        snap = {**demo_snapshot,"matches":retrieve(issue,demo_snapshot["evidence"])}
    else:
        meta = metadata or gh.meta(repo)
        snap = gh.snapshot(repo,issue,meta["default_branch"])
    from engine import budget_snapshot
    if provider in ("groq","ollama","openai") and not consent:
        raise AgentError("Consent to send bounded evidence to the configured model is required.")
    model_snap = budget_snapshot(snap) if provider in ("groq","ollama") else snap
    proposal = validate(model(issue,model_snap),model_snap)
    restricted = check_average_patch(proposal["changes"], issue)
    proposal["checks"].extend(restricted)
    refs = evidence_links(snap) if not demo_snapshot else [{**m, "url":""} for m in snap.get("matches",[])]
    if SECRET.search(proposal["summary"]+" "+proposal["diff"]+" "+json_text(proposal["test_plan"])):
        raise AgentError("Potential credential in proposed output; response blocked.")
    return {"triage":triage(issue),"evidence":refs,"dependencies":dependency_hints(snap["evidence"]),"base_sha":snap["base_sha"],
            "retrieval":"Local TF-IDF sparse vectors; cosine similarity; bounded candidates. "+snap.get("scan_note","Bundled fixture."),
            "provider":provider,"proposal":{k:proposal[k] for k in ("title","summary","confidence","checks","diff","test_plan","publishable")},
            "draft_reply":draft_reply(issue,proposal,refs),
            "validation":"Static patch/syntax checks; supported arithmetic AST checks when applicable. Arbitrary code is never executed. Inspect PR CI separately.",
            "mode":"demo" if demo_snapshot else "read-only"}

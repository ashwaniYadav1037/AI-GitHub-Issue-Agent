from __future__ import annotations
import os, json, sqlite3, secrets, hashlib, hmac, time, uuid
from datetime import datetime, timezone
from functools import wraps
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, abort
from werkzeug.security import check_password_hash, generate_password_hash
from copilot import PublicGitHub, inspect, discussion_text, triage
from engine import AgentError, GitHub, DEMO_REPO, DEMO_ISSUE, DEMO_SNAPSHOT, demo_proposal, model_proposal, validate, repo_name, groq_proposal, ollama_proposal, budget_snapshot, rules_proposal

def utc():return datetime.now(timezone.utc).isoformat(timespec="seconds")
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def db(path):
    con=sqlite3.connect(path,timeout=10); con.row_factory=sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL");con.execute("PRAGMA foreign_keys=ON")
    return con
def init(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)),exist_ok=True)
    with db(path) as c:
        c.executescript("""CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,repo TEXT NOT NULL,issue_number INTEGER NOT NULL,mode TEXT NOT NULL,state TEXT NOT NULL,created TEXT NOT NULL,updated TEXT NOT NULL,issue TEXT,snapshot TEXT,proposal TEXT,approval TEXT,pr TEXT,error TEXT,attempts INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL REFERENCES runs(id),when_utc TEXT NOT NULL,actor TEXT NOT NULL,event TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS runs_state ON runs(state,created);
        CREATE TABLE IF NOT EXISTS login_attempts(client TEXT PRIMARY KEY,attempts INTEGER NOT NULL,started REAL NOT NULL);""")
def audit(c,rid,actor,event):
    c.execute("INSERT INTO events(run_id,when_utc,actor,event) VALUES(?,?,?,?)",(rid,utc(),actor,event))
def get_run(c,rid):
    row=c.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
    if not row: raise AgentError("Run not found.")
    d=dict(row)
    for key in ("issue","snapshot","proposal","pr"):
        d[key]=json.loads(d[key]) if d[key] else None
    return d
def public_run(c,rid):
    r=get_run(c,rid);r["source_files"]=list((r.pop("snapshot") or {}).get("evidence",{}))
    if r.get("proposal"):
        r["proposal"]["changes"]=[{"path":x["path"],"rationale":x["rationale"]} for x in r["proposal"]["changes"]]
    r["events"]=[dict(i) for i in c.execute("SELECT when_utc,actor,event FROM events WHERE run_id=? ORDER BY id",(rid,))]
    return r
def set_state(c,rid,state,actor,event,**fields):
    allowed={"issue","snapshot","proposal","approval","pr","error","attempts"}
    assert set(fields)<=allowed
    for k in ("issue","snapshot","proposal","pr"):
        if k in fields and fields[k] is not None:fields[k]=json.dumps(fields[k])
    fields.update(state=state,updated=utc())
    c.execute("UPDATE runs SET "+",".join(k+"=?" for k in fields)+" WHERE id=?",[*fields.values(),rid]);audit(c,rid,actor,event)
def fail(c,rid,error):
    set_state(c,rid,"failed","worker","Run stopped safely",error=str(error)[:500])
def process_one(cfg):
    path=cfg["DATABASE"]
    with db(path) as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT id,state FROM runs WHERE state IN ('queued','publish_queued') ORDER BY created LIMIT 1").fetchone()
        if not row:return False
        rid=row["id"]; publishing=row["state"]=="publish_queued"
        set_state(c,rid,"publishing" if publishing else "analyzing","worker","Draft publication started" if publishing else "Repository evidence scan started")
    try:
        with db(path) as c:r=get_run(c,rid)
        if publishing:
            if not r["approval"] or r["approval"]!=digest(r["proposal"]) or not r["proposal"]["publishable"]:raise AgentError("Approval is missing or no longer matches the proposal.")
            if r["mode"]=="demo":pr={"url":None,"number":103,"draft":True,"branch":"issue-agent/issue-42-demo","simulated":True}
            else:
                if r["repo"] not in cfg["ALLOWLIST"]:raise AgentError("Repository is no longer authorized.")
                pr=cfg["GITHUB_FACTORY"]().publish(r)
            with db(path) as c:set_state(c,rid,"draft_opened","worker","Simulated draft PR created" if r["mode"]=="demo" else "GitHub confirmed draft PR",pr=pr)
        else:
            if r["mode"]=="demo":
                issue=DEMO_ISSUE;snap=DEMO_SNAPSHOT;prop=demo_proposal()
            else:
                if r["repo"] not in cfg["ALLOWLIST"]:raise AgentError("Repository is not authorized.")
                gh=cfg["GITHUB_FACTORY"]();meta=gh.meta(r["repo"]);issue=gh.issue(r["repo"],r["issue_number"])
                snap=gh.snapshot(r["repo"],issue,meta["default_branch"])
                with db(path) as c:audit(c,rid,"worker",f"Selected {len(snap['evidence'])} bounded source files")
                if cfg["MODEL_PROVIDER"] in ("groq","ollama"): snap=budget_snapshot(snap)
                raw=cfg["MODEL_FACTORY"](issue,snap);prop=validate(raw,snap)
                if cfg["MODEL_PROVIDER"]=="rules":prop["checks"].insert(0,"Deterministic static rule; no external AI call")
            with db(path) as c:
                set_state(c,rid,"review" if prop["publishable"] else "needs_investigation","worker","Patch ready for review" if prop["publishable"] else "Insufficient evidence for a safe patch",issue=issue,snapshot=snap,proposal=prop,error=None)
    except AgentError as e:
        with db(path) as c:fail(c,rid,e)
    except Exception:
        with db(path) as c:fail(c,rid,"Unexpected worker failure. Inspect server logs; no automatic write retry.")
    return True

def create_app(config=None):
    app=Flask(__name__);demo=os.getenv("DEMO_MODE","0")=="1"
    app.config.update(DEMO_MODE=demo, DATABASE=os.getenv("DATABASE_PATH","data/agent.sqlite3"), SECRET_KEY=os.getenv("SECRET_KEY") or (secrets.token_hex(32) if demo else None), PASSWORD_HASH=os.getenv("OPERATOR_PASSWORD_HASH",""),ALLOWLIST=set(x.strip() for x in os.getenv("GITHUB_ALLOWED_REPOS","").split(",") if x.strip()), MAX_CONTENT_LENGTH=16_384,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Strict",SESSION_COOKIE_SECURE=not demo,PERMANENT_SESSION_LIFETIME=1800,MODEL_PROVIDER=os.getenv("MODEL_PROVIDER","openai"),HOSTED_TRIAL=os.getenv("HOSTED_TRIAL","0")=="1")
    app.config["GITHUB_FACTORY"]=lambda:GitHub(os.getenv("GITHUB_TOKEN"))
    app.config["PUBLIC_GITHUB_FACTORY"]=lambda:PublicGitHub(os.getenv("GITHUB_PUBLIC_READ_TOKEN"))
    def provider_model(i,s):
        provider=app.config["MODEL_PROVIDER"]
        if provider=="rules":return rules_proposal(i,s)
        if provider=="groq":return groq_proposal(i,s,os.getenv("GROQ_API_KEY"),os.getenv("GROQ_MODEL","openai/gpt-oss-20b"))
        if provider=="ollama":return ollama_proposal(i,s,os.getenv("OLLAMA_MODEL","llama3.2:1b"),os.getenv("OLLAMA_BASE_URL","http://127.0.0.1:11434"))
        return model_proposal(i,s,os.getenv("OPENAI_API_KEY"),os.getenv("OPENAI_MODEL","gpt-4.1-mini"))
    app.config["MODEL_FACTORY"]=provider_model
    if config:app.config.update(config)
    if app.config["HOSTED_TRIAL"] and not app.config["PASSWORD_HASH"]:
        pw=os.getenv("OPERATOR_PASSWORD","")
        if len(pw)>=12:app.config["PASSWORD_HASH"]=generate_password_hash(pw)
    if app.config["MODEL_PROVIDER"] not in ("openai","groq","ollama","rules"):raise RuntimeError("MODEL_PROVIDER must be openai, groq, ollama or rules.")
    if not app.config["DEMO_MODE"] and (len(app.config["SECRET_KEY"] or "")<32 or not app.config["PASSWORD_HASH"] or not app.config["ALLOWLIST"]):raise RuntimeError("Production requires SECRET_KEY (32+ chars), OPERATOR_PASSWORD_HASH, and GITHUB_ALLOWED_REPOS.")
    init(app.config["DATABASE"])
    def conn():return db(app.config["DATABASE"])
    def auth(fn):
        @wraps(fn)
        def wrapper(*a,**kw):
            if not session.get("operator"):return jsonify(error="Sign in first."),401
            if request.method!="GET" and not hmac.compare_digest(str(request.headers.get("X-CSRF-Token","")),str(session.get("csrf",""))):return jsonify(error="Invalid CSRF token."),403
            return fn(*a,**kw)
        return wrapper
    def allowed(repo):
        repo=repo_name(repo)
        if app.config["DEMO_MODE"] and repo==DEMO_REPO:return repo
        if app.config["DEMO_MODE"] or repo not in app.config["ALLOWLIST"]:raise AgentError("Repository is not in the server's allowlist.")
        return repo
    @app.after_request
    def secure(resp):
        resp.headers.update({"X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Cache-Control":"no-store","Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return resp
    @app.errorhandler(AgentError)
    def error(e):return jsonify(error=str(e)),400
    @app.get("/health")
    def health():return jsonify(status="ok")
    @app.route("/login",methods=["GET","POST"])
    def login():
        if request.method=="GET":
            session["login_csrf"]=secrets.token_urlsafe(24)
            return render_template("login.html",demo=app.config["DEMO_MODE"],csrf=session["login_csrf"],error=None)
        if not hmac.compare_digest(request.form.get("csrf",""),session.get("login_csrf","x")):abort(403)
        client=request.remote_addr or "unknown";now=time.time()
        with conn() as c:
            c.execute("BEGIN IMMEDIATE");r=c.execute("SELECT attempts,started FROM login_attempts WHERE client=?",(client,)).fetchone()
            if r and now-r["started"]<300 and r["attempts"]>=8: return "Too many attempts. Wait five minutes.",429
            if not r or now-r["started"]>=300:c.execute("INSERT OR REPLACE INTO login_attempts VALUES(?,?,?)",(client,1,now))
            else:c.execute("UPDATE login_attempts SET attempts=attempts+1 WHERE client=?",(client,))
        ok=app.config["DEMO_MODE"] or check_password_hash(app.config["PASSWORD_HASH"],request.form.get("password","")[:1024])
        if not ok:return render_template("login.html",demo=False,csrf=session["login_csrf"],error="Invalid password"),401
        session.clear();session["operator"]=True;session["csrf"]=secrets.token_urlsafe(32);session.permanent=True
        with conn() as c:c.execute("DELETE FROM login_attempts WHERE client=?",(client,))
        return redirect(url_for("index"))
    @app.get("/")
    def index():
        if not session.get("operator"):return redirect(url_for("login"))
        return render_template("index.html",csrf=session["csrf"],demo=app.config["DEMO_MODE"],default_repo=DEMO_REPO if app.config["DEMO_MODE"] else sorted(app.config["ALLOWLIST"])[0],provider=app.config["MODEL_PROVIDER"],trial=app.config["HOSTED_TRIAL"])
    @app.post("/api/logout")
    @auth
    def logout():session.clear();return jsonify(ok=True)
    @app.get("/api/repos")
    @auth
    def repos():return jsonify(repos=[DEMO_REPO] if app.config["DEMO_MODE"] else sorted(app.config["ALLOWLIST"]),mode="demo" if app.config["DEMO_MODE"] else "live")
    @app.get("/api/issues")
    @auth
    def issues():
        repo=allowed(request.args.get("repo"))
        if repo==DEMO_REPO:return jsonify(repo=repo,branch="main",issues=[dict(DEMO_ISSUE,labels=["bug","good first issue"],priority="bug")])
        gh=app.config["GITHUB_FACTORY"]();meta=gh.meta(repo);return jsonify(repo=repo,branch=meta["default_branch"],issues=gh.issues(repo))
    # The explorer is intentionally separate from the allowlisted write workflow.
    # No route in this namespace publishes, labels, comments or approves anything.
    def explorer_repo(value):
        repo=repo_name(value)
        if app.config["DEMO_MODE"] and repo!=DEMO_REPO:
            raise AgentError("Demo mode uses the bundled fixture only.")
        return repo
    def explorer_number(value):
        if type(value) is not int or not 1<=value<=10_000_000:
            raise AgentError("Select a valid issue or PR number.")
        return value
    @app.get("/api/copilot/repository")
    @auth
    def explorer():
        repo=explorer_repo(request.args.get("repo"))
        if app.config["DEMO_MODE"]:
            return jsonify(repo=repo,branch="main",issues=[dict(DEMO_ISSUE,triage=triage(DEMO_ISSUE))],pulls=[],mode="demo")
        gh=app.config["PUBLIC_GITHUB_FACTORY"]()
        meta=gh.meta(repo)
        issues=[dict(i,triage=triage(i)) for i in gh.issues(repo)]
        return jsonify(repo=repo,branch=meta["default_branch"],issues=issues,pulls=gh.pulls(repo),mode="read-only")
    @app.post("/api/copilot/analyze")
    @auth
    def explorer_analyze():
        j=request.get_json(silent=True) or {}
        repo=explorer_repo(j.get("repo"))
        provider="rules" if app.config["DEMO_MODE"] else app.config["MODEL_PROVIDER"]
        if provider!="rules" and j.get("consent") is not True:
            raise AgentError("Confirm model evidence sharing before analysis.")
        gh=None if app.config["DEMO_MODE"] else app.config["PUBLIC_GITHUB_FACTORY"]()
        metadata=gh.meta(repo) if gh else None
        if j.get("kind")=="discussion":
            issue=discussion_text(j.get("title"),j.get("body"))
        else:
            n=explorer_number(j.get("number"))
            if not gh and n!=DEMO_ISSUE["number"]:raise AgentError("Select demo issue 42.")
            issue=gh.issue(repo,n) if gh else DEMO_ISSUE
        model=rules_proposal if app.config["DEMO_MODE"] else app.config["MODEL_FACTORY"]
        return jsonify(inspect(repo,issue,gh,provider,model,j.get("consent") is True,DEMO_SNAPSHOT if not gh else None,metadata=metadata))
    @app.get("/api/copilot/pulls/<int:number>")
    @auth
    def explorer_pull(number):
        repo=explorer_repo(request.args.get("repo"));explorer_number(number)
        if app.config["DEMO_MODE"]:
            raise AgentError("No live pull requests in the bundled demo.")
        gh=app.config["PUBLIC_GITHUB_FACTORY"]();gh.meta(repo)
        return jsonify(gh.pull_status(repo,number))
    @app.get("/api/runs")
    @auth
    def runs():
        with conn() as c:return jsonify(runs=[dict(x) for x in c.execute("SELECT id,repo,issue_number,mode,state,created,updated FROM runs ORDER BY created DESC LIMIT 40")])
    @app.post("/api/runs")
    @auth
    def start():
        j=request.get_json(silent=True) or {};repo=allowed(j.get("repo"));n=j.get("issue_number")
        if type(n) is not int or not 1<=n<=10_000_000:raise AgentError("Select an issue.")
        if repo==DEMO_REPO and n!=42:raise AgentError("Select demo issue 42.")
        if j.get("consent") is not True:raise AgentError("Confirm authorization to analyze this repository and send bounded evidence to the model.")
        with conn() as c:
            c.execute("BEGIN IMMEDIATE")
            active=c.execute("SELECT id FROM runs WHERE repo=? AND issue_number=? AND state IN ('queued','analyzing','review','publish_queued','publishing','draft_opened') ORDER BY created DESC LIMIT 1",(repo,n)).fetchone()
            if active:return jsonify(run_id=active["id"],existing=True)
            rid=uuid.uuid4().hex;c.execute("INSERT INTO runs(id,repo,issue_number,mode,state,created,updated) VALUES(?,?,?,?,?,?,?)",(rid,repo,n,"demo" if repo==DEMO_REPO else "live","queued",utc(),utc()));audit(c,rid,"operator","Repository and model analysis authorized")
        if app.config["DEMO_MODE"]:process_one(app.config)
        return jsonify(run_id=rid),202
    @app.get("/api/runs/<rid>")
    @auth
    def detail(rid):
        with conn() as c:
            r=public_run(c,rid);return jsonify(r)
    @app.post("/api/runs/<rid>/approve")
    @auth
    def approve(rid):
        data=request.get_json(silent=True) or {}
        if data.get("approved") is not True:raise AgentError("Explicit approval is required.")
        with conn() as c:
            c.execute("BEGIN IMMEDIATE");r=get_run(c,rid)
            if r["state"]=="draft_opened":return jsonify(run_id=rid,existing=True)
            if r["state"]!="review" or not r["proposal"]["publishable"]:raise AgentError("Only reviewed proposals may be published.")
            set_state(c,rid,"publish_queued","operator","Approved exact reviewed patch; draft PR only",approval=digest(r["proposal"]))
        if app.config["DEMO_MODE"]:process_one(app.config)
        return jsonify(run_id=rid),202
    @app.post("/api/runs/<rid>/decline")
    @auth
    def decline(rid):
        with conn() as c:
            c.execute("BEGIN IMMEDIATE");r=get_run(c,rid)
            if r["state"] not in ("review","needs_investigation"):raise AgentError("Run cannot be declined in this state.")
            set_state(c,rid,"declined","operator","Proposal declined; no GitHub change")
        return jsonify(ok=True)
    return app
if __name__=="__main__":
    app=create_app();app.run(host="127.0.0.1",port=int(os.getenv("PORT","8000")),debug=False)

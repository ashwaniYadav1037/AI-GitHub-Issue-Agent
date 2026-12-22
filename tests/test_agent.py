import unittest,tempfile,os,json,copy
from unittest.mock import Mock
from engine import *
from app import create_app,process_one,db,get_run

class EngineTests(unittest.TestCase):
    def test_demo_diff(self):
        p=demo_proposal();self.assertTrue(p["publishable"]);self.assertIn("+    if not values:",p["diff"]);self.assertEqual(len(p["changes"]),2)
    def test_unsafe_paths(self):
        for path in [".github/workflows/deploy.py","../bad.py","/etc/passwd","x/.env","secret.py","x\\y.py","vendor/evil.py","a/../b.py"]:
            self.assertFalse(safe_path(path),path)
        self.assertTrue(safe_path("src/app.py"))
    def test_rank(self):
        rows=[{"path":p,"type":"blob","mode":"100644","size":50} for p in ["zzz.py","inventory/metrics.py",".github/metrics.py"]]
        self.assertEqual(rank_files(DEMO_ISSUE,rows)[0]["path"],"inventory/metrics.py")
    def raw(self):
        return {"title":"Fix","summary":"test","confidence":"high","evidence":["inventory/metrics.py"],"changes":[{"path":"inventory/metrics.py","old_text":"    return sum(values) / len(values)","new_text":"    return 0 if not values else sum(values) / len(values)","rationale":"Guard"}],"test_plan":["empty input"]}
    def test_valid(self):self.assertTrue(validate(self.raw(),DEMO_SNAPSHOT)["publishable"])
    def test_low_confidence(self):
        p=self.raw();p["confidence"]="low";self.assertFalse(validate(p,DEMO_SNAPSHOT)["publishable"])
    def test_unknown_evidence(self):
        p=self.raw();p["evidence"]=["madeup.py"]
        with self.assertRaises(AgentError):validate(p,DEMO_SNAPSHOT)
    def test_unknown_path(self):
        p=self.raw();p["changes"][0]["path"]="x.py"
        with self.assertRaises(AgentError):validate(p,DEMO_SNAPSHOT)
    def test_exact_replacement(self):
        p=self.raw();p["changes"][0]["old_text"]="not present"
        with self.assertRaises(AgentError):validate(p,DEMO_SNAPSHOT)
    def test_syntax_failure(self):
        p=self.raw();p["changes"][0]["new_text"]="    return ("
        with self.assertRaises(AgentError):validate(p,DEMO_SNAPSHOT)
    def test_secret_reject(self):
        p=self.raw();p["changes"][0]["new_text"]='    token = "abcdef0123456789"'
        with self.assertRaises(AgentError):validate(p,DEMO_SNAPSHOT)
    def test_strict_schema(self):
        p=self.raw();p["secret"]="no"
        with self.assertRaises(AgentError):validate(p,DEMO_SNAPSHOT)
    def test_model_no_store(self):
        def fake(url,method,headers,data,timeout):
            self.assertFalse(data["store"]);self.assertTrue(data["text"]["format"]["strict"])
            return {"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(self.raw())}]}]}
        self.assertEqual(model_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,"fake","fake",fake)["title"],"Fix")
    def test_incomplete_model_block(self):
        with self.assertRaises(AgentError):model_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,"fake","fake",lambda *a,**kw:{"status":"incomplete"})
    def test_demo_regression(self):
        # Only execute the fixed, bundled fixture, not user repository/model code.
        env={};exec("def average_stock(values):\n    if not values:\n        return 0\n    return sum(values) / len(values)",env)
        self.assertEqual(env["average_stock"]([]),0);self.assertEqual(env["average_stock"]([3,5]),4)
    def test_draft_only(self):
        calls=[]
        def transport(url,method,headers,data):
            calls.append((method,url,data))
            if url.endswith("/repos/demo/inventory-api"):return {"permissions":{"push":True}}
            if "/commits/main" in url:return {"sha":DEMO_SNAPSHOT["base_sha"]}
            if "/pulls?" in url:return []
            if url.endswith("/git/blobs"):return {"sha":"blob"}
            if url.endswith("/git/trees"):return {"sha":"tree"}
            if url.endswith("/git/commits"):return {"sha":"commit"}
            if url.endswith("/git/refs"):return {"ref":data["ref"]}
            if url.endswith("/pulls"):return {"html_url":"https://github.com/demo/inventory-api/pull/103","number":103,"draft":True}
            raise AssertionError(url)
        job={"id":"a"*32,"snapshot":DEMO_SNAPSHOT,"proposal":demo_proposal(),"issue":DEMO_ISSUE}
        pr=GitHub("test",transport).publish(job);self.assertTrue(pr["draft"]);self.assertTrue(pr["branch"].startswith("issue-agent/"))
        self.assertEqual(calls[-1][2]["draft"],True)
        self.assertFalse(any(m=="PATCH" or "/merge" in u for m,u,d in calls))
    def test_stale_base_no_write(self):
        calls=[]
        def transport(url,method,headers,data):
            calls.append(method);return {"permissions":{"push":True}} if url.endswith("inventory-api") else {"sha":"new"}
        with self.assertRaises(AgentError):GitHub("test",transport).publish({"id":"a"*32,"snapshot":DEMO_SNAPSHOT,"proposal":demo_proposal(),"issue":DEMO_ISSUE})
        self.assertEqual(calls,["GET","GET"])

class WebTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.path=os.path.join(self.t.name,"agent.db")
        self.app=create_app({"TESTING":True,"DEMO_MODE":True,"DATABASE":self.path,"SECRET_KEY":"test-secret"*4,"SESSION_COOKIE_SECURE":False});self.c=self.app.test_client()
    def tearDown(self):self.t.cleanup()
    def login(self):
        self.c.get("/login")
        with self.c.session_transaction() as s:token=s["login_csrf"]
        r=self.c.post("/login",data={"csrf":token});self.assertEqual(r.status_code,302)
        with self.c.session_transaction() as s:self.h={"X-CSRF-Token":s["csrf"]}
    def start(self):
        r=self.c.post("/api/runs",json={"repo":DEMO_REPO,"issue_number":42,"consent":True},headers=self.h);self.assertEqual(r.status_code,202);return r.json["run_id"]
    def test_auth_and_csrf(self):
        self.assertEqual(self.c.get("/api/repos").status_code,401);self.login();self.assertEqual(self.c.post("/api/runs",json={}).status_code,403)
    def test_flow(self):
        self.login();self.assertEqual(self.c.get("/").status_code,200);self.assertEqual(self.c.get("/api/issues?repo="+DEMO_REPO).json["issues"][0]["number"],42)
        rid=self.start();r=self.c.get("/api/runs/"+rid).json;self.assertEqual(r["state"],"review");self.assertNotIn("snapshot",r);self.assertNotIn("new_text",r["proposal"]["changes"][0])
        self.assertEqual(self.c.post("/api/runs/"+rid+"/approve",headers=self.h,json={"approved":False}).status_code,400)
        self.assertEqual(self.c.post("/api/runs/"+rid+"/approve",headers=self.h,json={"approved":True}).status_code,202)
        r=self.c.get("/api/runs/"+rid).json;self.assertEqual(r["state"],"draft_opened");self.assertTrue(r["pr"]["simulated"]);self.assertTrue(r["pr"]["draft"])
    def test_decline(self):
        self.login();rid=self.start();self.c.post("/api/runs/"+rid+"/decline",headers=self.h,json={});self.assertEqual(self.c.get("/api/runs/"+rid).json["state"],"declined");self.assertEqual(self.c.post("/api/runs/"+rid+"/approve",headers=self.h,json={"approved":True}).status_code,400)
    def test_dedup(self):
        self.login();rid=self.start();r=self.c.post("/api/runs",headers=self.h,json={"repo":DEMO_REPO,"issue_number":42,"consent":True});self.assertTrue(r.json["existing"]);self.assertEqual(r.json["run_id"],rid)
    def test_allowlist(self):
        self.login();self.assertEqual(self.c.get("/api/issues?repo=example/private").status_code,400);self.assertEqual(self.c.post("/api/runs",headers=self.h,json={"repo":DEMO_REPO,"issue_number":42,"consent":False}).status_code,400)
    def test_production_misconfig(self):
        with self.assertRaises(RuntimeError):create_app({"DEMO_MODE":False,"SECRET_KEY":"short","PASSWORD_HASH":"","ALLOWLIST":set()})
    def test_security_headers(self):
        r=self.c.get("/health");self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"]);self.assertEqual(r.headers["Cache-Control"],"no-store")
if __name__=="__main__":unittest.main()

class LiveQueueTests(unittest.TestCase):
    def test_live_mock_full_worker_path(self):
        from werkzeug.security import generate_password_hash
        with tempfile.TemporaryDirectory() as t:
            snap=copy.deepcopy(DEMO_SNAPSHOT);snap["repo"]="owner/repo"
            gh=Mock();gh.meta.return_value={"default_branch":"main"};gh.issue.return_value=DEMO_ISSUE;gh.snapshot.return_value=snap;gh.publish.return_value={"draft":True,"number":17,"url":"https://github.com/owner/repo/pull/17","branch":"issue-agent/issue-42-abc"}
            raw=EngineTests().raw()
            a=create_app({"TESTING":True,"DEMO_MODE":False,"SECRET_KEY":"x"*40,"PASSWORD_HASH":generate_password_hash("example-password"),"ALLOWLIST":{"owner/repo"},"DATABASE":os.path.join(t,"jobs.db"),"SESSION_COOKIE_SECURE":False,"GITHUB_FACTORY":lambda:gh,"MODEL_FACTORY":lambda i,s:raw})
            c=a.test_client();c.get("/login")
            with c.session_transaction() as s:login=s["login_csrf"]
            self.assertEqual(c.post("/login",data={"csrf":login,"password":"example-password"}).status_code,302)
            with c.session_transaction() as s:h={"X-CSRF-Token":s["csrf"]}
            rid=c.post("/api/runs",headers=h,json={"repo":"owner/repo","issue_number":42,"consent":True}).json["run_id"]
            self.assertEqual(c.get("/api/runs/"+rid).json["state"],"queued");gh.publish.assert_not_called()
            self.assertTrue(process_one(a.config));self.assertEqual(c.get("/api/runs/"+rid).json["state"],"review");gh.publish.assert_not_called()
            self.assertEqual(c.post("/api/runs/"+rid+"/approve",headers=h,json={"approved":True}).status_code,202);self.assertTrue(process_one(a.config))
            self.assertEqual(c.get("/api/runs/"+rid).json["pr"]["number"],17);gh.publish.assert_called_once()
            self.assertFalse(process_one(a.config))

class AlternativeModelTests(unittest.TestCase):
    def test_groq_strict_schema_and_no_openai_key(self):
        raw=EngineTests().raw()
        def fake(url,method,headers,data,timeout):
            self.assertEqual(url,"https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(headers["Authorization"],"Bearer groq-only")
            self.assertTrue(data["response_format"]["json_schema"]["strict"])
            self.assertFalse(data["stream"])
            return {"choices":[{"finish_reason":"stop","message":{"content":json.dumps(raw)}}]}
        result=groq_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,"groq-only",transport=fake)
        self.assertTrue(validate(result,DEMO_SNAPSHOT)["publishable"])
    def test_groq_failure_is_not_fallback(self):
        with self.assertRaises(AgentError):groq_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,"",transport=lambda *a:None)
        with self.assertRaises(AgentError):groq_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,"test",transport=lambda *a,**kw:{"choices":[{"finish_reason":"length","message":{"content":"{}"}}]})
    def test_ollama_local_only(self):
        raw=EngineTests().raw()
        def fake(url,method,headers,data,timeout):
            self.assertEqual(url,"http://127.0.0.1:11434/api/chat")
            self.assertNotIn("Authorization",headers)
            self.assertEqual(data["format"],SCHEMA)
            return {"done":True,"done_reason":"stop","message":{"content":json.dumps(raw)}}
        self.assertTrue(validate(ollama_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,transport=fake),DEMO_SNAPSHOT)["publishable"])
        for endpoint in ["https://ollama.com","http://evil.example:11434"]:
            with self.assertRaises(AgentError):ollama_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,base=endpoint,transport=fake)
        with self.assertRaises(AgentError):ollama_proposal(DEMO_ISSUE,DEMO_SNAPSHOT,model="qwen:cloud",transport=fake)
    def test_budget_rejects_big_files(self):
        self.assertTrue(budget_snapshot(DEMO_SNAPSHOT,1000)["evidence"])
        with self.assertRaises(AgentError):budget_snapshot(DEMO_SNAPSHOT,1)

class KeylessRulesTests(unittest.TestCase):
    def test_genuine_detection_from_repo_fixture(self):
        from pathlib import Path
        snap={"evidence":{"inventory/metrics.py":{"text":Path("test-repository/inventory/metrics.py").read_text(),"mode":"100644","sha":"fixture"}}}
        issue={"title":"Average crash empty inventory","body":"Expected: return 0 for empty input."}
        result=validate(rules_proposal(issue,snap),snap);self.assertTrue(result["publishable"])
        self.assertIn("if not values:",result["changes"][0]["new_text"])
        # Execute only our authored known fixture output to verify behavior in this test.
        env={};exec(result["changes"][0]["new_text"],env)
        self.assertEqual(env["average_stock"]([]),0);self.assertEqual(env["average_stock"]([3,5]),4)
    def test_no_guess_unknown_semantics(self):
        issue={"title":"Crash when empty","body":"Please fix"}
        self.assertFalse(validate(rules_proposal(issue,DEMO_SNAPSHOT),DEMO_SNAPSHOT)["publishable"])
    def test_rule_avoids_shadowed_builtin(self):
        snap={"evidence":{"a.py":{"text":"sum = lambda x: 5\ndef avg(values):\n    return sum(values) / len(values)\n"}}}
        self.assertFalse(validate(rules_proposal({"title":"Empty","body":"Expected: return 0 for empty input."},snap),snap)["publishable"])

class FullKeylessContractTests(unittest.TestCase):
    def test_issue_to_draft_using_actual_engine_and_mock_http_contract(self):
        from werkzeug.security import generate_password_hash
        from pathlib import Path
        src=Path("test-repository/inventory/metrics.py").read_text()
        calls=[];repo="owner/disposable-test";base="a"*40
        issue={"number":7,"title":"Average stock crashes for empty inventory","body":"Expected: return 0 for empty input.","state":"open","html_url":"https://github.com/owner/disposable-test/issues/7","labels":[{"name":"bug"}]}
        def transport(url,method,headers,data):
            calls.append((method,url,data))
            if url.endswith("/repos/"+repo):return {"default_branch":"main","permissions":{"push":True}}
            if "/issues?" in url:return [issue]
            if url.endswith("/issues/7"):return issue
            if url.endswith("/commits/main"):return {"sha":base,"commit":{"tree":{"sha":"tree1"}}}
            if url.endswith("/git/trees/tree1?recursive=1"):return {"tree":[{"path":"inventory/metrics.py","type":"blob","mode":"100644","size":len(src),"sha":"blob1"}],"truncated":False}
            if url.endswith("/git/blobs/blob1"):return {"encoding":"base64","content":base64.b64encode(src.encode()).decode()}
            if "/pulls?" in url:return []
            if method=="POST" and url.endswith("/git/blobs"):
                self.assertIn("if not values",data["content"]);return {"sha":"blob2"}
            if method=="POST" and url.endswith("/git/trees"):
                self.assertEqual(data["base_tree"],"tree1");return {"sha":"tree2"}
            if method=="POST" and url.endswith("/git/commits"):
                self.assertEqual(data["parents"],[base]);return {"sha":"commit2"}
            if method=="POST" and url.endswith("/git/refs"):
                self.assertEqual(data["ref"],"refs/heads/issue-agent/issue-7-"+base[:12]);return {"ref":data["ref"]}
            if method=="POST" and url.endswith("/pulls"):
                self.assertEqual(data["draft"],True);self.assertEqual(data["base"],"main");return {"html_url":"https://github.com/owner/disposable-test/pull/8","number":8,"draft":True}
            raise AssertionError((method,url))
        with tempfile.TemporaryDirectory() as tmp:
            a=create_app({"TESTING":True,"DEMO_MODE":False,"SECRET_KEY":"s"*40,"PASSWORD_HASH":generate_password_hash("example-password"),"ALLOWLIST":{repo},"DATABASE":os.path.join(tmp,"runs.db"),"SESSION_COOKIE_SECURE":False,"MODEL_PROVIDER":"rules","GITHUB_FACTORY":lambda:GitHub("sandbox-test",transport)})
            c=a.test_client();c.get("/login")
            with c.session_transaction() as s:login=s["login_csrf"]
            c.post("/login",data={"csrf":login,"password":"example-password"})
            with c.session_transaction() as s:h={"X-CSRF-Token":s["csrf"]}
            self.assertEqual(c.get("/api/issues?repo="+repo).json["issues"][0]["priority"],"bug")
            rid=c.post("/api/runs",headers=h,json={"repo":repo,"issue_number":7,"consent":True}).json["run_id"]
            self.assertTrue(process_one(a.config));r=c.get("/api/runs/"+rid).json
            self.assertEqual(r["state"],"review");self.assertEqual(r["source_files"],["inventory/metrics.py"]);self.assertIn("+    if not values",r["proposal"]["diff"])
            self.assertFalse(any(m!="GET" for m,_,_ in calls))
            c.post("/api/runs/"+rid+"/approve",headers=h,json={"approved":True});self.assertTrue(process_one(a.config))
            r=c.get("/api/runs/"+rid).json;self.assertTrue(r["pr"]["draft"]);self.assertEqual(r["pr"]["number"],8)
            self.assertTrue(all(u.startswith("https://api.github.com/") for _,u,_ in calls))

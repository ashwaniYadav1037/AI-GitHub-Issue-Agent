import base64, os, tempfile, unittest
from unittest.mock import Mock
from app import create_app
from copilot import PublicGitHub, triage, retrieve, inspect, discussion_text, dependency_hints
from engine import AgentError, DEMO_REPO, DEMO_ISSUE, DEMO_SNAPSHOT, rules_proposal
from safe_checks import check_average_patch

class PublicExplorerTests(unittest.TestCase):
    def test_read_only_no_token(self):
        transport=Mock(return_value={"private":False,"visibility":"public"})
        gh=PublicGitHub(transport=transport)
        gh.meta("a/b")
        self.assertNotIn("Authorization",transport.call_args.args[2])
        with self.assertRaises(AgentError):gh.call("POST","/repos/a/b/issues",{})
        with self.assertRaises(AgentError):gh.publish({})
        self.assertEqual(transport.call_count,1)

    def test_private_rejected(self):
        gh=PublicGitHub(transport=Mock(return_value={"private":True,"visibility":"private"}))
        with self.assertRaises(AgentError):gh.meta("a/b")

    def test_tfidf_uses_content(self):
        found=retrieve({"title":"Calculate invoice refund","body":""},{
            "a.py":{"text":"refund = invoice.calculate()"},
            "b.py":{"text":"display graphics window"} })
        self.assertEqual(found[0]["path"],"a.py")
        self.assertEqual(found[0]["start"],1)
        self.assertNotIn("b.py",[x["path"] for x in found])

    def test_import_hints(self):
        deps=dependency_hints({"a.py":{"text":"import os\nfrom pkg import foo"},"b.ts":{"text":"import thing from 'pkg-two'"}})
        self.assertEqual(deps,[{"path":"a.py","imports":["os","pkg"]},{"path":"b.ts","imports":["pkg-two"]}])

    def test_triage_labels(self):
        self.assertEqual(triage({"title":"Credential leak","body":""})["priority"],"urgent review")
        self.assertEqual(triage({"title":"README typo","body":""})["category"],"documentation")
        self.assertEqual(triage(DEMO_ISSUE)["category"],"bug")

    def test_discussion_secret_filter(self):
        with self.assertRaises(AgentError):discussion_text("Question",'api_key = "abcdef1234567"')

    def test_snapshot_pinned_and_secret_filtered(self):
        calls=[]
        def transport(url,method,headers,data,timeout):
            calls.append(url)
            if "/commits/" in url:return {"sha":"abc123","commit":{"tree":{"sha":"treesha"}}}
            if "/trees/" in url:return {"tree":[{"path":"metrics.py","type":"blob","mode":"100644","size":70,"sha":"good"},{"path":"other.py","type":"blob","mode":"100644","size":40,"sha":"bad"}]}
            if url.endswith("/good"):t="def average_stock(values):\n    return sum(values)/len(values)\n"
            else:t='api_key = "abcdef1234567"'
            return {"encoding":"base64","content":base64.b64encode(t.encode()).decode()}
        result=PublicGitHub(transport=transport).snapshot("a/b",DEMO_ISSUE,"main")
        self.assertEqual(result["base_sha"],"abc123")
        self.assertIn("metrics.py",result["evidence"]);self.assertNotIn("other.py",result["evidence"])
        self.assertTrue(any("treesha" in x for x in calls))

    def test_pr_status_real_check_payload(self):
        def transport(url,method,headers,data,timeout):
            if "/reviews?" in url:return [{"user":{"login":"reviewer"},"state":"CHANGES_REQUESTED"},{"user":{"login":"reviewer"},"state":"APPROVED"}]
            if "/check-runs?" in url:return {"total_count":1,"check_runs":[{"name":"test","status":"completed","conclusion":"failure"}]}
            if "/status?" in url:return {"total_count":1,"state":"failure"}
            return {"head":{"sha":"abc"},"state":"closed","merged":True,"mergeable":None,"draft":False,"requested_reviewers":[]}
        d=PublicGitHub(transport=transport).pull_status("a/b",1)
        self.assertEqual(d["state"],"merged")
        self.assertEqual(d["reviews"],{"reviewer":"APPROVED"})
        self.assertEqual(d["checks"][0]["conclusion"],"failure")
        self.assertIn("not tests run",d["note"])

    def test_inspect_never_publishes_and_checks_supported_rule(self):
        model=Mock(side_effect=rules_proposal)
        d=inspect(DEMO_REPO,DEMO_ISSUE,None,"rules",model,False,DEMO_SNAPSHOT)
        self.assertEqual(d["mode"],"demo")
        self.assertTrue(d["proposal"]["publishable"])
        self.assertTrue(any("Restricted arithmetic AST check" in s for s in d["proposal"]["checks"]))
        self.assertIn("review",d["draft_reply"].lower())

    def test_reject_arbitrary_ast_execution(self):
        old="def average(x):\n    return sum(x) / len(x)\n"
        new="import os\n"+old
        self.assertEqual(check_average_patch([{"path":"x.py","old_text":old,"new_text":new}],DEMO_ISSUE),[])

    def test_provider_consent(self):
        with self.assertRaises(AgentError):inspect(DEMO_REPO,DEMO_ISSUE,None,"groq",Mock(),False,DEMO_SNAPSHOT)

class CopilotRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"DEMO_MODE":True,"DATABASE":os.path.join(self.tmp.name,"db"),"SECRET_KEY":"x"*32,"SESSION_COOKIE_SECURE":False})
        self.c=self.app.test_client()
    def tearDown(self):self.tmp.cleanup()
    def login(self):
        self.c.get("/login")
        with self.c.session_transaction() as s:csrf=s["login_csrf"]
        self.c.post("/login",data={"csrf":csrf})
        with self.c.session_transaction() as s:self.headers={"X-CSRF-Token":s["csrf"]}
    def test_auth(self):
        self.assertEqual(self.c.get("/api/copilot/repository?repo="+DEMO_REPO).status_code,401)
        self.login()
        self.assertEqual(self.c.post("/api/copilot/analyze",json={}).status_code,403)
    def test_demo_flow(self):
        self.login()
        self.assertIn(b"Repository Copilot",self.c.get("/").data)
        r=self.c.get("/api/copilot/repository?repo="+DEMO_REPO)
        self.assertEqual(r.json["mode"],"demo")
        d=self.c.post("/api/copilot/analyze",headers=self.headers,json={"repo":DEMO_REPO,"number":42,"consent":True})
        self.assertEqual(d.status_code,200);self.assertIn("draft_reply",d.json)
        self.assertEqual(self.c.get("/api/runs").json["runs"],[])
    def test_demo_no_network(self):
        self.login()
        self.assertEqual(self.c.get("/api/copilot/repository?repo=real/repo").status_code,400)
    def test_discussion_draft_only(self):
        self.login()
        r=self.c.post("/api/copilot/analyze",headers=self.headers,json={"repo":DEMO_REPO,"kind":"discussion","title":"How does average stock work?","body":"How is average_stock implemented?","consent":True})
        self.assertEqual(r.status_code,200)
        self.assertIn("draft_reply",r.json)
        self.assertEqual(self.c.get("/api/runs").json["runs"],[])

if __name__=="__main__":unittest.main()

"use strict";
(() => {
  let connected = null, picked = null, pickedPr = null, busy = false, seen = new Set(), refreshTimer = null;
  const ctrl = id => document.getElementById("cp-" + id);
  const set = (id, value) => { ctrl(id).textContent = value ?? ""; };
  const clear = () => { set("error", ""); set("copy-status", ""); };
  const error = e => set("error", e.message || String(e));
  function update() {
    ctrl("analyze").disabled = busy || !connected || !ctrl("consent").checked || (ctrl("kind").value === "issue" && !picked);
    ctrl("connect").disabled = busy;
    ctrl("refresh-pr").disabled = busy || !pickedPr;
  }
  const item = (root, title, subtitle, callback) => {
    const button = document.createElement("button");
    button.className = "cp-item";
    const b = document.createElement("b"), sm = document.createElement("small");
    b.textContent = title; sm.textContent = subtitle;
    button.append(b, sm); button.addEventListener("click", callback); root.append(button);
  };
  function reset() {
    connected = picked = pickedPr = null; seen = new Set();
    ctrl("result").hidden = true;
    ctrl("issues").replaceChildren(); ctrl("pulls").replaceChildren();
    ctrl("pr-details").replaceChildren();
    set("selection", "No issue selected"); set("pr-status", "Select a pull request above.");
    update();
  }
  ctrl("repo").addEventListener("input", reset);
  ctrl("consent").addEventListener("change", update);
  ctrl("kind").addEventListener("change", () => {
    ctrl("discussion").hidden = ctrl("kind").value !== "discussion";
    ctrl("result").hidden = true; update();
  });
  function renderLists(data) {
    ctrl("issues").replaceChildren(); ctrl("pulls").replaceChildren();
    if (picked && !data.issues.some(i => i.number === picked)) {
      picked = null; ctrl("result").hidden=true; set("selection","Issue no longer in returned list");
    }
      for (const issue of data.issues) item(ctrl("issues"), "#" + issue.number + " " + issue.title,
        issue.triage.category + " · " + issue.triage.priority, () => {
          picked = issue.number; ctrl("kind").value = "issue"; ctrl("discussion").hidden = true;
          set("selection", "Issue #" + picked); ctrl("result").hidden = true; update();
        });
      if (!data.issues.length) set("issues", "No open issues in the returned page.");
      for (const p of data.pulls) item(ctrl("pulls"), "#" + p.number + " " + p.title, p.draft ? "draft" : p.state, () => {
        pickedPr = p.number; refreshPr();
      });
      if (!data.pulls.length) set("pulls", "No pull requests in this view.");
    update();
  }
  function scheduleRefresh(){
    clearInterval(refreshTimer);
    if (!ctrl("auto").checked) return;
    refreshTimer=setInterval(async () => {
      if (!connected || busy || document.hidden || document.getElementById("copilot").hidden) return;
      const repo=connected; busy=true; update();
      try {
        const data=await api("/api/copilot/repository?repo="+encodeURIComponent(repo));
        if (repo!==connected) return;
        const added=data.issues.filter(i=>!seen.has(i.number));
        renderLists(data);
        for(const i of data.issues) seen.add(i.number);
        set("status",repo+" · refreshed "+new Date().toLocaleTimeString()+" · "+added.length+" newly seen issue(s) in the returned page");
      } catch(e) {error(e);set("status","Auto refresh failed; turn off or try again later.");ctrl("auto").checked=false;scheduleRefresh();}
      finally {busy=false;update();}
    },300000);
  }
  ctrl("auto").addEventListener("change", scheduleRefresh);
  ctrl("connect").addEventListener("click", async () => {
    clear(); reset(); busy = true; update(); set("status", "Fetching repository metadata, issues and pull requests…");
    const name = ctrl("repo").value.trim();
    try {
      const data = await api("/api/copilot/repository?repo=" + encodeURIComponent(name));
      if (ctrl("repo").value.trim() !== name) return;
      connected = data.repo;
      set("status", connected + " · " + data.branch + " · " + data.mode + " · " + data.issues.length + " issues loaded");
      renderLists(data); seen = new Set(data.issues.map(i => i.number));
    } catch (e) { error(e); set("status", "Repository could not be loaded."); }
    finally { busy = false; update(); }
  });
  function showResult(d) {
    list(ctrl("triage"), [d.triage.category, "Severity: " + d.triage.severity, "Priority: " + d.triage.priority,
      "Complexity: " + d.triage.complexity, "Labels: " + d.triage.suggested_labels.join(", "), d.triage.basis]);
    ctrl("evidence").replaceChildren();
    for (const e of d.evidence) {
      const li = document.createElement("li"), a = document.createElement("a");
      if (e.url.startsWith("https://github.com/") && mode !== "demo") {
        a.href = e.url; a.target = "_blank"; a.rel = "noopener noreferrer";
        a.textContent = e.path + ":" + e.start + "–" + e.end; li.append(a);
      } else li.textContent = e.path + ":" + e.start + "–" + e.end;
      li.append(document.createTextNode(" · similarity " + e.score)); ctrl("evidence").append(li);
    }
    if (!d.evidence.length) list(ctrl("evidence"), ["No positive vector match. Do not infer a root cause."]);
    list(ctrl("dependencies"), d.dependencies.length ? d.dependencies.map(x => x.path + " → " + x.imports.join(", ")) : ["No imports detected in eligible Python / JavaScript / TypeScript files."]);
    set("proposal-title", d.proposal.title + " · " + d.proposal.confidence + " confidence");
    set("proposal-summary", d.proposal.summary); list(ctrl("checks"), d.proposal.checks);
    list(ctrl("testplan"), d.proposal.test_plan); set("diff", d.proposal.diff || "No safe patch proposed.");
    ctrl("reply").value = d.draft_reply;
    set("method", "Provider: " + d.provider + " · " + d.retrieval + " · " + d.validation);
    ctrl("result").hidden = false;
  }
  ctrl("analyze").addEventListener("click", async () => {
    if (busy || !connected) return;
    clear(); busy = true; update(); ctrl("result").hidden = true;
    set("status", "Retrieving bounded source and analyzing…");
    const repo = connected, kind = ctrl("kind").value;
    try {
      const d = await api("/api/copilot/analyze", "POST", {repo, kind, number: picked,
        title: ctrl("title").value, body: ctrl("body").value, consent: ctrl("consent").checked});
      if (connected !== repo || ctrl("kind").value !== kind) return;
      showResult(d); set("status", "Analysis complete · no GitHub changes.");
    } catch (e) { error(e); set("status", "Analysis stopped safely."); }
    finally { busy = false; update(); }
  });
  async function refreshPr() {
    if (!connected || !pickedPr || busy) return;
    clear(); busy = true; update(); const repo = connected, number = pickedPr;
    set("pr-status", "Reading current PR details…"); ctrl("pr-details").replaceChildren();
    try {
      const d = await api("/api/copilot/pulls/" + number + "?repo=" + encodeURIComponent(repo));
      if (connected !== repo || pickedPr !== number) return;
      set("pr-status", "#" + d.number + " · " + d.state + (d.draft ? " · draft" : "") +
        " · Mergeable: " + (d.mergeable === null ? "unknown" : d.mergeable));
      const rows = ["Head SHA: " + d.sha, "Requested reviewers: " + (d.requested_reviewers.join(", ") || "none returned"),
        ...Object.entries(d.reviews).map(([name, state]) => name + ": " + state),
        "Combined status: " + (d.status_count ? d.combined_status : "no status contexts returned"),
        ...d.checks.map(c => c.name + " · " + c.status + (c.conclusion ? " · " + c.conclusion : "")), d.note];
      if (!d.check_count) rows.push("No check runs returned.");
      list(ctrl("pr-details"), rows);
    } catch (e) { error(e); set("pr-status", "PR status unavailable."); }
    finally {busy = false; update();}
  }
  ctrl("refresh-pr").addEventListener("click", refreshPr);
  ctrl("copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(ctrl("reply").value); set("copy-status", "Copied; review before posting."); }
    catch { ctrl("reply").select(); set("copy-status", "Text selected. Press Ctrl+C to copy."); }
  });
  update();
})();

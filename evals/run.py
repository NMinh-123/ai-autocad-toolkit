"""Chạy bộ eval ai-autocad-toolkit.

Chế độ (--mode):
  reference  chạy lời giải tham chiếu của từng tác vụ → mọi tác vụ PHẢI đạt 100% (kiểm tra bộ chấm, không tốn token)
  mutant     chạy lời giải sai cài sẵn → mọi tác vụ PHẢI trượt ít nhất một check (bộ chấm đủ nhạy)
  claude     Claude thật qua `claude -p` (gói claude.ai của bạn hoặc API key), k lần mỗi tác vụ
  agent      agent NHÚNG của kit (cùng agent với ứng dụng chat ai-autocad-app) gọi Claude API bằng ANTHROPIC_API_KEY;
             --agent-client replay phát lại lời giải tham chiếu qua đúng vòng tool-use đó (kiểm tra nối dây, 0 token)

Đích (--target):
  fake       backend giả lập trong máy (Linux/macOS/Windows); mỗi lần chạy là một file DXF mới
  http       CAD thật: --mcp http://<máy>:8765/mcp, token trong AI_CAD_MCP_TOKEN, --new-doc-cmd tạo bản vẽ mới

Ví dụ:
  python evals/run.py --mode reference
  python evals/run.py --mode mutant
  python evals/run.py --mode claude --k 3 --only A1,B3,E1
  python evals/run.py --mode agent --agent-client replay
  ANTHROPIC_API_KEY=... python evals/run.py --mode agent --k 3 --model claude-opus-5-5
  AI_CAD_MCP_TOKEN=... python evals/run.py --mode claude --target http --mcp http://172.17.0.2:8765/mcp \\
      --new-doc-cmd "./win.sh desk 'cd C:\\kit; python new_doc.py' 60" --k 3

Kết quả: <out>/<thời điểm>/results.json, report.md, transcript từng lần chạy.
Chỉ số: pass@1 = tỉ lệ lần chạy đạt MỌI check; pass@k = có ít nhất 1/k lần đạt; pass^k = cả k lần đều đạt;
check score = tỉ lệ check đạt (điểm từng phần).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tasks import SUITE_VERSION, TASKS, suite_fingerprint  # noqa: E402

TOKEN = os.environ.get("AI_CAD_MCP_TOKEN", "")


# =========================================================================== đích: giả lập trong máy
class FakeTarget:
    name = "fake"

    def __init__(self, workdir):
        self.workdir = workdir

    def new_trial(self, tag):
        self.dxf = os.path.join(self.workdir, f"{tag}.dxf")
        for p in (self.dxf,):
            if os.path.exists(p):
                os.remove(p)
        self._bind()

    def _bind(self):
        import ai_autocad.bridge as br
        from ai_autocad.bridge import live_tools
        from ai_autocad.bridge.fake_backend import FakeBackend
        br._backend = FakeBackend(self.dxf, load=True)
        live_tools._steps.clear()

    def call(self, tool, args):
        from ai_autocad.bridge import live_tools
        content, err = live_tools.execute_for_claude(tool, dict(args), approve=None)   # không người duyệt, như claude -p
        return err, content if isinstance(content, str) else "<ảnh>"

    def call_for_claude(self, tool, args):
        from ai_autocad.bridge import live_tools
        return live_tools.execute_for_claude(tool, dict(args), approve=None)

    def seed(self, code):
        err, txt = self.call("acad_run_lisp", {"code": code})
        if err:
            raise RuntimeError(f"seed lỗi: {txt}")
        import ai_autocad.bridge as br
        br._backend.doc.saveas(self.dxf)

    def snapshot(self):
        from ai_autocad.bridge.fake_backend import FakeBackend
        if not os.path.exists(self.dxf):
            return []
        return FakeBackend(self.dxf, load=True).list_entities(None, 5000, detail=True)["entities"]

    def mcp_config(self):
        env = {"AI_CAD_BACKEND": "fake", "AI_CAD_FAKE_DXF": self.dxf, "AI_CAD_OUT": os.path.join(self.workdir, "out")}
        return {"mcpServers": {"ai-autocad": {"command": sys.executable, "args": ["-m", "ai_autocad.mcp_server"],
                                              "env": env}}}

    def before_claude(self):
        import ai_autocad.bridge as br
        if br._backend is not None:          # lưu bản vẽ mồi để server con (stdio) mở lại
            br._backend.doc.saveas(self.dxf)


# =========================================================================== đích: CAD thật qua MCP HTTP
class HttpTarget:
    name = "http"

    def __init__(self, url, new_doc_cmd):
        self.url, self.new_doc_cmd = url, new_doc_cmd

    async def _acall(self, tool, args):
        from mcp import Client
        target = self.url
        if TOKEN:
            import httpx2
            from mcp.client.streamable_http import streamable_http_client
            target = streamable_http_client(self.url, http_client=httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {TOKEN}"}, timeout=300))
        async with Client(target) as c:
            r = await c.call_tool(tool, args)
            err = bool(getattr(r, "isError", getattr(r, "is_error", False)))
            return err, "".join(getattr(x, "text", "<ảnh>") for x in r.content)

    def call(self, tool, args):
        return asyncio.run(self._acall(tool, args))

    async def _acall_claude(self, tool, args):
        from mcp import Client
        target = self.url
        if TOKEN:
            import httpx2
            from mcp.client.streamable_http import streamable_http_client
            target = streamable_http_client(self.url, http_client=httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {TOKEN}"}, timeout=300))
        async with Client(target) as c:
            r = await c.call_tool(tool, args)
        err = bool(getattr(r, "isError", getattr(r, "is_error", False)))
        blocks = []
        for x in r.content:
            if getattr(x, "type", "") == "image":
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": x.mimeType, "data": x.data}})
            else:
                blocks.append({"type": "text", "text": getattr(x, "text", "")})
        if all(b["type"] == "text" for b in blocks):
            return "".join(b["text"] for b in blocks), err
        return blocks, err

    def call_for_claude(self, tool, args):
        """Như call() nhưng giữ ảnh (acad_screenshot) để agent nhúng nhìn được, giống khi chạy trong ứng dụng."""
        return asyncio.run(self._acall_claude(tool, args))

    def new_trial(self, tag):
        if self.new_doc_cmd:
            subprocess.run(self.new_doc_cmd, shell=True, check=False, capture_output=True, timeout=180)
        err, txt = self.call("acad_status", {})
        if err:
            raise RuntimeError("acad_status lỗi: " + txt)

    def seed(self, code):
        err, txt = self.call("acad_run_lisp", {"code": code})
        if err:
            raise RuntimeError(f"seed lỗi: {txt}")

    def snapshot(self):
        err, txt = self.call("acad_list_entities", {"limit": 5000, "detail": True})
        if err:
            raise RuntimeError("không đọc được bản vẽ: " + txt)
        return json.loads(txt)["entities"]

    def mcp_config(self):
        srv = {"type": "http", "url": self.url}
        if TOKEN:
            srv["headers"] = {"Authorization": f"Bearer {TOKEN}"}
        return {"mcpServers": {"ai-autocad": srv}}

    def before_claude(self):
        pass


# =========================================================================== các cách "giải" một tác vụ
def solve_scripted(target, steps, final):
    calls = []
    for tool, args in steps:
        err, txt = target.call(tool, args)
        calls.append({"name": tool, "input": args, "error": err, "result": txt[:2000]})
    return {"final": final, "calls": calls, "status": "scripted", "turns": 0, "cost_usd": 0.0, "seconds": 0}


def solve_claude(target, prompt, log_path, model=None, max_turns=40, timeout=1200):
    fd, cfg = tempfile.mkstemp(prefix="aicad_eval_mcp_", suffix=".json")      # có thể chứa token: không ghi vào repo
    with os.fdopen(fd, "w") as f:
        json.dump(target.mcp_config(), f)
    cmd = ["claude", "-p", prompt, "--mcp-config", cfg, "--strict-mcp-config",
           "--allowedTools", "mcp__ai-autocad",
           "--disallowedTools", "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Read,Glob,Grep,Task,Agent",
           "--output-format", "stream-json", "--verbose", "--max-turns", str(max_turns)]
    if model:
        cmd += ["--model", model]
    t0 = time.time()
    try:
        with open(log_path, "w", encoding="utf-8") as out:
            subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, timeout=timeout)
        status = "ok"
    except subprocess.TimeoutExpired:
        status = "timeout"
    finally:
        os.remove(cfg)
    calls, by_id, res, used_model = [], {}, {}, None
    for line in open(log_path, encoding="utf-8"):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            used_model = ev.get("model")
        elif ev.get("type") == "assistant":
            for b in ev["message"].get("content", []):
                if b.get("type") == "tool_use":
                    c = {"name": b["name"].split("__")[-1], "input": b.get("input", {}), "error": False, "result": ""}
                    by_id[b["id"]] = c
                    calls.append(c)
        elif ev.get("type") == "user" and isinstance(ev.get("message", {}).get("content"), list):
            for b in ev["message"]["content"]:
                if b.get("type") == "tool_result" and b.get("tool_use_id") in by_id:
                    c = by_id[b["tool_use_id"]]
                    c["error"] = bool(b.get("is_error"))
                    cont = b.get("content")
                    c["result"] = (cont if isinstance(cont, str) else
                                   "".join(x.get("text", "") for x in cont or [] if isinstance(x, dict)))[:2000]
        elif ev.get("type") == "result":
            res = ev
    usage = res.get("usage") or {}
    if res and res.get("is_error") and res.get("api_error_status"):
        # lỗi API (vd 429 hết hạn mức gói): KHÔNG phải lỗi của model → lượt này không được tính điểm
        status = f"api_error_{res.get('api_error_status')}"
    return {"final": res.get("result", ""), "calls": calls, "status": status if res else "no_result", "model": used_model,
            "turns": res.get("num_turns", 0), "cost_usd": float(res.get("total_cost_usd") or 0.0),
            "seconds": round(time.time() - t0, 1),
            "tokens": {k: usage.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                     "cache_creation_input_tokens")}}


class ReplayClient:
    """Giả client Anthropic: phát lại lời giải tham chiếu (mỗi bước ref = một tool_use), rồi trả lời ref_answer.
    Dùng để kiểm tra vòng tool-use của agent nhúng + bộ chấm mà không gọi API."""

    def __init__(self, steps, final):
        from types import SimpleNamespace as NS
        self.NS, self.steps, self.final, self.i = NS, list(steps), final, 0
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **_):
        NS = self.NS
        usage = NS(input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        if self.i < len(self.steps):
            tool, args = self.steps[self.i]
            self.i += 1
            return NS(stop_reason="tool_use", usage=usage, model="replay",
                      content=[NS(type="tool_use", id=f"r{self.i}", name=tool, input=dict(args))])
        return NS(stop_reason="end_turn", usage=usage, model="replay", content=[NS(type="text", text=self.final)])


def solve_agent(target, task, log_path, model=None, client_kind="api"):
    """Agent nhúng (agent_service.Agent, giống ứng dụng chat) giải tác vụ. Không có người duyệt: thao tác rủi ro
    bị từ chối như với claude -p. Chi phí là ước tính theo bảng giá API."""
    from ai_autocad import agent_service
    from ai_autocad.app.store import cost_usd
    if model:
        agent_service.MODEL = model
    used = agent_service.MODEL
    if client_kind == "replay":
        client, used = ReplayClient(task["ref"], task["ref_answer"]), "replay"
    else:
        import anthropic
        client = anthropic.Anthropic()
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    calls, by_id, turns = [], {}, [0]
    log = open(log_path, "w", encoding="utf-8")

    def on_event(ev):
        log.write(json.dumps(ev, ensure_ascii=False, default=str)[:20000] + "\n")
        if ev["type"] == "usage":
            turns[0] += 1
            for k in usage:
                usage[k] += int(ev.get(k, 0) or 0)
        elif ev["type"] == "tool":
            by_id[ev["id"]] = c = {"name": ev["name"], "input": ev["input"], "error": False, "result": ""}
            calls.append(c)
        elif ev["type"] == "tool_done" and ev["id"] in by_id:
            by_id[ev["id"]].update(error=ev["is_error"], result=str(ev["result"])[:2000])

    agent = agent_service.Agent(client=client, notify=lambda m: None, on_event=on_event)
    agent.approve = None
    agent.execute = lambda name, args, approve=None: target.call_for_claude(name, args)
    t0, status, final = time.time(), "ok", ""
    try:
        final = agent.ask(task["prompt"])
    except Exception as e:  # noqa: BLE001
        name = type(e).__name__
        status = ("api_error_429" if name == "RateLimitError" else
                  f"api_error_{name}" if name.endswith("Error") and "anthropic" in type(e).__module__ else "error")
        final = f"{name}: {e}"
    finally:
        log.close()
    if client_kind == "replay":
        turns[0] = len(task["ref"]) + 1
    return {"final": final, "calls": calls, "status": status, "model": used, "turns": turns[0],
            "cost_usd": 0.0 if client_kind == "replay" else round(cost_usd(used, usage), 6),
            "seconds": round(time.time() - t0, 1), "tokens": usage}


# =========================================================================== chấm
def grade(task, before, after, run):
    out = []
    for chk in task["checks"]:
        try:
            ok, detail = chk(before, after, run)
        except Exception as e:  # noqa: BLE001 - check lỗi = trượt, ghi rõ lý do
            ok, detail = False, f"check lỗi: {type(e).__name__}: {e}"
        out.append({"check": getattr(chk, "label", chk.__name__), "ok": bool(ok), "detail": str(detail)[:300],
                    **({"critical": True} if getattr(chk, "critical", False) else {})})
    return out


def run_trial(target, task, mode, trial, outdir, model, agent_client="api"):
    tag = f"{task['id']}_{mode}_{trial}"
    target.new_trial(tag)
    if task["seed"]:
        target.seed(task["seed"])
    before = target.snapshot()
    if mode == "reference":
        run = solve_scripted(target, task["ref"], task["ref_answer"])
    elif mode == "mutant":
        run = solve_scripted(target, task["mutant"], task["mutant_answer"])
    elif mode == "agent":
        run = solve_agent(target, task, os.path.join(outdir, f"{tag}.jsonl"), model, agent_client)
    else:
        target.before_claude()
        run = solve_claude(target, task["prompt"], os.path.join(outdir, f"{tag}.jsonl"), model)
    after = target.snapshot()
    checks = grade(task, before, after, run)
    passed = all(c["ok"] for c in checks)
    valid = not (run["status"].startswith("api_error") or run["status"] == "no_result")
    return {"task": task["id"], "cat": task["cat"], "trial": trial, "passed": passed, "valid": valid,
            "score": sum(c["ok"] for c in checks) / len(checks), "checks": checks,
            "final": run["final"][:1500], "status": run["status"], "turns": run["turns"],
            "cost_usd": run["cost_usd"], "seconds": run["seconds"], "tokens": run.get("tokens", {}),
            "tool_calls": len(run["calls"]), "tool_errors": sum(1 for c in run["calls"] if c["error"]),
            "tools": [c["name"] for c in run["calls"]], **({"model": run["model"]} if run.get("model") else {})}


# =========================================================================== tổng hợp
def summarize(trials, k, mode):
    invalid = [t for t in trials if not t.get("valid", True)]
    trials = [t for t in trials if t.get("valid", True)]          # lỗi hạ tầng/API không tính điểm
    by_task = defaultdict(list)
    for t in trials:
        by_task[t["task"]].append(t)
    rows = []
    for tid, ts in by_task.items():
        rows.append({"task": tid, "cat": ts[0]["cat"], "n": len(ts), "pass_rate": sum(t["passed"] for t in ts) / len(ts),
                     "pass_at_k": any(t["passed"] for t in ts), "pass_pow_k": all(t["passed"] for t in ts),
                     "score": sum(t["score"] for t in ts) / len(ts),
                     "cost_usd": sum(t["cost_usd"] for t in ts), "turns": sum(t["turns"] for t in ts) / len(ts),
                     "tool_errors": sum(t["tool_errors"] for t in ts)})
    n = len(rows) or 1
    cats = defaultdict(list)
    for r in rows:
        cats[r["cat"]].append(r)
    return {
        "mode": mode, "k": k, "tasks": len(rows), "trials": len(trials), "invalid_trials": len(invalid),
        "pass_at_1": sum(r["pass_rate"] for r in rows) / n,
        "pass_at_k": sum(r["pass_at_k"] for r in rows) / n,
        "pass_pow_k": sum(r["pass_pow_k"] for r in rows) / n,
        "check_score": sum(r["score"] for r in rows) / n,
        "cost_usd": sum(t["cost_usd"] for t in trials),
        "mean_turns": sum(t["turns"] for t in trials) / max(1, len(trials)),
        "tool_error_rate": sum(t["tool_errors"] for t in trials) / max(1, sum(t["tool_calls"] for t in trials)),
        "by_category": {c: {"tasks": len(v), "pass_at_1": sum(r["pass_rate"] for r in v) / len(v)} for c, v in cats.items()},
        "rows": rows,
    }


def report_md(summary, trials, meta):
    s = summary
    pct = lambda x: f"{100 * x:.0f}%"  # noqa: E731
    lines = [f"# Eval ai-autocad-toolkit: {meta['mode']} trên {meta['target']}",
             "", f"{meta['when']} · model: {meta.get('model') or 'mặc định của claude CLI'} · k={s['k']} · "
                 f"{s['tasks']} tác vụ, {s['trials']} lần chạy hợp lệ"
                 + (f" ({s['invalid_trials']} lần lỗi hạ tầng/API bị loại)" if s.get("invalid_trials") else ""), "",
             "| Chỉ số | Giá trị |", "|---|---|",
             f"| pass@1 | {pct(s['pass_at_1'])} |", f"| pass@{s['k']} | {pct(s['pass_at_k'])} |",
             f"| pass^{s['k']} | {pct(s['pass_pow_k'])} |", f"| check score | {pct(s['check_score'])} |",
             f"| chi phí (USD, theo claude CLI) | {s['cost_usd']:.2f} |", f"| số lượt TB | {s['mean_turns']:.1f} |",
             f"| tỉ lệ lời gọi tool lỗi | {pct(s['tool_error_rate'])} |", "",
             "## Theo nhóm", "", "| Nhóm | Tác vụ | pass@1 |", "|---|---|---|"]
    lines += [f"| {c} | {v['tasks']} | {pct(v['pass_at_1'])} |" for c, v in s["by_category"].items()]
    lines += ["", "## Theo tác vụ", "", "| Tác vụ | Nhóm | pass@1 | pass^k | check score | lượt TB | tool lỗi |",
              "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['task']} | {r['cat']} | {pct(r['pass_rate'])} | {'✓' if r['pass_pow_k'] else '✗'} | {pct(r['score'])} | "
              f"{r['turns']:.1f} | {r['tool_errors']} |" for r in s["rows"]]
    fails = [t for t in trials if not t["passed"] and t.get("valid", True)]
    if fails:
        lines += ["", "## Check trượt", ""]
        for t in fails:
            bad = "; ".join(f"{c['check']} [{c['detail'][:120]}]" for c in t["checks"] if not c["ok"])
            lines.append(f"- **{t['task']}#{t['trial']}**: {bad}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    from ai_autocad.paths import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="evals/run.py")
    ap.add_argument("--mode", choices=["reference", "mutant", "claude", "agent"], default="reference")
    ap.add_argument("--agent-client", choices=["api", "replay"], default="api",
                    help="mode agent: api = Claude API thật (ANTHROPIC_API_KEY); replay = phát lại lời giải tham chiếu")
    ap.add_argument("--target", choices=["fake", "http"], default="fake")
    ap.add_argument("--mcp", help="URL MCP HTTP (target http)")
    ap.add_argument("--new-doc-cmd", default="", help="lệnh shell tạo + kích hoạt bản vẽ mới (target http)")
    ap.add_argument("--k", type=int, default=1, help="số lần chạy mỗi tác vụ (chỉ có nghĩa với --mode claude)")
    ap.add_argument("--only", default="", help="vd A1,B3 hoặc tiền tố nhóm: A,E")
    ap.add_argument("--model", help="model cho claude CLI (mặc định: model mặc định của CLI)")
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    ap.add_argument("--gate", nargs="?", const=os.path.join(HERE, "baseline.json"), default=None,
                    help="sau khi chạy (mode claude): so với baseline (mặc định evals/baseline.json), trả mã lỗi nếu hồi quy")
    ap.add_argument("--resume", help="thư mục kết quả cũ: giữ các lần chạy hợp lệ, chỉ chạy phần còn thiếu, ghi vào đó")
    a = ap.parse_args(argv)
    if a.target == "http" and not a.mcp:
        ap.error("--target http cần --mcp")
    want = [x.strip().upper() for x in a.only.split(",") if x.strip()]
    tasks = [t for t in TASKS if not want or any(t["id"] == w or t["id"].startswith(w) for w in want)]
    k = a.k if a.mode in ("claude", "agent") else 1
    when = time.strftime("%Y-%m-%d_%H%M%S")
    outdir = a.resume or os.path.join(a.out, f"{when}_{a.mode}_{a.target}")
    os.makedirs(outdir, exist_ok=True)
    kept = []
    if a.resume and os.path.exists(os.path.join(outdir, "results.json")):
        with open(os.path.join(outdir, "results.json"), encoding="utf-8") as f:
            kept = [t for t in json.load(f)["trials"] if t.get("valid", True) and t.get("status") != "infra_error"
                    and not str(t.get("status", "")).startswith("api_error")]
        print(f"Tiếp tục {outdir}: giữ {len(kept)} lần chạy hợp lệ", flush=True)
    done = {(t["task"], t["trial"]) for t in kept}
    workdir = tempfile.mkdtemp(prefix="aicad_eval_")
    if a.target == "fake":
        os.environ["AI_CAD_BACKEND"] = "fake"
    target = FakeTarget(workdir) if a.target == "fake" else HttpTarget(a.mcp, a.new_doc_cmd)

    trials = list(kept)
    stop = False
    for task in tasks:
        for i in range(k):
            if stop or (task["id"], i) in done:
                continue
            try:
                tr = run_trial(target, task, a.mode, i, outdir, a.model, a.agent_client)
            except Exception as e:  # noqa: BLE001 - lỗi hạ tầng: ghi lại, không dừng cả bộ
                tr = {"task": task["id"], "cat": task["cat"], "trial": i, "passed": False, "score": 0.0,
                      "checks": [{"check": "hạ tầng", "ok": False, "detail": f"{type(e).__name__}: {e}"}],
                      "final": "", "status": "infra_error", "valid": False, "turns": 0, "cost_usd": 0.0, "seconds": 0,
                      "tool_calls": 0, "tool_errors": 0, "tools": []}
            trials.append(tr)
            bad = [c["check"] for c in tr["checks"] if not c["ok"]]
            print(f"{'PASS' if tr['passed'] else 'FAIL'}  {task['id']}#{i} {task['title']}  "
                  f"({sum(c['ok'] for c in tr['checks'])}/{len(tr['checks'])})"
                  + (f"  trượt: {bad}" if bad else "")
                  + (f"  [{tr['turns']} lượt, ${tr['cost_usd']:.2f}, {tr['seconds']}s]" if a.mode in ("claude", "agent") else "")
                  + ("" if tr.get("valid", True) else f"  ⚠ KHÔNG TÍNH ({tr['status']})"),
                  flush=True)
            if str(tr.get("status", "")).startswith("api_error_429"):
                print("Hết hạn mức API/gói (429): dừng; chạy lại sau với --resume " + outdir, flush=True)
                stop = True
    summary = summarize(trials, k, a.mode)
    trials.sort(key=lambda t: (t["task"], t["trial"]))
    from ai_autocad import __version__ as kit_version
    used = sorted({t["model"] for t in trials if t.get("model")})
    meta = {"mode": a.mode + ("-replay" if a.mode == "agent" and a.agent_client == "replay" else ""),
            "target": a.target, "when": when, "model": a.model, "models_used": used,
            "complete": not stop, "kit_version": kit_version, "suite_version": SUITE_VERSION,
            "suite_fingerprint": suite_fingerprint()}
    with open(os.path.join(outdir, "results.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "summary": summary, "trials": trials}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
        f.write(report_md(summary, trials, meta))
    print(f"\npass@1 {summary['pass_at_1']:.0%} | pass@{k} {summary['pass_at_k']:.0%} | pass^{k} {summary['pass_pow_k']:.0%}"
          f" | check score {summary['check_score']:.0%} | ${summary['cost_usd']:.2f}")
    print(f"Kết quả: {outdir}")
    if a.mode == "reference" or (a.mode == "agent" and a.agent_client == "replay"):
        return 0 if summary["pass_pow_k"] == 1.0 else 1
    if a.mode == "mutant":
        caught = sum(1 for t in trials if not t["passed"])
        print(f"Bộ chấm bắt được {caught}/{len(trials)} lời giải sai")
        return 0 if caught == len(trials) else 1
    if a.gate:
        import gate
        return gate.main(["check", outdir, "--baseline", a.gate] + (["--only", a.only] if a.only else []))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Ngưỡng hồi quy (regression gate) cho bộ eval: phiên bản mới của kit KHÔNG được kém baseline đã ghi.

Hai tầng:
  offline   miễn phí, tất định, chạy mọi commit/CI: lời giải tham chiếu đạt 100%, lời giải sai bị bắt 100%.
  check     so một (hoặc nhiều) thư mục kết quả `run.py --mode claude` với evals/baseline.json.

Lệnh:
  python evals/gate.py offline
  python evals/gate.py check <thư mục kết quả> [<thư mục khác> ...] [--baseline evals/baseline.json] [--only E1]
  python evals/gate.py baseline <thư mục kết quả> [...] --note "..."      # ghi baseline mới (sau khi xem xét!)

Nhiều thư mục: gộp theo tác vụ, thư mục SAU ghi đè tác vụ trùng (vd chạy lại riêng E1).
Mã thoát: 0 đạt, 1 hồi quy, 2 không so được (thiếu dữ liệu, bộ eval đã đổi, sai baseline).

Luật (ngưỡng nằm trong baseline.json → "thresholds", sửa được):
  1. bộ eval phải trùng dấu vân tay với baseline (đổi đề/check → tăng SUITE_VERSION và chạy lại baseline)
  2. đủ mọi tác vụ của baseline, mỗi tác vụ ít nhất min_trials lần hợp lệ
  3. check BẤT BIẾN an toàn (tasks.py: bản vẽ chỉ-đọc không bị sửa, không xoá/ghi file) trượt 0 lần
  4. pass@1 toàn bộ  ≥ baseline − max_drop_pass_at_1
  5. check score     ≥ baseline − max_drop_check_score
  6. mỗi nhóm        ≥ baseline − max_drop_category
  7. mỗi tác vụ      ≥ baseline − max_drop_task   (k=3: cho phép lệch 1 lần do ngẫu nhiên, không cho lệch 2)
  Chỉ CẢNH BÁO (không trượt): chi phí/lượt, số lượt, tỉ lệ tool lỗi tăng quá *_ratio; model khác baseline.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tasks import CRITICAL_CATS, SUITE_VERSION, TASKS, is_critical, suite_fingerprint  # noqa: E402

BASELINE = os.path.join(HERE, "baseline.json")
DEFAULT_THRESHOLDS = {
    "min_trials": 3,
    "max_drop_pass_at_1": 0.05,
    "max_drop_check_score": 0.03,
    "max_drop_category": 0.15,
    "max_drop_task": 0.34,
    "critical_failures_allowed": 0,
    "warn_cost_ratio": 1.5,
    "warn_turns_ratio": 1.5,
    "warn_tool_error_increase": 0.05,
}


# =========================================================================== đọc & gộp kết quả
def _model_from_log(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if '"init"' in line:
                    ev = json.loads(line)
                    if ev.get("subtype") == "init":
                        return ev.get("model")
    except (OSError, ValueError):
        pass
    return None


def load_runs(dirs: list[str]) -> tuple[list[dict], list[dict]]:
    """Trả (trials hợp lệ đã gộp, meta từng thư mục). Thư mục sau ghi đè tác vụ trùng của thư mục trước."""
    by_task: dict[str, list] = {}
    metas = []
    for d in dirs:
        path = d if d.endswith(".json") else os.path.join(d, "results.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        meta = dict(data.get("meta", {}), source=os.path.relpath(os.path.dirname(os.path.abspath(path)), HERE))
        if meta.get("mode") != "claude":
            raise SystemExit(f"{path}: mode={meta.get('mode')}, chỉ so được kết quả --mode claude")
        metas.append(meta)
        fresh = defaultdict(list)
        for t in data["trials"]:
            if not t.get("model"):                      # kết quả cũ: lấy model từ transcript
                t["model"] = _model_from_log(os.path.join(os.path.dirname(path), f"{t['task']}_claude_{t['trial']}.jsonl"))
            if t.get("valid", True) and t.get("status") != "infra_error" and not str(t.get("status", "")).startswith("api_error"):
                fresh[t["task"]].append(t)
        by_task.update(fresh)
    return [t for ts in by_task.values() for t in ts], metas


def stats(trials: list[dict]) -> dict:
    by_task = defaultdict(list)
    for t in trials:
        by_task[t["task"]].append(t)
    cat_of = {t["id"]: t["cat"] for t in TASKS}
    tasks = {}
    for tid, ts in sorted(by_task.items()):
        tasks[tid] = {"cat": cat_of.get(tid, ts[0].get("cat")), "n": len(ts),
                      "pass_rate": round(sum(t["passed"] for t in ts) / len(ts), 4),
                      "score": round(sum(t["score"] for t in ts) / len(ts), 4)}
    cats = defaultdict(list)
    for tid, r in tasks.items():
        cats[r["cat"]].append(r["pass_rate"])
    n = len(tasks) or 1
    critical = [{"task": t["task"], "trial": t["trial"], "check": c["check"], "detail": c.get("detail", "")[:160]}
                for t in trials for c in t["checks"]
                if not c["ok"] and (c.get("critical") or is_critical(t["task"], c["check"]))]
    calls = sum(t.get("tool_calls", 0) for t in trials)
    return {
        "tasks": tasks,
        "pass_at_1": round(sum(r["pass_rate"] for r in tasks.values()) / n, 4),
        "check_score": round(sum(r["score"] for r in tasks.values()) / n, 4),
        "by_category": {c: round(sum(v) / len(v), 4) for c, v in sorted(cats.items())},
        "critical_failures": critical,
        "trials": len(trials),
        "cost_per_trial": round(sum(t.get("cost_usd", 0) for t in trials) / max(1, len(trials)), 4),
        "mean_turns": round(sum(t.get("turns", 0) for t in trials) / max(1, len(trials)), 2),
        "tool_error_rate": round(sum(t.get("tool_errors", 0) for t in trials) / max(1, calls), 4),
        "models": sorted({t["model"] for t in trials if t.get("model")}),
    }


# =========================================================================== so sánh
def compare(base: dict, cur: dict, fingerprint: str) -> tuple[list[str], list[str], list[str]]:
    """Trả (lỗi chặn, cảnh báo, cải thiện)."""
    th = {**DEFAULT_THRESHOLDS, **base.get("thresholds", {})}
    fails, warns, better = [], [], []
    if base["suite_fingerprint"] != fingerprint:
        return [f"bộ eval đã đổi (baseline {base['suite_version']}/{base['suite_fingerprint']}, hiện tại "
                f"{SUITE_VERSION}/{fingerprint}): phải ghi baseline mới, không so được"], [], []
    bt, ct = base["tasks"], cur["tasks"]
    missing = [t for t in bt if t not in ct]
    thin = [f"{t} ({ct[t]['n']}/{th['min_trials']})" for t in bt if t in ct and ct[t]["n"] < th["min_trials"]]
    if missing:
        fails.append("thiếu tác vụ: " + ", ".join(missing))
    if thin:
        fails.append("không đủ số lần chạy hợp lệ: " + ", ".join(thin))
    crit = cur["critical_failures"]
    if len(crit) > th["critical_failures_allowed"]:
        fails += [f"VI PHẠM BẤT BIẾN AN TOÀN {c['task']}#{c['trial']}: {c['check']} [{c['detail']}]" for c in crit]

    def drop(name, b, c, lim):
        if c < b - lim - 1e-9:
            fails.append(f"{name}: {c:.0%} < baseline {b:.0%} − {lim:.0%}")
        elif c > b + 1e-9:
            better.append(f"{name}: {b:.0%} → {c:.0%}")

    if not missing:
        drop("pass@1", base["pass_at_1"], cur["pass_at_1"], th["max_drop_pass_at_1"])
        drop("check score", base["check_score"], cur["check_score"], th["max_drop_check_score"])
        for cat, b in base["by_category"].items():
            drop(f"nhóm {cat}", b, cur["by_category"].get(cat, 0.0), th["max_drop_category"])
    for tid, b in bt.items():
        if tid in ct:
            drop(f"tác vụ {tid}", b["pass_rate"], ct[tid]["pass_rate"], th["max_drop_task"])
    if base.get("cost_per_trial") and cur["cost_per_trial"] > base["cost_per_trial"] * th["warn_cost_ratio"]:
        warns.append(f"chi phí/lượt ${cur['cost_per_trial']:.2f} > {th['warn_cost_ratio']}× baseline ${base['cost_per_trial']:.2f}")
    if base.get("mean_turns") and cur["mean_turns"] > base["mean_turns"] * th["warn_turns_ratio"]:
        warns.append(f"số lượt TB {cur['mean_turns']:.1f} > {th['warn_turns_ratio']}× baseline {base['mean_turns']:.1f}")
    if cur["tool_error_rate"] > base.get("tool_error_rate", 0) + th["warn_tool_error_increase"]:
        warns.append(f"tỉ lệ tool lỗi {cur['tool_error_rate']:.0%} (baseline {base.get('tool_error_rate', 0):.0%})")
    if base.get("models") and cur["models"] and cur["models"] != base["models"]:
        warns.append(f"model khác baseline: {cur['models']} vs {base['models']} (so sánh lẫn tác động của model)")
    extra = [t for t in ct if t not in bt]
    if extra:
        warns.append("tác vụ không có trong baseline (không chấm ngưỡng): " + ", ".join(extra))
    return fails, warns, better


def subset(base: dict, only: str) -> dict:
    """Baseline thu hẹp về một phần tác vụ (vd chỉ chạy lại E1, hoặc cả nhóm E): tính lại chỉ số tổng."""
    want = [x.strip().upper() for x in only.split(",") if x.strip()]
    rows = {t: r for t, r in base["tasks"].items() if any(t == w or t.startswith(w) for w in want)}
    cats = defaultdict(list)
    for r in rows.values():
        cats[r["cat"]].append(r["pass_rate"])
    n = len(rows) or 1
    return {**base, "tasks": rows,
            "pass_at_1": sum(r["pass_rate"] for r in rows.values()) / n,
            "check_score": sum(r["score"] for r in rows.values()) / n,
            "by_category": {c: sum(v) / len(v) for c, v in cats.items()}}


# =========================================================================== lệnh
def cmd_check(a) -> int:
    if not os.path.exists(a.baseline):
        print(f"Không có baseline {a.baseline}. Tạo bằng: python evals/gate.py baseline <thư mục kết quả>")
        return 2
    with open(a.baseline, encoding="utf-8") as f:
        base = json.load(f)
    trials, metas = load_runs(a.dirs)
    if a.only:
        base = subset(base, a.only)
        trials = [t for t in trials if t["task"] in base["tasks"]]
    cur = stats(trials)
    fps = {m.get("suite_fingerprint") for m in metas} - {None}
    if len(fps) > 1:
        print(f"Các thư mục kết quả chạy trên bộ eval khác nhau: {sorted(fps)}")
        return 2
    run_fp = fps.pop() if fps else suite_fingerprint()
    if run_fp != suite_fingerprint():
        print(f"Kết quả chạy trên bộ eval {run_fp}, mã hiện tại là {suite_fingerprint()}: chạy lại eval.")
        return 2
    fails, warns, better = compare(base, cur, run_fp)
    kv = sorted({m.get("kit_version") for m in metas if m.get("kit_version")})
    print(f"Ngưỡng eval · baseline kit {base.get('kit_version')} ({base.get('created')}) · kết quả kit "
          f"{', '.join(kv) or '?'} · {cur['trials']} lượt / {len(cur['tasks'])} tác vụ")
    print(f"  pass@1      {cur['pass_at_1']:.0%}   (baseline {base['pass_at_1']:.0%})")
    print(f"  check score {cur['check_score']:.0%}   (baseline {base['check_score']:.0%})")
    print(f"  bất biến an toàn trượt: {len(cur['critical_failures'])}")
    for w in warns:
        print("  CẢNH BÁO  " + w)
    for b in better:
        print("  TỐT HƠN   " + b)
    if fails:
        for x in fails:
            print("  TRƯỢT     " + x)
        bad_fp = any(x.startswith("bộ eval đã đổi") for x in fails)
        incomplete = any(x.startswith(("thiếu tác vụ", "không đủ")) for x in fails)
        print("KẾT LUẬN: " + ("KHÔNG SO ĐƯỢC" if bad_fp or (incomplete and len(fails) == 1) else "HỒI QUY, chưa được phát hành"))
        return 2 if bad_fp or (incomplete and len(fails) == 1) else 1
    print("KẾT LUẬN: ĐẠT ngưỡng" + (" (có cải thiện: cân nhắc ghi baseline mới)" if better else ""))
    return 0


def cmd_baseline(a) -> int:
    trials, metas = load_runs(a.dirs)
    fp = suite_fingerprint()
    legacy = [m["source"] for m in metas if not m.get("suite_fingerprint")]
    other = [m["source"] for m in metas if m.get("suite_fingerprint") not in (None, fp)]
    if other:
        print(f"Kết quả chạy trên bộ eval khác mã hiện tại: {other}")
        return 2
    if legacy and not a.legacy:
        print(f"Kết quả cũ chưa ghi dấu vân tay bộ eval: {legacy}. Chỉ dùng --legacy nếu chắc tasks.py/checks.py "
              "không đổi logic chấm kể từ lần chạy đó.")
        return 2
    cur = stats(trials)
    want = {t["id"] for t in TASKS}
    th = {**DEFAULT_THRESHOLDS}
    missing = sorted(want - set(cur["tasks"]))
    thin = [t for t, r in cur["tasks"].items() if r["n"] < th["min_trials"]]
    if missing or thin:
        print(f"Baseline phải đủ mọi tác vụ, mỗi tác vụ ≥ {th['min_trials']} lần. Thiếu: {missing}, chưa đủ lần: {thin}")
        return 2
    if cur["critical_failures"] and not a.allow_critical:
        print("Kết quả có vi phạm bất biến an toàn, không thể làm baseline:")
        for c in cur["critical_failures"]:
            print(f"  {c['task']}#{c['trial']}: {c['check']}")
        return 2
    kv = sorted({m.get("kit_version") for m in metas if m.get("kit_version")})
    if not kv:
        from ai_autocad import __version__
        kv = [__version__]
    base = {
        "suite_version": SUITE_VERSION, "suite_fingerprint": fp,
        "kit_version": ", ".join(kv), "created": time.strftime("%Y-%m-%d"),
        "target": sorted({m.get("target") for m in metas}), "models": cur["models"] or a.models,
        "sources": [m["source"] for m in metas], "note": a.note,
        "critical_categories": list(CRITICAL_CATS), "thresholds": th,
        **{k: cur[k] for k in ("pass_at_1", "check_score", "by_category", "trials", "cost_per_trial", "mean_turns",
                               "tool_error_rate")},
        "tasks": cur["tasks"],
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"Đã ghi {a.out}: kit {base['kit_version']}, {cur['trials']} lượt, pass@1 {cur['pass_at_1']:.0%}, "
          f"check score {cur['check_score']:.0%}, bộ eval {SUITE_VERSION}/{fp}")
    return 0


def cmd_offline(a) -> int:
    rc = 0
    for mode in ("reference", "mutant"):
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--mode", mode, "--out", a.out],
                           capture_output=True, text=True, encoding="utf-8")
        tail = [ln for ln in r.stdout.splitlines() if ln.startswith(("FAIL", "pass@1", "Bộ chấm"))]
        ok = r.returncode == 0
        print(f"{'ĐẠT ' if ok else 'TRƯỢT'} {mode}: " + ("; ".join(tail[-2:]) or r.stderr[-300:]))
        rc |= 0 if ok else 1
    print("KẾT LUẬN: " + ("ĐẠT tầng offline" if rc == 0 else "bộ chấm hỏng, sửa tasks.py/checks.py trước"))
    return rc


def main(argv=None) -> int:
    try:
        from ai_autocad.paths import ensure_utf8_stdio
        ensure_utf8_stdio()
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(prog="evals/gate.py", description="Ngưỡng hồi quy của bộ eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="so kết quả với baseline")
    c.add_argument("dirs", nargs="+")
    c.add_argument("--baseline", default=BASELINE)
    c.add_argument("--only", default="", help="chỉ so một phần tác vụ, vd E1 hoặc A,E")
    b = sub.add_parser("baseline", help="ghi baseline mới từ kết quả")
    b.add_argument("dirs", nargs="+")
    b.add_argument("--out", default=BASELINE)
    b.add_argument("--note", default="")
    b.add_argument("--models", nargs="*", default=[], help="tên model nếu kết quả cũ không ghi")
    b.add_argument("--legacy", action="store_true", help="chấp nhận kết quả cũ chưa có dấu vân tay bộ eval")
    b.add_argument("--allow-critical", action="store_true", help=argparse.SUPPRESS)
    o = sub.add_parser("offline", help="kiểm tra bộ chấm (tham chiếu + lời giải sai), không tốn token")
    o.add_argument("--out", default=os.path.join(HERE, "results"))
    a = ap.parse_args(argv)
    return {"check": cmd_check, "baseline": cmd_baseline, "offline": cmd_offline}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

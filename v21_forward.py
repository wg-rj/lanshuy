# -*- coding: utf-8 -*-
"""V2.1 云端自动前瞻台账

流程：
  1. 读 赔率历史.csv（抓赔率.py 每小时写入）
  2. 取「开球前 60±5 分钟」的快照，每场一条 → v21_snapshots.csv
  3. 跑 stage26 监测 → v21_report.json
  4. 新场次 lock 进 v21_forward_ledger.jsonl（已锁的跳过）
  5. 已锁定且已过开球时间的场次，用 赛果.py 补赛果 → settle
"""
import csv, json, sys, os, importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
HERE = Path(__file__).resolve().parent
IN = HERE / "赔率历史.csv"
SNAP = HERE / "v21_snapshots.csv"
REPORT = HERE / "v21_report.json"
LEDGER = HERE / "v21_forward_ledger.jsonl"
CFG = HERE / "heuristic_bands.user_confirmed_v1.json"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


stage26 = load("v21_stage26", HERE / "v21_stage26.py")
ledger_mod = load("v21_ledger", HERE / "v21_ledger.py")


def parse_cst(s):
    """'2026-12-21 20:00' / '2026-12-21 20:00:00' → aware datetime (CST)"""
    s = str(s).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=CST)
        except ValueError:
            pass
    return None


def num(x):
    try:
        v = float(str(x).strip())
        return v if v > 1 else None
    except (TypeError, ValueError):
        return None


def build_snapshots():
    if not IN.exists():
        print("没有 赔率历史.csv，跳过")
        return []
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    reg = datetime.fromisoformat(str(cfg["registered_at"]).replace("Z", "+00:00"))
    best = {}
    with IN.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    print("赔率历史 %d 行" % len(rows))
    for r in rows:
        kick = parse_cst(r.get("开球"))
        cap = parse_cst(r.get("抓取时间"))
        if not kick or not cap:
            continue
        if kick <= reg or cap >= kick:
            continue
        delta = abs((cap - (kick - timedelta(minutes=60))).total_seconds()) / 60
        if delta > 5:
            continue
        oh, od = num(r.get("欧胜")), num(r.get("欧平"))
        hc, hd, ha = num(r.get("让胜")), num(r.get("让平")), num(r.get("让负"))
        line = r.get("让球线")
        try:
            line = float(str(line).replace("+", "")) if str(line).strip() else None
        except ValueError:
            line = None
        if None in (oh, od, hc, hd, ha, line):
            continue
        mid = "%s-%s" % (r.get("业务日"), r.get("编号"))
        key = mid
        if key in best and best[key]["_delta"] <= delta:
            continue
        best[key] = {
            "match_id": mid, "kickoff_at": kick.isoformat(),
            "odds_captured_at": cap.isoformat(), "odds_source": "竞彩官方+捷报欧赔",
            "home": r.get("主队"), "away": r.get("客队"),
            "handicap_line": line, "home_win_1x2": oh, "draw_1x2": od,
            "handicap_home_win_odds": hc, "handicap_draw_odds": hd,
            "handicap_away_win_odds": ha, "settlement_label": "",
            "_delta": delta,
        }
    out = []
    for v in best.values():
        v.pop("_delta", None)
        out.append(v)
    out.sort(key=lambda x: x["kickoff_at"])
    cols = list(stage26.REQ)
    with SNAP.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for v in out:
            w.writerow({k: v.get(k, "") for k in cols})
    print("T-60±5 合格快照 %d 场 → %s" % (len(out), SNAP.name))
    return out


def lock_new():
    if not SNAP.exists():
        return 0
    rep = stage26.evaluate(str(SNAP), str(CFG))
    REPORT.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("监测：合格 %d，触发 %d，排除 %d" % (
        rep["counts"]["eligible_post_registration_matches"],
        rep["counts"]["triggered_matches"], rep["counts"]["excluded_rows"]))
    locked = set()
    if LEDGER.exists():
        try:
            locked = set(ledger_mod.verify_ledger(str(LEDGER))["state"].keys())
        except Exception as e:
            print("[X] 台账校验失败：", e)
            return 0
    new_recs = [x for x in rep["records"] if x["match_id"] not in locked]
    if not new_recs:
        print("没有新场次可锁定")
        return 0
    sub = dict(rep)
    sub["records"] = new_recs
    tmp = HERE / "_v21_new_report.json"
    tmp.write_text(json.dumps(sub, ensure_ascii=False, indent=2), encoding="utf-8")
    res = ledger_mod.lock_report(str(tmp), str(LEDGER))
    tmp.unlink(missing_ok=True)
    print("锁定 %d 场新比赛，台账共 %d 场" % (res["locked"], res["verification"]["matches_locked"]))
    return res["locked"]


def settle_all():
    """已锁定、未结算、开球已过 → 查赛果并追加 SETTLE"""
    if not LEDGER.exists():
        return 0
    try:
        v = ledger_mod.verify_ledger(str(LEDGER))
    except Exception as e:
        print("[X] 台账校验失败：", e)
        return 0
    todo = []
    now = datetime.now(timezone.utc)
    for mid, st in v["state"].items():
        if st["settlement"] is not None:
            continue
        rec = st["lock"]["record"]
        kick = datetime.fromisoformat(str(rec["kickoff_at"]).replace("Z", "+00:00"))
        if now < kick + timedelta(hours=2):
            continue
        todo.append((mid, rec))
    if not todo:
        print("没有待结算场次")
        return 0
    print("待结算 %d 场" % len(todo))
    try:
        import 赛果
        days = sorted({str(rec["kickoff_at"])[:10] for _, rec in todo})
        idx = 赛果.index(days)
    except Exception as e:
        print("拉赛果失败：", type(e).__name__, e)
        return 0
    n = 0
    for mid, rec in todo:
        sc = 赛果.find(idx, rec.get("home", ""), rec.get("away", ""))
        if not sc or "-" not in sc:
            continue
        try:
            hg, ag = [int(x) for x in sc.replace(":", "-").split("-")[:2]]
        except ValueError:
            continue
        diff = (hg - ag) + float(rec.get("handicap_line", 0))
        label = "让胜" if diff > 0 else ("让平" if diff == 0 else "让负")
        try:
            ledger_mod.settle_match(str(LEDGER), mid, label, "捷报/体彩官网赛果",
                                    datetime.now(timezone.utc).isoformat())
            n += 1
            print("  结算 %s %s 赛果 %s → %s" % (mid, rec.get("home", ""), sc, label))
        except Exception as e:
            print("  结算失败 %s：%s" % (mid, e))
    return n


def main():
    os.chdir(HERE)
    build_snapshots()
    lock_new()
    settle_all()
    if LEDGER.exists():
        try:
            out = ledger_mod.make_report(str(LEDGER), str(HERE / "v21_eval.json"))
            print("评估：锁定 %d，触发已结算 %d" % (
                out["sample"]["locked_matches"], out["sample"]["triggered_settled_matches"]))
        except Exception as e:
            print("评估失败：", e)


if __name__ == "__main__":
    main()

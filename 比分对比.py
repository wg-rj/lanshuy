# -*- coding: utf-8 -*-
"""模型 vs 市场：比分概率谁更准

读 赔率历史.csv（每场取最新快照）+ 官方赛果，逐场比较：
① 两边各自的首选比分命中
② 对数损失（越低越准）
③ 模型认为比市场高的比分，实际出现几次

用法：
    python 比分对比.py                只看汇总
    python 比分对比.py --detail       逐场列出
    python 比分对比.py --save         把逐场结果追加进 比分战绩.csv
"""
import argparse
import csv
import difflib
import json
import math
import os
import re
import time
import urllib.request
from collections import defaultdict

RANK = {"AM": 0, "MID": 1, "PM": 2}


def _rk(r):
    return RANK.get(str(r.get("时段", "")).strip(), -1)


import numpy as np
import importlib.util

spec = importlib.util.spec_from_file_location("m", "预测.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

ODDS_CSV = "赔率历史.csv"
OUT = "比分战绩.csv"
API = ("https://webapi.sporttery.cn/gateway/uniform/football/"
       "getUniformMatchResultV1.qry?matchBeginDate={a}&matchEndDate={b}"
       "&leagueId=&pageSize=100&pageNo=1&isFix=0&matchPage=1&pcOrWap=1")
H = {"User-Agent": "Mozilla/5.0 Chrome/120", "Accept": "application/json",
     "Referer": "https://www.lottery.gov.cn/jc/zqsgkj/"}

COLS = ["日期", "编号", "主队", "客队", "实际比分",
        "市场首选", "市场概率", "模型首选", "模型概率",
        "市场命中", "模型命中", "市场对数损失", "模型对数损失", "模型加分"]


def fnum(x):
    try:
        v = float(x)
        return v if v > 1 else None
    except (TypeError, ValueError):
        return None


def load_snapshots():
    if not os.path.exists(ODDS_CSV):
        return []
    rows = list(csv.DictReader(open(ODDS_CSV, encoding="utf-8-sig")))
    best = {}
    for r in rows:
        k = (r.get("业务日", ""), r.get("编号", ""))
        cur = best.get(k)
        if cur is None or _rk(r) >= _rk(cur):
            best[k] = r
    return list(best.values())


def market_probs(crs_json):
    d = json.loads(crs_json) if crs_json else {}
    inv = {}
    for k, v in d.items():
        o = fnum(v)
        if o:
            inv[k] = 1.0 / o
    s = sum(inv.values())
    return {k: v / s for k, v in inv.items()} if s > 0 else {}


def model_probs(row):
    eu = [fnum(row.get("胜")), fnum(row.get("平")), fnum(row.get("负"))]
    if any(x is None for x in eu):
        return {}, None
    eu = np.array(eu, float)
    inv = 1 / eu
    p0 = inv / inv.sum()
    lh, la = M.fit_lambda(p0)
    G = M.dc_grid(lh, la)
    out = {}
    for i in range(G.shape[0]):
        for j in range(G.shape[1]):
            out[f"{i}:{j}"] = float(G[i, j])
    return out, (lh, la)


# ---------- 赛果抓取（内嵌，避免云端缺 赛果.py 依赖）----------
JB = "https://m.zhiyunsports.com"
H_JB = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120 Mobile Safari/537.36",
        "Referer": JB + "/"}
RESULT_API = ("https://webapi.sporttery.cn/gateway/uniform/football/"
              "getUniformMatchResultV1.qry?matchBeginDate={a}&matchEndDate={b}"
              "&leagueId=&pageSize=100&pageNo=1&isFix=0&matchPage=1&pcOrWap=1")
H_API = {"User-Agent": "Mozilla/5.0 Chrome/120", "Accept": "application/json",
         "Referer": "https://www.lottery.gov.cn/jc/zqsgkj/"}

# 官网在海外机房常连不上；一旦失败就整轮不再试，免得每个日期都等超时
_API_OK = True


def norm(s):
    s = str(s or "")
    for w in ["FC", "队", " ", "　", "·", "（", "）", "(", ")", "城", "联", "竞技"]:
        s = s.replace(w, "")
    return s


def _sim(a, b):
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 3.0
    lo, sh = (na, nb) if len(na) >= len(nb) else (nb, na)
    if len(sh) >= 2 and sh in lo and len(sh) / len(lo) >= 0.5:
        return 2.5
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _from_jb(day):
    """捷报：返回 [(主队全名, 客队全名, 全场比分)]"""
    out = []
    try:
        t = urllib.request.urlopen(urllib.request.Request(
            f"{JB}/results.htm?date={day}", headers=H_JB), timeout=30
        ).read().decode("utf-8", "ignore")
    except Exception:
        return out
    m = re.search(r'var\s+jsData\s*=\s*"([^"]{50,})"', t)
    if not m:
        return out
    body = m.group(1).split("$", 1)[1] if "$" in m.group(1) else ""
    for rec in body.split("!"):
        f = rec.split("^")
        if len(f) < 11 or not re.match(r"^\d{6,8}$", f[0]):
            continue
        if f[2] != "3" and not str(f[8]).strip().isdigit():
            continue
        hs, as_ = str(f[7]).strip(), str(f[8]).strip()
        if not (hs.isdigit() and as_.isdigit()):
            continue
        out.append((f[5], f[6], f"{hs}-{as_}"))
    return out


def _from_api(day):
    global _API_OK
    out = []
    try:
        u = RESULT_API.format(a=day, b=day)
        j = json.loads(urllib.request.urlopen(
            urllib.request.Request(u, headers=H_API), timeout=10
        ).read().decode("utf-8", "ignore"))
    except Exception:
        _API_OK = False
        return out
    try:
        matches = j["value"].get("matchResult") or []
    except Exception:
        return out
    for m in matches:
        full = str(m.get("sectionsNo999") or "").replace(":", "-")
        if "-" not in full:
            continue
        out.append((m.get("homeTeam", ""), m.get("awayTeam", ""), full))
    return out


def fetch_results(dates):
    """捷报优先、体彩官网兜底；与本地 赛果.py 行为一致"""
    import datetime as _dt
    win = set()
    for d in dates:
        try:
            x = _dt.date.fromisoformat(str(d)[:10])
        except Exception:
            continue
        for off in (-1, 0, 1):          # 前后各一天：跨零点的比赛常落在次日
            win.add((x + _dt.timedelta(days=off)).isoformat())
    idx = {}
    for d in sorted(win):
        a = _from_jb(d)
        b = _from_api(d) if _API_OK else []
        rows = a + b
        idx[d] = {"src": f"捷报{len(a)}/官网{len(b)}", "rows": rows}
        print(f"    赛果 {d}：{len(rows)} 场（捷报 {len(a)} + 官网 {len(b)}）")
        time.sleep(0.3)
    return idx


def result_find(idx, home, away, thresh=2.4):
    """在所有已拉取的日期里找这场比赛，返回 'H-A' 或 None"""
    best = (0.0, None)
    for d, pack in idx.items():
        for h, a, sc in pack["rows"]:
            s = _sim(home, h) + _sim(away, a)
            if s > best[0]:
                best = (s, sc)
    return best[1] if best[0] >= thresh else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--detail", action="store_true")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()

    rows = load_snapshots()
    if not rows:
        print("还没有 赔率历史.csv 数据")
        return
    dates = {r.get("业务日", "")[:10] for r in rows}
    print(f"快照 {len(rows)} 场，日期 {sorted(dates)}")
    idx = fetch_results(dates)

    recs = []
    for r in rows:
        full = result_find(idx, r.get("主队"), r.get("客队"))
        if not full:
            continue
        act = full.replace("-", ":")
        mp = market_probs(r.get("比分赔率"))
        mo, lam = model_probs(r)
        if not mp or not mo:
            continue
        keys = [k for k in mp if k in mo]
        if len(keys) < 8 or act not in keys:
            continue
        sm = sum(mp[k] for k in keys)
        so = sum(mo[k] for k in keys)
        mp = {k: mp[k] / sm for k in keys}
        mo = {k: mo[k] / so for k in keys}
        bm = max(mp, key=lambda k: mp[k])
        bk = max(mo, key=lambda k: mo[k])
        recs.append({
            "日期": r.get("业务日", "")[:10], "编号": r.get("编号", ""),
            "主队": r.get("主队", ""), "客队": r.get("客队", ""),
            "实际比分": act,
            "市场首选": bm, "市场概率": round(mp[bm], 4),
            "模型首选": bk, "模型概率": round(mo[bk], 4),
            "市场命中": int(bm == act), "模型命中": int(bk == act),
            "市场对数损失": round(-math.log(max(mp.get(act, 1e-9), 1e-9)), 4),
            "模型对数损失": round(-math.log(max(mo.get(act, 1e-9), 1e-9)), 4),
            "模型加分": round(mo.get(act, 0) - mp.get(act, 0), 4),
        })

    print(f"有赛果的 {len(recs)} 场")
    if not recs:
        print("还没有已完赛的场次，等比赛结束再来。")
        return

    n = len(recs)
    hm = sum(x["市场命中"] for x in recs)
    hk = sum(x["模型命中"] for x in recs)
    lm = sum(x["市场对数损失"] for x in recs) / n
    lk = sum(x["模型对数损失"] for x in recs) / n
    print()
    print("=" * 52)
    print(f"{'':<12}{'市场':>15}{'模型':>15}")
    print("-" * 42)
    print(f"{'首选命中':<12}{f'{hm}/{n} = {hm/n:.1%}':>17}{f'{hk}/{n} = {hk/n:.1%}':>17}")
    print(f"{'对数损失':<12}{lm:>17.4f}{lk:>17.4f}")
    print()
    print("（对数损失越小越准；差 0.01 以上算有区别）")

    if a.detail:
        print()
        for x in recs:
            print(f"  {x['编号']:<8}{x['主队']} vs {x['客队']:<10} 实际 {x['实际比分']:<5}"
                  f" 市场 {x['市场首选']}{'✓' if x['市场命中'] else '✗'}"
                  f"　模型 {x['模型首选']}{'✓' if x['模型命中'] else '✗'}")

    if a.save:
        old = []
        if os.path.exists(OUT):
            old = list(csv.DictReader(open(OUT, encoding="utf-8-sig")))
        key = lambda x: (x.get("日期"), x.get("编号"))
        newkeys = {key(x) for x in recs}
        old = [x for x in old if key(x) not in newkeys]
        allrows = old + recs
        with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
            w.writeheader()
            for x in allrows:
                w.writerow({c: x.get(c, "") for c in COLS})
        print()
        print(f"写入 {OUT}（新增 {len(recs)}，累计 {len(allrows)}）")

        if len(allrows) >= 30:
            hm2 = sum(int(x["市场命中"]) for x in allrows)
            hk2 = sum(int(x["模型命中"]) for x in allrows)
            lm2 = sum(float(x["市场对数损失"]) for x in allrows) / len(allrows)
            lk2 = sum(float(x["模型对数损失"]) for x in allrows) / len(allrows)
            print(f"累计 {len(allrows)} 场：市场 {hm2} 中（{hm2/len(allrows):.1%}）"
                  f" 模型 {hk2} 中（{hk2/len(allrows):.1%}）")
            print(f"对数损失 市场 {lm2:.4f}　模型 {lk2:.4f}")


if __name__ == "__main__":
    main()

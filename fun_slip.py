# -*- coding: utf-8 -*-
"""试做娱乐单：用今天的赔率历史，按历史同赔率频率挑高赔"""
import csv
import json
from collections import Counter

RANK = {"AM": 0, "MID": 1, "PM": 2}


def _rk(r):
    return RANK.get(str(r.get("时段", "")).strip(), -1)


import numpy as np
import pandas as pd

ODDS_CSV = "赔率历史.csv"

# 高赔候选
SCORES = ["2:2", "3:2", "4:2", "5:2", "2:3", "2:4", "2:5", "3:3",
          "3:1", "4:1", "1:3", "1:4", "3:4", "4:3"]
HAFU = ["胜负", "负胜", "胜平", "负平", "平胜", "平负"]
# 竞彩接口的半全场键：第一位半场(h主胜/d平/a客负)，第二位全场
HAFU_KEY = {"胜负": "ha", "负胜": "ah", "胜平": "hd",
            "负平": "ad", "平胜": "dh", "平负": "da"}

# 历史分布（从数据库算）
d = pd.read_csv("竞彩数据集_补全.csv", encoding="utf-8-sig")
f = d.比分.astype(str).str.replace(":", "-").str.split("-", expand=True)
ok = f[0].str.isdigit() & f[1].str.isdigit()
d = d[ok].copy()
d["hg"] = f[0][ok].astype(int)
d["ag"] = f[1][ok].astype(int)
d["sc"] = d.hg.astype(str) + ":" + d.ag.astype(str)
n = len(d)
c_sc = Counter(d.sc)
c_hf = Counter(d.半全场.astype(str))

print(f"历史基准（{n} 场）")
print("  比分频率：" + "　".join(
    f"{s} {c_sc.get(s,0)/n:.1%}" for s in ["2:2", "3:2", "2:3", "3:1", "4:1", "3:3"]))
print("  半全场频率：" + "　".join(
    f"{s} {c_hf.get(s,0)/n:.1%}" for s in ["胜负", "负胜", "胜平", "负平", "平胜", "平负"]))
print()

rows = list(csv.DictReader(open(ODDS_CSV, encoding="utf-8-sig")))
best = {}
for r in rows:
    k = (r.get("业务日", ""), r.get("编号", ""))
    if k not in best or _rk(r) >= _rk(best[k]):
        best[k] = r

print("=" * 96)
print("今天在售场次的娱乐单（只用比分 + 半全场频率，不按赔率细分档）")
print("=" * 96)
out = []
for r in sorted(best.values(), key=lambda x: x.get("开球", "")):
    try:
        crs = json.loads(r["比分赔率"]) if r["比分赔率"] else {}
        hafu = json.loads(r["半全场赔率"]) if r["半全场赔率"] else {}
    except Exception:
        continue
    if not crs or not hafu:
        continue
    # 比分：候选里挑「频率 × 赔率」最高的
    cand = []
    for s in SCORES:
        o = crs.get(s)
        if not o:
            continue
        cand.append((c_sc.get(s, 0) / n * o, s, o))
    cand.sort(reverse=True)
    # 半全场
    cand2 = []
    for s in HAFU:
        o = hafu.get(HAFU_KEY.get(s, s))
        if not o:
            continue
        cand2.append((c_hf.get(s, 0) / n * o, s, o))
    cand2.sort(reverse=True)
    if not cand or not cand2:
        continue
    out.append((r, cand[:2], cand2[:2]))

for r, c1, c2 in out:
    print(f"{r['编号']} {r['主队']} vs {r['客队']}　{r['开球'][:16]}")
    for ev, s, o in c1:
        print(f"    比分 {s}　赔 {o:>6.2f}　历史 {c_sc.get(s,0)/n:.2%}　"
              f"期望 {ev:.2f}")
    for ev, s, o in c2:
        print(f"    半全场 {s}　赔 {o:>6.2f}　历史 {c_hf.get(s,0)/n:.2%}　"
              f"期望 {ev:.2f}")
    print()

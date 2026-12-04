# -*- coding: utf-8 -*-
"""娱乐单 v2：先定方向，再在这个方向里挑「赔率高 + 历史上真出现过」的赛果"""
import csv
import json
from collections import Counter

RANK = {"AM": 0, "MID": 1, "PM": 2}


def _rk(r):
    return RANK.get(str(r.get("时段", "")).strip(), -1)


import numpy as np
import pandas as pd

ODDS_CSV = "赔率历史.csv"

d = pd.read_csv("竞彩数据集_补全.csv", encoding="utf-8-sig")
for c in ["竞彩主胜", "竞彩平局", "竞彩客胜"]:
    d[c] = pd.to_numeric(d[c], errors="coerce")
f = d.比分.astype(str).str.replace(":", "-").str.split("-", expand=True)
ok = f[0].str.isdigit() & f[1].str.isdigit() & d[["竞彩主胜", "竞彩平局", "竞彩客胜"]].notna().all(axis=1)
ok &= (d.竞彩主胜 > 1) & (d.竞彩客胜 > 1)
d = d[ok].copy()
d["hg"] = f[0][ok].astype(int)
d["ag"] = f[1][ok].astype(int)
d["sc"] = d.hg.astype(str) + ":" + d.ag.astype(str)
d["res"] = np.where(d.hg > d.ag, "主", np.where(d.hg == d.ag, "平", "客"))
d["hf"] = d.半全场.astype(str)


def band(o):
    for lo, hi, nm in [(1.0, 1.4, "1.0-1.4"), (1.4, 1.8, "1.4-1.8"),
                       (1.8, 2.2, "1.8-2.2"), (2.2, 2.8, "2.2-2.8"),
                       (2.8, 3.6, "2.8-3.6"), (3.6, 99, "3.6+")]:
        if lo <= o < hi:
            return nm
    return "?"


# 主队视角的分档用「主胜赔率」；客队热门用「客胜赔率」，这里统一用「热门方赔率」
d["fav"] = d[["竞彩主胜", "竞彩客胜"]].min(axis=1)
d["bd"] = d.fav.apply(band)

# 历史分布：按 (热门赔率档, 方向) 统计比分 / 半全场
sc_dist = {}
hf_dist = {}
for (b, r), g in d.groupby(["bd", "res"]):
    sc_dist[(b, r)] = Counter(g.sc)
    hf_dist[(b, r)] = Counter(g.hf)
    _ = len(g)

print(f"历史基准 {len(d)} 场，按「热门赔率档 + 方向」切成 {len(sc_dist)} 组")
print()

NUM = {"aa": "负负", "ad": "负平", "ah": "负胜", "da": "平负",
       "dd": "平平", "dh": "平胜", "ha": "胜负", "hd": "胜平", "hh": "胜胜"}
# 方向 → 允许的比分 / 半全场
ALLOW_SC = {"主": lambda h, a: h > a, "平": lambda h, a: h == a, "客": lambda h, a: h < a}
ALLOW_HF = {"主": ["胜胜", "平胜", "负胜"], "平": ["平平", "胜平", "负平"],
            "客": ["负负", "平负", "胜负"]}

rows = list(csv.DictReader(open(ODDS_CSV, encoding="utf-8-sig")))
best = {}
for r in rows:
    k = (r.get("业务日", ""), r.get("编号", ""))
    if k not in best or _rk(r) >= _rk(best[k]):
        best[k] = r


def parse(x):
    try:
        return json.loads(x) if x else {}
    except Exception:
        return {}


def fnum(x):
    try:
        v = float(x)
        return v if v > 1 else None
    except (TypeError, ValueError):
        return None


print("=" * 96)
print("娱乐单 v2：先定方向，再在这个方向里挑「赔率高且历史出现过」的赛果")
print("=" * 96)
for r in sorted(best.values(), key=lambda x: x.get("开球", "")):
    crs = parse(r.get("比分赔率"))
    hfu = parse(r.get("半全场赔率"))
    if not crs or not hfu:
        continue
    eu = [fnum(r.get("胜")), fnum(r.get("平")), fnum(r.get("负"))]
    if any(x is None for x in eu):
        continue
    inv = np.array([1 / x for x in eu])
    p = inv / inv.sum()
    pi = int(np.argmax(p))
    res = ["主", "平", "客"][pi]
    fav_odds = min(r["胜"] and float(r["胜"]), float(r["负"])) if False else min(
        float(r["胜"]) if float(r["胜"]) > 1 else 99,
        float(r["负"]) if float(r["负"]) > 1 else 99)
    b = band(fav_odds)
    print(f"{r['编号']} {r['主队']} vs {r['客队']}　{r['开球'][:16]}")
    print(f"   方向：{'主胜' if res=='主' else ('平局' if res=='平' else '客胜')}"
          f" {p[pi]:.1%}　赔率档 {b}")

    # 比分：该方向 + 赔率≥15，按历史同档频率排
    cand = []
    for s, o in crs.items():
        oo = fnum(o)
        if oo is None or oo < 15:
            continue
        h, a = map(int, s.split(":"))
        if not ALLOW_SC[res](h, a):
            continue
        c = sc_dist.get((b, res))
        if not c:
            continue
        cnt = c.get(s, 0)
        if cnt < 2:
            continue
        cand.append((cnt, s, oo))
    cand.sort(reverse=True)
    for cnt, s, o in cand[:2]:
        print(f"   比分　{s}　赔 {o:>6.1f}　同类场次出现 {cnt} 次")

    # 半全场：该方向 + 赔率≥8
    cand2 = []
    for k2, o in hfu.items():
        nm = NUM.get(k2)
        if not nm or nm not in ALLOW_HF[res]:
            continue
        oo = fnum(o)
        if oo is None or oo < 8:
            continue
        c = hf_dist.get((b, res))
        cnt = c.get(nm, 0) if c else 0
        if cnt < 2:
            continue
        cand2.append((cnt, nm, oo))
    cand2.sort(reverse=True)
    for cnt, nm, o in cand2[:2]:
        print(f"   半全场　{nm}　赔 {o:>6.1f}　同类场次出现 {cnt} 次")
    print()

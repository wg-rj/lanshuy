# -*- coding: utf-8 -*-
"""通用单场预测（v2：自动用「总进球赔率」做联合拟合）

用法：
    python 预测单场.py 主胜赔 平赔 客胜赔 让球线 让胜 让平 让负 [标题]

如果 赔率历史.csv 里有同名场次且带总进球赔率，会自动做联合拟合；
没有就退回只用胜平负（和以前一样）。
"""
import csv
import json
import sys

import numpy as np
import importlib.util

spec = importlib.util.spec_from_file_location("m", "预测.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

a = sys.argv[1:]
if len(a) < 7:
    print(__doc__)
    sys.exit(0)
eu = np.array([float(a[0]), float(a[1]), float(a[2])])
line = int(float(a[3]))
hh = np.array([float(a[4]), float(a[5]), float(a[6])])
title = a[7] if len(a) > 7 else "本场"

SER = ["胜胜", "胜平", "胜负", "平胜", "平平", "平负", "负胜", "负平", "负负"]
RES = ["主胜", "平", "客胜"]
TG_KEYS = ["0", "1", "2", "3", "4", "5", "6", "7"]

inv = 1 / eu
p0 = inv / inv.sum()
ps = p0 ** (1 / M.SHARPEN_T)
ps = ps / ps.sum()

tg_mkt = None
src = ""
try:
    best = {}
    for r in csv.DictReader(open("赔率历史.csv", encoding="utf-8-sig")):
        k = (r.get("业务日", ""), r.get("编号", ""))
        if k not in best or str(r.get("抓取时间")) > str(best[k].get("抓取时间")):
            best[k] = r
    for r in best.values():
        if title and r.get("主队", "") and r.get("客队", "") \
                and r["主队"] in title and r["客队"] in title:
            raw = r.get("总进球赔率") or ""
            if not raw:
                break
            d = json.loads(raw)
            o = [float(d[k]) for k in TG_KEYS if d.get(k) and float(d[k]) > 1]
            if len(o) == 8:
                iv = 1 / np.array(o)
                tg_mkt = iv / iv.sum()
                src = f"{r.get('编号')}（{r.get('业务日', '')[:10]}）"
            break
except Exception:
    tg_mkt = None

cache = {}


def grid_of(lh, la):
    k = (round(lh, 3), round(la, 3))
    if k not in cache:
        G = M.dc_grid(lh, la)
        n = G.shape[0]
        p3 = np.zeros(3)
        tg = [0.0] * 60
        for i in range(n):
            for j in range(n):
                p3[0 if i > j else (1 if i == j else 2)] += G[i, j]
                tg[i + j] += G[i, j]
        tgv = np.array([tg[0], tg[1], tg[2], tg[3], tg[4], tg[5], tg[6],
                        sum(tg[7:])])
        cache[k] = (p3, tgv, G)
    return cache[k]


lh0, la0 = M.fit_lambda(p0)
if tg_mkt is not None:
    bestfit = None
    for lh_ in np.arange(max(0.15, lh0 - 0.9), lh0 + 0.9 + 1e-9, 0.05):
        for la_ in np.arange(max(0.15, la0 - 0.9), la0 + 0.9 + 1e-9, 0.05):
            p3v, tgv_, _ = grid_of(lh_, la_)
            e = np.sum((p3v - p0) ** 2) / 3 + np.sum((tgv_ - tg_mkt) ** 2) / 8
            if bestfit is None or e < bestfit[0]:
                bestfit = (e, lh_, la_)
    lh, la = bestfit[1], bestfit[2]
    fit_tag = f"联合拟合（总进球赔率来自快照 {src}）"
else:
    lh, la = lh0, la0
    fit_tag = "只用胜平负（快照里没有这场或没有总进球赔率）"

p3v, tgv, G = grid_of(lh, la)
hf = M.htft(lh, la)
n = G.shape[0]
top = sorted(((G[i, j], i, j) for i in range(n) for j in range(n)), reverse=True)
rp = [0, 0, 0]
for i in range(n):
    for j in range(n):
        t = i - j + line
        rp[0 if t > 0 else (1 if t == 0 else 2)] += G[i, j]
pi = int(np.argmax(ps))

print("=" * 66)
print(title)
print("=" * 66)
print(f"  胜平负 {eu[0]:.2f}/{eu[1]:.2f}/{eu[2]:.2f}　让球 {line:+d} "
      f"{hh[0]:.2f}/{hh[1]:.2f}/{hh[2]:.2f}")
print(f"  去水：主 {p0[0]:.1%}　平 {p0[1]:.1%}　客 {p0[2]:.1%}")
print(f"  {fit_tag}")
extra = f"　（只用胜平负是 {lh0:.2f}/{la0:.2f}）" if tg_mkt is not None else ""
print(f"  λ：主 {lh:.2f}　客 {la:.2f}{extra}")
print(f"  模型：主 {ps[0]:.1%}　平 {ps[1]:.1%}　客 {ps[2]:.1%}"
      f"　→ {RES[pi]}（{ps.max():.1%}，{M.tier_1x2(float(ps.max()))}）")
print(f"  三球以上 {tgv[3:].sum():.1%}")
if tg_mkt is not None:
    print("  总进球分布（模型 vs 市场）：")
    for k in range(8):
        lab = f"{k}球" if k < 7 else "7+球"
        print(f"    {lab:<5}模型 {tgv[k]:>6.1%}　市场 {tg_mkt[k]:>6.1%}"
              f"　差 {(tgv[k]-tg_mkt[k])*100:>+5.1f}pp")
print()
# ---------- 同赔率历史 ----------
try:
    import pandas as pd
    _d = pd.read_csv("竞彩数据集_补全.csv", encoding="utf-8-sig")
    _c = ["竞彩主胜", "竞彩平局", "竞彩客胜", "让球主胜", "让球平局",
          "让球客胜", "让球"]
    for _k in _c:
        _d[_k] = pd.to_numeric(_d[_k], errors="coerce")
    _f = _d.比分.astype(str).str.replace(":", "-").str.split("-", expand=True)
    _ok = (_f[0].str.isdigit() & _f[1].str.isdigit()
           & _d[_c].notna().all(axis=1))
    _d = _d[_ok].copy()
    _d["hg"] = _f[0][_ok].astype(int)
    _d["ag"] = _f[1][_ok].astype(int)
    _d["t"] = _d.hg - _d.ag + _d.让球
    _d["res"] = np.where(_d.hg > _d.ag, "主胜",
                         np.where(_d.hg == _d.ag, "平", "客胜"))
    _d["hcr"] = np.where(_d.t > 0, "让胜",
                         np.where(_d.t == 0, "让平", "让负"))
    _m = (_d.让球 == line)
    _m &= _d.竞彩主胜.between(eu[0] - 0.12, eu[0] + 0.12)
    _m &= _d.竞彩平局.between(eu[1] - 0.12, eu[1] + 0.12)
    _m &= _d.竞彩客胜.between(eu[2] - 0.12, eu[2] + 0.12)
    _s = _d[_m]
    if len(_s) >= 8:
        p = {k: float(np.mean(_s.res == k)) for k in ["主胜", "平", "客胜"]}
        q = {k: float(np.mean(_s.hcr == k)) for k in ["让胜", "让平", "让负"]}
        tag = "可靠" if len(_s) >= 30 else "样本少，仅供参考"
        print(f"  同赔率历史（三个赔率各±0.12、同盘口，{len(_s)} 场，{tag}）")
        print(f"    主胜 {p['主胜']:>5.1%}　平 {p['平']:>5.1%}　"
              f"客胜 {p['客胜']:>5.1%}")
        print(f"    让胜 {q['让胜']:>5.1%}　让平 {q['让平']:>5.1%}　"
              f"让负 {q['让负']:>5.1%}")
        gaps = [(p[RES[k]] - ps[k], RES[k]) for k in range(3)]
        g, who = max(gaps, key=lambda z: abs(z[0]))
        g = g * 100
        if abs(g) < 5:
            print("    → 三个方向都与模型接近，没有分歧")
        elif g > 0:
            print(f"    → 历史比模型更看好 {who}（高 {g:.1f}pp）"
                  f"　两边打架，这注风险高")
        else:
            print(f"    → 模型比历史更看好 {who}（高 {-g:.1f}pp）"
                  f"　两边打架，这注风险高")
        print()
except Exception as _e:
    pass

print(f"  半全场首选：{SER[int(np.argmax(hf))]} {hf.max():.1%}")
print("  前四：" + "　".join(f"{SER[k]} {hf[k]:.1%}" for k in np.argsort(-hf)[:4]))
print()
print("  比分前三：" + "　".join(f"{t[1]}-{t[2]} {t[0]:.1%}" for t in top[:3]))
print()
DIST = json.load(open("_fun_dist.json", encoding="utf-8"))
RESK = ["H", "D", "A"]


def band(o):
    for i, (lo, hi) in enumerate([(1.0, 1.4), (1.4, 1.8), (1.8, 2.2),
                                  (2.2, 2.8), (2.8, 3.6), (3.6, 99)]):
        if lo <= o < hi:
            return str(i + 1)
    return "6"


pack = DIST.get(band(min(eu[0], eu[2])) + RESK[pi], {"n": 1, "s": {}})


def cons(i, j):
    return i > j if pi == 0 else (i == j if pi == 1 else i < j)


cand = []
for s, cnt in (pack.get("s") or {}).items():
    i_, j_ = map(int, s.split(":"))
    if cons(i_, j_):
        cand.append({"s": s, "sh": cnt / pack["n"], "cnt": cnt, "mp": G[i_, j_]})
if cand:
    cost = sorted([c for c in cand if 0.02 <= c["sh"] <= 0.10],
                  key=lambda z: -z["mp"])
    lk = max(cand, key=lambda z: z["mp"])
    cm = max(cand, key=lambda z: z["cnt"])
    print("  三个格子：")
    if cost:
        print(f"    有性价比 {cost[0]['s']}　模型 {cost[0]['mp']:.1%}"
              f"　同类 {cost[0]['sh']:.1%}　{cost[0]['cnt']} 次")
    print(f"    最可能　 {lk['s']}　模型 {lk['mp']:.1%}　同类 {lk['sh']:.1%}")
    print(f"    历史最常 {cm['s']}　同类 {cm['sh']:.1%}　{cm['cnt']} 次")
print()
ivt = (1 / hh).sum()
q = (1 / hh) / ivt
print(f"  让球 {line:+d}（模型 vs 市场去水）：")
for j, nm in enumerate(["让胜", "让平", "让负"]):
    d = (rp[j] - q[j]) * 100
    tag = "模型低 %.0fpp" % (-d) if d <= -5 else (
        "模型高 %.0fpp" % d if d >= 5 else "差不多")
    print(f"    {nm}　模型 {rp[j]:>6.1%}　市场 {q[j]:>5.1%}　"
          f"竞彩 {hh[j]:>5.2f}　{tag}")
print(f"  抽水 {(1 - 1/ivt)*100:.1f}%")

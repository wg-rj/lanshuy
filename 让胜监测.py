# -*- coding: utf-8 -*-
"""让球结果监测：让胜 / 让平 / 让负

历史规律（竞彩数据集实测）：
- +1 盘让胜，赔率 1.8-2.2 → 711 场，命中 49.6%，期望 0.977
- -1 盘结构（主胜 1.9-2.3 / 让胜 3.8-4.8 / 让平 3.7-4.3 / 让负 1.4-1.7）
  → 688 场：让胜 19.8%、让平 23.5%、让负 55.8%
  其中让平 4.0 期望约 0.97，让负 1.5 期望约 0.86（偏贵）

读 赔率历史.csv，写三个文件（每场取最新快照）：
  让胜监测.csv  +1 盘让胜 1.8-2.2
  让平监测.csv  -1 盘结构，统计让平命中
  让负监测.csv  -1 盘结构，统计让负命中

文件名沿用「让胜监测」是为了云端 workflow 不用改，实际三项都跑。
"""
import csv
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import 赛果

RANK = {"AM": 0, "MID": 1, "PM": 2}
SRC = "赔率历史.csv"

# target -> (输出文件, 基准命中率, 说明文字)
TARGETS = {
    "让胜": ("让胜监测.csv", 0.498, "历史 677 场 49.8%，期望 0.974"),
    "让平": ("让平监测.csv", 0.250, "历史 688 场 25%，期望 0.97"),
    "让负": ("让负监测.csv", 0.560, "历史 688 场 56%，期望 0.86"),
}


def _rk(r):
    return RANK.get(str(r.get("时段", "")).strip(), -1)


def fnum(x):
    try:
        v = float(x)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def line_of(r):
    try:
        return int(float(str(r.get("让球线", "")).strip()))
    except (TypeError, ValueError):
        return None


def between(x, lo, hi, hi_open=False):
    v = fnum(x)
    if v is None:
        return False
    return lo <= v < hi if hi_open else lo <= v <= hi


def is_a(r):
    """+1 盘让胜 1.8-2.2（原让胜监测条件）"""
    return line_of(r) == 1 and between(r.get("让胜"), 1.8, 2.2, hi_open=True)


def is_b(r):
    """-1 盘 2.1 / 4.0 结构（让平、让负都用这个样本）"""
    if line_of(r) != -1:
        return False
    return (between(r.get("胜"), 1.9, 2.3)
            and between(r.get("让胜"), 3.8, 4.8)
            and between(r.get("让平"), 3.7, 4.3)
            and between(r.get("让负"), 1.4, 1.7))


PICKERS = {"让胜": is_a, "让平": is_b, "让负": is_b}


def cols(target):
    return ["日期", "编号", "主队", "客队", "让球线",
            f"{target}赔率", f"{target}概率", "标准赔率", "边缘",
            "实际比分", "差", "命中", "回报"]


def make_rec(r, full, target):
    line = line_of(r) or 0
    o = fnum(r.get(target))
    base = TARGETS[target][1]
    rec = {
        "日期": r.get("业务日", "")[:10], "编号": r.get("编号", ""),
        "主队": r.get("主队", ""), "客队": r.get("客队", ""),
        "让球线": r.get("让球线", ""),
        f"{target}赔率": r.get(target, ""),
        f"{target}概率": "",
        "标准赔率": round(1 / base, 3),
        "边缘": round(o - 1 / base, 3) if o else "",
        "实际比分": "", "差": "", "命中": "", "回报": "",
    }
    if full:
        try:
            hg, ag = map(int, full.split("-"))
        except (ValueError, AttributeError):
            return rec
        d = hg - ag + line
        actual = "让胜" if d > 0 else ("让平" if d == 0 else "让负")
        hit = int(actual == target)
        rec["实际比分"] = full
        rec["差"] = hg - ag
        rec["命中"] = hit
        rec["回报"] = round(hit * o, 3) if o else ""
    return rec


def main():
    if not os.path.exists(SRC):
        print("还没有 赔率历史.csv")
        return
    rows = list(csv.DictReader(open(SRC, encoding="utf-8-sig")))
    best = {}
    for r in rows:
        k = (r.get("业务日", ""), r.get("编号", ""))
        if k not in best or _rk(r) >= _rk(best[k]):
            best[k] = r

    picks = {}
    for target, picker in PICKERS.items():
        picks[target] = [r for r in best.values() if picker(r)]
        print(f"快照 {len(best)} 场　{target}候选 {len(picks[target])} 场")

    all_dates = set()
    for ps in picks.values():
        all_dates |= {r.get("业务日", "")[:10] for r in ps}
    if not all_dates:
        print("今天没有符合条件的新场次")
        return
    pool_idx = 赛果.index(all_dates)

    for target in ("让胜", "让平", "让负"):
        out, _, base_text = TARGETS[target]
        old = []
        if os.path.exists(out):
            old = list(csv.DictReader(open(out, encoding="utf-8-sig")))
        have = {(x.get("日期"), x.get("编号")) for x in old}

        recs = []
        for r in picks[target]:
            k = (r.get("业务日", "")[:10], r.get("编号", ""))
            if k in have:
                continue
            full = 赛果.find(pool_idx, r.get("主队"), r.get("客队"))
            recs.append(make_rec(r, full, target))

        allrows = old + recs
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols(target), extrasaction="ignore")
            w.writeheader()
            for x in allrows:
                w.writerow({c: x.get(c, "") for c in cols(target)})
        print()
        print(f"[{target}] 新增 {len(recs)} 条，累计 {len(allrows)} 条 → {out}")

        for x in recs:
            mark = "✓" if str(x.get("命中")) == "1" else (
                "✗" if str(x.get("命中")) == "0" else "待赛")
            print(f"  {x['日期']} {x['编号']} {x['主队']} vs {x['客队']}"
                  f"　{target} {x.get(f'{target}赔率')}　{x['实际比分'] or '未完'} {mark}")

        done = [x for x in allrows if str(x.get("命中")) in ("0", "1")]
        if done:
            hits = sum(int(x["命中"]) for x in done)
            ret = sum(float(x["回报"] or 0) for x in done) / len(done)
            print()
            print(f"  累计已完赛 {len(done)} 场：命中 {hits}（{hits/len(done):.1%}）"
                  f"　期望 {ret:.3f}")
            print(f"  基线：{base_text}")
            if len(done) < 300:
                print(f"  还差 {300-len(done)} 场才够下结论")


if __name__ == "__main__":
    main()

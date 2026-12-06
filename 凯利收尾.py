# -*- coding: utf-8 -*-
"""凯利收尾：比赛结束后，把 Coral 的最终（收盘）凯利补进 凯利历史.csv

用法：python 凯利收尾.py
读 赔率历史.csv 里记下的 捷报mid，逐场重抓变化表，合并去重。
"""
import csv
import os
import sys

from 抓赔率 import _coral_page  # 复用同一个解析器

ODDS = "赔率历史.csv"
KH = "凯利历史.csv"
KH_COLS = ["抓取时间", "业务日", "编号", "主队", "客队", "变化时间",
           "主", "平", "客", "返还率", "凯利主", "凯利平", "凯利客"]


def refresh_today():
    """凯利今日.json 不是今天的，就先跑一次抓赔率，保证 App 有最新快照"""
    import datetime as dt
    import json
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime(
        "%Y-%m-%d")
    try:
        j = json.load(open("凯利今日.json", encoding="utf-8"))
        if j.get("date") == today:
            return
    except Exception:
        pass
    try:
        import 抓赔率
        print("凯利今日.json 不是今天的，先刷一次快照")
        抓赔率.main()
    except SystemExit:
        pass
    except Exception as e:
        print("刷快照失败：", type(e).__name__, str(e)[:80])


def main():
    refresh_today()
    if not os.path.exists(ODDS):
        print("没有 赔率历史.csv")
        return
    rows = list(csv.DictReader(open(ODDS, encoding="utf-8-sig")))
    targets = {}
    for r in rows:
        mid = str(r.get("捷报mid") or "").strip()
        num = str(r.get("编号") or "").strip()
        if mid and num and num not in targets:
            targets[num] = (mid, r.get("主队", ""), r.get("客队", ""),
                            r.get("业务日", ""))
    print(f"已知 mid 的场次：{len(targets)}")

    old = []
    if os.path.exists(KH):
        old = list(csv.DictReader(open(KH, encoding="utf-8-sig")))
    have = {(x.get("业务日"), x.get("编号"), x.get("变化时间"))
            for x in old}

    added = 0
    upd = 0
    for num, (mid, h, a, bday) in targets.items():
        try:
            latest, hist = _coral_page(mid)
        except Exception:
            continue
        if not hist:
            continue
        for k in hist:
            key = (bday, num, k["time"])
            if key in have:
                continue
            old.append({"抓取时间": "收尾", "业务日": bday,
                        "编号": num, "主队": h, "客队": a,
                        "变化时间": k["time"], "主": k["h"], "平": k["d"],
                        "客": k["a"], "返还率": k["ret"],
                        "凯利主": k["kh"], "凯利平": k["kd"],
                        "凯利客": k["ka"]})
            have.add(key)
            added += 1
        upd += 1

    with open(KH, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=KH_COLS, extrasaction="ignore")
        w.writeheader()
        for x in old:
            w.writerow({c: x.get(c, "") for c in KH_COLS})
    print(f"重抓 {upd} 场，新增 {added} 条，累计 {len(old)} 条")


if __name__ == "__main__":
    main()

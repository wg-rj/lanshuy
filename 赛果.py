# -*- coding: utf-8 -*-
"""赛果获取（海外也能跑）

主源：捷报 m.zhiyunsports.com/results.htm?date=
备源：体彩官网 webapi.sporttery.cn（国内能通，海外 403）

用法：
    import 赛果
    idx = 赛果.index(["2026-11-24","2026-11-25"])
    full = 赛果.find(idx, "纽喷气机", "柏太阳神")   # -> "1-2" 或 None
"""
import difflib
import json
import re
import time
import urllib.error
import urllib.request

JB = "https://m.zhiyunsports.com"
H_JB = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120 Mobile Safari/537.36",
        "Referer": JB + "/"}
API = ("https://webapi.sporttery.cn/gateway/uniform/football/"
       "getUniformMatchResultV1.qry?matchBeginDate={a}&matchEndDate={b}"
       "&leagueId=&pageSize=100&pageNo=1&isFix=0&matchPage=1&pcOrWap=1")
H_API = {"User-Agent": "Mozilla/5.0 Chrome/120", "Accept": "application/json",
         "Referer": "https://www.lottery.gov.cn/jc/zqsgkj/"}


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


def from_jb(day):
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


def from_api(day):
    out = []
    try:
        u = API.format(a=day, b=day)
        j = json.loads(urllib.request.urlopen(
            urllib.request.Request(u, headers=H_API), timeout=30
        ).read().decode("utf-8", "ignore"))
    except Exception:
        return out
    for m in j["value"].get("matchResult") or []:
        full = str(m.get("sectionsNo999") or "").replace(":", "-")
        if "-" not in full:
            continue
        out.append((m.get("homeTeam", ""), m.get("awayTeam", ""), full))
    return out


def index(days):
    """把若干天的赛果汇成一个索引：(主,客) -> 比分"""
    import datetime as _dt
    win = set()
    for d in days:
        try:
            x = _dt.date.fromisoformat(str(d)[:10])
        except Exception:
            continue
        for off in (-1, 0, 1):          # 前后各一天：跨零点的比赛常落在次日
            win.add((x + _dt.timedelta(days=off)).isoformat())
    idx = {}
    for d in sorted(win):
        a = from_jb(d)      # 捷报
        b = from_api(d)     # 官网（可能被墙，拿不到就是空）
        rows = a + b        # 两个源合并，谁的覆盖多用谁的
        idx[d] = {"src": f"捷报{a and len(a) or 0}/官网{len(b)}", "rows": rows}
        print(f"    赛果 {d}：{len(rows)} 场（捷报 {len(a)} + 官网 {len(b)}）")
        time.sleep(0.3)
    return idx


def find(idx, home, away, thresh=2.4):
    """在所有已拉取的日期里找这场比赛，返回 'H-A' 或 None"""
    best = (0.0, None)
    for d, pack in idx.items():
        for h, a, sc in pack["rows"]:
            s = _sim(home, h) + _sim(away, a)
            if s > best[0]:
                best = (s, sc)
    return best[1] if best[0] >= thresh else None

# -*- coding: utf-8 -*-
"""抓竞彩官方赔率快照（免费，不限次）

每场存：胜平负 / 让球 / 比分 / 总进球 / 半全场 + 涨跌标记
写进 赔率历史.csv，一天两次（开盘 AM / 收盘 PM）就能算变盘幅度
"""
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
OUT = "赔率历史.csv"
# 用阿里云自己的函数（noodds=1 不消耗任何额度），GitHub Actions 在海外也能访问
API = "https://jcdata-pxigzkgjcb.cn-hangzhou.fcapp.run?noodds=1"
H = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.lottery.gov.cn/",
}

COLS = ["抓取时间", "时段", "业务日", "编号", "联赛", "主队", "客队", "开球",
        "状态", "胜", "平", "负", "主涨跌", "平涨跌", "客涨跌",
        "让球线", "让胜", "让平", "让负",
        "欧胜", "欧平", "欧客", "捷报mid",
        "比分赔率", "总进球赔率", "半全场赔率"]

# 欧赔来源：捷报（m.zhiyunsports.com），1X2 详情页
JB = "https://m.zhiyunsports.com"
H_JB = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                  "Mobile Safari/537.36",
    "Referer": JB + "/",
}

ALIAS = {
    "曼联": "曼彻斯特联", "曼城": "曼彻斯特城", "巴萨": "巴塞罗那",
    "马竞": "马德里竞技", "国米": "国际米兰", "维拉": "阿斯顿维拉",
    "比利亚雷": "比利亚雷亚尔", "巴黎圣曼": "巴黎圣日尔曼",
    "纽喷气机": "纽卡斯尔喷气机", "珀斯": "珀斯光荣",
    "首尔FC": "首尔", "蔚山现代": "蔚山", "国际图尔": "国际图尔库",
    "沙尔克04": "沙尔克", "库奥皮奥": "库普斯", "布拉迪斯": "布拉迪斯拉发",
    "加拉塔萨": "加拉塔萨雷", "斯拉维亚": "布拉格斯拉维亚",
    "莱红牛": "RB莱比锡", "奥因茨": "美因茨", "埃沃斯堡": "埃尔沃斯堡",
}


def _get(u, hdr, t=25):
    with urllib.request.urlopen(urllib.request.Request(u, headers=hdr),
                                timeout=t) as r:
        return r.read().decode("utf-8", "ignore")


def _norm(s):
    s = str(s or "")
    for w in ["FC", "队", " ", "　", "·", "（", "）", "(", ")", "04",
              "U21", "U19", "U20"]:
        s = s.replace(w, "")
    return s


def _name_score(a, b):
    import difflib
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 2.0
    long_, short_ = (na, nb) if len(na) >= len(nb) else (nb, na)
    if len(short_) >= 2 and short_ in long_ \
            and len(short_) / len(long_) >= 0.35:
        return 1.8
    aa, bb = ALIAS.get(na, na), ALIAS.get(nb, nb)
    if aa == bb:
        return 1.9
    return difflib.SequenceMatcher(None, aa, bb).ratio()


def _coral_page(mid):
    """抓一场的 Coral 变化表：返回 (最新一行, 全部历史)"""
    import re as _re
    try:
        h = _get(f"{JB}/1x2Detail/{mid}_88.htm", H_JB, 20)
    except Exception:
        return None, []
    i = h.find("mytable2")
    if i < 0:
        return None, []
    seg = h[i:]
    rows = []
    for m in _re.finditer(r"<tr\s*>(.*?)</tr>", seg, _re.S):
        blk = m.group(1)
        tds = _re.findall(r"<td[^>]*>(.*?)</td>", blk, _re.S)
        if len(tds) < 5:
            continue
        txt = lambda x: _re.sub(r"<[^>]+>", " ", x).strip()
        try:
            oh = float(txt(tds[0]))
            od = float(txt(tds[1]))
            oa = float(txt(tds[2]))
            ret = float(txt(tds[3]))
        except (ValueError, IndexError):
            continue
        ks = [float(x) for x in
              _re.findall(r'<span class="odds[^"]*">([0-9.]+)', tds[4])]
        if len(ks) < 3:
            ks = [float(x) for x in _re.findall(r">([0-9]\.[0-9]+)<", tds[4])]
        if len(ks) < 3:
            continue
        tm = " ".join(txt(x) for x in tds[5:])
        tm = _re.sub(r"\s+", " ", tm).strip()
        rows.append({"h": oh, "d": od, "a": oa, "ret": ret,
                     "kh": ks[0], "kd": ks[1], "ka": ks[2], "time": tm})
    return (rows[0] if rows else None), rows


def fetch_eu(rows):
    """给每场补欧赔 + 凯利全程；失败就留空，不影响主流程"""
    import datetime as dt
    import re as _re
    from concurrent.futures import ThreadPoolExecutor

    dates = set()
    for r in rows:
        try:
            x = dt.date.fromisoformat(str(r.get("开球", ""))[:10])
            for off in (-1, 0, 1):
                dates.add((x + dt.timedelta(days=off)).isoformat())
        except Exception:
            pass
    if not dates:
        return {}, {}, {}

    pool = []
    for dstr in sorted(dates):
        try:
            t = _get(f"{JB}/results.htm?date={dstr}", H_JB, 25)
        except Exception:
            continue
        m = _re.search(r'var\s+jsData\s*=\s*"([^"]{50,})"', t)
        if not m:
            continue
        body = m.group(1).split("$", 1)[1] if "$" in m.group(1) else ""
        for rec in body.split("!"):
            f = rec.split("^")
            if len(f) >= 7 and _re.match(r"^\d{6,8}$", f[0]) \
                    and _re.match(r"^\d{14}$", f[3]):
                pool.append((f[0], f[5], f[6]))

    mids = []
    for r in rows:
        best = (0, None)
        for mid, jh, ja in pool:
            s = _name_score(r.get("主队"), jh) + _name_score(r.get("客队"), ja)
            if s > best[0]:
                best = (s, mid)
        mids.append(best[1] if best[0] >= 1.2 else None)

    uniq = sorted({m for m in mids if m})
    if not uniq:
        return {}, {}, {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = list(ex.map(_coral_page, uniq))
    latest = {m: v[0] for m, v in zip(uniq, got) if v[0]}
    hist = {m: v[1] for m, v in zip(uniq, got) if v[1]}

    eu = {}
    kh = {}
    midmap = {}
    for r, m in zip(rows, mids):
        if m:
            midmap[r.get("编号")] = m
        if not m:
            continue
        if m in latest:
            v = latest[m]
            eu[r.get("编号")] = (v["h"], v["d"], v["a"])
        if hist.get(m):
            kh[r.get("编号")] = hist[m]
    return eu, kh, midmap


def g(d, *keys, default=""):
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
    return default if d is None else d


def grab():
    req = urllib.request.Request(API, headers=H)
    raw = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")
    d = json.loads(raw)
    if not d.get("success"):
        raise RuntimeError("接口返回失败：" + str(d)[:200])
    out = []
    for grp in d["value"].get("matchInfoList") or []:
        for m in grp.get("subMatchList") or []:
            had = m.get("had") or {}
            hhad = m.get("hhad") or {}

            crs = {}
            for k, v in (m.get("crs") or {}).items():
                if not k.startswith("s") or k.endswith("f"):
                    continue
                try:
                    o = float(v)
                except (TypeError, ValueError):
                    continue
                if o <= 1:
                    continue
                if len(k) == 6:
                    crs[f"{int(k[1:3])}:{int(k[4:6])}"] = o
                elif k in ("s1sa", "s1sd", "s1sh"):
                    # 胜其他 / 平其他 / 负其他
                    crs[{"s1sa": "胜其他", "s1sd": "平其他",
                         "s1sh": "负其他"}[k]] = o

            ttg = {}
            for k, v in (m.get("ttg") or {}).items():
                if not k.startswith("s") or k.endswith("f"):
                    continue
                try:
                    o = float(v)
                except (TypeError, ValueError):
                    continue
                if o > 1:
                    ttg[k[1:]] = o

            hafu = {}
            for k, v in (m.get("hafu") or {}).items():
                if k in ("goalLine", "goalLineValue", "id",
                         "updateDate", "updateTime") or k.endswith("f"):
                    continue
                try:
                    o = float(v)
                except (TypeError, ValueError):
                    continue
                if o > 1:
                    hafu[k] = o

            out.append({
                "业务日": g(m, "businessDate"),
                "编号": g(m, "matchNumStr"),
                "联赛": g(m, "leagueAbbName"),
                "主队": g(m, "homeTeamAbbName"),
                "客队": g(m, "awayTeamAbbName"),
                "开球": (g(m, "matchDate") + " " + g(m, "matchTime")).strip(),
                "状态": g(m, "matchStatus"),
                "胜": g(had, "h"), "平": g(had, "d"), "负": g(had, "a"),
                "主涨跌": g(had, "hf"), "平涨跌": g(had, "df"), "客涨跌": g(had, "af"),
                "让球线": g(hhad, "goalLine"),
                "让胜": g(hhad, "h"), "让平": g(hhad, "d"), "让负": g(hhad, "a"),
                "比分赔率": json.dumps(crs, ensure_ascii=False, separators=(",", ":")),
                "总进球赔率": json.dumps(ttg, ensure_ascii=False, separators=(",", ":")),
                "半全场赔率": json.dumps(hafu, ensure_ascii=False, separators=(",", ":")),
            })
    return out


def main():
    now = datetime.now(CST)
    # 按抓取时刻分三段：AM（开盘，13 点前）/ MID（中间点，13-19 点）/ PM（收盘，19 点后）
    # 这样即使 Actions 延迟一两个小时，也不会把「开盘」错标成「收盘」
    if now.hour < 13:
        slot = "AM"
    elif now.hour < 19:
        slot = "MID"
    else:
        slot = "PM"
    stamp = now.strftime("%Y-%m-%d %H:%M")
    day = now.strftime("%Y-%m-%d")

    try:
        rows = grab()
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}：{e.read().decode('utf-8','ignore')[:300]}")
        sys.exit(1)
    except Exception as e:
        print("失败：", type(e).__name__, str(e)[:300])
        sys.exit(1)

    for r in rows:
        r["抓取时间"] = stamp
        r["时段"] = slot

    # 补欧赔 + Coral 凯利全程（失败不影响竞彩快照）
    KH_COLS = ["抓取时间", "业务日", "编号", "主队", "客队", "变化时间",
               "主", "平", "客", "返还率", "凯利主", "凯利平", "凯利客"]
    try:
        eu, kh, midmap = fetch_eu(rows)
        n_eu = 0
        for r in rows:
            v = eu.get(r.get("编号"))
            r["捷报mid"] = midmap.get(r.get("编号"), "")
            if v:
                r["欧胜"], r["欧平"], r["欧客"] = v
                n_eu += 1
            else:
                r["欧胜"] = r["欧平"] = r["欧客"] = ""
        print(f"   欧赔补到 {n_eu} / {len(rows)} 场")

        if kh:
            old_kh = []
            if os.path.exists("凯利历史.csv"):
                with open("凯利历史.csv", encoding="utf-8-sig",
                          newline="") as f:
                    old_kh = list(csv.DictReader(f))
            bday = {r.get("编号"): r.get("业务日") for r in rows}
            newkeys = {(bday.get(n), n, hh.get("time"))
                       for n, hs in kh.items() for hh in hs}
            keep = [x for x in old_kh
                    if (x.get("业务日"), x.get("编号"), x.get("变化时间"))
                    not in newkeys]
            new_kh = []
            for r in rows:
                for hh in kh.get(r.get("编号"), []):
                    new_kh.append({
                        "抓取时间": stamp,
                        "业务日": r.get("业务日"), "编号": r.get("编号"),
                        "主队": r.get("主队"), "客队": r.get("客队"),
                        "变化时间": hh["time"], "主": hh["h"], "平": hh["d"],
                        "客": hh["a"], "返还率": hh["ret"],
                        "凯利主": hh["kh"], "凯利平": hh["kd"],
                        "凯利客": hh["ka"],
                    })
            with open("凯利历史.csv", "w", encoding="utf-8-sig",
                      newline="") as f:
                w2 = csv.DictWriter(f, fieldnames=KH_COLS,
                                    extrasaction="ignore")
                w2.writeheader()
                for x in keep + new_kh:
                    w2.writerow({c: x.get(c, "") for c in KH_COLS})
            print(f"   凯利 {len(new_kh)} 条（累计 {len(keep)+len(new_kh)}）")

            # 给 App 用的当天快照（只存当天的，文件很小）
            today = {}
            for n, hs in kh.items():
                row0 = next((r for r in rows if r.get("编号") == n), None)
                if row0 is None:
                    continue
                rs = sorted(hs, key=lambda x: str(x.get("time")), reverse=True)
                today[n] = {
                    "h": row0.get("主队", ""), "a": row0.get("客队", ""),
                    "lg": row0.get("联赛", ""), "mid": midmap.get(n, ""),
                    "rows": [{"t": x.get("time"), "oh": x.get("h"),
                              "od": x.get("d"), "oa": x.get("a"),
                              "ret": x.get("ret"), "kh": x.get("kh"),
                              "kd": x.get("kd"), "ka": x.get("ka")}
                             for x in rs],
                }
            try:
                oldj = json.load(open("凯利今日.json", encoding="utf-8"))
                if oldj.get("date") == day:
                    oldj.get("data", {}).update(today)
                    today = oldj["data"]
            except Exception:
                pass
            json.dump({"date": day, "updated": stamp, "n": len(today),
                       "data": today},
                      open("凯利今日.json", "w", encoding="utf-8"),
                      ensure_ascii=False, separators=(",", ":"))
            print(f"   凯利今日.json：{len(today)} 场")
    except Exception as e:
        print("   欧赔/凯利抓取失败：", type(e).__name__, str(e)[:80])
        for r in rows:
            r["欧胜"] = r["欧平"] = r["欧客"] = ""

    old = []
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8-sig", newline="") as f:
            old = list(csv.DictReader(f))

    key = lambda x: (str(x.get("抓取时间"))[:10], x.get("时段"), x.get("编号"))
    seen = {key(r) for r in rows}
    kept = [r for r in old if key(r) not in seen]
    allrows = kept + rows

    with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        for r in allrows:
            w.writerow({c: r.get(c, "") for c in COLS})

    print(f"{stamp}（{slot}）：抓到 {len(rows)} 场，历史累计 {len(allrows)} 行")
    for r in rows[:5]:
        print(f"  {r['编号']:<8}{r['联赛']:<6}{r['主队']} vs {r['客队']:<10}"
              f"胜平负 {r['胜']}/{r['平']}/{r['负']}　让球 {r['让球线']} "
              f"{r['让胜']}/{r['让平']}/{r['让负']}")


if __name__ == "__main__":
    main()

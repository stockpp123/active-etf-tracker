#!/usr/bin/env python3
"""資金流向百分點（成交值占比變化）基準資料。

Universe：輪動圖 32 群成分股聯集（去重，一檔多群以第一群為主要族群）。
pp ＝ 今日成交值占比 － 近 20 個交易日平均成交值占比；
占比 ＝ 個股成交值 ÷ 上市+櫃買總成交值（不含 ETF）×100%。
基準（近20日平均占比）由證交所 MI_INDEX 與櫃買上櫃日報表盤後資料建立，
19:45 滾動；盤中前端每30秒以鉅亨個股成交值與指數成交值估算今日占比。
歷史占比存於 data/FLOW.json，增量更新只抓缺少的交易日。
"""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http_json(url):
    for _ in range(4):
        out = subprocess.run(
            ["curl", "-s", "--max-time", "45", "-A", "Mozilla/5.0", url],
            capture_output=True)
        try:
            return json.loads(out.stdout.decode("utf-8", "ignore"))
        except Exception:
            continue
    raise RuntimeError(url)


def num(s):
    try:
        return float(str(s).replace(",", ""))
    except Exception:
        return 0.0


def fetch_day(ds):
    """回傳 (amt, chg, close)；ds=YYYYMMDD。無資料回傳 (None, None, None)。"""
    cache = f"/tmp/amt{ds}.json"
    amt = None
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            cached = json.load(f)
        if isinstance(cached, dict) and "amt" in cached:
            return cached["amt"], cached.get("chg", {}), cached.get("close", {})
    chg = {}
    close = {}
    if amt is None:
        tw = http_json(
            "https://www.twse.com.tw/exchangeReport/MI_INDEX"
            f"?response=json&date={ds}&type=ALLBUT0999")
        amt = {}
        for t in tw.get("tables", []):
            if "每日收盤行情" in (t.get("title") or ""):
                for r in t["data"]:
                    amt[r[0]] = num(r[4])
                    cl, diff = num(r[8]), num(r[10])
                    if cl:
                        close[r[0]] = cl
                    sign = -1 if "green" in str(r[9]) else 1
                    if cl and cl - sign * diff:
                        chg[r[0]] = round(sign * diff / (cl - sign * diff) * 100, 2)
        if not amt:
            return None, None, None
        d = f"{ds[:4]}/{ds[4:6]}/{ds[6:]}"
        tp = http_json(
            "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
            f"?date={d}&type=EW&response=json")
        for t in tp.get("tables", []):
            for r in t["data"]:
                amt[r[0]] = num(r[8])
                cl, diff = num(r[2]), num(r[3])
                if cl:
                    close[r[0]] = cl
                if cl and cl - diff:
                    chg[r[0]] = round(diff / (cl - diff) * 100, 2)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"amt": amt, "chg": chg, "close": close}, f)
    return amt, chg, close


def constituents():
    rot = load("ROTDATA.json")
    stocks = {}
    for g in rot["groups"]:
        for c in g["constituents"]:
            code, name = c[0], c[1]
            if code not in stocks:
                stocks[code] = {"code": code, "name": name,
                                "group": g["name"], "groups": [g["name"]],
                                "lastChg": c[3]}
            elif g["name"] not in stocks[code]["groups"]:
                stocks[code]["groups"].append(g["name"])
    return stocks


def main(now=None):
    now = now or datetime.now(TPE)
    stocks = constituents()
    codes = sorted(stocks)

    history = []
    try:
        history = load("FLOW.json").get("history", [])
    except Exception:
        pass
    have = {h["date"] for h in history}

    # 由近往遠補齊到 21 個交易日（最新收盤日 + 前20日）
    d = now.date()
    fetched = []
    while len(history) < 21 and (now.date() - d).days < 60:
        ds = d.strftime("%Y%m%d")
        iso = d.strftime("%Y-%m-%d")
        if d.weekday() < 5 and iso not in have:
            amt, chg, close = fetch_day(ds)
            if amt:
                total_all = sum(amt.values())
                total = sum(v for k, v in amt.items() if not k.startswith("00"))
                history.append({
                    "date": iso, "total": total, "totalAll": total_all,
                    "shares": {c: round(amt.get(c, 0) / total * 100, 4)
                               for c in codes},
                    "chg": {c: chg.get(c) for c in codes},
                    "close": {c: close.get(c) for c in codes},
                })
                fetched.append(iso)
        d -= timedelta(days=1)
    history.sort(key=lambda h: h["date"])
    history = history[-21:]
    for h in history[-6:]:
        if not h.get("close"):
            amt, chg, close = fetch_day(h["date"].replace("-", ""))
            if close:
                h["close"] = {c: close.get(c) for c in codes}
            if chg and not any(v is not None for v in h.get("chg", {}).values()):
                h["chg"] = {c: chg.get(c) for c in codes}
    if len(history) < 21:
        raise RuntimeError(f"FLOW history only {len(history)} days")

    base_days = history[-20:]          # 盤中基準：最近20個收盤日平均
    prev20 = history[-21:-1]           # 快照基準：最新收盤日的前20日
    latest = history[-1]
    ratio = sum(h["total"] / h["totalAll"] for h in base_days) / len(base_days)

    rows = []
    for c in codes:
        s = stocks[c]
        avg20 = sum(h["shares"][c] for h in base_days) / len(base_days)
        avg_prev = sum(h["shares"][c] for h in prev20) / len(prev20)
        rows.append({
            "code": c, "name": s["name"], "group": s["group"],
            "groups": s["groups"],
            "avg20": round(avg20, 4),
            "share": round(latest["shares"][c], 4),
            "prevShare": round(history[-2]["shares"][c], 4),
            "close": (latest.get("close") or {}).get(c),
            "ma5": (round(sum((h.get("close") or {})[c] for h in history[-5:]) / 5, 2)
                    if all((h.get("close") or {}).get(c) for h in history[-5:])
                    else None),
            "pp": round(latest["shares"][c] - avg_prev, 4),
            "chg": latest["chg"].get(c) if latest["chg"].get(c) is not None
                   else s["lastChg"],
        })

    flow = {
        "baseDate": latest["date"],
        "baseDays": [base_days[0]["date"], base_days[-1]["date"]],
        "method": "pp＝今日成交值占比－近20個交易日平均成交值占比；"
                  "占比＝個股成交值÷上市+櫃買總成交值（不含ETF）×100%",
        "source": "基準：證交所 MI_INDEX＋櫃買上櫃日報表盤後成交值（19:45滾動）；"
                  "盤中：鉅亨 cnyes 個股與指數成交值，每30秒估算",
        "included": len(codes),
        "denomRatio": round(ratio, 4),
        "history": history,
        "rows": rows,
    }
    save("FLOW.json", flow)
    print(f"FLOW baseDate={latest['date']} included={len(codes)} fetched={fetched}")
    return {"baseDate": latest["date"], "included": len(codes),
            "fetched": fetched}


if __name__ == "__main__":
    main()

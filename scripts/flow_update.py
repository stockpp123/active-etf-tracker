#!/usr/bin/env python3
"""資金流向百分點（成交值占比變化）基準資料。

Universe：輪動圖 33 群成分股聯集（去重，一檔多群以第一群為主要族群）。
pp ＝ 今日成交值占比 － 近 20 個交易日平均成交值占比（主欄，2026-12-28
窗口回測四種基準中 20 日最好）；另產近5日 pp（今日占比－近5日平均占比）
供「降溫進場點」判讀（20日pp>=+0.30 且上漲且5日pp在0~0.15，回測60日
勝率58.9%/超額+2.62，探索性小樣本）；
占比 ＝ 個股成交值 ÷ 上市+櫃買總成交值（不含 ETF）×100%。
基準（近20日平均占比）由證交所 MI_INDEX 與櫃買上櫃日報表盤後資料建立，
19:45 滾動；盤中前端每30秒以鉅亨個股成交值與指數成交值估算今日占比。
歷史占比存於 data/FLOW.json，增量更新只抓缺少的交易日。
保留 45 個交易日歷史（基準仍用最近 21 日），供前端算「訊號第N天」
（強勢流入/爆量連續符合天數）；另補大盤濾網（加權指數 vs MA60，
證交所 FMTQIK 每日收盤）與個股 RS（讀 STOCKRS.json），供三濾網
（大盤>MA60＋RS>100＋訊號第3天起）使用。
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


def fetch_market(base_date, prev_market=None):
    """加權指數每日收盤（證交所 FMTQIK 月資料）→ MA60 大盤濾網。
    回傳 {date, close, ma60, above, closes:[[date,close]...最近65日]}；
    抓不到回傳 prev_market（保留前值，不假造）。"""
    try:
        y, m = int(base_date[:4]), int(base_date[5:7])
        closes = {}
        for back in range(5):
            yy, mm = y, m - back
            while mm <= 0:
                mm += 12
                yy -= 1
            d = http_json("https://www.twse.com.tw/exchangeReport/FMTQIK"
                          f"?response=json&date={yy}{mm:02d}01")
            for r in d.get("data", []):
                p = str(r[0]).split("/")
                if len(p) != 3:
                    continue
                iso = f"{int(p[0]) + 1911}-{int(p[1]):02d}-{int(p[2]):02d}"
                if iso <= base_date and num(r[4]):
                    closes[iso] = num(r[4])
        series = sorted(closes.items())
        if len(series) < 60:
            return prev_market
        last60 = [v for _, v in series[-60:]]
        ma60 = sum(last60) / 60
        return {"date": series[-1][0], "close": series[-1][1],
                "ma60": round(ma60, 2), "above": series[-1][1] > ma60,
                "closes": [[d, v] for d, v in series[-65:]],
                "source": "證交所 FMTQIK 每日收盤（19:45滾動）；盤中前端以鉅亨指數估算"}
    except Exception as e:
        print(f"market MA60 fetch failed, keep previous: {e}")
        return prev_market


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

    prev_flow = {}
    try:
        prev_flow = load("FLOW.json")
    except Exception:
        pass
    history = prev_flow.get("history", [])
    have = {h["date"] for h in history}

    # 保留 45 個交易日（基準用最近21日，多出來的供訊號第N天計算）；
    # 由近往遠補缺少的交易日（含最新收盤日，滾動更新）。
    # 今日盤中（15:00前）不抓，避免把盤中半套資料當收盤。
    KEEP = 45
    d = now.date()
    fetched = []
    while (now.date() - d).days < 100:
        ds = d.strftime("%Y%m%d")
        iso = d.strftime("%Y-%m-%d")
        recent = (now.date() - d).days <= 10
        if len(history) >= KEEP and not recent:
            break
        if d.weekday() < 5 and iso not in have:
            if not (d == now.date() and now.hour < 15):
                amt, chg, close = fetch_day(ds)
                if amt:
                    total_all = sum(amt.values())
                    total = sum(v for k, v in amt.items()
                                if not k.startswith("00"))
                    history.append({
                        "date": iso, "total": total, "totalAll": total_all,
                        "shares": {c: round(amt.get(c, 0) / total * 100, 4)
                                   for c in codes},
                        "chg": {c: chg.get(c) for c in codes},
                        "close": {c: close.get(c) for c in codes},
                    })
                    have.add(iso)
                    fetched.append(iso)
        d -= timedelta(days=1)
    history.sort(key=lambda h: h["date"])
    history = history[-KEEP:]
    # universe 新增成分股時，舊 history 沒有該檔占比/漲跌/收盤，逐日回補
    # （2026-12-28 機器人群加入氣立/和大/盟立後需要；回補成功後存回
    # FLOW.json，之後的 run 不再重抓）。
    missing = [c for c in codes
               if any(c not in h.get("shares", {}) for h in history)]
    if missing:
        # 用 FinMind 個股日成交值回補（逐日抓 MI_INDEX 45 天太慢）；
        # share 分母沿用 history 已存的全市場成交值 total。
        for c in missing:
            try:
                d = http_json(
                    "https://api.finmindtrade.com/api/v4/data"
                    f"?dataset=TaiwanStockPrice&data_id={c}"
                    f"&start_date={history[0]['date']}")
                by_date = {r["date"]: r for r in d.get("data", [])}
            except Exception as e:
                print(f"FLOW backfill {c} failed: {e}")
                continue
            for h in history:
                if c in h.get("shares", {}):
                    continue
                r = by_date.get(h["date"])
                total = h.get("total")
                if r and total:
                    h.setdefault("shares", {})[c] = round(
                        (r.get("Trading_money") or 0) / total * 100, 4)
                    cl, spread = r.get("close"), r.get("spread")
                    h.setdefault("close", {})[c] = cl
                    h.setdefault("chg", {})[c] = (
                        round(spread / (cl - spread) * 100, 2)
                        if cl and spread is not None and cl - spread
                        else None)
                else:
                    h.setdefault("shares", {})[c] = 0
                    h.setdefault("chg", {})[c] = None
                    h.setdefault("close", {})[c] = None
        print(f"FLOW backfilled new constituents {missing}")
    for h in history:
        if not h.get("close") or not any(
                v is not None for v in h.get("chg", {}).values()):
            try:
                amt, chg, close = fetch_day(h["date"].replace("-", ""))
            except Exception:
                continue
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

    try:
        rs_data = load("STOCKRS.json").get("data", {})
    except Exception:
        rs_data = {}

    rows = []
    for c in codes:
        s = stocks[c]
        avg20 = sum(h["shares"].get(c, 0) for h in base_days) / len(base_days)
        avg_prev = sum(h["shares"].get(c, 0) for h in prev20) / len(prev20)
        avg5 = sum(h["shares"].get(c, 0) for h in history[-5:]) / 5
        avg_prev5 = sum(h["shares"].get(c, 0) for h in history[-6:-1]) / 5
        rows.append({
            "code": c, "name": s["name"], "group": s["group"],
            "groups": s["groups"],
            "avg20": round(avg20, 4),
            "avg5": round(avg5, 4),
            "share": round(latest["shares"].get(c, 0), 4),
            "prevShare": round(history[-2]["shares"].get(c, 0), 4),
            "close": (latest.get("close") or {}).get(c),
            "ma5": (round(sum((h.get("close") or {})[c] for h in history[-5:]) / 5, 2)
                    if all((h.get("close") or {}).get(c) for h in history[-5:])
                    else None),
            "ma20": (round(sum((h.get("close") or {})[c] for h in history[-20:]) / 20, 2)
                     if len(history) >= 20 and all(
                         (h.get("close") or {}).get(c) for h in history[-20:])
                     else None),
            "pp": round(latest["shares"].get(c, 0) - avg_prev, 4),
            "pp5": round(latest["shares"].get(c, 0) - avg_prev5, 4),
            "chg": latest["chg"].get(c) if latest["chg"].get(c) is not None
                   else s["lastChg"],
            "rs": (rs_data[c][0] if c in rs_data and rs_data[c] else None),
        })

    flow = {
        "baseDate": latest["date"],
        "baseDays": [base_days[0]["date"], base_days[-1]["date"]],
        "method": "pp＝今日成交值占比－近20個交易日平均成交值占比；"
                  "近5日pp＝今日占比－近5個交易日平均占比；"
                  "占比＝個股成交值÷上市+櫃買總成交值（不含ETF）×100%",
        "source": "基準：證交所 MI_INDEX＋櫃買上櫃日報表盤後成交值（19:45滾動）；"
                  "盤中：鉅亨 cnyes 個股與指數成交值，每30秒估算",
        "included": len(codes),
        "denomRatio": round(ratio, 4),
        "market": fetch_market(latest["date"], prev_flow.get("market")),
        "history": history,
        "rows": rows,
    }
    save("FLOW.json", flow)
    print(f"FLOW baseDate={latest['date']} included={len(codes)} fetched={fetched}")
    return {"baseDate": latest["date"], "included": len(codes),
            "fetched": fetched}


if __name__ == "__main__":
    main()

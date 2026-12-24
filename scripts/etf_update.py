#!/usr/bin/env python3
"""四檔主動式 ETF 持股揭露自動更新（19:45 full 模式呼叫）。

來源：各投信官網每日持股揭露。抓到比現有更新的揭露日才滾動：
持股股數變化推估買賣（排除申購/贖回單位數等比例變化）、
推估成交價以當日成交均價 VWAP（鉅亨成交值/成交量）計，
推估買入均價沿用既有加權平均（加碼併入、減碼不變；00982A 2026-07-03 基準）。
抓不到或揭露日未更新：保留前值並在 manifest 標明，絕不顯示 0 或假資料。
"""
import json
import os
import re
import statistics
import subprocess
import time
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
ETFS = ["00981A", "00991A", "00982A", "00985A"]


def load(name, default=None):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http(url, data=None, headers=None, timeout=30, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})},
                                         method="POST" if data is not None else "GET")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries - 1:
                time.sleep(2 * (i + 1))
    raise last


def http_json(url, payload=None, headers=None, timeout=30):
    data = json.dumps(payload).encode() if payload is not None else None
    h = {"Content-Type": "application/json"} if payload is not None else {}
    return json.loads(http(url, data=data, headers={**h, **(headers or {})}, timeout=timeout)
                      .decode("utf-8", "replace"))


def num(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


# ---------------- 各投信揭露抓取 ----------------
# 回傳 {date, aum(億), nav, units, holdings:[{code,name,shares,weight}],
#       futuresLots, futuresWeight, source}

def fetch_00985a():
    j = http_json("https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundAssets",
                  {"FundID": "00985A"})
    if j.get("StatusCode") != 0:
        raise RuntimeError(f"Nomura StatusCode={j.get('StatusCode')} {j.get('Message')}")
    data = j["Entries"]["Data"]
    fa = data["FundAsset"]
    rows = []
    for t in data.get("Table", []):
        if t.get("TableTitle") == "股票":
            rows = t.get("Rows", [])
    holdings = [{"code": r[0], "name": r[1], "shares": num(r[2]), "weight": num(r[3])}
                for r in rows if r and r[0]]
    return {"date": fa["NavDate"].replace("/", "-"),
            "aum": round(num(fa["Aum"]) / 1e8, 1) if num(fa.get("Aum")) else None,
            "nav": num(fa.get("Nav")), "units": num(fa.get("Units")),
            "holdings": holdings, "futuresLots": None, "futuresWeight": None,
            "source": "野村投信官網 GetFundAssets"}



def fetch_00981a():
    """統一 ezmoney：urllib 被 WAF 擋，改用 curl（Actions 內建），持股內嵌頁面 JSON。"""
    url = "https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=49YTW"
    import tempfile
    jar = tempfile.NamedTemporaryFile(suffix=".txt", delete=False).name
    out = subprocess.run(
        ["curl", "-sL", "--max-time", "40", "--max-redirs", "10",
         "-c", jar, "-b", jar,
         "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
         "-H", "Accept: text/html,application/xhtml+xml",
         "-H", "Accept-Language: zh-TW", url],
        capture_output=True, timeout=60)
    page = out.stdout.decode("utf-8", "replace")
    import html as _html
    assets = None
    for m in re.finditer(r'data-content="([^"]{200,})"', page):
        try:
            j = json.loads(_html.unescape(m.group(1)))
        except Exception:
            continue
        if isinstance(j, list) and j and isinstance(j[0], dict) and j[0].get("AssetCode") == "NAV":
            assets = {a["AssetCode"]: a for a in j}
            break
    if not assets or "ST" not in assets:
        raise RuntimeError(f"ezmoney parse failed (curl rc={out.returncode}, {len(page)} bytes)")
    details = assets["ST"].get("Details") or []
    holdings = [{"code": d["DetailCode"].strip(), "name": d["DetailName"].strip(),
                 "shares": num(d["Share"]), "weight": num(d["NavRate"])}
                for d in details if d.get("DetailCode")]
    date = details[0]["TranDate"][:10] if details else None
    fut = (assets.get("GD") or {}).get("Details") or []
    return {"date": date,
            "aum": round(assets["NAV"]["Value"] / 1e8, 1),
            "nav": num(assets["P_UNIT"]["Value"]),
            "units": num(assets["OUT_UNIT"]["Value"]),
            "holdings": holdings,
            "futuresLots": int(fut[0]["Share"]) if fut else None,
            "futuresWeight": num(fut[0]["NavRate"]) if fut else None,
            "source": "統一投信 ezmoney 基金頁（curl）"}


def fetch_00991a():
    """復華：GET /api/assets?fundID=ETF23&qDate=yyyy/MM/dd，往回找最新有資料日。"""
    today = datetime.now(TPE).date()
    for back in range(0, 8):
        d = today - timedelta(days=back)
        q = urllib.parse.urlencode({"fundID": "ETF23", "qDate": d.strftime("%Y/%m/%d")})
        try:
            j = http_json(f"https://www.fhtrust.com.tw/api/assets?{q}", timeout=25)
        except Exception:
            continue
        res = (j.get("result") or [None])[0]
        if not res or not res.get("detail"):
            continue
        holdings, fut_lots, fut_w = [], None, None
        for row in res["detail"]:
            if row.get("ftype") == "股票" and row.get("stockid"):
                holdings.append({"code": row["stockid"].strip(),
                                 "name": row["stockname"].strip(),
                                 "shares": num(row["qshare"]),
                                 "weight": num(row["prate_addaccint"])})
            elif row.get("ftype") == "期貨":
                fut_lots, fut_w = int(num(row["qshare"]) or 0), num(row["prate_addaccint"])
        if len(holdings) < 20:
            continue
        return {"date": res["dDate"].replace("/", "-"),
                "aum": round(num(res["pcf_FundNav"]) / 1e8, 1),
                "nav": num(res["pcf_Fundpnav"]),
                "units": num(res["pcf_FundQissue"]),
                "holdings": holdings, "futuresLots": fut_lots,
                "futuresWeight": fut_w,
                "source": "復華投信官網 /api/assets"}
    raise RuntimeError("fhtrust /api/assets no data in last 8 days")


def fetch_00982a():
    """群益：POST CFWeb/api/etf/buyback {fundId:399,date:PCF日}，date2 為揭露日。
    往後試 PCF 日取最新揭露。"""
    today = datetime.now(TPE).date()
    best = None
    for fwd in range(0, 5):
        d = today + timedelta(days=fwd)
        try:
            j = http_json("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback",
                          {"fundId": 399, "date": d.strftime("%Y/%m/%d")}, timeout=25)
        except Exception:
            continue
        data = j.get("data") or {}
        pcf, stocks = data.get("pcf") or {}, data.get("stocks") or []
        if not stocks or not pcf.get("date2"):
            continue
        cand = {"date": pcf["date2"],
                "aum": round(num(pcf["nav"]) / 1e8, 1) if num(pcf.get("nav")) else None,
                "nav": num(pcf.get("pUnit")), "units": num(pcf.get("totUnit")),
                "holdings": [{"code": s["stocNo"].strip(), "name": s["stocName"].strip(),
                              "shares": num(s["share"]), "weight": num(s["weight"])}
                             for s in stocks if s.get("stocNo")],
                "futuresLots": None, "futuresWeight": None,
                "source": "群益投信官網 CFWeb buyback API"}
        if best is None or cand["date"] > best["date"]:
            best = cand
    if best is None:
        raise RuntimeError("capitalfund buyback no data")
    return best


FETCHERS = {"00981A": fetch_00981a, "00991A": fetch_00991a,
            "00982A": fetch_00982a, "00985A": fetch_00985a}


# ---------------- 報價（收盤/VWAP/成交量） ----------------

def quotes_cnyes(codes):
    """{code:{price,prev,vol(張),vwap,date}}，含指數 t00。"""
    sym_map = {"TWS:TSE01:INDEX": "t00"}
    syms = list(sym_map) + [f"TWS:{c}:STOCK" for c in codes]
    out = {}
    for i in range(0, len(syms), 100):
        url = "https://ws.api.cnyes.com/ws/api/v1/quote/quotes/" + ",".join(syms[i:i + 100])
        data = http_json(url, timeout=20)
        for row in data.get("data", []):
            sym = row.get("0") or ""
            code = sym_map.get(sym) or (sym.split(":")[1] if sym.count(":") == 2 else None)
            price, ts = row.get("6"), row.get("200007")
            if not code or not price:
                continue
            vol = num(row.get("200013"))
            turnover = num(row.get("200067"))
            vwap = turnover / (vol * 1000) if vol and turnover else None
            dt = datetime.fromtimestamp(ts, TPE) if ts else None
            out[code] = {"price": float(price), "prev": num(row.get("21")),
                         "vol": vol, "vwap": vwap,
                         "date": dt.strftime("%Y-%m-%d") if dt else None}
    return out


def yahoo_history(sym):
    """[(date, close)] 近一年日線。"""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
           "?interval=1d&range=1y")
    d = http_json(url, timeout=20)
    res = d["chart"]["result"][0]
    ts, closes = res["timestamp"], res["indicators"]["quote"][0]["close"]
    return [(datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d"), c)
            for t, c in zip(ts, closes) if c]


# ---------------- 滾動邏輯 ----------------

def market_map():
    m = {}
    for part in load("ALLS.json")["dir"].split(";"):
        p = part.split("|")
        if len(p) >= 3:
            m[p[0]] = "上市" if p[2] == "1" else "上櫃"
    return m


def name_map():
    m = {}
    for part in load("ALLS.json")["dir"].split(";"):
        p = part.split("|")
        if len(p) >= 2:
            m[p[0]] = p[1]
    return m


def roll_etf(etf, disc, data, flow, quotes, state, names=None):
    """把一檔新揭露滾進 DATA/ETFFLOW。回傳 actions list。"""
    e = data["etfs"][etf]
    old = {h["code"]: h for h in e["holdings"]}
    new = {h["code"]: h for h in disc["holdings"]}
    # 申贖等比例調整：單位數比優先，否則共同持股股數比中位數
    scale = None
    old_units = (state.get("units") or {}).get(etf)
    if disc.get("units") and old_units:
        scale = disc["units"] / old_units
    if scale is None:
        ratios = [new[c]["shares"] / (old[c]["lots"] * 1000)
                  for c in new if c in old and old[c]["lots"] > 10]
        med = statistics.median(ratios) if ratios else 1.0
        scale = med if 0.9 < med < 1.1 else 1.0
    if abs(scale - 1) < 0.0005:
        scale = 1.0

    actions = []
    for code in sorted(set(old) | set(new)):
        old_lots = old[code]["lots"] if code in old else 0
        new_lots = new[code]["shares"] / 1000 if code in new else 0
        delta = new_lots - old_lots * scale
        # 整張為主：小於 0.5 張視為申贖/零股噪音（新進/出清除外）
        if code in old and code in new and abs(delta) < 0.5:
            continue
        if code not in old and new_lots < 0.5:
            continue
        delta_r = round(delta, 3) if abs(delta % 1) > 0.001 else int(round(delta))
        if delta_r == 0:
            continue
        q = quotes.get(code) or {}
        price = q.get("vwap") or q.get("price") or (old[code]["close"] if code in old else None)
        amount = int(round(delta_r * price / 10)) if price else 0  # 萬元
        kind = ("new" if code not in old else "exit" if code not in new
                else "add" if delta_r > 0 else "reduce")
        actions.append({"code": code,
                        "name": (old.get(code) or {}).get("name")
                                or (names or {}).get(code)
                                or (new.get(code) or {})["name"],
                        "kind": kind, "delta": delta_r,
                        "price": round(price, 1) if price else None,
                        "amount": amount,
                        "after": round(new_lots, 3) if new_lots % 1 else int(new_lots),
                        "weight": new[code]["weight"] if code in new else None})
    actions.sort(key=lambda a: -abs(a["amount"]))

    # 持股與推估均價
    holdings = []
    for code, h in new.items():
        lots = h["shares"] / 1000
        o = old.get(code)
        act = next((a for a in actions if a["code"] == code), None)
        avg = o["avg"] if o else None
        buy_lots = o["buyLots"] if o else 0
        sell_lots = o["sellLots"] if o else 0
        last_buy_date = o["lastBuyDate"] if o else None
        last_buy_price = o["lastBuyPrice"] if o else None
        if act and act["delta"] > 0 and act["price"]:
            if avg is not None and buy_lots:
                avg = (avg * buy_lots + act["price"] * act["delta"]) / (buy_lots + act["delta"])
            elif avg is None:
                avg = act["price"]
            buy_lots = round(buy_lots + act["delta"], 3)
            last_buy_date, last_buy_price = disc["date"], act["price"]
        elif act and act["delta"] < 0:
            sell_lots = round(sell_lots - act["delta"], 3)
        q = quotes.get(code) or {}
        close = q.get("price") if q.get("date") == disc["date"] else (o["close"] if o else q.get("price"))
        holdings.append({
            "code": code,
            "name": (o or {}).get("name") or (names or {}).get(code) or h["name"],
            "lots": round(lots, 3) if lots % 1 else int(lots),
            "weight": h["weight"], "close": close,
            "avg": round(avg, 1) if avg else None,
            "vsAvg": round((close / avg - 1) * 100, 1) if close and avg else None,
            "buyLots": buy_lots, "sellLots": sell_lots,
            "lastBuyDate": last_buy_date, "lastBuyPrice": last_buy_price})
    holdings.sort(key=lambda x: -(x["weight"] or 0))

    buy_amt = sum(a["amount"] for a in actions if a["amount"] > 0)
    sell_amt = sum(a["amount"] for a in actions if a["amount"] < 0)
    e["holdings"] = holdings
    e["summary"].update({"date": disc["date"], "aum": disc["aum"], "nav": disc["nav"],
                         "holdingsCount": len(holdings),
                         "buyAmount": buy_amt, "sellAmount": sell_amt,
                         "futuresLots": disc.get("futuresLots"),
                         "futuresWeight": disc.get("futuresWeight")})
    if actions:
        e["actionDays"] = ([{"date": disc["date"], "buy": buy_amt, "sell": sell_amt,
                             "actions": actions}]
                           + [d for d in e["actionDays"] if d["date"] != disc["date"]])[:15]
    # ETFFLOW 滾動 60 個揭露日
    f = flow[etf]
    if disc["date"] not in f["dates"]:
        f["dates"] = (f["dates"] + [disc["date"]])[-60:]
        shift = 1 if len(f["dates"]) == 60 else 0
        idx = len(f["dates"]) - 1
        for code in list(f["s"]):
            ev = [[i - shift, d, a] for i, d, a in f["s"][code] if i - shift >= 0]
            if ev:
                f["s"][code] = ev
            else:
                del f["s"][code]
        for a in actions:
            f["s"].setdefault(a["code"], []).append([idx, a["delta"], a["amount"]])
    if disc.get("units"):
        state.setdefault("units", {})[etf] = disc["units"]
    return actions


def recompute_derived(data, flow, quotes, mmap):
    """flows / scopes / weekly / windows / common 重算。"""
    names = {}
    for etf in ETFS:
        for h in data["etfs"][etf]["holdings"]:
            names[h["code"]] = h["name"]
    for etf in ETFS:
        for d in data["etfs"][etf]["actionDays"]:
            for a in d["actions"]:
                names.setdefault(a["code"], a["name"])

    # flows
    flows = []
    for etf in ETFS:
        e, s = data["etfs"][etf], data["etfs"][etf]["summary"]
        old_flow = next((x for x in data["flows"] if x["etf"] == etf), {})
        bars = old_flow.get("bars", [])
        if old_flow.get("date") != s["date"]:
            bars = (bars + [round((s["buyAmount"] + s["sellAmount"]) / 1e4, 2)])[-20:]
        streak_dir, streak_days = 0, 0
        for b in reversed(bars):
            d = 1 if b > 0 else -1 if b < 0 else 0
            if d == 0:
                break
            if streak_dir == 0:
                streak_dir, streak_days = d, 1
            elif d == streak_dir:
                streak_days += 1
            else:
                break
        flows.append({"etf": etf, "name": s["name"], "date": s["date"],
                      "net": round((s["buyAmount"] + s["sellAmount"]) / 1e4, 2),
                      "streakDir": streak_dir, "streakDays": streak_days,
                      "cum20": round(sum(bars), 2),
                      "buyDays20": sum(1 for b in bars if b > 0),
                      "sellDays20": sum(1 for b in bars if b < 0),
                      "aum": s["aum"], "nav": s["nav"],
                      "holdingsCount": s["holdingsCount"], "bars": bars})
    data["flows"] = flows
    data["totalNet"] = round(sum(f["net"] for f in flows), 2)
    data["date"] = max(data["etfs"][e]["summary"]["date"] for e in ETFS)

    def avg_of(code, etf=None):
        num_ = den = 0
        for k in ([etf] if etf else ETFS):
            for h in data["etfs"][k]["holdings"]:
                if h["code"] == code and h["avg"] and h["buyLots"]:
                    num_ += h["avg"] * h["buyLots"]
                    den += h["buyLots"]
        return round(num_ / den, 1) if den else None

    def events(etf, ndays):
        f = flow[etf]
        out = {}
        for code, evs in f["s"].items():
            sel = [e for e in evs if e[0] >= len(f["dates"]) - ndays]
            if sel:
                out[code] = sel
        return out

    def scope_item(code, per, amount, etf=None):
        q = quotes.get(code) or {}
        close = q.get("price")
        if close is None:
            for k in ETFS:
                h = next((x for x in data["etfs"][k]["holdings"] if x["code"] == code), None)
                if h:
                    close = h["close"]
                    break
        chg = round((close / q["prev"] - 1) * 100, 2) if close and q.get("prev") else None
        vol = q.get("vol")
        delta = sum(per)
        ratio = round(abs(delta) / vol * 100, 2) if vol else None
        # cum15 / streak（四檔合計或單檔）
        cum15 = streak = 0
        for k in ([etf] if etf else ETFS):
            for evs in [flow[k]["s"].get(code, [])]:
                cum15 += sum(e[1] for e in evs if e[0] >= len(flow[k]["dates"]) - 15)
        # streak：自最新揭露日往回同方向連續日數（單檔或合計）
        daily = {}
        for k in ([etf] if etf else ETFS):
            for i, d, a in flow[k]["s"].get(code, []):
                daily[flow[k]["dates"][i]] = daily.get(flow[k]["dates"][i], 0) + d
        sign = 1 if delta > 0 else -1 if delta < 0 else 0
        for date in sorted(daily, reverse=True):
            v = daily[date]
            if (v > 0) == (sign > 0) and v != 0:
                streak += 1
            else:
                break
        score = int(round(min(25, ratio or 0) / 25 * 70 + min(5, streak) * 6))
        avg = avg_of(code, etf)
        weight = None
        if etf:
            h = next((x for x in data["etfs"][etf]["holdings"] if x["code"] == code), None)
            weight = h["weight"] if h else None
        badge = "add" if delta > 0 else "reduce"
        return {"code": code, "name": names.get(code, code),
                "market": mmap.get(code, "上市"), "badge": badge, "score": score,
                "close": close, "chg": chg, "deltaLots": delta, "ratio": ratio,
                "vol": vol, "cum15": cum15, "streak": streak, "per": per,
                "avg": avg,
                "vsAvg": round((close / avg - 1) * 100, 2) if close and avg else None,
                "amount": amount, "weight": weight}

    # scopes：各檔最新揭露日動作 + 四檔合計（各檔最新日）
    scopes = {}
    all_per, all_amt = {}, {}
    for i, etf in enumerate(ETFS):
        days = data["etfs"][etf]["actionDays"]
        day = days[0] if days and days[0]["date"] == data["etfs"][etf]["summary"]["date"] else {"actions": []}
        items = []
        for a in day["actions"]:
            per = [0, 0, 0, 0]
            per[i] = a["delta"]
            it = scope_item(a["code"], per, a["amount"], etf)
            it["badge"] = a["kind"]
            items.append(it)
            all_per.setdefault(a["code"], [0, 0, 0, 0])[i] = a["delta"]
            all_amt[a["code"]] = all_amt.get(a["code"], 0) + a["amount"]
        scopes[etf] = sorted(items, key=lambda x: -abs(x["amount"]))
    scopes["ALL"] = sorted((scope_item(c, p, all_amt[c]) for c, p in all_per.items()),
                           key=lambda x: -abs(x["amount"]))
    data["scopes"] = scopes

    # weekly：近5個揭露日四檔合計
    wk_per, wk_amt = {}, {}
    for i, etf in enumerate(ETFS):
        for code, evs in events(etf, 5).items():
            wk_per.setdefault(code, [0, 0, 0, 0])[i] = sum(e[1] for e in evs)
            wk_amt[code] = wk_amt.get(code, 0) + sum(e[2] for e in evs)
    weekly = []
    for c, p in wk_per.items():
        if sum(p) == 0:
            continue
        it = scope_item(c, p, wk_amt[c])
        it["ratio"] = None
        dirs = [1 if x > 0 else -1 for x in p if x]
        if len(dirs) >= 2 and len(set(dirs)) == 1:
            it["badge"] = "commonBuy" if dirs[0] > 0 else "commonSell"
        weekly.append(it)
    data["weekly"] = sorted(weekly, key=lambda x: -abs(x["amount"]))[:46]

    # windows：5/10/20/60
    windows = {}
    for etf in ETFS:
        windows[etf] = {}
        held = {h["code"]: h for h in data["etfs"][etf]["holdings"]}
        for w in (5, 10, 20, 60):
            rows = []
            for code, evs in events(etf, w).items():
                net_lots = sum(e[1] for e in evs)
                net_amt = sum(e[2] for e in evs)
                if net_lots == 0:
                    continue
                q = quotes.get(code) or {}
                close = q.get("price") or (held[code]["close"] if code in held else None)
                avg_price = round(abs(net_amt) * 10 / abs(net_lots), 1) if net_lots else None
                rows.append({"code": code, "name": names.get(code, code),
                             "netLots": net_lots, "netAmt": net_amt,
                             "avgPrice": avg_price, "close": close,
                             "vsAvg": (round((close / avg_price - 1) * 100, 1)
                                       if close and avg_price and net_lots > 0 else None),
                             "days": len(evs),
                             "weight": held[code]["weight"] if code in held else None})
            windows[etf][str(w)] = {
                "buys": sorted([r for r in rows if r["netLots"] > 0],
                               key=lambda r: -r["netAmt"])[:10],
                "sells": sorted([r for r in rows if r["netLots"] < 0],
                                key=lambda r: r["netAmt"])[:10]}
    data["windows"] = windows

    # common：近30天兩家以上同方向
    for key, sign in (("commonBuys", 1), ("commonSells", -1)):
        agg = {}
        for etf in ETFS:
            for code, evs in events(etf, 30).items():
                lots = sum(e[1] for e in evs)
                if lots * sign <= 0:
                    continue
                a = agg.setdefault(code, {"code": code, "name": names.get(code, code),
                                          "etfs": [], "totalLots": 0, "totalAmount": 0,
                                          "lastDate": ""})
                a["etfs"].append(etf)
                a["totalLots"] += lots
                a["totalAmount"] += sum(e[2] for e in evs)
                a["lastDate"] = max(a["lastDate"], flow[etf]["dates"][max(e[0] for e in evs)])
        data[key] = sorted((a for a in agg.values() if len(a["etfs"]) >= 2),
                           key=lambda a: -abs(a["totalAmount"]))[:8]


def update_perf(data, perf, quotes, state):
    """PERF：規模/淨值取揭露；市價/單日取鉅亨收盤；近一週/YTD 以儲存的
    收盤序列與還原基準滾動（基準由 2026-12-23 快照反推，YTD 為還原報酬）。"""
    ps = state.setdefault("perf", {})
    # 種子：以快照 asOf 反推 YTD 還原基準與一週前收盤
    for it in perf["items"]:
        etf = it["etf"]
        if etf not in ps:
            ps[etf] = {
                "ytdBase": it["price"] / (1 + it["ytd"] / 100) if it.get("ytd") is not None else None,
                "closes": [[perf["asOf"], it["price"]]],
                "weekAgo": it["price"] / (1 + it["week"] / 100) if it.get("week") is not None else None,
            }
    if "market" not in ps and data.get("index"):
        ps["market"] = {"ytdBase": data["index"]["close"] / (1 + perf["marketYtd"] / 100)}
    items = []
    orig_asof = perf.get("asOf", "")
    for it in perf["items"]:
        etf = it["etf"]
        s = data["etfs"][etf]["summary"]
        it = dict(it)
        it["aum"] = round(s["aum"]) if s["aum"] else None
        it["nav"] = s["nav"]
        q = quotes.get(etf)
        if q and q.get("date") and q["date"] > orig_asof:
            price = round(q["price"], 2)
            it["price"] = price
            if q.get("prev"):
                it["day"] = round((q["price"] / q["prev"] - 1) * 100, 2)
            closes = [c for c in ps[etf]["closes"] if c[0] != q["date"]]
            closes.append([q["date"], price])
            ps[etf]["closes"] = closes[-10:]
            ref = closes[-6][1] if len(closes) >= 6 else ps[etf].get("weekAgo")
            if ref:
                it["week"] = round((price / ref - 1) * 100, 2)
            if ps[etf].get("ytdBase"):
                it["ytd"] = round((price / ps[etf]["ytdBase"] - 1) * 100, 2)
            perf["asOf"] = q["date"]
            perf["ytdAsOf"] = q["date"]
        items.append(it)
    perf["items"] = items
    q = quotes.get("t00")
    if q and ps.get("market", {}).get("ytdBase"):
        perf["marketYtd"] = round((q["price"] / ps["market"]["ytdBase"] - 1) * 100, 2)
    return perf

def combined_weights(data):
    """{code:{name,weight(四檔權重加總 pp),per:{etf:weight}}}"""
    out = {}
    for etf in ETFS:
        for h in data["etfs"][etf]["holdings"]:
            r = out.setdefault(h["code"], {"code": h["code"], "name": h["name"],
                                           "weight": 0.0, "per": {}})
            r["weight"] += h["weight"] or 0
            r["per"][etf] = h["weight"]
    return out


def sector_map():
    m = {}
    try:
        rot = load("ROTDATA.json")
        for g in rot.get("groups", []):
            name = re.sub(r"\(.*\)$", "", g["name"])
            for c in g.get("constituents", []):
                m.setdefault(c[0], name)
    except Exception:
        pass
    return m


def save_weightchg(prev, data, quotes, prev_dates):
    cur = combined_weights(data)
    sectors = sector_map()
    rows = []
    for code in set(prev) | set(cur):
        w = cur.get(code, {}).get("weight", 0.0)
        pw = prev.get(code, {}).get("weight", 0.0)
        q = quotes.get(code) or {}
        chg = round((q["price"] / q["prev"] - 1) * 100, 2) if q.get("price") and q.get("prev") else None
        rows.append({"code": code,
                     "name": (cur.get(code) or prev.get(code))["name"],
                     "sector": sectors.get(code, ""),
                     "weight": round(w, 4), "prevWeight": round(pw, 4),
                     "pp": round(w - pw, 4), "chg": chg})
    rows.sort(key=lambda r: -r["pp"])
    save("WEIGHTCHG.json", {
        "date": data["date"], "prevDates": prev_dates,
        "dates": {e: data["etfs"][e]["summary"]["date"] for e in ETFS},
        "method": "四檔 ETF 各自持股權重加總（pp），最新揭露 vs 前一揭露",
        "rows": rows})


def main(now=None):
    now = now or datetime.now(TPE)
    data, flow, perf = load("DATA.json"), load("ETFFLOW.json"), load("PERF.json")
    state = load("ETFSTATE.json", {"units": {}, "fetch": {}})
    mmap = market_map()
    results = {}
    discs = {}
    for etf in ETFS:
        fn = FETCHERS.get(etf)
        if not fn:
            results[etf] = {"ok": False, "error": "fetcher not implemented"}
            continue
        try:
            disc = fn()
            discs[etf] = disc
            results[etf] = {"ok": True, "date": disc["date"], "source": disc["source"],
                            "holdings": len(disc["holdings"])}
        except Exception as e:  # noqa: BLE001
            results[etf] = {"ok": False, "error": str(e)[:200]}
            print(f"ETF {etf} fetch failed:", e)
    # 報價：全部持股+動作代號
    codes = set(ETFS)
    for etf in ETFS:
        codes |= {h["code"] for h in data["etfs"][etf]["holdings"]}
        if etf in discs:
            codes |= {h["code"] for h in discs[etf]["holdings"]}
    try:
        quotes = quotes_cnyes(sorted(codes))
    except Exception as e:  # noqa: BLE001
        print("ETF quotes failed:", e)
        quotes = {}
    prev_weights = combined_weights(data)
    prev_dates = {e: data["etfs"][e]["summary"]["date"] for e in ETFS}
    changed = []
    filled = False
    for etf in ETFS:
        disc = discs.get(etf)
        cur = data["etfs"][etf]["summary"]["date"]
        if disc and disc["date"] > cur and len(disc["holdings"]) >= 20:
            acts = roll_etf(etf, disc, data, flow, quotes, state, name_map())
            changed.append(etf)
            results[etf]["rolled"] = True
            results[etf]["actions"] = len(acts)
            print(f"ETF {etf} rolled {cur} -> {disc['date']} actions={len(acts)}")
        elif disc:
            results[etf]["rolled"] = False
            # 同揭露日但快照缺規模/淨值（如 00982A 曾 503）：補值，不動持股
            summ = data["etfs"][etf]["summary"]
            if disc["date"] == cur and (summ.get("aum") is None or summ.get("nav") is None):
                summ["aum"], summ["nav"] = disc["aum"], disc["nav"]
                filled = True
                print(f"ETF {etf} filled aum/nav for {cur}")
            if disc.get("units"):
                state.setdefault("units", {})[etf] = disc["units"]
            print(f"ETF {etf} disclosure {disc['date']} not newer than {cur}; keep")
    if changed:
        recompute_derived(data, flow, quotes, mmap)
        if "t00" in quotes and quotes["t00"].get("prev"):
            q = quotes["t00"]
            data["index"] = {"close": q["price"],
                             "change": round(q["price"] - q["prev"], 2),
                             "pct": round((q["price"] / q["prev"] - 1) * 100, 4)}
        perf = update_perf(data, perf, quotes, state)
        save("DATA.json", data)
        save("ETFFLOW.json", flow)
        save("PERF.json", perf)
        save_weightchg(prev_weights, data, quotes, prev_dates)
    elif filled:
        save("DATA.json", data)
    state["fetch"] = results
    state["checkedAt"] = now.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    save("ETFSTATE.json", state)
    return results, changed


if __name__ == "__main__":
    print(main())

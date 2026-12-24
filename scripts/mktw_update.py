#!/usr/bin/env python3
"""全市場市值權重變化（佔大盤比重）基準資料，19:45 full 模式呼叫。

Universe：全上市+上櫃普通股（證交所/櫃買公司基本資料清單）。
股數：證交所 OpenAPI t187ap03_L「已發行普通股數或TDR原股發行股數」、
櫃買 OpenAPI mopsfin_t187ap03_O「IssueShares」，出表日期標明。
前日收盤基準：鉅亨報價昨收（盤後跑時即當日收盤滾為次日基準）。
權重＝個股市值÷全市場總市值；pp＝盤中/收盤權重 vs 前一交易日收盤權重。
前端每60秒抓鉅亨盤中價分批重算；本檔同時存一份後端快照 rows 供 fallback。
抓不到股數/報價的股票列入 excluded 並在頁面標示，絕不假造。
"""
import json
import os
import re
import subprocess
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "zh-TW"}

INDUSTRY = {
    "01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織纖維",
    "05": "電機機械", "06": "電器電纜", "08": "玻璃陶瓷", "09": "造紙",
    "10": "鋼鐵", "11": "橡膠", "12": "汽車", "14": "建材營造",
    "15": "航運", "16": "觀光餐旅", "17": "金融保險", "18": "貿易百貨",
    "20": "其他", "21": "化學", "22": "生技醫療", "23": "油電燃氣",
    "24": "半導體", "25": "電腦及週邊", "26": "光電", "27": "通信網路",
    "28": "電子零組件", "29": "電子通路", "30": "資訊服務",
    "31": "其他電子", "32": "文化創意", "33": "農業科技",
    "34": "電子商務", "35": "綠能環保", "36": "數位雲端",
    "37": "運動休閒", "38": "居家生活", "80": "管理股票",
}


def load(name, default=None):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http_json(url, timeout=60):
    """urllib 優先，失敗改 curl（櫃買偶有逾時/TLS 問題）。"""
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        out = subprocess.run(
            ["curl", "-sL", "--max-time", str(timeout),
             "-A", UA["User-Agent"], url],
            capture_output=True, timeout=timeout + 10)
        return json.loads(out.stdout.decode("utf-8", "replace"))


def roc_date(s):
    s = str(s or "").strip()
    if len(s) == 7 and s.isdigit():
        return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:7]}"
    return s or None


def sector_map():
    m = {}
    rot = load("ROTDATA.json") or {}
    for g in rot.get("groups", []):
        name = re.sub(r"\(.*\)$", "", g["name"])
        for c in g.get("constituents", []):
            m.setdefault(c[0], name)
    return m


def fetch_companies():
    """回傳 (stocks, shares_date, excluded)。stocks: dict code->info"""
    stocks, excluded, dates = {}, [], []
    # 上市
    twse = http_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L")
    for r in twse:
        code = str(r.get("公司代號") or "").strip()
        shares = r.get("已發行普通股數或TDR原股發行股數")
        dates.append(roc_date(r.get("出表日期")))
        try:
            shares = int(float(str(shares).replace(",", "")))
        except (TypeError, ValueError):
            shares = 0
        if not code or shares <= 0:
            excluded.append({"code": code, "name": r.get("公司簡稱") or "",
                             "reason": "股數未取得"})
            continue
        stocks[code] = {"code": code, "name": (r.get("公司簡稱") or "").strip(),
                        "market": "上市",
                        "industry": INDUSTRY.get(str(r.get("產業別") or "").zfill(2), "其他"),
                        "shares": shares}
    # 上櫃
    tpex = http_json("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O")
    for r in tpex:
        code = str(r.get("SecuritiesCompanyCode") or "").strip()
        dates.append(roc_date(r.get("Date")))
        try:
            shares = int(float(str(r.get("IssueShares")).replace(",", "")))
        except (TypeError, ValueError):
            shares = 0
        if not code or shares <= 0:
            excluded.append({"code": code,
                             "name": r.get("CompanyAbbreviation") or "",
                             "reason": "股數未取得"})
            continue
        if code in stocks:
            continue
        stocks[code] = {"code": code,
                        "name": (r.get("CompanyAbbreviation") or "").strip(),
                        "market": "上櫃",
                        "industry": INDUSTRY.get(
                            str(r.get("SecuritiesIndustryCode") or "").zfill(2), "其他"),
                        "shares": shares}
    shares_date = max([d for d in dates if d], default=None)
    return stocks, shares_date, excluded


def quotes_cnyes(codes):
    codes = sorted(set(codes))
    batches = [codes[i:i + 100] for i in range(0, len(codes), 100)]

    def one(b):
        url = ("https://ws.api.cnyes.com/ws/api/v1/quote/quotes/"
               + ",".join(f"TWS:{x}:STOCK" for x in b))
        try:
            return http_json(url, timeout=25).get("data", [])
        except Exception as e:  # noqa: BLE001
            print("MKTW cnyes batch failed:", e)
            return []

    out = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for rows in ex.map(one, batches):
            for row in rows:
                sym = row.get("0") or ""
                code = sym.split(":")[1] if sym.count(":") == 2 else None
                if not code or not (row.get("6") or row.get("21")):
                    continue
                ts = row.get("200007")
                out[code] = {
                    # 今日未成交（無現價）以昨收計，chg 標 None
                    "price": float(row["6"]) if row.get("6")
                    else float(row["21"]),
                    "noTrade": not row.get("6"),
                    "prev": float(row["21"]) if row.get("21") else None,
                    "chg": float(row["56"]) if row.get("56") is not None else None,
                    "ts": ts,
                    "date": datetime.fromtimestamp(ts, TPE).strftime("%Y-%m-%d")
                    if ts else None,
                }
    return out


def compute_rows(stocks, quotes, sectors):
    """權重 pp：現價市值權重 vs 昨收市值權重（分母各為全市場總市值）。"""
    usable = []
    for code, s in stocks.items():
        q = quotes.get(code)
        if q and q["price"] and q["prev"]:
            usable.append((s, q))
    tot = sum(s["shares"] * q["price"] for s, q in usable)
    tot_prev = sum(s["shares"] * q["prev"] for s, q in usable)
    rows = []
    for s, q in usable:
        w = s["shares"] * q["price"] / tot * 100
        wp = s["shares"] * q["prev"] / tot_prev * 100
        rows.append({"code": s["code"], "name": s["name"],
                     "sector": sectors.get(s["code"], s["industry"]),
                     "weight": round(w, 4), "prevWeight": round(wp, 4),
                     "pp": round(w - wp, 4),
                     "chg": None if q.get("noTrade")
                     else round(q["chg"], 2) if q["chg"] is not None
                     else round((q["price"] / q["prev"] - 1) * 100, 2)})
    rows.sort(key=lambda x: -x["pp"])
    return rows, tot, tot_prev


def main(now=None):
    now = now or datetime.now(TPE)
    stocks, shares_date, excluded = fetch_companies()
    sectors = sector_map()
    quotes = quotes_cnyes(stocks.keys())
    rows, tot, tot_prev = compute_rows(stocks, quotes, sectors)
    covered = {r["code"] for r in rows}
    for code, s in stocks.items():
        if code not in covered:
            excluded.append({"code": code, "name": s["name"],
                             "reason": "報價未取得"})
    qdates = [q["date"] for q in quotes.values() if q["date"]]
    qts = [q["ts"] for q in quotes.values() if q["ts"]]
    quote_date = max(qdates) if qdates else None
    quote_time = (datetime.fromtimestamp(max(qts), TPE)
                  .strftime("%Y-%m-%d %H:%M:%S") if qts else None)
    # 基準日＝前一交易日（報價昨收所屬日）；盤後跑時昨收即當日收盤，
    # 前端次日以鉅亨昨收為準，本檔 prevClose 僅供 fallback 顯示。
    stock_list = []
    for code in sorted(covered):
        s, q = stocks[code], quotes[code]
        stock_list.append([code, s["name"], s["market"],
                           sectors.get(code, s["industry"]),
                           s["shares"], q["prev"]])
    save("MKTW.json", {
        "sharesDate": shares_date,
        "quoteDate": quote_date,
        "quoteTime": quote_time,
        "source": "股數：證交所OpenAPI t187ap03_L＋櫃買OpenAPI "
                  "mopsfin_t187ap03_O；報價：鉅亨 cnyes",
        "method": "全市場市值權重（佔大盤比重）：權重＝個股市值"
                  "（發行股數×股價）÷全上市櫃普通股總市值×100%，"
                  "pp＝現價權重－前一交易日收盤權重",
        "included": len(rows),
        "noTrade": sum(1 for q in quotes.values() if q.get("noTrade")),
        "excluded": excluded,
        "totalMktCap": round(tot / 1e8),        # 億
        "prevTotalMktCap": round(tot_prev / 1e8),
        "stocks": stock_list,   # [code,name,market,sector,shares,prevClose]
        "rows": rows,           # 後端快照（fallback），前端盤中即時重算
    })
    print(f"MKTW included={len(rows)} excluded={len(excluded)} "
          f"sharesDate={shares_date} quote={quote_time} "
          f"totalMktCap={tot/1e8:,.0f}億")
    for probe in ("2330", "7765"):
        r = next((x for x in rows if x["code"] == probe), None)
        rank = next((i + 1 for i, x in enumerate(rows)
                     if x["code"] == probe), None)
        print("MKTW probe", probe, "rank", rank, r)
    print("MKTW top5", [(r["code"], r["name"], r["pp"]) for r in rows[:5]])
    print("MKTW bottom5", [(r["code"], r["name"], r["pp"]) for r in rows[-5:]])
    return {"included": len(rows), "excluded": len(excluded),
            "sharesDate": shares_date, "quoteTime": quote_time}


if __name__ == "__main__":
    main()

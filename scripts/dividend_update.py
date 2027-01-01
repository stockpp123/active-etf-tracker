"""歷年配息（除權息）彙總：證交所 TWT49U + 櫃買 exDailyQ，近10年。
輸出 data/DIV.json：{date, years:[...], data:{code:[[cash,stock,total,yieldPct],...]}}
cash/stock 為該除息年度合計（元/股）；上市權息同日者官方表只給權值+息值合計，
cash/stock 記 null、total 記合計，不假拆。yieldPct=各次現金股利/除息前收盤合計(% )，
現金不明時 null。上市純權：股票股利由參考價推算 stock=10*(前收/參考價-1)。"""
import json, os, time
from datetime import datetime, timedelta, timezone

import requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "data")
H = {"User-Agent": "Mozilla/5.0"}
YEARS = 10


def num(x):
    try:
        return float(str(x).replace(",", ""))
    except Exception:
        return None


def fetch_twse(year):
    r = requests.get("https://www.twse.com.tw/rwd/zh/exRight/TWT49U",
                     params={"startDate": f"{year}0101", "endDate": f"{year}1231",
                             "response": "json"}, headers=H, timeout=60)
    r.raise_for_status()
    out = []
    for row in r.json().get("data", []):
        # 資料日期,代號,名稱,前收,參考價,權值+息值,權/息,...
        code, prev, ref, val, kind = row[1], num(row[3]), num(row[4]), num(row[5]), row[6]
        if val is None or not prev:
            continue
        if kind == "息":
            cash, stock = val, 0.0
        elif kind == "權":
            cash = 0.0
            stock = 10 * (prev / ref - 1) if ref else None
        else:  # 權息：不假拆
            cash = stock = None
        out.append((code, cash, stock, val, prev))
    return out


def fetch_tpex(year):
    r = requests.get("https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ",
                     params={"startDate": f"{year}/01/01", "endDate": f"{year}/12/31"},
                     headers=H, timeout=60)
    r.raise_for_status()
    tbl = r.json()["tables"][0]
    ci = {f: i for i, f in enumerate(tbl["fields"])}
    out = []
    for row in tbl.get("data", []):
        code = row[ci["代號"]].strip()
        prev = num(row[ci["除權息前收盤價"]])
        cash = num(row[ci["現金股利"]]) or 0.0
        shares = num(row[ci["每仟股無償配股"]]) or 0.0
        stock = shares / 100.0  # 每仟股配股股數 -> 元/股（面額10）
        total = num(row[ci["權值+息值"]])
        if prev is None:
            continue
        out.append((code, cash, stock, total, prev))
    return out


def main(now=None):
    now = now or datetime.now(timezone(timedelta(hours=8)))
    years = list(range(now.year - YEARS + 1, now.year + 1))
    agg = {}  # code -> year -> [cash, stock, total, yield, cash_unknown]
    for y in years:
        rows = []
        for fn in (fetch_twse, fetch_tpex):
            for attempt in range(3):
                try:
                    rows += fn(y)
                    break
                except Exception as e:
                    if attempt == 2:
                        raise
                    time.sleep(3)
            time.sleep(0.3)
        for code, cash, stock, total, prev in rows:
            a = agg.setdefault(code, {}).setdefault(y, [0.0, 0.0, 0.0, 0.0, False])
            if cash is None:
                a[4] = True
            else:
                a[0] += cash
                a[3] += cash / prev * 100
            if stock is not None:
                a[1] += stock
            if total is not None:
                a[2] += total
        print("dividend", y, len(rows))
    data = {}
    for code, by_year in agg.items():
        row = []
        for y in years:
            a = by_year.get(y)
            if not a:
                row.append(None)
            else:
                row.append([None if a[4] else round(a[0], 4),
                            None if a[4] else round(a[1], 4),
                            round(a[2], 4),
                            None if a[4] else round(a[3], 2)])
        if any(row):
            data[code] = row
    obj = {"date": now.strftime("%Y-%m-%d"), "years": years, "data": data,
           "source": "證交所除權除息計算結果表 TWT49U＋櫃買除權息彙總 exDailyQ，依除息年度彙總"}
    with open(os.path.join(DATA, "DIV.json"), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    print("DIV codes", len(data), "years", years)
    return {"date": obj["date"], "codes": len(data)}


if __name__ == "__main__":
    main()

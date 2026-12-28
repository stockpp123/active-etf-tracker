"""加權/櫃買指數月K+週K資料（data/MONTHK.json），19:45 full 模式滾動。

來源 FinMind TaiwanStockPrice 指數日線（TAIEX/TPEx，2015 年起，匿名額度足夠每日 2 次）。
月K rows: [YYYY-MM, open, high, low, close]；週K weekly: [該週週一 YYYY-MM-DD, o, h, l, c]，
未完月/未完週以最新收盤為準（前端實心無標籤比照既有月K）。抓不到保留前值。
"""
import json
import os
import urllib.request
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDICES = [("taiex", "加權指數", "TAIEX"), ("otc", "櫃買指數", "TPEx")]


def fetch_daily(data_id):
    url = ("https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPrice"
           f"&data_id={data_id}&start_date=2015-01-01")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rows = json.load(r)["data"]
    rows = [x for x in rows if x.get("open") and x.get("close")]
    rows.sort(key=lambda x: x["date"])
    return rows


def aggregate(daily, keyfn):
    out, cur_key, cur = [], None, None
    for x in daily:
        k = keyfn(x["date"])
        if k != cur_key:
            if cur:
                out.append(cur)
            cur_key = k
            cur = [k, x["open"], x["max"], x["min"], x["close"]]
        else:
            cur[2] = max(cur[2], x["max"])
            cur[3] = min(cur[3], x["min"])
            cur[4] = x["close"]
    if cur:
        out.append(cur)
    return [[r[0]] + [round(v, 2) for v in r[1:]] for r in out]


def monday(iso):
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


def main(now=None):
    result = {"asOf": None}
    for key, name, data_id in INDICES:
        daily = fetch_daily(data_id)
        if len(daily) < 1000:
            raise RuntimeError(f"{data_id} daily rows too few: {len(daily)}")
        result[key] = {
            "name": name,
            "rows": aggregate(daily, lambda d: d[:7]),
            "weekly": aggregate(daily, monday),
        }
        result["asOf"] = max(result["asOf"] or "", daily[-1]["date"])
    path = os.path.join(ROOT, "data", "MONTHK.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    info = {"asOf": result["asOf"],
            "months": len(result["taiex"]["rows"]),
            "weeks": len(result["taiex"]["weekly"])}
    print("MONTHK updated:", info)
    return info


if __name__ == "__main__":
    main()

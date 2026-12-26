#!/usr/bin/env python3
"""MACD突破掃描（優化版・勝率優先，2026-12-26 統一口徑優化決選）。

條件同日成立：MACD(12,26,9) 柱由負翻正、收盤突破前20日最高收盤、
成交量 > 前20日均量 1.2 倍、成交量 ≥500 張、股價 ≥50 元，
且近1月營收 YoY > 10%，掃全上市上櫃四位代號普通股（不含 00 開頭 ETF）。
入選依突破幅度（breakoutPct）由高至低排序。
回測口徑：持有60日、無停損、突破幅度排序、槽位10；勝率52.1%／
盈虧比2.32／年化+34.9%／回撤-43.2%／420筆（營收門檻20%→10%再優化；回撤版維持營收20%+停損10%）（2016-2026、次日收盤進場、
成本0.585%、倖存者偏差）。
資料：證交所 MI_INDEX 與櫃買上櫃日報表盤後行情，19:45 full 模式滾動；
營收 YoY 取證交所/櫃買 openapi 最新月營收。營收是必要條件：抓不到時
不產生新入選、不推進狀態（保留前值下次重試），不用無營收版冒充。
注意：歷史補抓多日時，openapi 只有最新月營收，各補抓日一律以最新月
YoY 近似，非該日當時已知營收；首次暖機期入選同理。
狀態存 data/MACDSTATE.json（EMA/DEA/近20日收盤與量），增量只抓缺少交易日，
首次建立往回抓約 200 個曆日暖機。結果存 data/MACDSCAN.json 近10日。
抓不到就保留前值，不假造。
"""
import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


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
            time.sleep(1)
    raise RuntimeError(url)


def num(s):
    try:
        return float(str(s).replace(",", "").replace("+", ""))
    except Exception:
        return 0.0


def is_stock(code):
    return len(code) == 4 and code.isdigit() and not code.startswith("00")


def fetch_day(ds):
    """回傳 {code: [name, market, close, changePct, volumeLots]}；無資料回 None。"""
    cache = f"/tmp/macd{ds}.json"
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    tw = http_json("https://www.twse.com.tw/exchangeReport/MI_INDEX"
                   f"?response=json&date={ds}&type=ALLBUT0999")
    rows = {}
    for t in tw.get("tables", []):
        if "每日收盤行情" in (t.get("title") or ""):
            for r in t["data"]:
                code = r[0]
                if not is_stock(code):
                    continue
                close, diff = num(r[8]), num(r[10])
                if not close:
                    continue
                sign = -1 if "green" in str(r[9]) else 1
                prev = close - sign * diff
                rows[code] = [r[1], "tse", close,
                              round(sign * diff / prev * 100, 2) if prev else 0.0,
                              round(num(r[2]) / 1000)]
    if not rows:
        return None
    d = f"{ds[:4]}/{ds[4:6]}/{ds[6:]}"
    tp = http_json("https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
                   f"?date={d}&type=EW&response=json")
    for t in tp.get("tables", []):
        for r in t.get("data", []):
            code = r[0]
            if not is_stock(code):
                continue
            close, diff = num(r[2]), num(r[3])
            if not close:
                continue
            prev = close - diff
            rows[code] = [r[1], "tpex", close,
                          round(diff / prev * 100, 2) if prev else 0.0,
                          round(num(r[7]) / 1000)]
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    return rows


def fetch_revenue():
    """({code: yoyPct}, 資料年月字串)。證交所/櫃買 openapi 最新月營收，
    同 robust_update.py fetch_revenue 的兩個 URL 與欄位。覆蓋不足視為失敗。"""
    out, ym = {}, None
    for url in ["https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
                "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"]:
        data = http_json(url)
        for r in data:
            code = r.get("公司代號", "")
            if is_stock(code):
                out[code] = num(r.get("營業收入-去年同月增減(%)"))
                ym = r.get("資料年月") or ym
    if len(out) < 1000:
        raise RuntimeError(f"revenue coverage {len(out)}")
    return out, ym


def apply_day(state, iso, rows, rev=None):
    """推進一日狀態，回傳當日入選清單（依 breakoutPct 由高至低）。
    state: {code:[name,market,ema12,ema26,dea,hist,closes,vols,count]}
    rev: {code: 近1月營收YoY%}，必要條件 revYoy>10；rev 為 None 或
    該股無營收資料時不入選（狀態照常推進）。"""
    rev = rev or {}
    picks = []
    for code, (name, market, close, chg, vol) in rows.items():
        s = state.get(code)
        if s is None:
            state[code] = [name, market, close, close, 0.0, 0.0, [close], [vol], 1]
            continue
        _, _, e12, e26, dea, hist, closes, vols, count = s
        e12 = e12 + (close - e12) * 2 / 13
        e26 = e26 + (close - e26) * 2 / 27
        dif = e12 - e26
        dea = dea + (dif - dea) * 2 / 10
        new_hist = dif - dea
        rev_yoy = rev.get(code)
        if (count >= 40 and len(closes) >= 20 and hist <= 0 < new_hist
                and close > max(closes[-20:])
                and vol > 1.2 * (sum(vols[-20:]) / 20)
                and vol >= 500 and close >= 50
                and rev_yoy is not None and rev_yoy > 10):
            picks.append({
                "code": code, "name": name, "market": market, "close": close,
                "changePct": chg, "volumeLots": vol,
                "volRatio": round(vol / (sum(vols[-20:]) / 20), 2),
                "breakoutPct": round((close / max(closes[-20:]) - 1) * 100, 2),
                "macdHist": round(new_hist, 3),
                "revYoy": round(rev_yoy, 2),
            })
        state[code] = [name, market, e12, e26, dea, new_hist,
                       (closes + [close])[-20:], (vols + [vol])[-20:], count + 1]
    picks.sort(key=lambda x: -x["breakoutPct"])
    return picks


def main(now=None):
    now = now or datetime.now(TPE)
    saved = load("MACDSTATE.json") or {}
    state = saved.get("stocks", {})
    state_date = saved.get("date")
    scan = load("MACDSCAN.json") or {"date": None, "days": []}
    days = {d["date"]: d for d in scan.get("days", [])}

    # 決定要抓的日期範圍：有狀態就補缺日；首次往回 200 曆日暖機
    end = now.date()
    if state_date:
        start = datetime.strptime(state_date, "%Y-%m-%d").date() + timedelta(days=1)
    else:
        start = end - timedelta(days=200)
    # 平行預抓缺少的交易日（首次暖機約140日，逐日抓太慢）
    todo = []
    d = start
    while d <= end:
        if d.weekday() < 5 and not (d == end and now.hour < 15):
            todo.append(d)
        d += timedelta(days=1)
    if len(todo) > 3:
        from concurrent.futures import ThreadPoolExecutor
        def _fetch(dd):
            try:
                return fetch_day(dd.strftime("%Y%m%d"))
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_fetch, todo))
    fetched = []
    rev = None  # 營收 YoY，首個有行情的交易日才抓；補抓多日共用最新月近似
    d = start
    while d <= end:
        if d.weekday() < 5 and not (d == end and now.hour < 15):
            iso = d.strftime("%Y-%m-%d")
            if iso != state_date:
                try:
                    rows = fetch_day(d.strftime("%Y%m%d"))
                except Exception as e:
                    print(f"MACD fetch {iso} failed: {e}")
                    rows = None
                if rows:
                    if rev is None:
                        try:
                            rev, rev_ym = fetch_revenue()
                            print(f"MACD revenue ym={rev_ym} coverage={len(rev)}")
                        except Exception as e:
                            # 營收是必要條件：抓不到不產生新入選、不推進狀態，
                            # 保留前值下次重試，不用無營收版冒充。
                            print(f"MACD revenue fetch failed, keep previous "
                                  f"state/scan, no new picks: {e}")
                            return {"date": state_date, "fetched": [],
                                    "error": f"revenue: {e}"}
                    picks = apply_day(state, iso, rows, rev)
                    days[iso] = {"date": iso, "universeCount": len(rows),
                                 "items": picks}
                    state_date = iso
                    fetched.append(iso)
        d += timedelta(days=1)
    if not fetched and state_date:
        print(f"MACD scan up to date {state_date}")
        return {"date": state_date, "fetched": []}
    save("MACDSTATE.json", {"date": state_date, "stocks": state})
    recent = [days[k] for k in sorted(days)][-10:]
    recent.reverse()
    save("MACDSCAN.json", {"date": state_date, "days": recent})
    today = recent[0] if recent else {"items": []}
    print(f"MACD scan date={state_date} fetched={len(fetched)} "
          f"picks={len(today['items'])} {[p['code'] for p in today['items']]}")
    return {"date": state_date, "fetched": fetched,
            "picks": [p["code"] for p in today["items"]]}


if __name__ == "__main__":
    main()

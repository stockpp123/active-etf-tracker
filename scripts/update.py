#!/usr/bin/env python3
"""GitHub Pages 版資料更新：輪動圖 / 個股 RS / 風度估算。

模式：
  intraday  盤中每5分鐘：以 baseline（前一交易日收盤定版）為基準，
            用盤中報價等比縮放 RS/動能（ToAlpha 公式的近似：RS 與動能
            同乘 (1+族群報酬)/(1+大盤報酬)），標明來源與報價時間。
  pre       16:00 先行版（取代原 15:10 提早版）：以收盤價計算並滾動
            baseline，行為同 full——收盤基準/FLOW/已揭露 ETF 持股/投信
            （上市15:00、上櫃15:30公布）皆更新；各模組有日期防呆，
            未揭露/未公布的項目保留前值並標日期；19:45 full 補齊。
            舊排程傳入 early 時相容轉為 pre。
  full      19:45 完整版：同上並把結果滾動為新 baseline。

報價來源：證交所 MIS（近即時）優先，失敗改鉅亨 cnyes（近即時，實測延遲數秒至1分鐘），
再失敗改 Yahoo Finance（延遲約15-20分鐘）。
抓不到或覆蓋不足時不寫入，保留前值，絕不顯示 0 或假資料。
full 模式另滾動選擇權/權證/投信/融資借券（各 scripts/*_update.py，抓不到保留前值標日期）。
"""
import json
import os
import sys
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http_json(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def market_map():
    alls = load("ALLS.json")
    m = {}
    for part in alls["dir"].split(";"):
        p = part.split("|")
        if len(p) >= 3:
            m[p[0]] = "tse" if p[2] == "1" else "otc"
    return m


def quotes_mis(codes, mmap):
    """回傳 {code: {price, prev, date, time}}，含指數 t00/o00。"""
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        opener.open(urllib.request.Request("https://mis.twse.com.tw/stock/index.jsp", headers=UA), timeout=15).read()
    except Exception:
        pass
    items = ["tse_t00.tw", "otc_o00.tw"] + [f"{mmap.get(c, 'tse')}_{c}.tw" for c in codes]
    out = {}
    for i in range(0, len(items), 60):
        chunk = "|".join(items[i:i + 60])
        url = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=" + urllib.parse.quote(chunk) + "&json=1&delay=0"
        req = urllib.request.Request(url, headers={**UA, "Referer": "https://mis.twse.com.tw/stock/index.jsp"})
        with opener.open(req, timeout=25) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        for row in data.get("msgArray", []):
            code = row.get("c")
            z = row.get("z")
            if not code or z in (None, "-", ""):
                # 無成交價時用最佳買價 b 第一檔
                b = (row.get("b") or "").split("_")[0]
                z = b if b not in ("", "-") else None
            if z is None:
                continue
            try:
                out[code] = {"price": float(z), "prev": float(row["y"]) if row.get("y") not in (None, "-") else None,
                             "date": row.get("d"), "time": row.get("t")}
            except (ValueError, TypeError):
                continue
    return out


def quotes_cnyes(codes, mmap):
    """鉅亨公開報價 API。回傳 {code: {price, prev, date, time, ts}}，含指數 t00/o00。

    symbol 格式 TWS:<代號>:STOCK、指數 TWS:TSE01:INDEX / TWS:OTC01:INDEX；
    欄位 6=最新價、21=昨收、200007=報價時間 epoch 秒。實測延遲數秒至約1分鐘。
    """
    sym_map = {"TWS:TSE01:INDEX": "t00", "TWS:OTC01:INDEX": "o00"}
    syms = list(sym_map) + [f"TWS:{c}:STOCK" for c in codes]
    out = {}
    for i in range(0, len(syms), 100):
        chunk = syms[i:i + 100]
        url = "https://ws.api.cnyes.com/ws/api/v1/quote/quotes/" + ",".join(chunk)
        data = http_json(url, timeout=20)
        for row in data.get("data", []):
            sym = row.get("0") or ""
            code = sym_map.get(sym) or (sym.split(":")[1] if sym.count(":") == 2 else None)
            price, ts = row.get("6"), row.get("200007")
            if not code or not price:
                continue
            dt = datetime.fromtimestamp(ts, TPE) if ts else None
            out[code] = {"price": float(price),
                         "prev": float(row["21"]) if row.get("21") else None,
                         "date": dt.strftime("%Y%m%d") if dt else None,
                         "time": dt.strftime("%H:%M:%S") if dt else None,
                         "ts": ts}
    return out


def quotes_yahoo(codes, mmap):
    def one(sym_code):
        sym, code = sym_code
        try:
            d = http_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval=1m&range=1d", timeout=15)
            meta = d["chart"]["result"][0]["meta"]
            ts = meta.get("regularMarketTime")
            dt = datetime.fromtimestamp(ts, TPE) if ts else None
            return code, {"price": float(meta["regularMarketPrice"]),
                          "prev": float(meta.get("chartPreviousClose") or 0) or None,
                          "date": dt.strftime("%Y%m%d") if dt else None,
                          "time": dt.strftime("%H:%M:%S") if dt else None}
        except Exception:
            return code, None
    jobs = [("^TWII", "t00"), ("^TWOII", "o00")] + [
        (f"{c}.TW" if mmap.get(c) == "tse" else f"{c}.TWO", c) for c in codes]
    out = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for code, q in ex.map(one, jobs):
            if q:
                out[code] = q
    return out


def wind_summary(series_rows, close, date_iso):
    rows = [r for r in series_rows if r[0] != date_iso] + [[date_iso, close]]
    closes = [r[1] for r in rows]
    ma20 = sum(closes[-20:]) / min(20, len(closes))
    dist = (close / ma20 - 1) * 100
    def ema(vals, n):
        k = 2 / (n + 1); e = vals[0]; out = [e]
        for v in vals[1:]:
            e = v * k + e * (1 - k); out.append(e)
        return out
    e12, e26 = ema(closes, 12), ema(closes, 26)
    dif = [a - b for a, b in zip(e12, e26)]
    dea = ema(dif, 9)
    hist, hist_prev = dif[-1] - dea[-1], dif[-2] - dea[-2]
    above, rising = close >= ma20, hist > hist_prev
    return rows, {
        "date": date_iso, "close": round(close, 2), "ma20": round(ma20, 2),
        "dist": round(dist, 2), "hist": round(hist, 2), "histPrev": round(hist_prev, 2),
        "state": "強風" if above and rising else "亂流" if above else "陣風" if rising else "無風",
        "score": int(round(max(0, min(100, 50 + 8.5 * dist)))),
        "streak": 1,
        "cycle": "強風循環" if dist >= 2 else "無風循環" if dist <= -2 else "循環交界",
    }


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "intraday"
    if mode == "early":  # 15:10 提早版已取消，一律改 16:00 先行版（舊排程相容）
        mode = "pre"
    now = datetime.now(TPE)
    base_rot = load("baseline-ROTDATA.json")
    base_rs = load("baseline-STOCKRS.json")
    base_wind = load("baseline-WIND.json")
    codes = sorted({c[0] for g in base_rot["groups"] for c in g["constituents"]})
    mmap = market_map()

    quotes, source, delay_note = {}, None, None
    try:
        quotes = quotes_mis(codes, mmap)
        if "t00" in quotes and len(quotes) > len(codes) * 0.5:
            source, delay_note = "證交所 MIS", "近即時（來源時間見 quoteTime）"
    except Exception as e:
        print("MIS failed:", e)
    if not source:
        try:
            quotes = quotes_cnyes(codes, mmap)
            if "t00" in quotes and len(quotes) > len(codes) * 0.5:
                ts = quotes["t00"].get("ts")
                delay = max(0, int(now.timestamp() - ts)) if ts else None
                source = "鉅亨 cnyes"
                delay_note = (f"近即時（加權報價延遲約{delay}秒）" if delay is not None
                              else "近即時（來源時間見 quoteTime）")
        except Exception as e:
            print("cnyes failed:", e)
    if not source:
        try:
            quotes = quotes_yahoo(codes, mmap)
            if "t00" in quotes and len(quotes) > len(codes) * 0.5:
                source, delay_note = "Yahoo Finance", "延遲約15-20分鐘"
        except Exception as e:
            print("Yahoo failed:", e)
    if not source:
        print("No usable quotes; keep previous data.")
        return 0

    idx = quotes["t00"]
    qdate_raw = idx.get("date") or now.strftime("%Y%m%d")
    qdate = f"{qdate_raw[:4]}-{qdate_raw[4:6]}-{qdate_raw[6:8]}"
    if qdate <= base_rot["date"] and mode == "intraday":
        print(f"Quote date {qdate} <= baseline {base_rot['date']} (holiday/after close); skip.")
        return 0
    if qdate < base_rot["date"]:
        print("Stale quotes; skip.")
        return 0

    base_index_close = base_wind["taiex"]["close"]
    index_ret = idx["price"] / base_index_close - 1 if qdate > base_rot["date"] else 0.0

    def stock_ret(code, base_close):
        q = quotes.get(code)
        if not q or not base_close:
            return None
        return q["price"] / base_close - 1

    # --- 輪動圖 ---
    rot = json.loads(json.dumps(base_rot))
    append_point = False
    if rot["dates"] and qdate > rot["dates"][-1]:
        last = datetime.strptime(rot["dates"][-1], "%Y-%m-%d").date()
        if (datetime.strptime(qdate, "%Y-%m-%d").date() - last).days >= 7:
            append_point = True
    covered = 0
    for g in rot["groups"]:
        rets = []
        for c in g["constituents"]:
            r = stock_ret(c[0], c[2])
            if r is not None:
                rets.append(r)
                covered += 1
                scale = (1 + r) / (1 + index_ret)
                c[2] = quotes[c[0]]["price"]
                c[3] = round(r * 100, 2)
                # 新加入成分股 RS/動能可能為 null（無歷史），以中性 100 起算，避免崩潰
                c[4] = round((c[4] if c[4] else 100.0) * scale, 2)  # 0/null 視為未取得，中性100起算，防假0
                c[5] = round((c[5] if c[5] else 100.0) * scale, 2)
        if rets:
            gscale = (1 + sum(rets) / len(rets)) / (1 + index_ret)
            pt = [round(g["points"][-1][0] * gscale, 2), round(g["points"][-1][1] * gscale, 2)]
            if append_point:
                g["points"] = g["points"][1:] + [pt]
            else:
                g["points"][-1] = pt
    if append_point:
        rot["dates"] = rot["dates"][1:] + [qdate]
    rot["date"] = qdate
    rot["intraday"] = {
        "covered": covered, "total": len(codes),
        "delayMinutes": None,
        "delaySeconds": (max(0, int(now.timestamp() - idx["ts"])) if idx.get("ts") else None),
        "finalDate": base_rot["date"],
        "mode": "intraday" if mode == "intraday" else "closeEstimate",
        "quoteTime": f"{qdate} {idx.get('time') or ''}".strip(),
        "source": source, "delayNote": delay_note,
    }

    # --- 個股 RS（僅輪動成分股有盤中報價者更新，其餘保留） ---
    rs = json.loads(json.dumps(base_rs))
    base_close = {c[0]: c[2] for g in base_rot["groups"] for c in g["constituents"]}
    # 新加入成分股不在 RS 快照範圍時，以成分股 RS/動能（無則中性 100）種子一筆，
    # 之後每班等比縮放、軌跡逐週累積；無基準價者（如未上市）不種子，避免假值。
    for g in base_rot["groups"]:
        for c in g["constituents"]:
            if c[0] not in rs["data"] and c[2]:
                seed_rs = c[4] if c[4] else 100.0
                seed_mom = c[5] if c[5] else 100.0
                rs["data"][c[0]] = [round(seed_rs, 2), round(seed_mom, 2),
                                    [[round(seed_rs, 2), round(seed_mom, 2)]]]
    for g in base_rot["groups"]:
        for c in g["constituents"]:
            d0 = rs["data"].get(c[0])
            if d0 and c[2] and (not d0[0] or not d0[1]):
                d0[0] = round(c[4], 2) if c[4] else 100.0
                d0[1] = round(c[5], 2) if c[5] else 100.0
                if d0[2] and (not d0[2][-1][0] or not d0[2][-1][1]):
                    d0[2][-1] = [d0[0], d0[1]]
    for code, bc in base_close.items():
        r = stock_ret(code, bc)
        if r is None or code not in rs["data"]:
            continue
        scale = (1 + r) / (1 + index_ret)
        d = rs["data"][code]
        d[0] = round((d[0] if d[0] else 100.0) * scale, 2)
        d[1] = round((d[1] if d[1] else 100.0) * scale, 2)
        if d[2]:
            last_pt = [round((d[2][-1][0] or 100.0) * scale, 2), round((d[2][-1][1] or 100.0) * scale, 2)]
            if append_point and len(d[2]) >= 52:
                d[2] = d[2][1:] + [last_pt]
            elif append_point:
                d[2] = d[2] + [last_pt]
            else:
                d[2][-1] = last_pt
    if append_point and rs["dates"]:
        rs["dates"] = rs["dates"][1:] + [qdate]
    rs["date"] = qdate

    # --- 風度 ---
    wind = json.loads(json.dumps(base_wind))
    rows_t, sum_t = wind_summary(base_wind["series"]["taiex"], idx["price"], qdate)
    wind["series"]["taiex"] = rows_t
    wind["taiex"] = sum_t
    if "o00" in quotes:
        rows_o, sum_o = wind_summary(base_wind["series"]["otc"], quotes["o00"]["price"], qdate)
        wind["series"]["otc"] = rows_o
        wind["otc"] = sum_o
    wind["date"] = qdate
    wind["intraday"] = {
        "mode": "intraday" if mode == "intraday" else "closeEstimate",
        "source": source, "delayNote": delay_note,
        "quoteTime": f"{qdate} {idx.get('time') or ''}".strip(),
        "otcQuoteTime": (f"{qdate} {quotes['o00'].get('time') or ''}".strip()
                         if "o00" in quotes else None),
    }
    if mode != "intraday":
        hist = [h for h in wind["history"] if h["d"] != qdate[5:]]
        hist.append({"d": qdate[5:], "o": wind["otc"]["state"], "os": wind["otc"]["score"],
                     "t": wind["taiex"]["state"], "ts": wind["taiex"]["score"]})
        wind["history"] = hist[-60:]

    save("ROTDATA.json", rot)
    save("STOCKRS.json", rs)
    save("WIND.json", wind)
    if mode in ("full", "pre"):
        for name, obj in [("baseline-ROTDATA.json", rot), ("baseline-STOCKRS.json", rs), ("baseline-WIND.json", wind)]:
            save(name, obj)

    etf_info = None
    if mode in ("full", "pre"):
        try:
            import etf_update
            results, changed = etf_update.main(now)
            data_now = load("DATA.json")
            etf_info = {"dates": {e: data_now["etfs"][e]["summary"]["date"]
                                  for e in etf_update.ETFS},
                        "fetch": results, "rolled": changed}
        except Exception as e:
            print(f"ETF update failed, keep previous holdings: {e}")
            etf_info = {"error": str(e)[:200]}
        try:
            import macd_update
            macd_info = macd_update.main(now)
            etf_info = etf_info or {}
            etf_info["macd"] = macd_info
        except Exception as e:
            print(f"MACD scan failed, keep previous: {e}")
        try:
            import robust_update
            robust_info = robust_update.main(now)
            etf_info = etf_info or {}
            etf_info["robust"] = robust_info
        except Exception as e:
            print(f"ROBUST scan failed, keep previous: {e}")
        for mod_name in ["options_update", "trust_update", "margin_update", "warrant_update", "tdcc_update", "monthk_update", "dividend_update"]:
            try:
                mod = __import__(mod_name)
                info = mod.main(now)
                etf_info = etf_info or {}
                etf_info[mod_name] = info
            except Exception as e:
                print(f"{mod_name} failed, keep previous: {e}")
        try:
            import flow_update
            flow_results = flow_update.main(now)
            etf_info = etf_info or {}
            etf_info["flow"] = flow_results
        except Exception as e:
            print(f"FLOW update failed, keep previous: {e}")

    manifest = load("manifest.json")
    manifest["updatedAt"] = now.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    manifest["mode"] = {"intraday": "盤中近即時", "pre": "16:00先行版", "full": "19:45完整版"}.get(mode, mode)
    manifest["quoteSource"] = source
    manifest["quoteTime"] = rot["intraday"]["quoteTime"]
    manifest["delayNote"] = delay_note
    manifest["autoUpdated"] = ["輪動圖(ROTDATA)", "個股RS(STOCKRS,成分股)", "風度(WIND)",
                               "四檔ETF持股/資金流向(19:45揭露)",
                               "資金流向百分點FLOW(19:45成交值基準/盤中前端每30秒)",
                               "個股目錄收盤ALLS(19:45)", "MACD突破掃描MACDSCAN(19:45)",
                               "穩健出量A/B/C+品質趨勢2.6掃描ROBUSTSCAN(19:45)", "選擇權OPTDATA/OPTEXTRA/OPTFUT(19:45)",
                               "投信TRUSTP/TRUSTD(19:45)", "融資借券MARGIN/MARGINHIST(19:45)",
                               "權證通報WARRANT(19:45,MoneyDJ未更新時標pending)",
                               "大戶籌碼TDCC(19:45,集保週資料與上週比較)"]
    manifest["snapshot"] = ["每日選股六策略(MACD/穩健出量/品質趨勢除外)", "個股基本面"]
    manifest["note"] = ("輪動圖/個股RS/風度由 GitHub Actions 自動更新（盤中每5分鐘、16:00先行、19:45），"
                        f"報價來源 {source}，{delay_note}，報價時間 {rot['intraday']['quoteTime']}。"
                        "四檔 ETF 持股於 16:00先行/19:45 抓各投信官網揭露更新（未揭露者保留前一揭露並標日期，盤中不覆蓋）；"
                        "權重變化圖為資金流向百分點（AI供應鏈成分股成交值占比 vs 近20日平均，基準證交所/櫃買盤後成交值），"
                        "盤中前端每30秒以鉅亨成交值估算、19:45 滾動基準。投信於16:00先行/19:45更新（上市15:00、上櫃15:30公布）；選擇權/融資借券/權證通報於19:45盤後自動更新，抓不到保留前值並標日期（權證分點未更新時標pending不寫假0）；融資借券公布較晚，日期可能落後一交易日。每日選股六策略與個股基本面仍為快照並標日期。")
    if etf_info:
        manifest["etf"] = etf_info
        if etf_info.get("dates"):
            for name in ["DATA", "ETFFLOW", "PERF", "WEIGHTCHG"]:
                manifest["files"][name] = {"file": f"data/{name}.json",
                                           "date": max(etf_info["dates"].values()),
                                           "source": "各投信官網揭露（19:45）"}
    for name in ["ROTDATA", "STOCKRS", "WIND"]:
        manifest["files"][name] = {"file": f"data/{name}.json", "date": qdate, "source": source}
    try:
        flow = load("FLOW.json")
        manifest["files"]["FLOW"] = {
            "file": "data/FLOW.json", "date": flow.get("baseDate"),
            "source": "成交值證交所/櫃買盤後（基準期間" + "~".join(flow.get("baseDays") or [])
                      + "）；盤中鉅亨 cnyes 成交值，前端每30秒重算"}
        manifest["files"].pop("MKTW", None)
    except Exception:
        pass
    try:
        robust = load("ROBUSTSCAN.json")
        manifest["files"]["ROBUSTSCAN"] = {
            "file": "data/ROBUSTSCAN.json", "date": robust.get("date"),
            "source": "證交所/櫃買盤後行情+月營收+MOPS逐季財報，19:45滾動（scripts/robust_update.py）"}
    except Exception:
        pass
    try:
        macd = load("MACDSCAN.json")
        manifest["files"]["MACDSCAN"] = {
            "file": "data/MACDSCAN.json", "date": macd.get("date"),
            "source": "證交所/櫃買盤後行情，19:45滾動（scripts/macd_update.py）"}
    except Exception:
        pass
    for name, key, src in [
            ("OPTDATA", "date", "期交所/FinMind盤後，19:45滾動"),
            ("OPTEXTRA", "volDate", "期交所/FinMind盤後，19:45滾動（近5年百分位沿用標明日期）"),
            ("OPTFUT", "date", "期交所三大法人台指期，19:45滾動"),
            ("TRUSTP", "date", "證交所/櫃買投信明細，19:45滾動"),
            ("MARGIN", "date", "證交所/櫃買融資融券與借券，19:45滾動（公布較晚可能落後一日）")]:
        try:
            obj = load(f"{name}.json")
            manifest["files"][name] = {"file": f"data/{name}.json", "date": obj.get(key), "source": src}
        except Exception:
            pass
    try:
        dv = load("DIV.json")
        manifest["files"]["DIV"] = {"file": "data/DIV.json", "date": dv.get("date"),
            "source": "證交所TWT49U＋櫃買exDailyQ除權息彙總，依除息年度近10年，19:45滾動（scripts/dividend_update.py）"}
    except Exception:
        pass
    try:
        td = load("TDCC.json")
        manifest["files"]["TDCC"] = {"file": "data/TDCC.json", "date": td.get("date"),
            "source": "TDCC集保戶股權分散表，19:45抓最新週與上週比較（scripts/tdcc_update.py）"}
    except Exception:
        pass
    try:
        w = load("WARRANT.json")
        manifest["files"]["WARRANT"] = {"file": "data/WARRANT.json",
            "date": (w.get("days") or [{}])[0].get("date"),
            "source": "證交所/櫃買權證行情+MoneyDJ分點，19:45滾動（分點未更新標pending）"}
        manifest["files"]["TRUSTD"] = {"file": "data/TRUSTD.json",
            "date": manifest["files"].get("TRUSTP", {}).get("date"),
            "source": "證交所/櫃買投信明細，19:45滾動"}
        manifest["files"]["MARGINHIST"] = {"file": "data/MARGINHIST.json",
            "date": manifest["files"].get("MARGIN", {}).get("date"),
            "source": "證交所/櫃買融資融券與借券，19:45滾動"}
    except Exception:
        pass
    save("manifest.json", manifest)
    print(f"Updated mode={mode} date={qdate} source={source} covered={covered}/{len(codes)} index={idx['price']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

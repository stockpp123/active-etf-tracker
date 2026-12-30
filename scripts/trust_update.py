#!/usr/bin/env python3
"""投信買賣超（上市＋上櫃）盤後更新：TRUSTP.json / TRUSTD.json。

資料來源（皆官方盤後）：
  上市明細  證交所 T86 三大法人買賣超日報（投信買賣超股數）
  上市總額  證交所 BFI82U 三大法人買賣金額統計表（投信買賣差額）
  上市行情  證交所 MI_INDEX 每日收盤行情（收盤/漲跌/成交股數/成交金額→VWAP）
  上櫃明細  櫃買中心三大法人買賣明細（insti/dailyTrade，投信欄）
  上櫃總額  櫃買中心三大法人買賣金額彙總表（insti/summary，投信）
  上櫃行情  櫃買中心上櫃日報表（afterTrading/otc）

口徑（與既有快照一致）：
  整體 net/tw/tp = 官方投信買賣差額（億）；個股 lots = 投信買賣超股數/1000（張），
  推估金額 amt（億）= Σ 每日 lots × 當日成交均價 VWAP，avg = 期間買超（賣超）日
  lots×VWAP 加權平均，vol = 期間成交量（張），ratio = |lots|/vol×100，
  streak = 至期間最後交易日連買（連賣）天數，days = 期間買超（賣超）天數。
  buys/sells = 個股（四位代號、非 00 開頭，不含 ETF）中金額前 100 ∪ 張數前 100，
  依金額排序（買超遞減、賣超遞增）；前端預設金額排序、可展開前 100、可切張數。
  periods = 1/5/10/20/60 日，days = 近 5 個單日榜（新→舊）。

狀態 data/TRUSTSTATE.json：滾動保存近 75 個交易日每日明細
  （totals 官方總額、daily 每股 [日期,lots,推估金額萬元]、meta 名稱/市場/收盤/漲跌、
   volDaily 每日成交量、periodTotals/volAnchor 期間總額與期間量錨點、dayBoards 近5日榜）。
  首次建立以現有 TRUSTP/TRUSTD/ALLS 回推 60 日（ALLS.trust 逐日 lots/金額、
  TRUSTP bars/days/periods 總額、ALLS.vol 與 TRUSTP entries 期間量），不重抓歷史；
  之後每日增量：期間總額/期間量以錨點滾動（+新日 −掉出日，掉出日官方總額與量
  必要時補抓該日 summary/行情並快取進狀態），個股期間聚合由 daily 明細重算。
  TRUSTD 維持既有 245 檔宇宙，逐日 lots 滾動近 60 日。

抓不到（任一來源失敗或日期不符）就保留前值、不寫 TRUSTP/TRUSTD，絕不以 0 假造。
由 update.py full（19:45）模式呼叫 main(now)；也可單獨執行，
可帶日期參數 python3 scripts/trust_update.py 2026-12-24 補指定日。
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
PERIODS = [1, 5, 10, 20, 60]
KEEP_DATES = 75
NEW_BUY_LOOKBACK = 20  # 剛建倉回看交易日數（Su 指定）


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http_json(url, tries=4):
    for i in range(tries):
        out = subprocess.run(
            ["curl", "-s", "--max-time", "60", "-A", "Mozilla/5.0", url],
            capture_output=True)
        try:
            return json.loads(out.stdout.decode("utf-8", "ignore"))
        except Exception:
            if i + 1 < tries:
                time.sleep(2 + i * 3)
    raise RuntimeError(url)


def num(s):
    try:
        return float(str(s).replace(",", "").replace("+", "").strip())
    except Exception:
        return 0.0


def is_stock(code):
    return len(code) == 4 and code.isdigit() and not code.startswith("00")


def clean(x, nd=2):
    v = round(float(x), nd)
    return int(v) if v == int(v) and nd == 2 and abs(v) >= 100 else v


# ---------- 官方資料抓取 ----------

def fetch_quotes(iso):
    """{code: [name, mkt, close, chgPct, volLots, vwap]}，上市＋上櫃。"""
    ds = iso.replace("-", "")
    rows = {}
    tw = http_json("https://www.twse.com.tw/exchangeReport/MI_INDEX"
                   f"?response=json&date={ds}&type=ALLBUT0999")
    for t in tw.get("tables", []):
        if "每日收盤行情" in (t.get("title") or ""):
            for r in t.get("data", []):
                code, close, diff = r[0], num(r[8]), num(r[10])
                if not close:
                    continue
                sign = -1 if "green" in str(r[9]) else 1
                prev = close - sign * diff
                vol_sh = num(r[2])
                rows[code] = [r[1].strip(), "上市", close,
                              round(sign * diff / prev * 100, 2) if prev else 0.0,
                              vol_sh / 1000,
                              num(r[4]) / vol_sh if vol_sh else close]
    if len(rows) < 500:
        raise RuntimeError(f"MI_INDEX {iso} rows={len(rows)}")
    d = f"{iso[:4]}/{iso[5:7]}/{iso[8:]}"
    tp = http_json("https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
                   f"?date={d}&type=EW&response=json")
    n_tp = 0
    for t in tp.get("tables", []):
        if t.get("date") and t["date"] != f"{int(iso[:4]) - 1911}/{iso[5:7]}/{iso[8:]}":
            raise RuntimeError(f"otc date {t.get('date')} != {iso}")
        for r in t.get("data", []):
            code, close, diff = r[0], num(r[2]), num(r[3])
            if not close:
                continue
            prev = close - diff
            vol_sh = num(r[7])
            rows[code] = [r[1].strip(), "上櫃", close,
                          round(diff / prev * 100, 2) if prev else 0.0,
                          vol_sh / 1000,
                          num(r[8]) / vol_sh if vol_sh else close]
            n_tp += 1
    if n_tp < 500:
        raise RuntimeError(f"otc {iso} rows={n_tp}")
    return rows


def fetch_totals(iso):
    """官方投信總額 [net, tw, tp]（億）。"""
    ds = iso.replace("-", "")
    j = http_json("https://www.twse.com.tw/fund/BFI82U"
                  f"?response=json&dayDate={ds}&type=day")
    if j.get("date") != ds:
        raise RuntimeError(f"BFI82U date {j.get('date')} != {ds}")
    tw = [r for r in j.get("data", []) if r[0] == "投信"]
    if not tw:
        raise RuntimeError("BFI82U no 投信 row")
    d = f"{iso[:4]}/{iso[5:7]}/{iso[8:]}"
    k = http_json("https://www.tpex.org.tw/www/zh-tw/insti/summary"
                  f"?date={d}&type=Daily&response=json")
    tbl = (k.get("tables") or [{}])[0]
    if tbl.get("date") != f"{int(iso[:4]) - 1911}/{iso[5:7]}/{iso[8:]}":
        raise RuntimeError(f"tpex summary date {tbl.get('date')} != {iso}")
    tp = [r for r in tbl.get("data", []) if r[0].strip() == "投信"]
    if not tp:
        raise RuntimeError("tpex summary no 投信 row")
    tw_yi, tp_yi = num(tw[0][3]) / 1e8, num(tp[0][3]) / 1e8
    return [round(tw_yi + tp_yi, 2), round(tw_yi, 2), round(tp_yi, 2)]


def fetch_detail(iso):
    """投信買賣超明細 {code: [name, mkt, lots]}（非零者，含 ETF）。"""
    ds = iso.replace("-", "")
    j = http_json("https://www.twse.com.tw/fund/T86"
                  f"?response=json&date={ds}&selectType=ALLBUT0999")
    if j.get("date") != ds or not j.get("data"):
        raise RuntimeError(f"T86 date {j.get('date')} != {ds}")
    fi = j["fields"].index("投信買賣超股數")
    rows = {}
    for r in j["data"]:
        lots = num(r[fi]) / 1000
        if lots:
            rows[r[0]] = [r[1].strip(), "上市", lots]
    if sum(1 for c in rows if is_stock(c)) < 50:
        raise RuntimeError(f"T86 {iso} stock nz too few")
    d = f"{iso[:4]}/{iso[5:7]}/{iso[8:]}"
    k = http_json("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"
                  f"?date={d}&type=Daily&sect=AL&id=&response=json")
    tbl = (k.get("tables") or [{}])[0]
    if tbl.get("date") != f"{int(iso[:4]) - 1911}/{iso[5:7]}/{iso[8:]}":
        raise RuntimeError(f"tpex dailyTrade date {tbl.get('date')} != {iso}")
    # 欄位：代號,名稱,外資合計(2-4),外資不含自營(5-7),外資自營(8-10),投信(11-13),...
    n_tp = 0
    for r in tbl.get("data", []):
        lots = num(r[13]) / 1000
        if lots:
            rows[r[0]] = [r[1].strip(), "上櫃", lots]
            n_tp += 1
    if n_tp < 10:
        raise RuntimeError(f"tpex dailyTrade {iso} nz={n_tp}")
    return rows


def fetch_day(iso):
    """完整一日：totals + 明細（含推估金額萬元）+ 行情。任一失敗 raise。"""
    totals = fetch_totals(iso)
    detail = fetch_detail(iso)
    quotes = fetch_quotes(iso)
    stocks = {}
    for code, (name, mkt, lots) in detail.items():
        q = quotes.get(code)
        vwap = q[5] if q else None
        if not vwap:
            continue  # 無行情無法推估金額，略過（極少數停牌/下市）
        stocks[code] = [name, mkt, round(lots, 3), round(lots * vwap / 10, 1)]
    if sum(1 for c in stocks if is_stock(c)) < 60:
        raise RuntimeError(f"{iso} detail with quotes too few")
    return {"date": iso, "totals": totals, "stocks": stocks, "quotes": quotes}


# ---------- 狀態：首次回推 ----------

def bootstrap():
    trustp, trustd, alls = load("TRUSTP.json"), load("TRUSTD.json"), load("ALLS.json")
    if not trustp or not trustd:
        raise RuntimeError("no TRUSTP/TRUSTD baseline to bootstrap")
    dates = trustd["dates"]
    totals = {}
    bars = trustp["periods"]["60"]["bars"]
    for iso, net in zip(dates, bars):
        totals[iso] = [net, None, None]
    day_boards = {}
    for board in trustp.get("days", []):
        totals[board["to"]] = [board["net"], board["tw"], board["tp"]]
        day_boards[board["to"]] = board
    meta = {}
    if alls:
        for part in alls["dir"].split(";"):
            p = part.split("|")
            if len(p) >= 5:
                meta[p[0]] = [p[1], "上市" if p[2] == "1" else "上櫃",
                              float(p[3]) if p[3] else None,
                              float(p[4]) if p[4] else None]
    daily = {}
    if alls and alls.get("trust"):
        for code, rows in alls["trust"].items():
            daily[code] = [[dates[r[0]], r[1], r[2]] for r in rows
                           if 0 <= r[0] < len(dates)]
    else:  # 無 ALLS 時以 TRUSTD lots + 收盤價推估金額（粗估，僅備援）
        for code, series in trustd["s"].items():
            close = (meta.get(code) or [None, None, None])[2] or 0
            daily[code] = [[dates[i], v, round(v * close / 10, 1)]
                           for i, v in enumerate(series) if v]
    vol_anchor = {}
    if alls and alls.get("vol"):
        for code, v in alls["vol"].items():
            if len(v) == 5:
                vol_anchor[code] = [float(x) for x in v]
    for per in PERIODS:  # TRUSTP entries 的期間量較 ALLS.vol 精確，覆蓋
        idx = PERIODS.index(per)
        for side in ("buys", "sells"):
            for e in trustp["periods"][str(per)][side]:
                vol_anchor.setdefault(e["code"], [0.0] * 5)[idx] = e["vol"]
                meta[e["code"]] = [e["name"], e["mkt"], e["close"], e["chg"]]
    return {
        "version": 1,
        "date": trustp["date"],
        "dates": dates,
        "totals": totals,
        "periodTotals": {str(p): [trustp["periods"][str(p)]["net"],
                                  trustp["periods"][str(p)]["tw"],
                                  trustp["periods"][str(p)]["tp"]]
                         for p in PERIODS},
        "meta": meta,
        "daily": daily,
        "volDaily": {},
        "volAnchor": vol_anchor,
        "dayBoards": day_boards,
        "trustdCodes": sorted(trustd["s"].keys()),
        "source": "bootstrap from TRUSTP/TRUSTD/ALLS snapshot; "
                  "daily official TWSE T86/BFI82U/MI_INDEX + TPEx insti/otc",
    }


# ---------- 狀態滾動 ----------

def dropped_totals(state, iso, info):
    """掉出窗口那日的官方總額；狀態已有 tw/tp 直接用，否則補抓並快取。"""
    cur = state["totals"].get(iso)
    if cur and cur[1] is not None:
        return cur
    try:
        tot = fetch_totals(iso)
        state["totals"][iso] = tot
        return tot
    except Exception as e:
        print(f"TRUST dropped totals {iso} fetch failed, estimate split: {e}")
        info.setdefault("approx", []).append(f"totals:{iso}")
        net = cur[0] if cur else 0.0
        tw_amt = tp_amt = 0.0
        for code, rows in state["daily"].items():
            for d, _lots, amt_wan in rows:
                if d == iso:
                    if (state["meta"].get(code) or [None, "上市"])[1] == "上櫃":
                        tp_amt += amt_wan
                    else:
                        tw_amt += amt_wan
        tot_amt = tw_amt + tp_amt
        tw = round(net * tw_amt / tot_amt, 2) if tot_amt else net
        return [net, tw, round(net - tw, 2)]


def dropped_vol(state, iso, info):
    """掉出窗口那日的每股成交量（張）；快取於 volDaily，必要時補抓行情。"""
    if iso in state["volDaily"]:
        return state["volDaily"][iso]
    try:
        quotes = fetch_quotes(iso)
        vol = {c: round(q[4], 3) for c, q in quotes.items() if is_stock(c)}
        state["volDaily"][iso] = vol
        return vol
    except Exception as e:
        print(f"TRUST dropped vol {iso} fetch failed, estimate: {e}")
        info.setdefault("approx", []).append(f"vol:{iso}")
        return None  # 呼叫端以 volAnchor60/60 估計


def apply_day(state, day, info):
    iso, totals, stocks, quotes = day["date"], day["totals"], day["stocks"], day["quotes"]
    state["dates"].append(iso)
    state["totals"][iso] = totals
    for code, (name, mkt, lots, amt_wan) in stocks.items():
        rows = [r for r in state["daily"].get(code, []) if r[0] != iso]
        rows.append([iso, lots, amt_wan])
        state["daily"][code] = rows
    for code, q in quotes.items():
        if is_stock(code):
            state["meta"][code] = [q[0], q[1], q[2], q[3]]
    state["volDaily"][iso] = {c: round(q[4], 3) for c, q in quotes.items()
                               if is_stock(c)}
    # 期間總額錨點滾動：+新日 −掉出日
    for per in PERIODS:
        if per == 1:
            state["periodTotals"]["1"] = list(totals)
            continue
        anchor = state["periodTotals"][str(per)]
        drop = state["dates"][-per - 1] if len(state["dates"]) > per else None
        sub = dropped_totals(state, drop, info) if drop else [0, 0, 0]
        state["periodTotals"][str(per)] = [
            round(anchor[i] + totals[i] - sub[i], 2) for i in range(3)]
    # 期間量錨點滾動
    drop_vol = {}
    for per in PERIODS[1:]:
        drop = state["dates"][-per - 1] if len(state["dates"]) > per else None
        drop_vol[per] = dropped_vol(state, drop, info) if drop else {}
    for code, anchor in state["volAnchor"].items():
        new_vol = state["volDaily"][iso].get(code, 0.0)
        anchor[0] = new_vol
        for idx, per in enumerate(PERIODS[1:], start=1):
            dv = drop_vol[per]
            sub = dv.get(code, 0.0) if dv is not None else anchor[4] / 60
            anchor[idx] = max(0.0, anchor[idx] + new_vol - sub)
    for code, vol in state["volDaily"][iso].items():
        if code not in state["volAnchor"]:
            state["volAnchor"][code] = [vol, vol * 5, vol * 10, vol * 20, vol * 60]
    state["date"] = iso
    # 修剪舊資料
    keep = state["dates"][-KEEP_DATES:]
    keep_set = set(keep)
    state["dates"] = keep
    state["totals"] = {d: v for d, v in state["totals"].items() if d in keep_set}
    state["volDaily"] = {d: v for d, v in state["volDaily"].items()
                         if d in set(keep[-65:])}
    for code in list(state["daily"]):
        state["daily"][code] = [r for r in state["daily"][code] if r[0] in keep_set]
        if not state["daily"][code]:
            del state["daily"][code]


# ---------- 重算 TRUSTP / TRUSTD ----------

def streak_of(state, code, end_iso, sign):
    """至 end_iso 為止連續 sign 方向買賣超天數（無動作或反向即中斷）。"""
    by_date = {r[0]: r[1] for r in state["daily"].get(code, [])}
    dates = [d for d in state["dates"] if d <= end_iso]
    n = 0
    for d in reversed(dates):
        v = by_date.get(d, 0)
        if (sign > 0 and v > 0) or (sign < 0 and v < 0):
            n += 1
        else:
            break
    return n


def new_buy_info(state, code, end_iso):
    """剛建倉：end_iso 當日投信淨買超 >0，且前 20 個交易日淨買超皆 <=0 或無紀錄。

    回傳 (是否符合, 實際回看天數)；歷史不足 20 日時回看天數 <20，呼叫端須標明。
    """
    by_date = {r[0]: r[1] for r in state["daily"].get(code, [])}
    if by_date.get(end_iso, 0) <= 0:
        prev = [d for d in state["dates"] if d < end_iso][-NEW_BUY_LOOKBACK:]
        return False, len(prev)
    prev = [d for d in state["dates"] if d < end_iso][-NEW_BUY_LOOKBACK:]
    return all(by_date.get(d, 0) <= 0 for d in prev), len(prev)


def build_entries(state, window, end_iso, vol_idx=None, day_vol=None):
    agg = {}
    wset = set(window)
    for code, rows in state["daily"].items():
        if not is_stock(code):
            continue
        lots = amt_wan = bl = ba = sl = sa = 0.0
        bd = sd = 0
        for d, v, a in rows:
            if d not in wset:
                continue
            lots += v
            amt_wan += a
            if v > 0:
                bl += v; ba += a; bd += 1
            elif v < 0:
                sl += v; sa += a; sd += 1
        if lots:
            agg[code] = (lots, amt_wan, bl, ba, sl, sa, bd, sd)

    def entry(code, buy):
        lots, amt_wan, bl, ba, sl, sa, bd, sd = agg[code]
        name, mkt, close, chg = (state["meta"].get(code)
                                 or [code, "上市", None, None])
        if day_vol is not None:
            vol = day_vol.get(code, 0.0)
        elif vol_idx is not None:
            vol = (state["volAnchor"].get(code) or [0] * 5)[vol_idx]
        else:
            vol = 0.0
        avg = (ba * 10 / bl) if buy and bl else ((sa * 10 / sl) if not buy and sl else None)
        return {
            "code": code, "name": name, "mkt": mkt,
            "lots": round(lots, 3), "amt": round(amt_wan / 10000, 2),
            "close": clean(close) if close is not None else None,
            "chg": round(chg, 2) if chg is not None else None,
            "vol": round(vol, 3),
            "ratio": round(abs(lots) / vol * 100, 2) if vol else 0,
            "streak": streak_of(state, code, end_iso, 1 if buy else -1),
            "newBuy": new_buy_info(state, code, end_iso)[0] if buy else False,
            "days": bd if buy else sd,
            "avg": round(avg, 2) if avg else None,
        }

    def side(buy):
        cand = [c for c, v in agg.items() if (v[0] > 0 if buy else v[0] < 0)]
        by_amt = sorted(cand, key=lambda c: -agg[c][1] if buy else agg[c][1])[:100]
        by_lots = sorted(cand, key=lambda c: -abs(agg[c][0]))[:100]
        picked = sorted(set(by_amt) | set(by_lots),
                        key=lambda c: -agg[c][1] if buy else agg[c][1])
        return [entry(c, buy) for c in picked]

    return side(True), side(False)


def build_period(state, per):
    window = state["dates"][-per:]
    net, tw, tp = state["periodTotals"][str(per)]
    bars = [state["totals"][d][0] for d in window]
    # 整體連買/連賣（至最新日）
    streak_dir, streak_days = 0, 0
    for d in reversed(state["dates"]):
        v = state["totals"][d][0]
        s = 1 if v > 0 else -1 if v < 0 else 0
        if s and (streak_dir == 0 or s == streak_dir):
            streak_dir, streak_days = s, streak_days + 1
        else:
            break
    buys, sells = build_entries(state, window, window[-1],
                                vol_idx=PERIODS.index(per))
    return {
        "days": len(window), "to": window[-1],
        "net": round(net, 2), "tw": round(tw, 2), "tp": round(tp, 2),
        "buyDays": sum(1 for v in bars if v > 0),
        "sellDays": sum(1 for v in bars if v < 0),
        "streakDir": streak_dir, "streakDays": streak_days,
        "from": window[0], "bars": bars,
        "barDates": [d[5:] for d in window],
        "buys": buys, "sells": sells,
    }


def build_day_board(state, iso):
    net, tw, tp = state["totals"][iso]
    if tw is None:  # 理論上近5日皆有，備援估計拆分
        tw, tp = net, 0.0
    streak_dir = 1 if net > 0 else -1 if net < 0 else 0
    streak_days = 0
    for d in reversed([x for x in state["dates"] if x <= iso]):
        v = state["totals"][d][0]
        if (streak_dir > 0 and v > 0) or (streak_dir < 0 and v < 0):
            streak_days += 1
        else:
            break
    buys, sells = build_entries(state, [iso], iso,
                                day_vol=state["volDaily"].get(iso, {}))
    # 剛建倉全名單（不限前 100 榜）：當日買超且前 20 日皆未買超，依推估金額排序
    day_vol = state["volDaily"].get(iso, {})
    new_buys, prev_days = [], 0
    for code, rows in state["daily"].items():
        if not is_stock(code):
            continue
        ok, prev_days = new_buy_info(state, code, iso)
        if not ok:
            continue
        lots, amt_wan = next((r[1], r[2]) for r in rows if r[0] == iso)
        name, mkt, close, chg = (state["meta"].get(code)
                                 or [code, "上市", None, None])
        vol = day_vol.get(code, 0.0)
        new_buys.append({
            "code": code, "name": name, "mkt": mkt,
            "lots": round(lots, 3), "amt": round(amt_wan / 10000, 2),
            "close": clean(close) if close is not None else None,
            "chg": round(chg, 2) if chg is not None else None,
            "vol": round(vol, 3),
            "ratio": round(abs(lots) / vol * 100, 2) if vol else 0,
            "newBuy": True,
        })
    new_buys.sort(key=lambda e: -e["amt"])
    return {
        "days": 1, "to": iso, "net": round(net, 2),
        "tw": round(tw, 2), "tp": round(tp, 2),
        "buyDays": 1 if net > 0 else 0, "sellDays": 1 if net < 0 else 0,
        "streakDir": streak_dir, "streakDays": streak_days,
        "from": iso, "bars": [round(net, 2)], "barDates": [iso[5:]],
        "buys": buys, "sells": sells,
        "newBuys": new_buys, "newBuyPrevDays": prev_days,
    }


def rebuild(state):
    periods = {str(p): build_period(state, p) for p in PERIODS}
    # 近5日單日榜：新日重算、舊日沿用狀態保存的榜（收盤價更新為最新）
    boards = []
    for iso in reversed(state["dates"][-5:]):
        # 全部重算（資料皆在 state 內），舊榜才會帶剛建倉標記與最新收盤價
        board = build_day_board(state, iso)
        state["dayBoards"][iso] = board
        boards.append(board)
    state["dayBoards"] = {d: state["dayBoards"][d]
                          for d in state["dates"][-5:] if d in state["dayBoards"]}
    trustp = {"date": state["date"], "periods": periods, "days": boards}
    dates60 = state["dates"][-60:]
    series = {}
    for code in state["trustdCodes"]:
        by_date = {r[0]: r[1] for r in state["daily"].get(code, [])}
        series[code] = [by_date.get(d, 0) for d in dates60]
    trustd = {"dates": dates60, "s": series}
    return trustp, trustd


def sync_alls(state):
    """把 ALLS.trust/vol 重建對齊 TRUSTD 近60日日期（個股頁投信圖）。

    ALLS.trust[code]=[[日期序號,lots,推估金額萬元]]，序號對應 TRUSTD.dates；
    先前 ALLS 未隨投信管線滾動，序號停在舊窗口（圖停在前一日且整體錯位）。
    vol 以 volAnchor 期間量更新（無錨點者保留原值）。回傳是否有寫入。
    """
    alls = load("ALLS.json")
    if not alls:
        return False
    dates60 = state["dates"][-60:]
    idx = {d: i for i, d in enumerate(dates60)}
    trust = {}
    for code, rows in state["daily"].items():
        picked = [[idx[d], lots, amt] for d, lots, amt in rows if d in idx]
        if picked:
            trust[code] = sorted(picked)
    vol = dict(alls.get("vol") or {})
    for code, anchor in state["volAnchor"].items():
        if len(anchor) == 5:
            vol[code] = [round(float(x)) for x in anchor]
    if (alls.get("trust") == trust and alls.get("vol") == vol
            and alls.get("trustDate") == state["date"]):
        return False
    alls["trust"] = trust
    alls["vol"] = vol
    alls["trustDate"] = state["date"]
    save("ALLS.json", alls)
    print(f"ALLS trust synced to {state['date']} codes={len(trust)} "
          f"window={dates60[0]}..{dates60[-1]}")
    return True


# ---------- 主流程 ----------

def main(now=None):
    now = now or datetime.now(TPE)
    state = load("TRUSTSTATE.json")
    bootstrapped = False
    if not state:
        state = bootstrap()
        bootstrapped = True
    info = {"date": state["date"], "fetched": [], "bootstrapped": bootstrapped}
    # 候選交易日：狀態日期之後至今日（15:00 前不抓今日，盤後資料未出）
    end = now.date()
    if now.hour < 15:
        end -= timedelta(days=1)
    cur = datetime.strptime(state["date"], "%Y-%m-%d").date() + timedelta(days=1)
    while cur <= end:
        if cur.weekday() < 5:
            iso = cur.strftime("%Y-%m-%d")
            try:
                day = fetch_day(iso)
            except Exception as e:
                print(f"TRUST fetch {iso} failed, keep previous: {e}")
                info.setdefault("failed", []).append(iso)
                cur += timedelta(days=1)
                continue
            apply_day(state, day, info)
            info["fetched"].append(iso)
            print(f"TRUST {iso} net={day['totals'][0]} tw={day['totals'][1]} "
                  f"tp={day['totals'][2]} stocks={len(day['stocks'])}")
        cur += timedelta(days=1)
    info["date"] = state["date"]
    if not info["fetched"]:
        trustp, trustd = rebuild(state)
        save("TRUSTSTATE.json", state)
        save("TRUSTP.json", trustp)
        save("TRUSTD.json", trustd)
        info["allsSynced"] = sync_alls(state)
        print(f"TRUST up to date {state['date']}, rebuilt TRUSTP/TRUSTD from state")
        return info
    trustp, trustd = rebuild(state)
    save("TRUSTSTATE.json", state)
    save("TRUSTP.json", trustp)
    save("TRUSTD.json", trustd)
    info["allsSynced"] = sync_alls(state)
    top = trustp["periods"]["1"]
    info["net"] = top["net"]
    info["topBuys"] = [[e["code"], e["name"], e["amt"]] for e in top["buys"][:5]]
    info["topSells"] = [[e["code"], e["name"], e["amt"]] for e in top["sells"][:5]]
    print(f"TRUST updated date={state['date']} fetched={info['fetched']} "
          f"net={top['net']} buys={len(top['buys'])} sells={len(top['sells'])}")
    return info


if __name__ == "__main__":
    if len(sys.argv) > 1:
        d = datetime.strptime(sys.argv[1], "%Y-%m-%d").replace(
            hour=19, minute=45, tzinfo=TPE)
        main(d)
    else:
        main()

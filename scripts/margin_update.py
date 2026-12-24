#!/usr/bin/env python3
"""融資融券餘額＋借券賣出餘額（上市＋上櫃），19:45 full 模式呼叫。

資料來源（皆盤後公布，當日晚間才齊；抓不到就保留前值、照實標日期）：
- 上市融資：證交所 MI_MARGN（selectType=ALL）信用交易統計
  「融資(交易單位)」今日餘額＝融資張數、「融資金額(仟元)」今日餘額÷100000＝億元；
  同回應第二表為個股融資明細（今日餘額/前日餘額，張）。
- 上市借券賣出：證交所 TWT93U 信用額度總量管制餘額表，借券賣出
  當日餘額/前日餘額（股）÷1000＝張。注意：表末有一列代號空白的「合計」，
  加總時必須排除，否則借券總額會變兩倍（舊版 MARGIN/MARGINHIST 即犯此錯，
  本腳本偵測到歷史值約為真值兩倍時會自動把 MARGINHIST 上市借券欄除以 2 修復）。
- 上櫃融資：櫃買中心融資融券餘額表
  https://www.tpex.org.tw/zh-tw/mainboard/trading/margin-trading/transactions.html
  背後 API www/zh-tw/margin/balance，頁面最下方總結 summary 兩列：
  「合計(張)」今日餘額＝融資張數、「融資金(仟元)」今日餘額÷100000＝融資金額億元。
  金額只能取總結列，不可用個股明細張數代替；明細（資餘額/前資餘額）只供個股。
- 上櫃借券賣出：櫃買 www/zh-tw/margin/sbl（信用額度總量管制餘額表），
  借券賣出當日餘額/前日餘額（股）÷1000＝張。

輸出 schema（與 index.html 用法一致）：
- MARGIN.json：{date, twseMarginAmt(億,1位小數), twseMarginAmtChg,
  twseMarginLots(張), twseMarginLotsChg, otcMarginLots, otcMarginLotsChg,
  otcMarginAmt(億), otcMarginAmtChg, twseLend(借券賣出餘額張,3位小數), twseLendChg,
  otcLend, otcLendChg, stocks:{代號:[融資張,融資增減張,借券張,借券增減張]},
  stocksDate(個股明細日期), otcAmtDate(上櫃融資金額日期)}
  增減＝與 MARGINHIST 前一交易日列之差（金額用未四捨五入值減前列已存值）。
- MARGINHIST.json：近 65 個交易日逐列
  [日期, 上市融資億, 上市融資張, 上櫃融資張, 上市借券張, 上櫃借券張, 上櫃融資億]，
  上櫃融資億尚未公布時為 null（前端顯示沿用 otcAmtDate 值），之後補齊。

規則：以「四個來源都齊全的最新交易日」為主日期（當日未公布就退到前一交易日，
不假造、不把空表當 0）；缺漏的交易日逐日回補；任一來源抓不到時保留前值。
"""
import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
KEEP_HIST = 65          # 近 3 月（約 13 週）交易日
SCAN_BACK_DAYS = 14     # 往回找最新齊全交易日／回補缺漏的範圍


def load(name, default=None):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except Exception:
        return None


def http_json(url, retries=5):
    """curl 抓 JSON（櫃買偶有 525／截斷，重試並驗證可解析）。"""
    last = None
    for i in range(retries):
        out = subprocess.run(
            ["curl", "-s", "--compressed", "--max-time", "45", "-A", UA, url],
            capture_output=True)
        try:
            return json.loads(out.stdout.decode("utf-8", "ignore"))
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries - 1:
                time.sleep(2 * (i + 1))
    raise RuntimeError(f"http_json failed {url}: {last}")


# ---------- 各來源單日抓取（無資料回傳 None，不假造） ----------

def fetch_twse_margin(d):
    """證交所 MI_MARGN ALL：彙總金額/張數＋個股融資。d=date。"""
    j = http_json("https://www.twse.com.tw/exchangeReport/MI_MARGN"
                  f"?response=json&date={d:%Y%m%d}&selectType=ALL")
    tables = j.get("tables") or []
    if j.get("stat") != "OK" or len(tables) < 2:
        return None
    lots = amt_yi = None
    for r in tables[0].get("data", []):
        if str(r[0]).startswith("融資(交易單位)"):
            lots = num(r[5])                      # 今日餘額（張）
        elif str(r[0]).startswith("融資金額"):
            v = num(r[5])                         # 今日餘額（仟元）
            amt_yi = v / 100000 if v is not None else None
    stocks = {}
    for r in tables[1].get("data", []):
        code = str(r[0]).strip()
        if code:
            stocks[code] = (num(r[6]) or 0, num(r[5]) or 0)   # 今日/前日餘額（張）
    if not lots or amt_yi is None or len(stocks) < 500:
        return None
    if not (1_000_000 < lots < 30_000_000 and 500 < amt_yi < 20_000):
        return None
    return {"lots": int(lots), "amt": amt_yi, "stocks": stocks}


def fetch_twse_lend(d):
    """證交所 TWT93U：借券賣出餘額（股→張），排除代號空白的「合計」列。"""
    j = http_json("https://www.twse.com.tw/exchangeReport/TWT93U"
                  f"?response=json&date={d:%Y%m%d}")
    rows = j.get("data") or []
    stocks = {}
    for r in rows:
        code = str(r[0]).strip()
        if not code:                              # 合計列，不可計入
            continue
        stocks[code] = ((num(r[12]) or 0) / 1000, (num(r[8]) or 0) / 1000)
    if len(stocks) < 500:
        return None
    total = sum(v[0] for v in stocks.values())
    if not (1_000_000 < total < 60_000_000):
        return None
    return {"total": total, "stocks": stocks}


def fetch_tpex_margin(d):
    """櫃買 margin/balance：總結列融資張數＋融資金額（億元）＋個股融資明細。"""
    j = http_json("https://www.tpex.org.tw/www/zh-tw/margin/balance"
                  f"?date={d:%Y/%m/%d}&response=json")
    tables = j.get("tables") or []
    if not tables:
        return None
    t = tables[0]
    rows = t.get("data") or []
    lots = amt_yi = None
    for r in t.get("summary") or []:
        label = str(r[1]) if len(r) > 1 else ""
        if label.startswith("合計"):
            lots = num(r[6])                      # 今日餘額（張）
        elif label.startswith("融資金"):
            v = num(r[6])                         # 總結「融資金(仟元)」今日餘額
            amt_yi = v / 100000 if v is not None else None
    stocks = {}
    for r in rows:
        code = str(r[0]).strip()
        if code:
            stocks[code] = (num(r[6]) or 0, num(r[2]) or 0)   # 資餘額/前資餘額（張）
    if not lots or amt_yi is None or len(stocks) < 300:
        return None
    if not (300_000 < lots < 10_000_000 and 100 < amt_yi < 10_000):
        return None
    return {"lots": int(lots), "amt": amt_yi, "stocks": stocks}


def fetch_tpex_lend(d):
    """櫃買 margin/sbl：借券賣出餘額（股→張）。"""
    j = http_json("https://www.tpex.org.tw/www/zh-tw/margin/sbl"
                  f"?date={d:%Y/%m/%d}&response=json")
    tables = j.get("tables") or []
    if not tables:
        return None
    stocks = {}
    for r in tables[0].get("data") or []:
        code = str(r[0]).strip()
        if code:
            stocks[code] = ((num(r[12]) or 0) / 1000, (num(r[8]) or 0) / 1000)
    if len(stocks) < 300:
        return None
    total = sum(v[0] for v in stocks.values())
    if not (100_000 < total < 20_000_000):
        return None
    return {"total": total, "stocks": stocks}


FETCHERS = {"twse_margin": fetch_twse_margin, "tpex_margin": fetch_tpex_margin,
            "twse_lend": fetch_twse_lend, "tpex_lend": fetch_tpex_lend}


class Fetcher:
    """單次執行內的快取，避免同日同來源重複抓。"""

    def __init__(self):
        self.cache = {}

    def get(self, kind, d):
        key = (kind, d.isoformat())
        if key not in self.cache:
            try:
                self.cache[key] = FETCHERS[kind](d)
            except Exception as e:  # noqa: BLE001
                print(f"margin {kind} {d} failed: {e}")
                self.cache[key] = None
        return self.cache[key]

    def day(self, d):
        """四來源齊全才回傳整日資料，否則 None（未公布／抓不到）。"""
        out = {}
        for kind in FETCHERS:
            v = self.get(kind, d)
            if v is None:
                return None
            out[kind] = v
        return out


def hist_row(iso, day):
    return [iso,
            round(day["twse_margin"]["amt"], 1),
            day["twse_margin"]["lots"],
            day["tpex_margin"]["lots"],
            round(day["twse_lend"]["total"], 3),
            round(day["tpex_lend"]["total"], 3),
            round(day["tpex_margin"]["amt"], 1)]


def build_stocks(day):
    """個股 [融資張, 融資增減, 借券張, 借券增減]：上市＋上櫃聯集，增減用各表前日餘額。"""
    stocks = {}

    def put(code, margin=None, lend=None):
        cur = stocks.setdefault(code, [0, 0, 0.0, 0.0])
        if margin is not None:
            cur[0] = int(margin[0])
            cur[1] = int(margin[0] - margin[1])
        if lend is not None:
            cur[2] = round(lend[0], 3)
            cur[3] = round(lend[0] - lend[1], 3)

    for code, v in day["twse_margin"]["stocks"].items():
        put(code, margin=v)
    for code, v in day["twse_lend"]["stocks"].items():
        put(code, lend=v)
    for code, v in day["tpex_margin"]["stocks"].items():
        put(code, margin=v)
    for code, v in day["tpex_lend"]["stocks"].items():
        put(code, lend=v)
    return stocks


def main(now=None):
    now = now or datetime.now(TPE)
    margin = load("MARGIN.json", {}) or {}
    hist = load("MARGINHIST.json", []) or []
    hist = sorted([r for r in hist if r and r[0]], key=lambda r: r[0])
    f = Fetcher()
    info = {"added": [], "filledOtcAmt": [], "repairedDoubleCount": False,
            "keptPrevious": False}

    # 找四來源齊全的最新交易日（當日未公布自動退前一交易日）
    latest = None
    latest_day = None
    for back in range(SCAN_BACK_DAYS + 1):
        d = now.date() - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        day = f.day(d)
        if day is not None:
            latest, latest_day = d, day
            break

    # 修復舊版上市借券雙倍計算（含「合計」列）：歷史最後一列約為真值兩倍時整欄除以 2
    if hist:
        last_d = datetime.strptime(hist[-1][0], "%Y-%m-%d").date()
        lend = f.get("twse_lend", last_d)
        if lend and hist[-1][4] and 1.9 < hist[-1][4] / lend["total"] < 2.1:
            for r in hist:
                if r[4] is not None:
                    r[4] = round(r[4] / 2, 3)
            info["repairedDoubleCount"] = True
            if margin.get("date") == hist[-1][0] and margin.get("twseLend"):
                margin["twseLend"] = round(margin["twseLend"] / 2, 3)
                margin["twseLendChg"] = round((margin.get("twseLendChg") or 0) / 2, 3)
            if isinstance(margin.get("stocks"), dict):
                margin["stocks"].pop("", None)

    # 回補缺漏交易日（近 SCAN_BACK_DAYS 天內的平日、且不晚於最新齊全日）
    if latest is not None:
        have = {r[0] for r in hist}
        for back in range(SCAN_BACK_DAYS + 1):
            d = now.date() - timedelta(days=back)
            iso = d.isoformat()
            if d.weekday() >= 5 or d > latest or iso in have:
                continue
            if hist and iso < hist[0][0]:
                continue
            day = latest_day if d == latest else f.day(d)
            if day is not None:
                hist.append(hist_row(iso, day))
                info["added"].append(iso)
        hist.sort(key=lambda r: r[0])

    # 補齊歷史列尚未公布的上櫃融資金額（null → 總結金額）
    for r in hist[-10:]:
        if len(r) > 6 and r[6] is None:
            d = datetime.strptime(r[0], "%Y-%m-%d").date()
            tp = f.get("tpex_margin", d)
            if tp is not None:
                r[6] = round(tp["amt"], 1)
                info["filledOtcAmt"].append(r[0])

    if latest is None or (margin.get("date") and latest.isoformat() < margin["date"]):
        # 抓不到更新的齊全日：保留前值（僅存回上面的修復/補齊）
        info["keptPrevious"] = True
        info["date"] = margin.get("date")
        info["stocksDate"] = margin.get("stocksDate")
        info["otcAmtDate"] = margin.get("otcAmtDate")
        # 若主日期的上櫃金額剛補齊，同步 MARGIN 金額欄
        for i, r in enumerate(hist):
            if r[0] == margin.get("date") and len(r) > 6 and r[6] is not None \
                    and (margin.get("otcAmtDate") or "") < r[0]:
                prev_amt = hist[i - 1][6] if i > 0 and len(hist[i - 1]) > 6 else None
                margin["otcMarginAmt"] = r[6]
                if prev_amt is not None:
                    margin["otcMarginAmtChg"] = round(r[6] - prev_amt, 1)
                margin["otcAmtDate"] = r[0]
                info["otcAmtDate"] = r[0]
        hist = hist[-KEEP_HIST:]
        if margin:
            save("MARGIN.json", margin)
        save("MARGINHIST.json", hist)
        return info

    iso = latest.isoformat()
    row = hist_row(iso, latest_day)
    hist = [r for r in hist if r[0] != iso] + [row]
    hist.sort(key=lambda r: r[0])
    idx = [r[0] for r in hist].index(iso)
    prev = hist[idx - 1] if idx > 0 else None

    def chg_amt(today_unrounded, prev_idx, fallback=None):
        pv = prev[prev_idx] if prev and len(prev) > prev_idx else None
        if pv is None:
            pv = fallback
        return round(today_unrounded - pv, 1) if pv is not None else 0.0

    def chg_val(today, prev_idx):
        pv = prev[prev_idx] if prev and len(prev) > prev_idx else None
        return today - pv if pv is not None else 0

    tw, tp = latest_day["twse_margin"], latest_day["tpex_margin"]
    twl, tpl = latest_day["twse_lend"], latest_day["tpex_lend"]
    margin = {
        "date": iso,
        "twseMarginAmt": round(tw["amt"], 1),
        "twseMarginAmtChg": chg_amt(tw["amt"], 1),
        "twseMarginLots": tw["lots"],
        "twseMarginLotsChg": int(chg_val(tw["lots"], 2)),
        "otcMarginLots": tp["lots"],
        "otcMarginLotsChg": int(chg_val(tp["lots"], 3)),
        "otcMarginAmt": round(tp["amt"], 1),
        "otcMarginAmtChg": chg_amt(tp["amt"], 6, fallback=margin.get("otcMarginAmt")),
        "twseLend": round(twl["total"], 3),
        "twseLendChg": round(chg_val(twl["total"], 4), 3),
        "otcLend": round(tpl["total"], 3),
        "otcLendChg": round(chg_val(tpl["total"], 5), 3),
        "stocks": build_stocks(latest_day),
        "stocksDate": iso,
        "otcAmtDate": iso,
    }
    hist = hist[-KEEP_HIST:]
    save("MARGIN.json", margin)
    save("MARGINHIST.json", hist)
    info.update({"date": iso, "stocksDate": iso, "otcAmtDate": iso,
                 "twseMarginAmt": margin["twseMarginAmt"],
                 "twseMarginAmtChg": margin["twseMarginAmtChg"],
                 "twseMarginLots": margin["twseMarginLots"],
                 "otcMarginAmt": margin["otcMarginAmt"],
                 "otcMarginAmtChg": margin["otcMarginAmtChg"],
                 "otcMarginLots": margin["otcMarginLots"],
                 "twseLend": margin["twseLend"], "otcLend": margin["otcLend"],
                 "stocks": len(margin["stocks"]), "histRows": len(hist)})
    return info


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False))

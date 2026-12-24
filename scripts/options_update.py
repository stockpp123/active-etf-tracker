#!/usr/bin/env python3
"""台指選擇權部位更新（OPTDATA / OPTEXTRA / OPTFUT），19:45 full 模式盤後跑。

資料來源（2026-12-24 以 12/23 基準檔逐欄驗證過公式與數值）：
  主：FinMind 公開 API（免 token）
    - TaiwanOptionDaily (TXO, trading_session=position)：各合約履約價未平倉與結算價
    - TaiwanOptionInstitutionalInvestors (TXO)：三大法人買權/賣權淨部位（分計）
    - TaiwanFuturesInstitutionalInvestors (TX)：三大法人台指期未平倉
    - TaiwanStockPrice (TAIEX)：近 20 日實際波動
  輔：期交所官網 CSV（Big5）
    - optDataDown：契約到期日對照（FinMind 無到期日；抓不到改用規則推算，
      月選第 3 個週三、週三選第 n 個週三、週五選第 n 個週五，不含假日順延）
    - optContractsDateDown：三大法人選擇權未平倉契約金額淨額 → holders「偏向（億）」
      （= 金額淨額千元 / 100000；與買/賣權分計口數不同源，基準檔即如此）
  FinMind 選擇權行情抓不到時，改用期交所 optDataDown 的一般時段行情當備援。

計算（與基準檔 2026-12-23 對照還原）：
  - 合約：到期日在資料日之後、最近 7 個到期合約（週選＋月選依到期日排序）
  - 期貨推估 F：買賣權結算價最接近（|C-P| 最小）的履約價 K，F = K + C - P（平價）
  - 價平跨式：C、P 結算價在 F 處線性內插後相加；隱含範圍 = 最接近 F 的
    bars 履約價 ± 跨式 * sqrt(pi/2)（約 68%）；IV：Black-76 以跨式反解（T=天數/365）
  - 壓力 = F 上方 10% 內買權未平倉最多履約價；支撐 = F 下方 10% 內賣權最多
  - 最大痛苦點：全履約價（不限 ±10%）總賠付最小的履約價
  - bars：F ±10% 內且買＋賣未平倉 > 0 的履約價
    [履約價, 買權未平倉, 買權增減, 賣權未平倉, 賣權增減, 買權結算價, 賣權結算價]
    前一交易日無此合約（新上市）時增減為 null
  - 簡評：Put/Call 比（<40% 偏多過熱、40-65% 偏多、65-100% 平衡、>100% 偏空）
    與最大痛苦點距離（±2% 外加減分）合成標籤；IV >=30% 偏高、<=18% 偏低
  - rich 四卡：30 天 IV（各合約 IV 以總變異數內插）、隱含-實際（實際 =
    加權指數近 20 日 log 報酬樣本標準差 * sqrt(252)）、期限結構 7 天-90 天、
    偏斜（最接近 30 天到期合約 delta 0.25 賣權 IV - 買權 IV，Black-76）
  - 近 5 年百分位：本地無 5 年歷史可算，不造假——沿用前值並在卡片文字註明
    沿用日期；volDate 為本次 rich 數值日期。calib（過去準不準）為歷史統計，保留不動
  - holders 散戶 = -(外資+自營商+投信) 殘差；OPTFUT series = 外資淨空近 60 交易日滾動

抓不到或日期不符時保留前值不覆寫，絕不寫 0 或假資料。
main(now) 回傳 dict 說明各檔更新狀態與關鍵數字；也可直接執行。
"""
import csv
import io
import json
import math
import os
import statistics
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/124 Safari/537.36"}
FINMIND = "https://api.finmindtrade.com/api/v4/data"
TAIFEX = "https://www.taifex.com.tw/cht/3"
NAMES = ["外資", "自營商", "投信"]          # holders 順序（散戶最後）
FUT_NAMES = ["外資", "投信", "自營商"]       # OPTFUT rows 順序
TAIFEX_NAME = {"外資及陸資": "外資", "外資": "外資", "自營商": "自營商", "投信": "投信"}


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http_bytes(url, timeout=40):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def finmind(dataset, data_id, start, end):
    q = urllib.parse.urlencode({"dataset": dataset, "data_id": data_id,
                                "start_date": start, "end_date": end})
    obj = json.loads(http_bytes(f"{FINMIND}?{q}").decode("utf-8", "replace"))
    if obj.get("status") != 200:
        raise RuntimeError(f"finmind {dataset}: {obj.get('msg')}")
    return obj.get("data") or []


def taifex_csv(path, params):
    q = urllib.parse.urlencode(params)
    text = http_bytes(f"{TAIFEX}/{path}?{q}").decode("big5", "replace")
    rows = [r for r in csv.reader(io.StringIO(text)) if r and r[0].strip()]
    if len(rows) < 2:
        raise RuntimeError(f"taifex {path}: no rows")
    return rows


def num(s, default=None):
    try:
        return float(str(s).replace(",", "").strip())
    except Exception:
        return default


def clean(x, nd=2):
    """round 後整數值轉 int（與基準檔格式一致：1146 而非 1146.0）。"""
    if x is None:
        return None
    v = round(float(x), nd)
    return int(v) if v == int(v) else v


# ---------- 選擇權行情鏈 ----------
# chain[date][code][strike] = {"call": (oi, settle), "put": (oi, settle)}

def chain_finmind(start, end):
    rows = finmind("TaiwanOptionDaily", "TXO", start, end)
    chain = {}
    for r in rows:
        if r.get("trading_session") != "position":
            continue
        code = str(r["contract_date"]).strip()
        k = int(round(float(r["strike_price"])))
        slot = chain.setdefault(r["date"], {}).setdefault(code, {}).setdefault(k, {})
        slot[r["call_put"]] = (int(r["open_interest"]), float(r["settlement_price"]))
    return {d: c for d, c in chain.items() if c}


def chain_taifex(start, end):
    """期交所 optDataDown 一般時段；同時回傳 code -> 到期日對照。"""
    rows = taifex_csv("optDataDown", {
        "down_type": 1, "commodity_id": "TXO",
        "queryStartDate": start.replace("-", "/"),
        "queryEndDate": end.replace("-", "/")})
    chain, expiry = {}, {}
    for r in rows[1:]:
        if len(r) < 21 or r[17].strip() != "一般":
            continue
        d = r[0].strip().replace("/", "-")
        code = r[2].strip()
        k = int(round(num(r[3], 0)))
        side = "call" if r[4].strip() == "買權" else "put"
        oi = int(num(r[11], 0) or 0)
        settle = num(r[10], 0) or 0.0
        slot = chain.setdefault(d, {}).setdefault(code, {}).setdefault(k, {})
        slot[side] = (oi, settle)
        exp = r[20].strip()
        if len(exp) == 8 and exp.isdigit():
            expiry[code] = f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
    return {d: c for d, c in chain.items() if c}, expiry


def expiry_map_taifex(day):
    _, expiry = chain_taifex(day, day)
    return expiry


def nth_weekday(year, month, weekday, n):
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
    return d


def expiry_rule(code):
    """無期交所對照時的推算（不含假日順延，僅備援）。"""
    y, m = int(code[:4]), int(code[4:6])
    if len(code) > 6 and code[6] in "WF":
        return nth_weekday(y, m, 4 if code[6] == "F" else 2, int(code[7:]))
    return nth_weekday(y, m, 2, 3)


def label_of(code):
    if len(code) > 6 and code[6] == "F":
        return "週五選"
    if len(code) > 6 and code[6] == "W":
        return "週三選"
    return f"{int(code[4:6])}月選"


# ---------- Black-76 ----------

def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def b76(F, K, T, sig, side):
    d1 = (math.log(F / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    if side == "call":
        return F * _ncdf(d1) - K * _ncdf(d2)
    return K * _ncdf(-d2) - F * _ncdf(-d1)


def iv_solve(F, K, T, price, side="straddle"):
    if T <= 0 or price <= 0:
        return None
    intrinsic = abs(F - K) if side == "straddle" else max(
        0.0, (F - K) if side == "call" else (K - F))
    if price <= intrinsic:
        return None

    def val(sig):
        if side == "straddle":
            return b76(F, K, T, sig, "call") + b76(F, K, T, sig, "put")
        return b76(F, K, T, sig, side)

    lo, hi = 0.001, 3.0
    if val(hi) < price:
        return None
    for _ in range(70):
        mid = (lo + hi) / 2
        if val(mid) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---------- 單合約計算 ----------

def contract_stats(code, strikes):
    """回傳 F / 壓力 / 支撐 / 最大痛苦點 / 總未平倉；資料不足回 None。"""
    ks = sorted(strikes)
    call_oi = sum(strikes[k].get("call", (0, 0))[0] for k in ks)
    put_oi = sum(strikes[k].get("put", (0, 0))[0] for k in ks)
    atm = None
    for k in ks:
        c = strikes[k].get("call")
        p = strikes[k].get("put")
        if c and p and c[1] > 0 and p[1] > 0:
            diff = abs(c[1] - p[1])
            if atm is None or diff < atm[0]:
                atm = (diff, k, k + c[1] - p[1])
    if atm is None or call_oi + put_oi == 0:
        return None
    F = atm[2]
    pressure = support = None
    for k in ks:
        if F < k <= F * 1.1:
            oi = strikes[k].get("call", (0, 0))[0]
            if pressure is None or oi > pressure[1]:
                pressure = (k, oi)
        if F * 0.9 <= k < F:
            oi = strikes[k].get("put", (0, 0))[0]
            if support is None or oi > support[1]:
                support = (k, oi)
    max_pain, best = None, None
    for s in ks:
        pain = sum(max(0, s - k) * strikes[k].get("call", (0, 0))[0]
                   + max(0, k - s) * strikes[k].get("put", (0, 0))[0] for k in ks)
        if best is None or pain < best or (pain == best and abs(s - F) < abs(max_pain - F)):
            max_pain, best = s, pain
    return {"futures": F, "callOi": call_oi, "putOi": put_oi,
            "pressure": pressure, "support": support, "maxPain": max_pain}


def interp_price(strikes, side, x):
    pts = [(k, strikes[k][side][1]) for k in sorted(strikes)
           if side in strikes[k] and strikes[k][side][1] > 0]
    if not pts:
        return None
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for (k1, v1), (k2, v2) in zip(pts, pts[1:]):
        if k1 <= x <= k2:
            return v1 + (v2 - v1) * (x - k1) / (k2 - k1)
    return None


def verdict(pc, max_pain, F, iv):
    score, reasons = 0, []
    pct = round(pc * 100) if pc is not None else None
    if pc is None:
        reasons.append("Put/Call 比無法計算（買權未平倉為 0）")
    elif pc < 0.40:
        score += 2
        reasons.append(f"Put/Call 比 {pct}% 過低，押漲部位遠多於押跌，短線追價風險高")
    elif pc < 0.65:
        score += 1
        reasons.append(f"Put/Call 比 {pct}%，買權部位明顯多於賣權，籌碼偏多")
    elif pc <= 1.0:
        reasons.append(f"Put/Call 比 {pct}%，多空部位接近平衡")
    elif pc <= 1.6:
        score -= 1
        reasons.append(f"Put/Call 比 {pct}%，賣權避險部位偏多，籌碼偏空")
    else:
        score -= 2
        reasons.append(f"Put/Call 比 {pct}% 過高，押跌避險部位遠多於押漲，短線殺低風險高")
    dist = (max_pain / F - 1) * 100 if max_pain and F else 0.0
    if dist > 2:
        score += 1
        reasons.append(f"最大痛苦點 {max_pain:,} 高於期貨推估 {dist:.1f}%，接近到期有往上吸的力道")
    elif dist < -2:
        score -= 1
        reasons.append(f"最大痛苦點 {max_pain:,} 低於期貨推估 {abs(dist):.1f}%，接近到期有往下吸的力道")
    else:
        reasons.append(f"最大痛苦點與期貨推估接近（{dist:+.1f}%），吸力不強")
    if iv is None:
        reasons.append("隱含波動率無法反解")
    elif iv >= 30:
        reasons.append(f"隱含波動率 {iv:.1f}% 偏高，市場預期大波動、選擇權偏貴")
    elif iv <= 18:
        reasons.append(f"隱含波動率 {iv:.1f}% 偏低，市場預期平靜、選擇權偏便宜")
    else:
        reasons.append(f"隱含波動率 {iv:.1f}% 中性")
    label = ("偏多" if score >= 2 else "中性偏多" if score == 1 else
             "中性" if score == 0 else "中性偏空" if score == -1 else "偏空")
    overheated = None
    if pc is not None and pc < 0.40:
        overheated = "偏多過熱"
    elif pc is not None and pc > 1.6:
        overheated = "偏空過熱"
    return {"label": label, "overheated": overheated, "reasons": reasons}


def build_optdata(chain, day, prev_day, expiry):
    day_d = date.fromisoformat(day)
    codes = []
    for code, strikes in chain[day].items():
        exp = expiry.get(code)
        exp_d = date.fromisoformat(exp) if exp else expiry_rule(code)
        if exp_d > day_d:
            codes.append((exp_d, code))
    codes.sort()
    contracts = []
    for exp_d, code in codes[:7]:
        strikes = chain[day][code]
        st = contract_stats(code, strikes)
        if st is None:
            continue
        F = st["futures"]
        dte = (exp_d - day_d).days
        c_atm = interp_price(strikes, "call", F)
        p_atm = interp_price(strikes, "put", F)
        straddle = (c_atm + p_atm) if c_atm is not None and p_atm is not None else None
        iv = iv_solve(F, F, dte / 365, straddle) if straddle else None
        iv_pct = iv * 100 if iv else None
        prev_strikes = chain.get(prev_day, {}).get(code) if prev_day else None
        prev_st = contract_stats(code, prev_strikes) if prev_strikes else None
        bars = []
        for k in sorted(strikes):
            if not (F * 0.9 <= k <= F * 1.1):
                continue
            co, cs = strikes[k].get("call", (0, None))
            po, ps = strikes[k].get("put", (0, None))
            if co + po == 0:
                continue
            if prev_strikes is None:
                cd = pd = None
            else:
                cd = co - prev_strikes.get(k, {}).get("call", (0, 0))[0]
                pd = po - prev_strikes.get(k, {}).get("put", (0, 0))[0]
            bars.append([k, co, cd, po, pd,
                         clean(cs) if cs else None, clean(ps) if ps else None])
        if straddle and bars:
            mid = min((b[0] for b in bars), key=lambda k: abs(k - F))
            half = round(straddle * math.sqrt(math.pi / 2))
            range_low, range_high = mid - half, mid + half
        else:
            range_low = range_high = None
        pc = st["putOi"] / st["callOi"] if st["callOi"] else None
        contracts.append({
            "code": code,
            "expiry": exp_d.isoformat(),
            "label": label_of(code),
            "daysToExpiry": dte,
            "futures": clean(F, 1),
            "callOi": st["callOi"],
            "putOi": st["putOi"],
            "pcRatio": round(pc, 4) if pc is not None else None,
            "straddle": clean(straddle),
            "straddlePct": round(straddle / F * 100, 2) if straddle else None,
            "rangeLow": range_low,
            "rangeHigh": range_high,
            "pressure": ({"strike": st["pressure"][0], "oi": st["pressure"][1],
                          "distPct": round((st["pressure"][0] / F - 1) * 100, 2)}
                         if st["pressure"] else None),
            "support": ({"strike": st["support"][0], "oi": st["support"][1],
                         "distPct": round((st["support"][0] / F - 1) * 100, 2)}
                        if st["support"] else None),
            "prevPressureStrike": prev_st["pressure"][0] if prev_st and prev_st["pressure"] else None,
            "prevSupportStrike": prev_st["support"][0] if prev_st and prev_st["support"] else None,
            "maxPain": st["maxPain"],
            "prevMaxPain": prev_st["maxPain"] if prev_st else None,
            "iv": round(iv_pct, 2) if iv_pct else None,
            "verdict": verdict(pc, st["maxPain"], F, iv_pct),
            "bars": bars,
        })
    if not contracts:
        return None
    tot_c = sum(c["callOi"] for c in contracts)
    tot_p = sum(c["putOi"] for c in contracts)
    return {"date": day, "prevDate": prev_day,
            "allPcRatio": round(tot_p / tot_c, 4) if tot_c else None,
            "contracts": contracts}


# ---------- OPTEXTRA：holders / rich / three ----------

def build_holders(day):
    """買/賣權淨部位 FinMind 分計；偏向（億）期交所金額淨額；散戶殘差。"""
    rows = finmind("TaiwanOptionInstitutionalInvestors", "TXO", day, day)
    net = {}
    for r in rows:
        if r["date"] != day:
            continue
        name = TAIFEX_NAME.get(r["institutional_investors"])
        if not name:
            continue
        side = "call" if r["call_put"] == "買權" else "put"
        net.setdefault(name, {})[side] = (
            int(r["long_open_interest_balance_volume"])
            - int(r["short_open_interest_balance_volume"]))
    if any(n not in net or "call" not in net[n] or "put" not in net[n] for n in NAMES):
        raise RuntimeError("finmind option institutional incomplete")
    rows = taifex_csv("optContractsDateDown", {
        "queryStartDate": day.replace("-", "/"),
        "queryEndDate": day.replace("-", "/"), "commodityId": "TXO"})
    bias = {}
    for r in rows[1:]:
        if len(r) < 15 or r[0].strip().replace("/", "-") != day:
            continue
        name = TAIFEX_NAME.get(r[2].strip())
        if name:
            bias[name] = (num(r[14], 0) or 0) / 100000  # 千元 -> 億
    if any(n not in bias for n in NAMES):
        raise RuntimeError("taifex optContracts incomplete")
    holders = [[n, net[n]["call"], net[n]["put"], round(bias[n], 2)] for n in NAMES]
    holders.append(["散戶",
                    -sum(net[n]["call"] for n in NAMES),
                    -sum(net[n]["put"] for n in NAMES),
                    round(-sum(bias[n] for n in NAMES), 2)])
    return holders


def iv_at_days(contracts, days):
    pts = sorted((c["daysToExpiry"], c["iv"]) for c in contracts if c["iv"])
    if not pts:
        return None
    if days <= pts[0][0]:
        return pts[0][1]
    if days >= pts[-1][0]:
        return pts[-1][1]
    for (d1, v1), (d2, v2) in zip(pts, pts[1:]):
        if d1 <= days <= d2:
            var = v1 * v1 * d1 + (v2 * v2 * d2 - v1 * v1 * d1) * (days - d1) / (d2 - d1)
            return math.sqrt(var / days)
    return None


def skew_of(chain, day, contract):
    """最接近 30 天到期合約 delta 0.25 賣權 IV - 買權 IV（點）。"""
    strikes = chain[day][contract["code"]]
    F = contract["futures"]
    T = contract["daysToExpiry"] / 365
    out = {}
    for side, target in (("call", 0.25), ("put", -0.25)):
        cand = []
        for k in sorted(strikes):
            if side not in strikes[k]:
                continue
            price = strikes[k][side][1]
            iv = iv_solve(F, k, T, price, side)
            if not iv:
                continue
            d1 = (math.log(F / k) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
            delta = _ncdf(d1) if side == "call" else _ncdf(d1) - 1
            cand.append((delta, iv * 100))
        cand.sort()
        val = None
        for (x1, y1), (x2, y2) in zip(cand, cand[1:]):
            if x1 <= target <= x2 and x2 != x1:
                val = y1 + (y2 - y1) * (target - x1) / (x2 - x1)
                break
        out[side] = val
    if out["call"] is None or out["put"] is None:
        return None
    return out["put"] - out["call"]


def realized_vol(day):
    start = (date.fromisoformat(day) - timedelta(days=50)).isoformat()
    rows = finmind("TaiwanStockPrice", "TAIEX", start, day)
    closes = [(r["date"], float(r["close"])) for r in rows if r["date"] <= day]
    closes.sort()
    if len(closes) < 21 or closes[-1][0] != day:
        return None
    cs = [c for _, c in closes[-21:]]
    rets = [math.log(cs[i] / cs[i - 1]) for i in range(1, len(cs))]
    return statistics.stdev(rets) * math.sqrt(252) * 100


def signed_pts(v):
    return f"{'−' if v < 0 else '+'}{abs(v):.1f} 點"


def build_rich_three(optdata, chain, day, prev_extra):
    contracts = optdata["contracts"]
    iv30 = iv_at_days(contracts, 30)
    iv7 = iv_at_days(contracts, 7)
    iv90 = iv_at_days(contracts, 90)
    rv = realized_vol(day)
    near30 = min(contracts, key=lambda c: abs(c["daysToExpiry"] - 30))
    skew = skew_of(chain, day, near30)
    if None in (iv30, iv7, iv90, rv, skew):
        return None
    prev_rich = (prev_extra or {}).get("rich") or []
    prev_vol = (prev_extra or {}).get("volDate")

    def pct(i):
        return prev_rich[i][2] if i < len(prev_rich) else None

    def prev_val(i):
        return prev_rich[i][1] if i < len(prev_rich) else "—"

    def pct_text(i):
        p = pct(i)
        if p is None:
            return "近 5 年百分位歷史不足，未提供"
        return f"近 5 年第 {p} 百分位（沿用 {prev_vol}）"

    diff = iv30 - rv
    term = iv7 - iv90
    rich = [
        ["30 天隱含波動率", f"{iv30:.1f}%", pct(0),
         f"{pct_text(0)} · 前值 {prev_val(0)}",
         f"換算每天約 ±{iv30 / math.sqrt(252):.1f}%",
         "IV 處歷史高檔，選擇權本身很貴。" if (pct(0) or 0) >= 80 else
         "IV 處歷史低檔，選擇權本身便宜。" if (pct(0) or 100) <= 20 else
         "IV 在歷史中段，選擇權價格中性。"],
        ["隱含 − 實際波動", signed_pts(diff), pct(1),
         f"{pct_text(1)} · 前值 {prev_val(1)}",
         f"加權指數近 20 日實際波動 {rv:.1f}%",
         "比實際波動便宜，市場認為最近的震盪不會持續。" if diff < 0 else
         "比實際波動貴，市場預期接下來波動比最近更大。"],
        ["期限結構（7 天 − 90 天）", signed_pts(term), pct(2),
         f"{pct_text(2)} · 前值 {prev_val(2)}",
         f"7 天 {iv7:.1f}% · 90 天 {iv90:.1f}%",
         "近的比遠的便宜，沒有倒掛，市場怕的不是眼前幾天。" if term < 0 else
         "近的比遠的貴，期限結構倒掛，市場在防眼前幾天的波動。"],
        ["偏斜（價外賣權 − 買權）", signed_pts(skew), pct(3),
         f"{pct_text(3)} · 前值 {prev_val(3)}",
         f"近 30 天合約（{near30['daysToExpiry']} 天到期）、delta 0.25 的賣權與買權",
         "防跌保險偏貴，避險需求仍強。" if skew >= 2 else
         "防跌保險不貴，避險需求平淡。"],
    ]
    first = contracts[0]
    exp = date.fromisoformat(first["expiry"])
    three = [
        ["選擇權很貴" if iv30 >= 30 else "選擇權便宜" if iv30 <= 18 else "選擇權價格中性",
         f"30 天隱含波動率 {iv30:.1f}%，{pct_text(0)}，"
         + (f"但比指數最近實際的波動（{rv:.1f}%）還便宜 {abs(diff):.1f} 點"
            " —— 市場認為最近的震盪不會持續。" if diff < 0 else
            f"比指數最近實際的波動（{rv:.1f}%）還貴 {diff:.1f} 點"
            " —— 市場預期接下來波動更大。")],
        ["防跌的保險特別貴" if skew >= 5 else "防跌保險偏貴" if skew >= 2 else "防跌保險不貴",
         f"價外賣權比價外買權貴 {skew:.1f} 點（{pct_text(3)}）。"],
        [f"{first['label']}隱含範圍",
         f"{exp.month}/{exp.day} 到期的{first['label']}，選擇權價格隱含到期前漲跌約 "
         f"±{first['straddlePct']:.1f}%（{first['rangeLow']:,}～{first['rangeHigh']:,}，約 68% 機率）。"],
    ]
    return {"volDate": day, "three": three, "rich": rich,
            "metrics": {"iv30": round(iv30, 2), "rv20": round(rv, 2),
                        "iv7": round(iv7, 2), "iv90": round(iv90, 2),
                        "skew": round(skew, 2), "skewContract": near30["code"]}}


# ---------- OPTFUT ----------

def build_optfut(day, prev_fut):
    start = (date.fromisoformat(day) - timedelta(days=120)).isoformat()
    rows = finmind("TaiwanFuturesInstitutionalInvestors", "TX", start, day)
    by_day = {}
    for r in rows:
        name = TAIFEX_NAME.get(r["institutional_investors"])
        if not name or r["date"] > day:
            continue
        by_day.setdefault(r["date"], {})[name] = (
            int(r["long_open_interest_balance_volume"]),
            int(r["short_open_interest_balance_volume"]))
    days = sorted(d for d in by_day if all(n in by_day[d] for n in FUT_NAMES))
    if not days or days[-1] != day:
        raise RuntimeError("finmind futures institutional: target day missing")
    prev_day = days[-2] if len(days) > 1 else None
    out_rows = []
    for n in FUT_NAMES:
        lng, sht = by_day[day][n]
        net = lng - sht
        prev_net = (by_day[prev_day][n][0] - by_day[prev_day][n][1]) if prev_day else net
        out_rows.append([n, net, net - prev_net, lng, sht])
    series = {d: -(by_day[d]["外資"][0] - by_day[d]["外資"][1]) for d in days}
    for d, v in (prev_fut or {}).get("series", []):   # 抓取範圍外保留舊點
        series.setdefault(d, v)
    merged = [[d, series[d]] for d in sorted(series) if d <= day][-60:]
    return {"date": day, "prevDate": prev_day, "rows": out_rows, "series": merged}


def build_optfut_taifex(day, prev_fut):
    """FinMind 失敗備援：期交所單日三大法人台指期，series 沿用舊檔滾動。"""
    rows = taifex_csv("futContractsDateDown", {
        "queryStartDate": day.replace("-", "/"),
        "queryEndDate": day.replace("-", "/"), "commodityId": "TXF"})
    pos = {}
    for r in rows[1:]:
        if len(r) < 15 or r[0].strip().replace("/", "-") != day:
            continue
        name = TAIFEX_NAME.get(r[2].strip())
        if name:
            pos[name] = (int(num(r[9], 0) or 0), int(num(r[11], 0) or 0))
    if any(n not in pos for n in FUT_NAMES):
        raise RuntimeError("taifex futContracts incomplete")
    prev_rows = {r[0]: r for r in (prev_fut or {}).get("rows", [])}
    prev_date = (prev_fut or {}).get("date")
    out_rows = []
    for n in FUT_NAMES:
        lng, sht = pos[n]
        net = lng - sht
        delta = net - prev_rows[n][1] if n in prev_rows and prev_date != day else 0
        out_rows.append([n, net, delta, lng, sht])
    series = {d: v for d, v in (prev_fut or {}).get("series", [])}
    series[day] = -(pos["外資"][0] - pos["外資"][1])
    merged = [[d, series[d]] for d in sorted(series) if d <= day][-60:]
    return {"date": day,
            "prevDate": prev_date if prev_date != day else (prev_fut or {}).get("prevDate"),
            "rows": out_rows, "series": merged}


# ---------- main ----------

def main(now=None):
    now = now or datetime.now(TPE)
    info = {"status": "kept"}
    prev_data = load("OPTDATA.json") or {}
    prev_extra = load("OPTEXTRA.json") or {}
    prev_fut = load("OPTFUT.json") or {}

    # 目標日：最近一個已有盤後未平倉的交易日（今天未收盤前不算今天）
    end = now.date()
    start = (end - timedelta(days=12)).isoformat()
    chain, source, expiry = None, None, {}
    try:
        chain = chain_finmind(start, end.isoformat())
        source = "finmind"
    except Exception as e:
        info["finmindError"] = str(e)
    if not chain:
        try:
            chain, expiry = chain_taifex(start, end.isoformat())
            source = "taifex"
        except Exception as e:
            info["taifexError"] = str(e)
    if not chain:
        info["reason"] = "選擇權行情兩來源皆抓不到，保留前值"
        return info
    days = sorted(d for d in chain
                  if not (d == end.isoformat() and now.hour < 15))
    if not days:
        info["reason"] = "尚無盤後資料，保留前值"
        return info
    day = days[-1]
    prev_day = days[-2] if len(days) > 1 else None
    info.update({"date": day, "prevDate": prev_day, "source": source})
    if prev_data.get("date") and day < prev_data["date"]:
        info["reason"] = f"抓到 {day} 比現有 {prev_data['date']} 舊，保留前值"
        return info

    if not expiry:
        try:
            expiry = expiry_map_taifex(day)
            info["expirySource"] = "taifex"
        except Exception as e:
            info["expirySource"] = f"rule-fallback ({e})"

    optdata = build_optdata(chain, day, prev_day, expiry)
    if not optdata:
        info["reason"] = "合約計算失敗，保留前值"
        return info
    optdata = {"date": optdata["date"], "prevDate": optdata["prevDate"],
               "source": source, "allPcRatio": optdata["allPcRatio"],
               "contracts": optdata["contracts"]}
    save("OPTDATA.json", optdata)
    info["optdata"] = "updated"
    info["allPcRatio"] = optdata["allPcRatio"]
    info["contracts"] = [[c["code"], c["expiry"], c["futures"], c["callOi"],
                          c["putOi"], c["pcRatio"], c["iv"], c["maxPain"]]
                         for c in optdata["contracts"]]

    # OPTEXTRA：holders 與 rich/three 分開成敗，失敗保留前值
    extra = dict(prev_extra)
    try:
        extra["holders"] = build_holders(day)
        info["holders"] = "updated"
        info["holdersRows"] = extra["holders"]
    except Exception as e:
        info["holders"] = f"kept ({e})"
    if prev_extra.get("volDate") == day:
        info["rich"] = "kept (volDate 已是當日，避免前值被同日覆寫)"
    else:
        try:
            rich = build_rich_three(optdata, chain, day, prev_extra)
        except Exception as e:
            rich = None
            info["richError"] = str(e)
        if rich:
            extra["volDate"] = rich["volDate"]
            extra["three"] = rich["three"]
            extra["rich"] = rich["rich"]
            info["rich"] = "updated (百分位沿用前值並註明)"
            info["volMetrics"] = rich["metrics"]
        else:
            info["rich"] = "kept (IV/RV/偏斜算不出)"
    # 欄位順序與基準檔一致：volDate, three, holders, rich, calib
    extra = {k: extra[k] for k in ("volDate", "three", "holders", "rich", "calib")
             if k in extra}
    if extra != prev_extra:
        save("OPTEXTRA.json", extra)
    info["volDate"] = extra.get("volDate")

    # OPTFUT
    try:
        fut = build_optfut(day, prev_fut)
        info["optfutSource"] = "finmind"
    except Exception as e:
        info["optfutFinmindError"] = str(e)
        try:
            fut = build_optfut_taifex(day, prev_fut)
            info["optfutSource"] = "taifex"
        except Exception as e2:
            fut = None
            info["optfut"] = f"kept ({e2})"
    if fut:
        if not prev_fut.get("date") or fut["date"] >= prev_fut["date"]:
            save("OPTFUT.json", fut)
            info["optfut"] = "updated"
            info["optfutRows"] = fut["rows"]
            info["seriesLen"] = len(fut["series"])
            info["seriesTail"] = fut["series"][-3:]
        else:
            info["optfut"] = "kept (比現有舊)"

    info["status"] = "updated"
    return info


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=1))

#!/usr/bin/env python3
"""穩健出量 A/B/C 三版＋品質趨勢＋綜合聯集（2026-12-26 統一口徑優化版 opt，
取代舊條件）＋旺季品質＋週K突破＋月強週量3.0＋月強優化版＋月強三率版
掃描（19:45 full 滾動）。W/K/T/O 四版條件不變（見各段註解）。
X版「月強三率版」（2026-12-26 加入，同日改月K>60＋沒三率數據不入選）：
  月K（上一完整月、還原價）>60、
  月MA6乖離+2~10%、120日報酬>+15%、20日均成交金額≥500萬元；
  三率數據須齊全（毛利率/營益率/淨利率 TTM 年增任一缺失不入選），
  且三率全<0 否決；依月K排序挑前8檔。回測（2016-2026、今日1,988檔＋
  2016後下市148檔真實價格納入、永遠排序、訊號次日收盤進場、
  停損-5%、移動停利20%、抱30日仍虧出場、最長抱60日、每日最多
  新進2檔、最多8檔、大盤≤MA60不新進場、成本0.585%）：
  勝率37.76%/盈虧比3.90/年化+22.48%/回撤-22.96%/490筆（2026-12-26再優化120日門檻+20%→+15%；原31.52%/4.33/+19.78%/-33.81%/552筆）
  （原月K>65＋沒數據不擋為37.83%/4.52/+28.50%/-19.51%/497筆；
  回測財報覆蓋率僅約73%，沒數據要擋在回測擋掉大量數據缺口與下市股，
  網頁端三率覆蓋率約93%，實際影響應小於回測顯示）。
  約60種基本面濾網挑選含過度配適，年化打折；頁面只列訊號，
  不追蹤停損/移動停利/到期出場。

共同定義：TREND＝收盤>MA20 且 MA20>MA60；RS＝個股60日報酬−大盤60日報酬（pp）；
VR5＝5日均量÷20日均量；月K＝上一個完成月的月K（9,3,3）；營收＝近1月營收YoY；
品質分＝品質8項（ROA>0、ROA連2季成長、營業現金流>0、非流動負債<近3季平均、
流動比>近5季平均、毛利率>近5季平均、資產週轉>近2季平均、近4季平均自由現金流>0）。
排序分數皆為候選池內百分位加權（滿分100），永遠排序取前N。
B版「穩健出量高勝率opt」：TREND、RS>0、20日均成交金額≥1,000萬元、VR5>0.9、
  營收>7.5%、月K>60、ROE（近四季）>8%、毛利率（單季）>20%；
  排序 RSx2＋營收x2＋出量＋月K，取前15檔。
A版「穩健出量2.2opt」：TREND、RS>0、成交≥500萬元、VR5>1.0、營收>10%、
  月K>40、ROE>10%、毛利率>20%、品質分≥6；排序 RSx2＋營收x2＋月Kx2，取前12檔。
C版「穩健出量2.5opt（無寬限）」：TREND、RS>3pp、成交≥2,000萬元、VR5>1.0、
  營收>15%、月K>40、ROE>15%、毛利率>25%；排序同A版，取前10檔。
  已移除舊版寬限延抱（掉出名單續列）邏輯，graceCount 恆為0。
Q版「品質趨勢opt」：營收>7.5%、品質分≥5、毛利率>20%、TREND、月K>60、
  VR5>1.0、RS>0；排序 營收＋ROA_TTM＋毛利改善＋FCF÷資產＋品質分x2，取前12檔。
  注意：整批資本支出資料不可得，每日掃描FCF以營業現金流（MOPS t163sb20）
  近似，與回測FCF口徑略有差異；毛利改善亦為掃描端近似定義。
U版「綜合聯集opt」：B版入選 ∪ Q版入選，再以 營收x2＋RS＋月K＋品質分＋ROA
  百分位排序截前15檔（缺值以最低處理）；qualCount 為截斷前聯集總數，標來源。
贏家延抱標記：前一交易日也在同一版入選名單者標「延抱」並計連續入選天數
  （回測延抱為60日再平衡時仍符合續抱；每日掃描以連續入選呈現），
  大盤<MA60減半提示。
回測（2026-12-26 統一口徑：2016-2026全上市櫃、訊號次日收盤進場、60日再平衡、
永遠排序取前N、延抱合併計筆、大盤<MA60曝險減半、成本0.585%；
勝率/盈虧比/年化/回撤）：
  B 高勝率opt 50.09%/2.34/+29.71%/-32.94%（約13.3檔，VR5>0.9）；
  A 2.2opt    48.38%/2.16/+36.08%/-29.69%（約7.8檔，成交≥500萬）；
  C 2.5opt    49.82%/2.48/+28.47%/-32.36%（約7.1檔，無寬限、營收>15%，降權）；
  Q 品質opt   54.07%/2.18/+36.26%/-30.19%（約10.2檔，毛利率>20%＋top12）；
  U 聯集opt   51.37%/2.13/+30.30%/-30.16%（約13.7檔，cap15，成分同步）。
  今日名單回溯有倖存者偏差（下市股不在名單），年化系統性高估；
  且經24,000組搜尋挑選，含過度配適。六個再平衡 offset 平均年化明顯較低
  （約 B+21.7%/A+21.7%/C+20.4%/Q+26.3%/U+23.5%）、最差回撤約-42%~-53%，
  頭條數字為錨點0結果，倉位規劃應以 offset 區間為準。
資料：證交所 MI_INDEX＋櫃買上櫃日報表（價格/量/成交金額/加權指數）、
證交所/櫃買 openapi 月營收、公開資訊觀測站 MOPS 逐季損益/資產負債表
（ROE＝近四季稅後淨利÷平均權益，毛利率＝單季毛利÷單季營收；
季報以申報期限日後視為已知）。狀態存 data/ROBUSTSTATE.json 增量滾動，
結果存 data/ROBUSTSCAN.json 近10日。抓不到保留前值並標日期，不假造。
首次無狀態時往回抓約460曆日暖機（較慢）；本機可用 ROBUST_SEED_DIR
指向 strategy-book 資料目錄快速種子。
"""
import copy
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def http(url, data=None, timeout=60):
    cmd = ["curl", "-s", "--max-time", str(timeout), "-A", UA]
    if data:
        cmd += ["-d", data]
    cmd.append(url)
    for a in range(4):
        out = subprocess.run(cmd, capture_output=True)
        if out.stdout:
            return out.stdout.decode("utf-8", "ignore")
        time.sleep(2 * (a + 1))
    raise RuntimeError(url)


def http_json(url, timeout=60):
    last = None
    for a in range(5):
        try:
            return json.loads(http(url, timeout=timeout))
        except Exception as e:
            last = e
            time.sleep(3 * (a + 1))
    raise last


def num(s):
    try:
        return float(str(s).replace(",", "").replace("+", "").strip())
    except Exception:
        return 0.0


def is_stock(code):
    return len(code) == 4 and code.isdigit() and not code.startswith("00")


# ---------- 每日行情 ----------
def fetch_day(ds):
    """{code:[name,market,close,chg,high,low,volLots,amtWan]}, taiexClose 或 None。"""
    cache = f"/tmp/robust{ds}.json"
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            d = json.load(f)
            return d["rows"], d["taiex"]
    tw = http_json("https://www.twse.com.tw/exchangeReport/MI_INDEX"
                   f"?response=json&date={ds}&type=ALLBUT0999")
    rows, taiex = {}, None
    for t in tw.get("tables", []):
        title = t.get("title") or ""
        if "價格指數" in title and "證券交易所" in title:
            for r in t.get("data", []):
                if "發行量加權股價指數" in str(r[0]):
                    taiex = num(r[1])
        if "每日收盤行情" in title:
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
                              num(r[6]) or close, num(r[7]) or close,
                              round(num(r[2]) / 1000), round(num(r[4]) / 10000)]
    if not rows:
        return None, None
    d = f"{ds[:4]}/{ds[4:6]}/{ds[6:]}"
    tp = http_json("https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
                   f"?date={d}&type=EW&response=json", timeout=90)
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
                          num(r[5]) or close, num(r[6]) or close,
                          round(num(r[7]) / 1000), round(num(r[8]) / 10000)]
    with open(cache, "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "taiex": taiex}, f, ensure_ascii=False)
    return rows, taiex


def apply_day(state, iso, rows, taiex):
    """state.stocks[code]=[name,market,closes61,vols20,amts20,months24,chg,volLots,weeks72]
    months=[[yyyymm,月高,月低,月收,月量張],...]（舊state無第5欄）
    weeks=[[isoYear*100+isoWeek,週高,週收,週量張,週低],...]（週低週K用，舊state無第5欄）"""
    ym = iso[:4] + iso[5:7]
    for code, (name, market, close, chg, high, low, vol, amt) in rows.items():
        s = state["stocks"].get(code)
        if s is None:
            s = [name, market, [], [], [], [], chg, vol, []]
            state["stocks"][code] = s
        if len(s) < 9:
            s.append([])
        s[0], s[1], s[6], s[7] = name, market, chg, vol
        s[2] = (s[2] + [close])[-121:]
        s[3] = (s[3] + [vol])[-20:]
        s[4] = (s[4] + [amt])[-20:]
        months = s[5]
        if months and months[-1][0] == ym:
            m = months[-1]
            m[1] = max(m[1], high); m[2] = min(m[2], low); m[3] = close
            if len(m) < 5:
                m.append(vol)
            else:
                m[4] += vol
        else:
            months.append([ym, high, low, close, vol])
            s[5] = months[-24:]
    _d = datetime.strptime(iso, "%Y-%m-%d").date()
    _wk = _d.isocalendar()[0] * 100 + _d.isocalendar()[1]
    for code, (name, market, close, chg, high, low, vol, amt) in rows.items():
        weeks = state["stocks"][code][8]
        if weeks and weeks[-1][0] == _wk:
            w = weeks[-1]
            w[1] = max(w[1], high); w[2] = close; w[3] += vol
            if len(w) < 5:
                w.append(low)
            else:
                w[4] = min(w[4], low)
        elif not weeks or weeks[-1][0] < _wk:
            weeks.append([_wk, high, close, vol, low])
            state["stocks"][code][8] = weeks[-72:]
    if taiex:
        state["taiex"] = (state.get("taiex") or [])[-60:] + [taiex]
    state["date"] = iso


def seed_from_local(state, base):
    """本機種子：strategy-book prices/*.json + taiex.json（至其最新日）。"""
    import glob
    tx_path = os.environ.get("ROBUST_TAIEX") or os.path.join(base, "taiex.json")
    tx = json.load(open(tx_path)) if os.path.exists(tx_path) else None
    uni = json.load(open(os.path.join(base, "data", "universe.json")))
    latest = None
    for code, name, mkt, cap in uni:
        if not is_stock(code):
            continue
        fn = os.path.join(base, "data", "prices", f"{code}.json")
        if not os.path.exists(fn):
            continue
        p = json.load(open(fn))
        rows = []
        for j, t in enumerate(p["ts"]):
            d = datetime.fromtimestamp(t, timezone.utc) + timedelta(hours=8)
            c = p["close"][j]
            if not c:
                continue
            rows.append((d.date(), c, p["high"][j] or c, p["low"][j] or c,
                         round((p["vol"][j] or 0) / 1000),
                         round((p["vol"][j] or 0) * c / 10000)))
        if len(rows) < 200:
            continue
        rows.sort()
        closes = [r[1] for r in rows][-121:]
        months = {}
        for d, c, h, l, v, a in rows:
            k = f"{d.year}{d.month:02d}"
            if k in months:
                m = months[k]; m[1] = max(m[1], h); m[2] = min(m[2], l); m[3] = c; m[4] += v
            else:
                months[k] = [k, h, l, c, v]
        chg = round((rows[-1][1] / rows[-2][1] - 1) * 100, 2) if len(rows) > 1 else 0
        weeks = {}
        for d, c, h, l, v, a in rows:
            k = d.isocalendar()[0] * 100 + d.isocalendar()[1]
            if k in weeks:
                w = weeks[k]; w[1] = max(w[1], h); w[2] = c; w[3] += v; w[4] = min(w[4], l)
            else:
                weeks[k] = [k, h, c, v, l]
        state["stocks"][code] = [name, "tse" if mkt == "twse" else "tpex", closes,
                                 [r[4] for r in rows][-20:], [r[5] for r in rows][-20:],
                                 [months[k] for k in sorted(months)][-24:], chg, rows[-1][4],
                                 [weeks[k] for k in sorted(weeks)][-72:]]
        latest = max(latest, rows[-1][0]) if latest else rows[-1][0]
    if tx and latest:
        seen = {}
        for t, c in zip(tx["ts"], tx["close"]):
            d = (datetime.fromtimestamp(t, timezone.utc) + timedelta(hours=8)).date()
            if d <= latest:
                seen[d] = c
        state["taiex"] = [seen[d] for d in sorted(seen)][-61:]
    state["date"] = latest.isoformat() if latest else None
    print(f"robust seed local: {len(state['stocks'])} stocks to {state['date']}")
    return state


# ---------- 基本面 ----------
def fetch_revenue():
    """{code: yoyPct}, 資料年月字串。證交所/櫃買 openapi 最新月營收。"""
    out, ym = {}, None
    for url in ["https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
                "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"]:
        data = http_json(url, timeout=90)
        for r in data:
            code = r.get("公司代號", "")
            if is_stock(code):
                out[code] = num(r.get("營業收入-去年同月增減(%)"))
                ym = r.get("資料年月") or ym
    if len(out) < 1000:
        raise RuntimeError(f"revenue coverage {len(out)}")
    return out, ym


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self._t, self._r, self._c = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._t = []
        elif tag == "tr" and self._t is not None:
            self._r = []
        elif tag in ("td", "th") and self._r is not None:
            self._c = []

    def handle_data(self, data):
        if self._c is not None:
            self._c.append(data.strip())

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._c is not None:
            self._r.append("".join(self._c)); self._c = None
        elif tag == "tr" and self._r is not None:
            if self._r:
                self._t.append(self._r)
            self._r = None
        elif tag == "table" and self._t is not None:
            self.tables.append(self._t); self._t = None


def mops_quarter(ep, mkt, roc_year, q):
    """MOPS 逐季表 → {code: {欄位: 值}}（一般產業表優先，多表合併）。"""
    data = (f"encodeURIComponent=1&step=1&firstin=1&off=1&isQuery=Y"
            f"&TYPEK={mkt}&year={roc_year}&season={q:02d}")
    html = http(f"https://mopsov.twse.com.tw/mops/web/{ep}", data=data, timeout=120)
    p = TableParser(); p.feed(html)
    out = {}
    for t in p.tables:
        if len(t) < 2:
            continue
        head = t[0]
        ci = [i for i, c in enumerate(head) if "代號" in c]
        if not ci:
            continue
        for row in t[1:]:
            if len(row) <= ci[0]:
                continue
            code = row[ci[0]].strip()
            if not is_stock(code):
                continue
            rec = out.setdefault(code, {})
            for i, h in enumerate(head):
                if i < len(row) and h and h not in rec:
                    rec[h] = row[i]
    return out


def known_quarter(today):
    """申報期限已過的最新季 (year,q)：Q1 5/15、Q2 8/14、Q3 11/14、Q4 次年3/31。"""
    y = today.year
    for (yy, q, dl) in [(y, 3, date(y, 11, 14)), (y, 2, date(y, 8, 14)),
                        (y, 1, date(y, 5, 15)), (y - 1, 4, date(y, 3, 31)),
                        (y - 1, 3, date(y - 1, 11, 14))]:
        if today >= dl:
            return yy, q
    return y - 1, 3


def prev_q(y, q, n=1):
    for _ in range(n):
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return y, q


def fetch_financials(today):
    """{code:[roePct, gmPct, gmImpPp, omImpPp, nmImpPp]}, 季別字串。
    ROE近四季、毛利率單季；三率改善＝毛利率/營益率/淨利率 TTM
    與去年同季 TTM 的百分點差（月強三率版否決用，沒數據為 None）。"""
    y, q = known_quarter(today)
    quarters = {(y, q), prev_q(y, q), (y - 1, q), (y - 1, 4), prev_q(y, q, 4),
                (y - 2, q), (y - 2, 4)}
    inc, bs = {}, {}
    jobs = []
    for (yy, qq) in sorted(quarters):
        for mkt in ("sii", "otc"):
            jobs.append(("inc", mkt, yy, qq))
            jobs.append(("bs", mkt, yy, qq))

    def run(job):
        kind, mkt, yy, qq = job
        ep = "ajax_t163sb04" if kind == "inc" else "ajax_t163sb05"
        try:
            return job, mops_quarter(ep, mkt, yy - 1911, qq)
        except Exception as e:
            print(f"MOPS {job} failed: {e}")
            return job, {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for (kind, mkt, yy, qq), table in ex.map(run, jobs):
            (inc if kind == "inc" else bs).setdefault((yy, qq), {}).update(table)

    def pick(rec, names):
        if not rec:
            return None
        for n in names:
            if n in rec:
                v = num(rec[n])
                return v
        for k, v in rec.items():
            if any(n in k for n in names):
                return num(v)
        return None

    def cum(yq, code, names):
        return pick(inc.get(yq, {}).get(code), names)

    out = {}
    codes = set(inc.get((y, q), {})) | set(bs.get((y, q), {}))
    for code in codes:
        rev_c = cum((y, q), code, ["營業收入"])
        gross_c = cum((y, q), code, ["營業毛利（毛損）淨額", "營業毛利（毛損）"])
        net_c = cum((y, q), code, ["本期淨利（損）", "本期稅後淨利（淨損）", "本期淨利（淨損）"])
        gm = None
        if rev_c and gross_c is not None:
            if q == 1:
                gm = gross_c / rev_c * 100 if rev_c > 0 else None
            else:
                pr = cum(prev_q(y, q), code, ["營業收入"])
                pg = cum(prev_q(y, q), code, ["營業毛利（毛損）淨額", "營業毛利（毛損）"])
                if pr is not None and pg is not None and rev_c - pr > 0:
                    gm = (gross_c - pg) / (rev_c - pr) * 100
        roe = None
        if net_c is not None:
            if q == 4:
                ttm = net_c
            else:
                prev_full = cum((y - 1, 4), code, ["本期淨利（損）", "本期稅後淨利（淨損）", "本期淨利（淨損）"])
                prev_same = cum((y - 1, q), code, ["本期淨利（損）", "本期稅後淨利（淨損）", "本期淨利（淨損）"])
                ttm = net_c + prev_full - prev_same if None not in (prev_full, prev_same) else None
            eq = pick(bs.get((y, q), {}).get(code), ["權益總計", "權益總額"])
            eq4 = pick(bs.get(prev_q(y, q, 4), {}).get(code), ["權益總計", "權益總額"])
            if ttm is not None and eq and eq > 0:
                avg = (eq + eq4) / 2 if eq4 and eq4 > 0 else eq
                roe = ttm / avg * 100
        def ttm(yy, names):
            if q == 4:
                return cum((yy, 4), code, names)
            a = cum((yy, q), code, names)
            b = cum((yy - 1, 4), code, names)
            c = cum((yy - 1, q), code, names)
            return a + b - c if None not in (a, b, c) else None
        imps = []
        for names in (["營業毛利（毛損）淨額", "營業毛利（毛損）"],
                      ["營業利益（損失）", "營業利益"],
                      ["本期淨利（損）", "本期稅後淨利（淨損）", "本期淨利（淨損）"]):
            cur_v, cur_r = ttm(y, names), ttm(y, ["營業收入"])
            old_v, old_r = ttm(y - 1, names), ttm(y - 1, ["營業收入"])
            if None not in (cur_v, old_v) and cur_r and cur_r > 0 and old_r and old_r > 0:
                imps.append(round((cur_v / cur_r - old_v / old_r) * 100, 2))
            else:
                imps.append(None)
        if roe is not None or gm is not None or any(v is not None for v in imps):
            out[code] = [round(roe, 2) if roe is not None else None,
                         round(gm, 2) if gm is not None else None] + imps
    if len(out) < 800 or sum(v[2] is not None for v in out.values()) < 700:
        raise RuntimeError(f"financials coverage {len(out)} "
                           f"gmImp={sum(v[2] is not None for v in out.values())}")
    return out, f"{y}Q{q}"



def fetch_quality(today):
    """{code:[score,roaTtmPct,gmImpPp,ocfAPct,gmPct]}, 季別。品質8項（見檔頭）。

    MOPS 逐季損益/資產負債/現金流彙總（t163sb20 營業現金流累計）近6季，
    單季值以累計差分。FCF 以營業現金流近似（資本支出整批不可得）。
    """
    y, q = known_quarter(today)
    quarters = [prev_q(y, q, k) for k in range(7)]  # cur..cur-6（單季差分需前一季，gmImp需5季）
    tables = {"inc": {}, "bs": {}, "cf": {}}
    jobs = []
    for (yy, qq) in quarters:
        for mkt in ("sii", "otc"):
            for kind in tables:
                jobs.append((kind, mkt, yy, qq))

    def run(job):
        kind, mkt, yy, qq = job
        ep = {"inc": "ajax_t163sb04", "bs": "ajax_t163sb05", "cf": "ajax_t163sb20"}[kind]
        try:
            return job, mops_quarter(ep, mkt, yy - 1911, qq)
        except Exception as e:
            print(f"MOPS quality {job} failed: {e}")
            return job, {}
    with ThreadPoolExecutor(max_workers=2) as ex:
        for (kind, mkt, yy, qq), table in ex.map(run, jobs):
            tables[kind].setdefault((yy, qq), {}).update(table)

    def pick(rec, names):
        if not rec:
            return None
        for n in names:
            if n in rec:
                return num(rec[n])
        for k, v in rec.items():
            if any(n in k for n in names):
                return num(v)
        return None

    NET = ["本期淨利（損）", "本期稅後淨利（淨損）", "本期淨利（淨損）"]
    GROSS = ["營業毛利（毛損）淨額", "營業毛利（毛損）"]

    def cum(kind, yq, code, names):
        return pick(tables[kind].get(yq, {}).get(code), names)

    def single(kind, yq, code, names):
        v = cum(kind, yq, code, names)
        if v is None:
            return None
        if yq[1] == 1:
            return v
        p = cum(kind, (yq[0], yq[1] - 1), code, names)
        return v - p if p is not None else None

    out = {}
    codes = set(tables["inc"].get((y, q), {})) | set(tables["bs"].get((y, q), {}))
    for code in codes:
        def bsval(k, names):
            return pick(tables["bs"].get(prev_q(y, q, k), {}).get(code), names)
        def roa(k):
            a = bsval(k, ["資產總計", "資產總額"])
            n = single("inc", prev_q(y, q, k), code, NET)
            return n / a if a and a > 0 and n is not None else None
        def gm_at(k):
            yq = prev_q(y, q, k)
            r = single("inc", yq, code, ["營業收入"])
            g = single("inc", yq, code, GROSS)
            return g / r if r and r > 0 and g is not None else None
        r0, r1, r2 = roa(0), roa(1), roa(2)
        ocf = [single("cf", prev_q(y, q, k), code, ["營業活動之淨現金流入（流出）"]) for k in range(4)]
        # 現金流彙總無Q4整批資料：TTM以當年累計＋去年同期累計推估剩餘季數
        ocf_cum = cum("cf", (y, q), code, ["營業活動之淨現金流入（流出）"])
        ocf_prev = cum("cf", (y - 1, q), code, ["營業活動之淨現金流入（流出）"])
        if ocf_cum is not None and ocf_prev is not None and q < 4:
            ocf_ttm = ocf_cum + ocf_prev * (4 - q) / q
        elif ocf_cum is not None:
            ocf_ttm = ocf_cum
        elif ocf_prev is not None:
            ocf_ttm = ocf_prev * 4 / q
        else:
            ocf_ttm = None
        nl = [bsval(k, ["非流動負債"]) for k in range(3)]
        cr = []
        for k in range(5):
            ca, cl = bsval(k, ["流動資產"]), bsval(k, ["流動負債"])
            cr.append(ca / cl if ca is not None and cl and cl > 0 else None)
        gms = [gm_at(k) for k in range(5)]
        at = []
        for k in range(2):
            a = bsval(k, ["資產總計", "資產總額"])
            rv = single("inc", prev_q(y, q, k), code, ["營業收入"])
            at.append(rv / a if a and a > 0 and rv is not None else None)
        def ok(vals):
            return all(v is not None for v in vals)
        items = [
            bool(r0 is not None and r0 > 0),
            bool(ok([r0, r1, r2]) and r0 > r1 > r2),
            bool((ocf[0] if ocf[0] is not None else ocf_ttm) is not None and (ocf[0] if ocf[0] is not None else ocf_ttm) > 0),
            bool(ok(nl) and nl[0] < sum(nl) / 3),
            bool(ok(cr) and cr[0] > sum(cr) / 5),
            bool(ok(gms) and gms[0] > sum(gms) / 5),
            bool(ok(at) and at[0] > sum(at) / 2),
            bool(ocf_ttm is not None and ocf_ttm > 0),
        ]
        assets = bsval(0, ["資產總計", "資產總額"])
        nets = [single("inc", prev_q(y, q, k), code, NET) for k in range(4)]
        roa_ttm = sum(nets) / assets * 100 if assets and assets > 0 and ok(nets) else None
        gm_imp = (gms[0] - sum(gms[1:]) / 4) * 100 if ok(gms) else None
        ocf_a = ocf_ttm / assets * 100 if assets and assets > 0 and ocf_ttm is not None else None
        out[code] = [sum(items),
                     round(roa_ttm, 2) if roa_ttm is not None else None,
                     round(gm_imp, 2) if gm_imp is not None else None,
                     round(ocf_a, 2) if ocf_a is not None else None,
                     round(gms[0] * 100, 2) if gms[0] is not None else None]
    if len(out) < 800 or sum(v[4] is not None for v in out.values()) < 800:
        raise RuntimeError(f"quality coverage {len(out)} gm={sum(v[4] is not None for v in out.values())}")
    return out, f"{y}Q{q}"


# ---------- 掃描 ----------
def month_kd(months, cur_ym):
    """上月完成月KD（9,3,3，遞迴自存檔月份），回傳 (K,D) 或 None。"""
    done = [m for m in months if m[0] < cur_ym]
    if len(done) < 3:
        return None
    K = D = 50.0
    for t, m in enumerate(done):
        win = done[max(0, t - 8):t + 1]
        h9 = max(x[1] for x in win); l9 = min(x[2] for x in win); c = m[3]
        rsv = 50.0 if h9 <= l9 else (c - l9) / (h9 - l9) * 100
        K = 2 / 3 * K + 1 / 3 * rsv
        D = 2 / 3 * D + 1 / 3 * K
    return K, D


def month_k(months, cur_ym):
    kd = month_kd(months, cur_ym)
    return kd[0] if kd else None


def week_kd(weeks):
    """完整週KD（9,3,3）；weeks=[[key,高,收,量,低],...]，缺低以收盤近似。"""
    if len(weeks) < 3:
        return None
    K = D = 50.0
    for t, w in enumerate(weeks):
        win = weeks[max(0, t - 8):t + 1]
        h9 = max(x[1] for x in win)
        l9 = min(x[4] if len(x) > 4 else x[2] for x in win)
        c = w[2]
        rsv = 50.0 if h9 <= l9 else (c - l9) / (h9 - l9) * 100
        K = 2 / 3 * K + 1 / 3 * rsv
        D = 2 / 3 * D + 1 / 3 * K
    return K, D


def pct_ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    for r, i in enumerate(order):
        ranks[i] = r / max(len(vals) - 1, 1)
    return ranks


def weekly_breakout_at(weeks, i):
    """第 i 週是否符合週K突破的週線條件（不含20日均成交金額濾網）。

    條件與每週掃描相同：週量>前5週均量1.2倍、週收盤站上週
    MA5/10/20/52、週收盤突破前10週最高價。一律用完整週K
    （週五收盤後統計，週中不重算）。
    """
    if i < 51 or i >= len(weeks):
        return False
    wclose = weeks[i][2]
    closes = [w[2] for w in weeks[:i + 1]]
    if not all(wclose > sum(closes[-n:]) / n for n in (5, 10, 20, 52)):
        return False
    if wclose <= max(w[1] for w in weeks[i - 10:i]):
        return False
    prev5_vol = sum(w[3] for w in weeks[i - 5:i]) / 5
    return bool(prev5_vol and weeks[i][3] / prev5_vol > 1.2)


def weekly_breakout_signal_week(weeks):
    """本輪連續符合週K突破條件的第一週。

    回傳 (signalWeek週一ISO日期, signalWeekKey, signalWeekApprox)；
    目前不符合回 None。用存檔72週歷史逐週回推，不受每日入選
    前10名與 signalDate 種子日影響。若連續段延伸到可判定範圍
    起點（第52週，之前缺週MA52無法判定），標 approx。
    """
    if not weekly_breakout_at(weeks, len(weeks) - 1):
        return None
    start = len(weeks) - 1
    while start > 51 and weekly_breakout_at(weeks, start - 1):
        start -= 1
    key = int(weeks[start][0])
    monday = date.fromisocalendar(key // 100, key % 100, 1)
    return monday.isoformat(), key, start == 51


def mark_signal(x, p, prev_date, iso):
    """訊號日追蹤：連續入選沿用首日 signalDate；舊資料無 signalDate 時
    以前一日為界標 signalApprox（實際訊號日可能更早，頁面顯示 ≤）。"""
    x["extend"] = bool(p)
    x["streak"] = (p.get("streak", 1) + 1) if p else 1
    if p:
        x["signalDate"] = p.get("signalDate") or prev_date
        x["signalApprox"] = bool(p.get("signalApprox") or not p.get("signalDate"))
    else:
        x["signalDate"] = iso
        x["signalApprox"] = False


def union_items(b_items, q_items, prev_u=None, prev_date=None, iso=None):
    """綜合聯集opt：穩健出量高勝率opt(b)入選 ∪ 品質趨勢opt(q)入選，
    再以 營收x2＋RS＋月K＋品質分＋ROA 百分位排序截前15檔，標來源。
    缺值（舊資料 b 無 qualScore/roaTtm、q 無 rsPp 等）排序以最低處理。
    回傳 (截斷後items, 截斷前聯集總數)。"""
    merged = {}
    for src, items in (("穩健出量高勝率opt", b_items), ("品質趨勢opt", q_items)):
        for x in items:
            y = merged.get(x["code"])
            if y is None:
                y = dict(x); y["sources"] = [src]; merged[x["code"]] = y
            else:
                y["sources"].append(src)
                for k, v in x.items():
                    if y.get(k) is None and v is not None:
                        y[k] = v
    out = list(merged.values())
    if out:
        specs = (("revYoy", 2), ("rsPp", 1), ("monthK", 1),
                 ("qualScore", 1), ("roaTtm", 1))
        ranks = {}
        for key, _w in specs:
            vals = [x.get(key) for x in out]
            r = pct_ranks([v if v is not None else -1e18 for v in vals])
            ranks[key] = [0.0 if v is None else r[i] for i, v in enumerate(vals)]
        for i, y in enumerate(out):
            y["score"] = round(
                sum(w * ranks[key][i] for key, w in specs)
                / sum(w for _k, w in specs) * 100, 1)
    prev = {x["code"]: x for x in (prev_u or [])}
    src_sig = {}
    for items in (b_items, q_items):
        for x in items:
            if x.get("signalDate"):
                cur = src_sig.get(x["code"])
                if cur is None or x["signalDate"] < cur[0]:
                    src_sig[x["code"]] = (x["signalDate"],
                                          bool(x.get("signalApprox")))
    for y in out:
        y["source"] = "＋".join(y["sources"])
        p = prev.get(y["code"])
        mark_signal(y, p, prev_date, iso)
        if not p and y["code"] in src_sig:
            y["signalDate"], y["signalApprox"] = src_sig[y["code"]]
    out.sort(key=lambda x: -(x.get("score") or 0))
    return out[:15], len(out)


def optimized_candidates(state, iso, rev, fin, mk_floor=55):
    """O版「月強優化版」：月K>70、月MA6乖離+2~8%、近1月營收YoY>10%、
    日趨勢（收盤>MA20>MA60）、20日均成交金額≥2,000萬元，候選依營收YoY
    由高至低挑前8檔。月K與月MA6乖離只用上一完整月（同回測）。
    回測（2016-2026、訊號次日收盤進場、收盤虧損3.5%停損、移動停利30%、
    抱60日、大盤<MA60不新進場、成本0.585%）：勝率38.94%/盈虧比4.21/
    年化+28.47%/回撤-17.63%/511筆（乖離+2~8%再優化；原0~10%永遠排序35.7%/4.05/+24.0%/-22.6%）。
    參數搜尋挑選且鄰域跳動、倖存者偏差，年化應打折。每日掃描只列
    選股訊號，不追蹤停損/移動停利/持有到期出場。回測月K為還原價，
    未還原月K僅作預篩（>55），候選再以 Yahoo 還原月K判定 >70。"""
    cur_ym = iso[:4] + iso[5:7]
    cand = []
    ready = 0
    for code, s in state["stocks"].items():
        name, market, closes, vols, amts, months, chg, vol = s[:8]
        if len(closes) < 60 or len(amts) < 20:
            continue
        done_m = [m for m in months if m[0] < cur_ym]
        if len(done_m) < 6:
            continue
        ready += 1
        close = closes[-1]
        ma20 = sum(closes[-20:]) / 20
        ma60 = sum(closes[-60:]) / 60
        if not (close > ma20 > ma60):
            continue
        amt20 = sum(amts[-20:]) / 20  # 萬元
        if amt20 < 2000:
            continue
        rev_yoy = rev.get(code)
        if rev_yoy is None or rev_yoy <= 10:
            continue
        mk = month_k(months, cur_ym)
        if mk is None or mk <= mk_floor:
            continue
        ma6 = sum(m[3] for m in done_m[-6:]) / 6
        if not ma6:
            continue
        bias6 = done_m[-1][3] / ma6 - 1
        if not (0.02 < bias6 < 0.08):
            continue
        roe, gm = (fin.get(code) or [None, None])[:2]
        cand.append({
            "code": code, "name": name, "market": market, "close": close,
            "changePct": chg, "volumeLots": vol,
            "revYoy": round(rev_yoy, 2), "roe": roe, "gm": gm,
            "monthK": round(mk, 1), "monthBias6Pct": round(bias6 * 100, 2),
            "ma20": round(ma20, 2), "ma60": round(ma60, 2),
            "amt20Yi": round(amt20 / 10000, 2), "_rev": rev_yoy,
        })
    return cand, ready


def fetch_adj_month_k(code, market, cur_ym):
    """Yahoo 還原月K（上一完整月，9,3,3）；抓不到回 None。"""
    suffixes = [".TW", ".TWO"] if market == "tse" else [".TWO", ".TW"]
    for suf in suffixes:
        try:
            d = http_json("https://query1.finance.yahoo.com/v8/finance/chart/"
                          f"{code}{suf}?interval=1mo&range=max&events=div%2Csplit",
                          timeout=30)
            r = d["chart"]["result"][0]
            q = r["indicators"]["quote"][0]
            adj = r["indicators"]["adjclose"][0]["adjclose"]
            rows = []
            for t, h, l, c, a in zip(r["timestamp"], q["high"], q["low"],
                                     q["close"], adj):
                if None in (h, l, c, a) or not c:
                    continue
                day = (datetime.fromtimestamp(t, timezone.utc)
                       + timedelta(hours=8)).date()
                if f"{day.year}{day.month:02d}" >= cur_ym:
                    continue
                f = a / c
                rows.append((h * f, l * f, a))
            if len(rows) < 9:
                continue
            K = 50.0
            for i, x in enumerate(rows):
                win = rows[max(0, i - 8):i + 1]
                h9 = max(y[0] for y in win); l9 = min(y[1] for y in win)
                rsv = 50.0 if h9 <= l9 else (x[2] - l9) / (h9 - l9) * 100
                K = 2 / 3 * K + 1 / 3 * rsv
            return round(K, 2)
        except Exception as e:
            print(f"adj monthK {code}{suf} failed: {e}")
    return None


def optimized_part(state, iso, rev, fin, prev_day, adj_mk=None):
    cand, ready = optimized_candidates(state, iso, rev, fin)
    out = []
    for x in cand:
        mk = (adj_mk or {}).get(x["code"], x["monthK"])
        if mk is None or mk <= 70:
            continue
        x = dict(x)
        x["monthK"] = round(mk, 1)
        out.append(x)
    out.sort(key=lambda x: -x["_rev"])
    if out:
        ranks = pct_ranks([x["_rev"] for x in out])
        for i, x in enumerate(out):
            x["score"] = round(ranks[i] * 100, 1)
    prev_map = {x["code"]: x for x in ((prev_day or {}).get("o", {}) or {}).get("items", [])}
    for x in out:
        mark_signal(x, prev_map.get(x["code"]), (prev_day or {}).get("date"), iso)
        x.pop("_rev", None)
    return {"qualCount": len(out), "items": out[:8], "pending": ready < 500}


def x_candidates(state, iso, rev, fin, mk_floor=50):
    """X版「月強三率版」候選（未還原月K>50預篩，判定用還原月K>60）：
    月MA6乖離+2~10%、120日報酬>+15%、20日均成交金額≥500萬元。
    三率全降否決在 x_part 套用（需還原月K先過關才計 qualCount）。"""
    cur_ym = iso[:4] + iso[5:7]
    cand, ready = [], 0
    for code, s in state["stocks"].items():
        name, market, closes, vols, amts, months, chg, vol = s[:8]
        if len(closes) < 121 or len(amts) < 20:
            continue
        done_m = [m for m in months if m[0] < cur_ym]
        if len(done_m) < 6:
            continue
        ready += 1
        amt20 = sum(amts[-20:]) / 20  # 萬元
        if amt20 < 500:
            continue
        if not closes[-121] or closes[-1] / closes[-121] - 1 <= 0.15:
            continue
        mk = month_k(months, cur_ym)
        if mk is None or mk <= mk_floor:
            continue
        ma6 = sum(m[3] for m in done_m[-6:]) / 6
        if not ma6:
            continue
        bias6 = done_m[-1][3] / ma6 - 1
        if not (0.02 < bias6 < 0.10):
            continue
        f = fin.get(code) or [None, None, None, None, None]
        rev_yoy = rev.get(code)
        cand.append({
            "code": code, "name": name, "market": market, "close": closes[-1],
            "changePct": chg, "volumeLots": vol,
            "revYoy": round(rev_yoy, 2) if rev_yoy is not None else None,
            "roe": f[0], "gm": f[1],
            "gmImpTtm": f[2] if len(f) > 2 else None,
            "omImpTtm": f[3] if len(f) > 3 else None,
            "nmImpTtm": f[4] if len(f) > 4 else None,
            "monthK": round(mk, 1), "monthBias6Pct": round(bias6 * 100, 2),
            "ret120Pct": round((closes[-1] / closes[-121] - 1) * 100, 2),
            "amt20Yi": round(amt20 / 10000, 2), "_mk": mk,
        })
    return cand, ready


def x_part(state, iso, rev, fin, prev_day, adj_mk=None):
    cand, ready = x_candidates(state, iso, rev, fin)
    out = []
    for x in cand:
        mk = (adj_mk or {}).get(x["code"], x["monthK"])
        if mk is None or mk <= 60:
            continue
        imps = [x["gmImpTtm"], x["omImpTtm"], x["nmImpTtm"]]
        if any(v is None for v in imps):
            continue  # 沒三率數據不入選（2026-12-26 Su 要求）
        if all(v < 0 for v in imps):
            continue  # 三率全降否決
        x = dict(x)
        x["monthK"] = round(mk, 1)
        x["_mk"] = mk
        out.append(x)
    out.sort(key=lambda x: -x["_mk"])
    if out:
        ranks = pct_ranks([x["_mk"] for x in out])
        for i, x in enumerate(out):
            x["score"] = round(ranks[i] * 100, 1)
    prev_map = {x["code"]: x for x in ((prev_day or {}).get("x", {}) or {}).get("items", [])}
    for x in out:
        mark_signal(x, prev_map.get(x["code"]), (prev_day or {}).get("date"), iso)
        x.pop("_mk", None)
    return {"qualCount": len(out), "items": out[:8], "pending": ready < 500}


def scan_day(state, iso, rev, fin, prev_day, qual=None, adj_mk=None, rev_hist=None, rev_ym=None, k_week_complete=False):
    taiex = state.get("taiex") or []
    tx_ret60 = taiex[-1] / taiex[-61] - 1 if len(taiex) >= 61 and taiex[-61] else None
    cur_ym = iso[:4] + iso[5:7]
    cand = []
    for code, s in state["stocks"].items():
        name, market, closes, vols, amts, months, chg, vol = s[:8]
        if len(closes) < 61 or len(vols) < 20 or tx_ret60 is None:
            continue
        close = closes[-1]
        ma20 = sum(closes[-20:]) / 20
        ma60 = sum(closes[-60:]) / 60
        if not (close > ma20 and ma20 > ma60):
            continue
        ret60 = close / closes[-61] - 1
        rs_pp = (ret60 - tx_ret60) * 100
        if rs_pp <= 0:
            continue
        amt20 = sum(amts[-20:]) / 20  # 萬元（a≥500萬、b≥1,000萬、c≥2,000萬，另篩）
        if amt20 < 500:
            continue
        vol5 = sum(vols[-5:]) / 5
        vol20 = sum(vols[-20:]) / 20
        vr5 = vol5 / vol20 if vol20 else 0
        if vr5 <= 0.9:  # b>0.9、a/c>1.0（另篩）
            continue
        rev_yoy = rev.get(code)
        if rev_yoy is None or rev_yoy <= 7.5:  # b>7.5%、a/c>10%（另篩）
            continue
        roe, gm = (fin.get(code) or [None, None])[:2]
        if gm is None or gm <= 20 or roe is None:  # a/b 毛利率>20%、c>25%（另篩）
            continue
        mk = month_k(months, cur_ym)
        if mk is None:
            continue
        qq = (qual or {}).get(code)
        cand.append({
            "code": code, "name": name, "market": market, "close": close,
            "changePct": chg, "volumeLots": vol,
            "rsPp": round(rs_pp, 2), "revYoy": round(rev_yoy, 2),
            "roe": roe, "gm": gm, "monthK": round(mk, 1),
            "qualScore": qq[0] if qq else None,
            "roaTtm": qq[1] if qq else None,
            "volRatio5": round(vr5, 2), "amt20Yi": round(amt20 / 10000, 2),
            "_rs": rs_pp, "_rev": rev_yoy, "_vr": vr5, "_mk": mk,
            "_amt": amt20,
        })

    def build(items, prev_items, specs):
        # specs=[(欄位,權重),...]，候選池內百分位加權，滿分100
        if items:
            ranks = {k: pct_ranks([x[k] for x in items]) for k, _w in specs}
            for i, x in enumerate(items):
                x["score"] = round(
                    sum(w * ranks[k][i] for k, w in specs)
                    / sum(w for _k, w in specs) * 100, 1)
        prev = {x["code"]: x for x in (prev_items or [])}
        for x in items:
            mark_signal(x, prev.get(x["code"]),
                        (prev_day or {}).get("date"), iso)
            for k in ("_rs", "_rev", "_vr", "_mk", "_amt"):
                x.pop(k, None)
        items.sort(key=lambda x: -x["score"])
        return items

    # 2026-12-26 統一口徑優化版（見檔頭）：b 高勝率opt / a 2.2opt / c 2.5opt無寬限
    b_all = [dict(x) for x in cand
             if x["_amt"] >= 1000 and x["_mk"] > 60 and x["roe"] > 8]
    a_all = [dict(x) for x in cand
             if x["_vr"] > 1.0 and x["_rev"] > 10 and x["_mk"] > 40 and x["roe"] > 10
             and x["qualScore"] is not None and x["qualScore"] >= 6]
    c_all = [dict(x) for x in cand
             if x["_vr"] > 1.0 and x["_rs"] > 3 and x["_amt"] >= 2000 and x["_rev"] > 15
             and x["_mk"] > 40 and x["roe"] > 15 and x["gm"] > 25]
    prev_a = (prev_day or {}).get("a", {}).get("items")
    prev_b = (prev_day or {}).get("b", {}).get("items")
    prev_c_items = (prev_day or {}).get("c", {}).get("items")
    b_items = build(b_all, prev_b,
                    [("_rs", 2), ("_rev", 2), ("_vr", 1), ("_mk", 1)])[:15]
    a_items = build(a_all, prev_a,
                    [("_rs", 2), ("_rev", 2), ("_mk", 2)])[:12]
    c_items = build(c_all, prev_c_items,
                    [("_rs", 2), ("_rev", 2), ("_mk", 2)])[:10]
    for x in c_items:  # 無寬限版：保留欄位相容頁面，恆非寬限
        x["grace"] = False
        x["graceDays"] = 0
    # Q版「品質趨勢opt」：營收>7.5%、品質分≥5、毛利率>15%、TREND、
    # 月K>60、VR5>1.0、RS>0；排序 營收+ROA+毛利改善+FCF/資產+品質分x2 前12（毛利率>20%）
    q_cand = []
    for code, s in state["stocks"].items():
        name, market, closes, vols, amts, months, chg, vol = s[:8]
        if len(closes) < 61 or len(vols) < 20 or tx_ret60 is None:
            continue
        close = closes[-1]
        if not (close > sum(closes[-20:]) / 20 and sum(closes[-20:]) / 20 > sum(closes[-60:]) / 60):
            continue
        rs_pp = (close / closes[-61] - 1 - tx_ret60) * 100
        if rs_pp <= 0:
            continue
        vol20 = sum(vols[-20:]) / 20
        vr5 = (sum(vols[-5:]) / 5) / vol20 if vol20 else 0
        if vr5 <= 1.0:
            continue
        rev_yoy = rev.get(code)
        if rev_yoy is None or rev_yoy <= 7.5:
            continue
        qq = (qual or {}).get(code)
        if not qq or qq[0] < 5 or qq[4] is None or qq[4] <= 20:
            continue
        mk = month_k(months, cur_ym)
        if mk is None or mk <= 60:
            continue
        roe = fin.get(code, [None, None])[0]
        amt20 = sum(amts[-20:]) / 20 if len(amts) >= 20 else None  # 萬元，僅顯示/聯集
        q_cand.append({
            "code": code, "name": name, "market": market, "close": close,
            "changePct": chg, "volumeLots": vol,
            "rsPp": round(rs_pp, 2), "volRatio5": round(vr5, 2),
            "amt20Yi": round(amt20 / 10000, 2) if amt20 is not None else None,
            "revYoy": round(rev_yoy, 2), "qualScore": qq[0],
            "roaTtm": qq[1], "gmImp": qq[2], "ocfA": qq[3], "gm": qq[4],
            "roe": roe, "monthK": round(mk, 1),
            "_rev": rev_yoy, "_roa": qq[1] if qq[1] is not None else -1e9,
            "_gmi": qq[2] if qq[2] is not None else -1e9,
            "_ocf": qq[3] if qq[3] is not None else -1e9, "_qs": qq[0],
        })
    if q_cand:
        specs = [("_rev", 1), ("_roa", 1), ("_gmi", 1), ("_ocf", 1), ("_qs", 2)]
        ranks = {k: pct_ranks([x[k] for x in q_cand]) for k, _w in specs}
        for i, x in enumerate(q_cand):
            x["score"] = round(
                sum(w * ranks[k][i] for k, w in specs)
                / sum(w for _k, w in specs) * 100, 1)
    prev_qmap = {x["code"]: x for x in ((prev_day or {}).get("q", {}) or {}).get("items", [])}
    for x in q_cand:
        mark_signal(x, prev_qmap.get(x["code"]), (prev_day or {}).get("date"), iso)
        for k in ("_rev", "_roa", "_gmi", "_ocf", "_qs"):
            x.pop(k, None)
    q_cand.sort(key=lambda x: -x["score"])
    # W版「旺季品質」：只在11-2月進場，其餘月份空手（季節性）；
    # 毛利率改善>0（最新單季毛利率高於前4季平均，qual[2]）、ROE>10%、
    # 20日均成交金額≥1,000萬元，趨勢效率+營收加速（近1月YoY減2個月前
    # YoY，rev_hist 月快照）百分位排序挑前8；營收歷史不足時以毛利改善
    # 近似並標 revAccApprox（過渡期，頁面標明）。回測 top8 勝率65.5%/
    # 盈虧比3.34/年化+21.5%/回撤-18.0%/110筆（錨點偏移平均年化約+12.1%）。
    season_on = int(iso[5:7]) in (11, 12, 1, 2)
    w_cand = []
    if season_on:
        for code, s in state["stocks"].items():
            name, market, closes, vols, amts, months, chg, vol = s[:8]
            if len(closes) < 61 or len(amts) < 20:
                continue
            qq = (qual or {}).get(code)
            if not qq or qq[2] is None or qq[2] <= 0:
                continue
            roe, gm = (fin.get(code) or [None, None])[:2]
            if roe is None or roe <= 10:
                continue
            amt20 = sum(amts[-20:]) / 20
            if amt20 < 1000:
                continue
            rets = [closes[i] / closes[i-1] - 1 for i in range(len(closes)-59, len(closes)) if closes[i-1]]
            denom = sum(abs(r) for r in rets)
            er = abs(closes[-1] / closes[-61] - 1) / denom if denom else 0
            mk = month_k(months, cur_ym)
            rev_yoy = rev.get(code)
            rev_acc = None
            if rev_hist and rev_ym and rev_yoy is not None:
                _y, _m = int(str(rev_ym)[:3]) + 1911, int(str(rev_ym)[3:5])
                _m2 = _m - 2; _y2 = _y
                if _m2 < 1: _m2 += 12; _y2 -= 1
                _prev = (rev_hist.get(f"{_y2-1911}{_m2:02d}") or {}).get(code)
                if _prev is not None:
                    rev_acc = rev_yoy - _prev
            w_cand.append({
                "code": code, "name": name, "market": market, "close": closes[-1],
                "changePct": chg, "volumeLots": vol,
                "revYoy": round(rev_yoy, 2) if rev_yoy is not None else None,
                "roe": roe, "gm": gm, "gmImp": qq[2], "er60": round(er, 3),
                "monthK": round(mk, 1) if mk is not None else None,
                "amt20Yi": round(amt20 / 10000, 2), "revAcc": round(rev_acc, 2) if rev_acc is not None else None, "_er": er, "_gmi": qq[2], "_ra": rev_acc if rev_acc is not None else qq[2],
            })
        if w_cand:
            r_er = pct_ranks([x["_er"] for x in w_cand])
            r_ra = pct_ranks([x["_ra"] for x in w_cand])
            for i, x in enumerate(w_cand):
                x["score"] = round((r_er[i] + r_ra[i]) / 2 * 100, 1)
        prev_wmap = {x["code"]: x for x in ((prev_day or {}).get("w", {}) or {}).get("items", [])}
        for x in w_cand:
            mark_signal(x, prev_wmap.get(x["code"]),
                        (prev_day or {}).get("date"), iso)
            x.pop("_er", None); x.pop("_gmi", None); x.pop("_ra", None)
        w_cand.sort(key=lambda x: -x["score"])

    # K版「週K突破」：週量>前5週均量1.2倍、週收盤>週MA5/10/20/52（2027-01-01 Su 指定由MA60改MA52）、
    # 週收盤>前10週最高價、20日均成交金額≥2,000萬元；品質分排序
    # （營收YoY/ROE/毛利率/月K百分位等權）挑前15（2027-01-01 Su 指定由前10改前15）。
    # 每週統計一次（2027-01-01 Su 指定，不是每日）：只在週五收盤後
    # 用完整週K重算；週五休市時由 main 以 k_week_complete 標記該週
    # 最後交易日（或下個交易日補算上一完整週）。週一至週四沿用
    # 上次週統計名單凍結不變，頁面標統計週（週一）與更新日。
    # 出場（頁面標明）：停損7%、抱60日後跌破MA20出場、最多15檔大盤弱半倉。
    # 回測MA52版36.4%/3.46/+22.9%/-24.8%/1007筆（20年年化+18.7%；MA60版35.6%/3.58/+22.5%/-24.6%），降權。
    _kd = datetime.strptime(iso, "%Y-%m-%d").date()
    _k_cur_wk = _kd.isocalendar()[0] * 100 + _kd.isocalendar()[1]
    if _kd.weekday() == 4 or k_week_complete:
        k_week_key = _k_cur_wk
        k_updated = iso
    else:
        _prev_fri = _kd - timedelta(days=_kd.weekday() + 3)
        k_week_key = _prev_fri.isocalendar()[0] * 100 + _prev_fri.isocalendar()[1]
        # 正常週一至週四會凍結沿用週五名單（updatedDate=週五）；
        # 只有週五休市/管線漏跑需補算上一完整週時，更新日才是補算日
        k_updated = iso
    k_monday = date.fromisocalendar(
        k_week_key // 100, k_week_key % 100, 1).isoformat()
    prev_k = (prev_day or {}).get("k") or {}
    k_frozen = None
    if (prev_k.get("weekly") and prev_k.get("weekKey") == k_week_key
            and not prev_k.get("pending")
            and all("weekMa52" in x for x in (prev_k.get("items") or []))
            and len(prev_k.get("items") or []) >= min(15, prev_k.get("qualCount") or 0)):
        k_frozen = copy.deepcopy(prev_k)
    k_cand = []
    for code, s in ({} if k_frozen else state["stocks"]).items():
        if len(s) < 9 or len(s[4]) < 20:
            continue
        name, market, closes, vols, amts, months, chg, vol = s[:8]
        weeks = [w for w in s[8] if w[0] <= k_week_key]
        if len(weeks) < 53 or weeks[-1][0] != k_week_key:
            continue
        wclose = weeks[-1][2]
        wcloses = [w[2] for w in weeks]
        wma = {n: sum(wcloses[-n:]) / n for n in (5, 10, 20, 52)}
        if not all(wclose > wma[n] for n in (5, 10, 20, 52)):
            continue
        prev10_high = max(w[1] for w in weeks[-11:-1])
        if wclose <= prev10_high:
            continue
        prev5_vol = sum(w[3] for w in weeks[-6:-1]) / 5
        if not prev5_vol:
            continue
        wvr = weeks[-1][3] / prev5_vol
        if wvr <= 1.2:
            continue
        amt20 = sum(amts[-20:]) / 20
        if amt20 < 2000:
            continue
        roe, gm = (fin.get(code) or [None, None])[:2]
        mk = month_k(months, cur_ym)
        rev_yoy = rev.get(code)
        sig_week = weekly_breakout_signal_week(weeks)
        k_cand.append({
            "code": code, "name": name, "market": market, "close": wclose,
            "changePct": round((wclose / weeks[-2][2] - 1) * 100, 2)
            if weeks[-2][2] else None,
            "volumeLots": weeks[-1][3],
            "weekVolRatio": round(wvr, 2), "prev10High": prev10_high,
            "breakPct": round((wclose / prev10_high - 1) * 100, 2),
            "weekMa5": round(wma[5], 2), "weekMa52": round(wma[52], 2),
            "revYoy": round(rev_yoy, 2) if rev_yoy is not None else None,
            "roe": roe, "gm": gm,
            "monthK": round(mk, 1) if mk is not None else None,
            "amt20Yi": round(amt20 / 10000, 2), "_wvr": wvr,
            "_brk": wclose / prev10_high - 1,
            "_qrev": rev_yoy if rev_yoy is not None else -1e9,
            "_qroe": roe if roe is not None else -1e9,
            "_qgm": gm if gm is not None else -1e9,
            "_qmk": mk if mk is not None else -1e9,
            "signalWeek": sig_week[0] if sig_week else None,
            "signalWeekKey": sig_week[1] if sig_week else None,
            "signalWeekApprox": bool(sig_week and sig_week[2]),
        })
    if k_cand:
        _qr = [pct_ranks([x[k] for x in k_cand]) for k in ("_qrev", "_qroe", "_qgm", "_qmk")]
        for i, x in enumerate(k_cand):
            x["score"] = round(sum(r[i] for r in _qr) / 4 * 100, 1)
    prev_kmap = {x["code"]: x for x in ((prev_day or {}).get("k", {}) or {}).get("items", [])}
    for x in k_cand:
        mark_signal(x, prev_kmap.get(x["code"]), (prev_day or {}).get("date"), iso)
        # 週K突破標「出現訊號那週」：signalDate 同步改為訊號週週一，
        # 不用每日入選前10名的首日（種子日會誤標 ≤12/24）。
        if x.get("signalWeek"):
            x["signalDate"] = x["signalWeek"]
            x["signalApprox"] = bool(x.get("signalWeekApprox"))
        for _k in ("_wvr", "_brk", "_qrev", "_qroe", "_qgm", "_qmk"):
            x.pop(_k, None)
    k_cand.sort(key=lambda x: -x["score"])
    # T版「月強週量3.0」：20000組針對性搜尋第1名。只用上一完整週/月
    # （同回測，不用未完成週/月、不用日指標）：月K>70、月K>月D、
    # 月MA6乖離0~10%（上月收盤÷近6月均收-1）、近1月營收YoY>15%、
    # 上週量>前5週均量1.3倍、週趨勢（週收>週MA10>週MA20）、
    # 20日均成交金額≥500萬元；營收YoY+週K+現金流/資產+毛利改善
    # 百分位等權排序挑前20（回測排序FCF以營業現金流/資產近似）。
    # 降權：頭條63.18%/3.07/+30.97%/-20.54%為錨點最佳，六offset平均年化約+17.4%，
    # 抱60天全出場、大盤<MA60減半；錨點偏移盈虧比掉至約1.9-2.3、
    # 回撤擴大，20年勝率56.64%/盈虧比2.35/年化+14.02%/回撤-26.50%。
    _d = datetime.strptime(iso, "%Y-%m-%d").date()
    cur_wk = _d.isocalendar()[0] * 100 + _d.isocalendar()[1]
    t_cand = []
    for code, s in state["stocks"].items():
        if len(s) < 9 or len(s[4]) < 20:
            continue
        name, market, closes, vols, amts, months, chg, vol = s[:8]
        amt20 = sum(amts[-20:]) / 20
        if amt20 < 500:
            continue
        rev_yoy = rev.get(code)
        if rev_yoy is None or rev_yoy <= 15:
            continue
        done_m = [m for m in months if m[0] < cur_ym]
        if len(done_m) < 6:
            continue
        kd = month_kd(months, cur_ym)
        if not kd or kd[0] <= 70 or kd[0] <= kd[1]:
            continue
        ma6 = sum(m[3] for m in done_m[-6:]) / 6
        if not ma6:
            continue
        bias6 = done_m[-1][3] / ma6 - 1
        if not (0 < bias6 < 0.10):
            continue
        weeks = [w for w in s[8] if w[0] < cur_wk]
        if len(weeks) < 21:
            continue
        wcloses = [w[2] for w in weeks]
        wma10 = sum(wcloses[-10:]) / 10
        wma20 = sum(wcloses[-20:]) / 20
        if not (wcloses[-1] > wma10 > wma20):
            continue
        prev5_vol = sum(w[3] for w in weeks[-6:-1]) / 5
        if not prev5_vol:
            continue
        wvr = weeks[-1][3] / prev5_vol
        if wvr <= 1.3:
            continue
        wkd = week_kd(weeks)
        if not wkd:
            continue
        qq = (qual or {}).get(code) or [None, None, None, None, None]
        roe, gm = (fin.get(code) or [None, None])[:2]
        t_cand.append({
            "code": code, "name": name, "market": market, "close": closes[-1],
            "changePct": chg, "volumeLots": vol,
            "revYoy": round(rev_yoy, 2), "roe": roe, "gm": gm,
            "monthK": round(kd[0], 1), "monthD": round(kd[1], 1),
            "monthBias6Pct": round(bias6 * 100, 2),
            "weekVolRatio": round(wvr, 2), "weekK": round(wkd[0], 1),
            "gmImp": qq[2], "ocfA": qq[3],
            "amt20Yi": round(amt20 / 10000, 2),
            "_rev": rev_yoy, "_wk": wkd[0],
            "_fcf": qq[3] if qq[3] is not None else -1e9,
            "_gmi": qq[2] if qq[2] is not None else -1e9,
        })
    if t_cand:
        ranks = [pct_ranks([x[k] for x in t_cand]) for k in ("_rev", "_wk", "_fcf", "_gmi")]
        for i, x in enumerate(t_cand):
            x["score"] = round(sum(r[i] for r in ranks) / 4 * 100, 1)
    prev_tmap = {x["code"]: x for x in ((prev_day or {}).get("t", {}) or {}).get("items", [])}
    for x in t_cand:
        mark_signal(x, prev_tmap.get(x["code"]), (prev_day or {}).get("date"), iso)
        for k in ("_rev", "_wk", "_fcf", "_gmi"):
            x.pop(k, None)
    t_cand.sort(key=lambda x: -x["score"])
    t_ready = sum(1 for s in state["stocks"].values()
                  if len(s) >= 9 and len([w for w in s[8] if w[0] < cur_wk]) >= 21)
    weeks_ready = sum(1 for s in state["stocks"].values() if len(s) >= 9 and len(s[8]) >= 61)
    u_items, u_total = union_items(
        b_items, q_cand[:12],
        ((prev_day or {}).get("u", {}) or {}).get("items"),
        (prev_day or {}).get("date"), iso)
    tx_vals = [v for v in taiex if v]
    tx_ma60 = sum(tx_vals[-60:]) / 60 if len(tx_vals) >= 60 else None
    return {
        "date": iso, "universeCount": len(state["stocks"]),
        "taiexClose": tx_vals[-1] if tx_vals else None,
        "taiexMa60": round(tx_ma60, 2) if tx_ma60 else None,
        "taiexBelowMa60": bool(tx_ma60 and tx_vals and tx_vals[-1] < tx_ma60),
        "a": {"qualCount": len(a_all), "items": a_items},
        "b": {"qualCount": len(b_all), "items": b_items},
        "c": {"qualCount": len(c_all), "graceCount": 0,
              "items": c_items},
        "q": {"qualCount": len(q_cand), "items": q_cand[:12]},
        "u": {"qualCount": u_total, "items": u_items},
        "w": {"qualCount": len(w_cand), "seasonOn": season_on,
              "items": w_cand[:8], "revAccApprox": any(x.get("revAcc") is None for x in w_cand[:8])},
        "k": k_frozen or {"qualCount": len(k_cand), "items": k_cand[:15],
              "pending": weeks_ready < 500, "weekly": True,
              "weekKey": k_week_key, "weekMonday": k_monday,
              "updatedDate": k_updated},
        "t": {"qualCount": len(t_cand), "items": t_cand[:20],
              "pending": t_ready < 500},
        "o": optimized_part(state, iso, rev, fin, prev_day, adj_mk),
        "x": x_part(state, iso, rev, fin, prev_day, adj_mk),
    }


def main(now=None):
    now = now or datetime.now(TPE)
    state = load("ROBUSTSTATE.json") or {"date": None, "stocks": {}, "taiex": []}
    scan = load("ROBUSTSCAN.json") or {"date": None, "days": []}
    if not state["stocks"] and os.environ.get("ROBUST_SEED_DIR"):
        state = seed_from_local(state, os.environ["ROBUST_SEED_DIR"])
    end = now.date()
    if state["date"]:
        start = datetime.strptime(state["date"], "%Y-%m-%d").date() + timedelta(days=1)
    else:
        start = end - timedelta(days=460)
    todo, d = [], start
    while d <= end:
        if d.weekday() < 5 and not (d == end and now.hour < 15):
            todo.append(d)
        d += timedelta(days=1)
    if len(todo) > 3:
        def _fetch(dd):
            try:
                return fetch_day(dd.strftime("%Y%m%d"))
            except Exception:
                return None, None
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_fetch, todo))
    fetched = []
    for d in todo:
        iso = d.isoformat()
        if iso == state["date"]:
            continue
        try:
            rows, taiex = fetch_day(d.strftime("%Y%m%d"))
        except Exception as e:
            print(f"robust fetch {iso} failed: {e}")
            rows = None
        if rows:
            apply_day(state, iso, rows, taiex)
            fetched.append(iso)
    if not state["date"]:
        print("robust: no price data, keep previous")
        return {"date": None, "fetched": []}
    # 週K突破需52週週線：state無週線時往回抓約460曆日只補週線（一次性）
    _ready = sum(1 for s in state["stocks"].values() if len(s) >= 9 and len(s[8]) >= 61)
    if _ready < 500 and not state.get("weeksBackfillTried"):
        state["weeksBackfillTried"] = True
        _end = datetime.strptime(state["date"], "%Y-%m-%d").date()
        _days = [_end - timedelta(days=i) for i in range(460, -1, -1)]
        _days = [d for d in _days if d.weekday() < 5]
        def _fetch2(dd):
            try:
                return fetch_day(dd.strftime("%Y%m%d"))
            except Exception:
                return None, None
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_fetch2, _days))
        for d in _days:
            try:
                rows, _tx = fetch_day(d.strftime("%Y%m%d"))
            except Exception:
                rows = None
            if not rows:
                continue
            _wk = d.isocalendar()[0] * 100 + d.isocalendar()[1]
            for code, (name, market, close, chg, high, low, vol, amt) in rows.items():
                s = state["stocks"].get(code)
                if s is None:
                    continue
                if len(s) < 9:
                    s.append([])
                weeks = s[8]
                if weeks and weeks[-1][0] == _wk:
                    w = weeks[-1]; w[1] = max(w[1], high); w[2] = close; w[3] += vol
                    if len(w) < 5:
                        w.append(low)
                    else:
                        w[4] = min(w[4], low)
                elif not weeks or weeks[-1][0] < _wk:
                    weeks.append([_wk, high, close, vol, low])
        for s in state["stocks"].values():
            if len(s) >= 9:
                s[8] = s[8][-72:]
        print(f"robust weeks backfill done ready={sum(1 for s in state['stocks'].values() if len(s)>=9 and len(s[8])>=61)}")
    # 月強三率版需120日報酬：state收盤不足121日時往回抓約230曆日
    # 只補收盤序列（一次性），最後一筆須為 state 日期才取代，避免錯位
    _ready121 = sum(1 for s in state["stocks"].values() if len(s[2]) >= 121)
    if _ready121 < 500 and not state.get("closes121BackfillTried"):
        state["closes121BackfillTried"] = True
        _end = datetime.strptime(state["date"], "%Y-%m-%d").date()
        _days = [_end - timedelta(days=i) for i in range(230, -1, -1)]
        _days = [d for d in _days if d.weekday() < 5]
        def _fetch3(dd):
            try:
                return fetch_day(dd.strftime("%Y%m%d"))
            except Exception:
                return None, None
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_fetch3, _days))
        _hist = {}
        for d in _days:
            try:
                rows, _tx = fetch_day(d.strftime("%Y%m%d"))
            except Exception:
                rows = None
            if not rows:
                continue
            iso_d = d.isoformat()
            for code, row in rows.items():
                _hist.setdefault(code, []).append((iso_d, row[2]))
        for code, hist in _hist.items():
            s = state["stocks"].get(code)
            if s is None or not hist or hist[-1][0] != state["date"]:
                continue
            closes = [c for _d2, c in hist][-121:]
            if len(closes) > len(s[2]):
                s[2] = closes
        print(f"robust closes121 backfill done ready={sum(1 for s in state['stocks'].values() if len(s[2]) >= 121)}")
    # 基本面：營收每月、財報每季；快取在 state，過期才抓，抓不到用舊值標日期
    fund = state.get("fund") or {}
    try:
        rev, rev_ym = fetch_revenue()
        fund["rev"], fund["revYm"] = rev, rev_ym
        _rh = fund.get("revHist") or {}
        if rev_ym:
            _rh[str(rev_ym)] = {k: v for k, v in rev.items() if v is not None}
            for _k in sorted(_rh)[:-6]:
                del _rh[_k]
            fund["revHist"] = _rh
    except Exception as e:
        print(f"robust revenue failed, keep previous: {e}")
    fin_stale = (not fund.get("fin") or fund.get("finVer") != 2 or
                 fund.get("finQuarter") != "%dQ%d" % known_quarter(now.date()) or
                 (now.date() - datetime.strptime(fund.get("finDate", "2000-01-01"), "%Y-%m-%d").date()).days > 14)
    if fin_stale:
        try:
            fin, fin_q = fetch_financials(now.date())
            fund["fin"], fund["finQuarter"], fund["finVer"] = fin, fin_q, 2
            fund["finDate"] = now.date().isoformat()
        except Exception as e:
            print(f"robust financials failed, keep previous: {e}")
    qual_stale = (not fund.get("qual") or fund.get("qualVer") != 3 or
                  fund.get("qualQuarter") != "%dQ%d" % known_quarter(now.date()) or
                  (now.date() - datetime.strptime(fund.get("qualDate", "2000-01-01"), "%Y-%m-%d").date()).days > 14)
    qual_updated = False
    if qual_stale:
        try:
            qual, qual_q = fetch_quality(now.date())
            qual_updated = True
            fund["qual"], fund["qualQuarter"], fund["qualVer"] = qual, qual_q, 3
            fund["qualDate"] = now.date().isoformat()
        except Exception as e:
            print(f"robust quality failed, keep previous: {e}")
    state["fund"] = fund
    save("ROBUSTSTATE.json", state)
    if not fund.get("rev") or not fund.get("fin"):
        print("robust: fundamentals unavailable, keep previous scan")
        return {"date": scan.get("date"), "fetched": fetched}
    days = {d["date"]: d for d in scan.get("days", [])}
    prev_day = days.get(max([k for k in days if k < state["date"]], default=None))
    adj_mk = {}
    try:
        _cur_ym = state["date"][:4] + state["date"][5:7]
        _cache = fund.get("adjMonthK") or {}
        if _cache.get("ym") != _cur_ym:
            _cache = {"ym": _cur_ym, "values": {}}
        _pre, _ready = optimized_candidates(state, state["date"], fund["rev"], fund["fin"])
        _pre_x, _ready_x = x_candidates(state, state["date"], fund["rev"], fund["fin"])
        _seen = set()
        _pre = [x for x in _pre + _pre_x
                if not (x["code"] in _seen or _seen.add(x["code"]))]
        for _x in _pre:
            if _x["code"] not in _cache["values"]:
                _v = fetch_adj_month_k(_x["code"], _x["market"], _cur_ym)
                if _v is not None:
                    _cache["values"][_x["code"]] = _v
        fund["adjMonthK"] = _cache
        adj_mk = _cache["values"]
        save("ROBUSTSTATE.json", state)
    except Exception as e:
        print(f"robust adj monthK failed, use unadjusted: {e}")
    if state["date"] not in days or fetched or qual_updated or "w" not in days[state["date"]] or days[state["date"]].get("w", {}).get("pending") or "k" not in days[state["date"]] or days[state["date"]].get("k", {}).get("pending") or "t" not in days[state["date"]] or days[state["date"]].get("t", {}).get("pending") or "o" not in days[state["date"]] or days[state["date"]].get("o", {}).get("pending") or "x" not in days[state["date"]] or days[state["date"]].get("x", {}).get("pending") or days[state["date"]].get("reoptVer") != 3:
        _sd = datetime.strptime(state["date"], "%Y-%m-%d").date()
        _nd = now.date()
        # 週五休市（今天週五但行情停在週四）或週末手動跑：該週週K已完整
        _k_complete = _nd.weekday() >= 5 or (_nd.weekday() == 4 and _sd < _nd)
        day = scan_day(state, state["date"], fund["rev"], fund["fin"], prev_day, fund.get("qual"), adj_mk, fund.get("revHist"), fund.get("revYm"), k_week_complete=_k_complete)
        day["reoptVer"] = 3
        day["revYm"] = fund.get("revYm")
        day["finQuarter"] = fund.get("finQuarter")
        days[state["date"]] = day
    for k in sorted(days):
        d = days[k]
        if "w" not in d:
            d["w"] = {"qualCount": 0, "seasonOn": int(k[5:7]) in (11, 12, 1, 2),
                      "items": [], "pending": True}
        if "k" not in d:
            d["k"] = {"qualCount": 0, "items": [], "pending": True}
        if "t" not in d:
            d["t"] = {"qualCount": 0, "items": [], "pending": True}
        if "o" not in d:
            d["o"] = {"qualCount": 0, "items": [], "pending": True}
        if "x" not in d:
            d["x"] = {"qualCount": 0, "items": [], "pending": True}
        if "u" not in d and "b" in d and "q" in d:
            prev_u = None
            earlier = [x for x in sorted(days) if x < k]
            if earlier:
                prev_u = (days[earlier[-1]].get("u") or {}).get("items")
            items, u_total = union_items(
                d["b"]["items"], d["q"]["items"], prev_u,
                days[earlier[-1]]["date"] if earlier else None, k)
            d["u"] = {"qualCount": u_total, "items": items}
    recent = [days[k] for k in sorted(days)][-10:]
    recent.reverse()
    save("ROBUSTSCAN.json", {"date": state["date"], "days": recent})
    today = recent[0]
    print(f"robust scan date={state['date']} fetched={len(fetched)} "
          f"A qual={today['a']['qualCount']} top12={[p['code'] for p in today['a']['items']]} "
          f"B qual={today['b']['qualCount']} top15={[p['code'] for p in today['b']['items']]} "
          f"C qual={today['c']['qualCount']} top10={[p['code'] for p in today['c']['items']]} grace={today['c']['graceCount']} "
          f"Q qual={today['q']['qualCount']} top12={[p['code'] for p in today['q']['items']]} "
          f"U qual={today['u']['qualCount']} top15={[p['code'] for p in today['u']['items']]} "
          f"T qual={today['t']['qualCount']} top20={[p['code'] for p in today['t']['items']]} "
          f"O qual={today['o']['qualCount']} top8={[p['code'] for p in today['o']['items']]} "
          f"X qual={today['x']['qualCount']} top8={[p['code'] for p in today['x']['items']]} "
          f"revYm={fund.get('revYm')} fin={fund.get('finQuarter')}")
    return {"date": state["date"], "fetched": fetched,
            "a": [p["code"] for p in today["a"]["items"]],
            "b": [p["code"] for p in today["b"]["items"]],
            "c": [p["code"] for p in today["c"]["items"]],
            "q": [p["code"] for p in today["q"]["items"]],
            "o": [p["code"] for p in today["o"]["items"]],
            "x": [p["code"] for p in today["x"]["items"]]}


if __name__ == "__main__":
    main()

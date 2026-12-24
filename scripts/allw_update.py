#!/usr/bin/env python3
"""全部台股主動式 ETF（27 檔）合計權重變化，19:45 full 模式呼叫。

逐檔抓投信官網每日持股揭露（最新＋前一揭露），合計權重＝各 ETF
AUM加權（依各ETF規模加權合計，pp）顯示，另存直接加總版供對照。抓不到的 ETF
列入 missing 並在頁面標示，絕不假造。狀態存 ALLWSTATE.json，
只有最新揭露的來源（摩根/施羅德/統一00981A頁面）靠每日快照比前日。
同時更新 ALLS.json 全市場收盤/漲跌%與日期（盤後才寫）。
"""
import html as _html
import io
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from http.cookiejar import CookieJar
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "zh-TW"}

# 台股主動式 ETF 全清單（2026-12-24 已上市；海外型/債券型排除）
ALL_ETFS = [
    ("00980A", "主動野村臺灣優選"), ("00981A", "主動統一台股增長"),
    ("00982A", "主動群益台灣強棒"), ("00984A", "主動安聯台灣高息"),
    ("00985A", "主動野村台灣50"), ("00987A", "主動台新優勢成長"),
    ("00991A", "主動復華未來50"), ("00992A", "主動群益科技創新"),
    ("00993A", "主動安聯台灣"), ("00994A", "主動第一金台股優"),
    ("00995A", "主動中信台灣卓越"), ("00996A", "主動兆豐台灣豐收"),
    ("00999A", "主動野村臺灣高息"), ("00400A", "主動國泰動能高息"),
    ("00401A", "主動摩根台灣鑫收"), ("00403A", "主動統一升級50"),
    ("00404A", "主動聯博動能50"), ("00405A", "主動富邦台灣龍耀"),
    ("00406A", "主動中信台灣收益"), ("00407A", "主動凱基台灣"),
    ("00408A", "主動第一金優股息"), ("00410A", "主動永豐科技趨勢"),
    ("00413A", "主動玉山關鍵科技"), ("00415A", "主動群益核心50"),
    ("00416A", "主動台新臺灣中小"), ("00418A", "主動復華台灣新星"),
    ("00419A", "主動施羅德AI台股"),
]


def load(name, default=None):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def num(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = re.sub(r"<[^>]+>", "", _html.unescape(str(x)))
    s = s.replace(",", "").replace("%", "").replace("TWD$", "").replace("NT$", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def clean(x):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", str(x)))).strip()


class Client:
    def __init__(self):
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def req(self, url, data=None, headers=None, timeout=30, retries=3, raw_data=False):
        last = None
        for i in range(retries):
            try:
                body = data
                h = dict(UA)
                if data is not None and not raw_data:
                    if isinstance(data, dict) and headers and \
                            headers.get("Content-Type") == "application/json":
                        body = json.dumps(data).encode()
                    elif isinstance(data, dict):
                        body = urllib.parse.urlencode(data).encode()
                        h.setdefault("Content-Type",
                                     "application/x-www-form-urlencoded")
                    elif isinstance(data, str):
                        body = data.encode()
                h.update(headers or {})
                r = urllib.request.Request(url, data=body, headers=h,
                                           method="POST" if body is not None else "GET")
                with self.opener.open(r, timeout=timeout) as resp:
                    return resp.read()
            except Exception as e:  # noqa: BLE001
                last = e
                if i < retries - 1:
                    time.sleep(2 * (i + 1))
        raise last

    def json(self, url, data=None, headers=None, timeout=30):
        h = {"Content-Type": "application/json"} if isinstance(data, dict) else {}
        h.update(headers or {})
        return json.loads(self.req(url, data=data, headers=h, timeout=timeout)
                          .decode("utf-8", "replace"))

    def text(self, url, data=None, headers=None, timeout=30):
        return self.req(url, data=data, headers=headers, timeout=timeout) \
            .decode("utf-8", "replace")


def result(d, aum_yi, nav, units, holdings, source):
    holdings = [h for h in holdings if h.get("code") and h.get("shares") is not None]
    if not d or len(holdings) < 10:
        raise RuntimeError(f"no holdings ({len(holdings)}) date={d}")
    return {"date": str(d)[:10].replace("/", "-"),
            "aum": round(aum_yi, 2) if aum_yi else None,
            "nav": nav, "units": int(units) if units else None,
            "holdings": holdings, "source": source}


def daterange_back(start, days=8):
    for i in range(days):
        yield start - timedelta(days=i)


# ---------- 野村 00980A/00985A/00999A ----------
def fetch_nomura(code, want=None):
    c = Client()
    payload = {"FundID": code}
    if want:
        payload["SearchDate"] = want.isoformat()
    j = c.json("https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundAssets",
               payload)
    if j.get("StatusCode") != 0:
        raise RuntimeError(f"Nomura {j.get('StatusCode')} {j.get('Message')}")
    data = j["Entries"]["Data"]
    fa, rows = data["FundAsset"], []
    for t in data.get("Table", []):
        if t.get("TableTitle") == "股票":
            rows = t.get("Rows", [])
    if not rows:
        raise RuntimeError("Nomura empty table (date not disclosed)")
    return result(fa["NavDate"], (num(fa.get("Aum")) or 0) / 1e8,
                  num(fa.get("Nav")), num(fa.get("Units")),
                  [{"code": r[0], "name": r[1], "shares": num(r[2]),
                    "weight": num(r[3])} for r in rows if r and r[0]],
                  "野村投信官網 GetFundAssets")


# ---------- 統一 00981A(頁面,僅最新)/00403A(GetPCF) ----------
def _ezmoney_curl(url, post=None):
    jar = tempfile.NamedTemporaryFile(suffix=".txt", delete=False).name
    base = ["curl", "-sL", "--max-time", "40", "--max-redirs", "10",
            "-c", jar, "-b", jar,
            "-A", UA["User-Agent"], "-H", "Accept-Language: zh-TW"]
    subprocess.run(base + ["https://www.ezmoney.com.tw/ETF/Transaction/PCF"],
                   capture_output=True, timeout=60)
    cmd = base + [url]
    if post is not None:
        cmd = base + ["-H", "Content-Type: application/json",
                      "-H", "X-Requested-With: XMLHttpRequest",
                      "--data", json.dumps(post), url]
    out = subprocess.run(cmd, capture_output=True, timeout=60)
    return out.stdout.decode("utf-8", "replace")


def fetch_ezmoney_page(code, want=None):
    if want:
        raise RuntimeError("ezmoney page latest only")
    page = _ezmoney_curl("https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=49YTW")
    assets = None
    for m in re.finditer(r'data-content="([^"]{200,})"', page):
        try:
            j = json.loads(_html.unescape(m.group(1)))
        except Exception:
            continue
        if isinstance(j, list) and j and isinstance(j[0], dict) \
                and j[0].get("AssetCode") == "NAV":
            assets = {a["AssetCode"]: a for a in j}
            break
    if not assets or "ST" not in assets:
        raise RuntimeError("ezmoney parse failed")
    details = assets["ST"].get("Details") or []
    return result(details[0]["TranDate"][:10], assets["NAV"]["Value"] / 1e8,
                  num(assets["P_UNIT"]["Value"]), num(assets["OUT_UNIT"]["Value"]),
                  [{"code": d["DetailCode"].strip(), "name": d["DetailName"].strip(),
                    "shares": num(d["Share"]), "weight": num(d["NavRate"])}
                   for d in details if d.get("DetailCode")],
                  "統一投信 ezmoney 基金頁（curl）")


EZMONEY_CODE = {"00981A": "49YTW", "00403A": "63YTW"}


def fetch_ezmoney_pcf(code, want=None):
    # date = 民國年 PCF 公告日（揭露次一交易日）；want=持股日
    start = (want + timedelta(days=1)) if want else datetime.now(TPE).date()
    for off in range(0, 8):
        d = start + timedelta(days=off) if want else start - timedelta(days=off)
        roc = f"{d.year - 1911}/{d.month:02d}/{d.day:02d}"
        try:
            txt = _ezmoney_curl(
                "https://www.ezmoney.com.tw/ETF/Transaction/GetPCF",
                {"fundCode": EZMONEY_CODE[code], "date": roc,
                 "specificDate": True})
            j = json.loads(txt)
        except Exception:
            continue
        pcf = {x["PCFCode"]: x for x in (j.get("pcf") or [])}
        assets = {a["AssetCode"]: a for a in (j.get("asset") or [])}
        if "NAV" not in pcf or "ST" not in assets:
            continue
        details = assets["ST"].get("Details") or []
        if not details:
            continue
        td = str(pcf["NAV"].get("TranDate") or "")[:10]
        m = re.search(r"/Date\((\d+)\)/", str(pcf["NAV"].get("TranDate") or ""))
        if m:
            td = datetime.fromtimestamp(int(m.group(1)) / 1000, TPE).strftime("%Y-%m-%d")
        if want and td != want.isoformat():
            continue
        return result(td, (num(pcf["NAV"].get("Amount")) or 0) / 1e8,
                      num((pcf.get("P_UNIT") or {}).get("Amount")),
                      num((pcf.get("OUT_UNIT") or {}).get("Amount")),
                      [{"code": x["DetailCode"].strip(),
                        "name": x["DetailName"].strip(),
                        "shares": num(x["Share"]), "weight": num(x["NavRate"])}
                       for x in details if x.get("DetailCode")],
                      "統一投信 ezmoney GetPCF（curl）")
    raise RuntimeError("ezmoney GetPCF no data")


# ---------- 群益 00982A=399/00992A=500/00415A=504 ----------
CAPITAL_ID = {"00982A": 399, "00992A": 500, "00415A": 504}


def fetch_capital(code, want=None):
    c = Client()
    today = datetime.now(TPE).date()
    # date=PCF 公告日，date2=揭露(持股)日
    cands = [want + timedelta(days=i) for i in range(1, 8)] if want \
        else [today + timedelta(days=i) for i in range(0, 5)]
    best = None
    for d in cands:
        try:
            j = c.json("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback",
                       {"fundId": CAPITAL_ID[code], "date": d.strftime("%Y/%m/%d")},
                       timeout=25)
        except Exception:
            continue
        data = j.get("data") or {}
        pcf, stocks = data.get("pcf") or {}, data.get("stocks") or []
        if not stocks or not pcf.get("date2"):
            continue
        if want and pcf["date2"] != want.isoformat():
            continue
        cand = result(pcf["date2"], (num(pcf.get("nav")) or 0) / 1e8,
                      num(pcf.get("pUnit")), num(pcf.get("totUnit")),
                      [{"code": s["stocNo"].strip(), "name": s["stocName"].strip(),
                        "shares": num(s["share"]), "weight": num(s["weight"])}
                       for s in stocks if s.get("stocNo")],
                      "群益投信官網 CFWeb buyback API")
        if best is None or cand["date"] > best["date"]:
            best = cand
        if want:
            break
    if best is None:
        raise RuntimeError("capitalfund buyback no data")
    return best


# ---------- 復華 00991A=ETF23/00418A=ETF27 ----------
FH_ID = {"00991A": "ETF23", "00418A": "ETF27"}


def fetch_fhtrust(code, want=None):
    c = Client()
    days = [want] if want else list(daterange_back(datetime.now(TPE).date()))
    for d in days:
        q = urllib.parse.urlencode({"fundID": FH_ID[code],
                                    "qDate": d.strftime("%Y/%m/%d")})
        try:
            j = c.json(f"https://www.fhtrust.com.tw/api/assets?{q}", timeout=25)
        except Exception:
            continue
        res = (j.get("result") or [None])[0]
        if not res or not res.get("detail"):
            continue
        holdings = [{"code": r["stockid"].strip(), "name": r["stockname"].strip(),
                     "shares": num(r["qshare"]),
                     "weight": num(r["prate_addaccint"])}
                    for r in res["detail"]
                    if r.get("ftype") == "股票" and r.get("stockid")]
        if len(holdings) < 10:
            continue
        out = result(res["dDate"], (num(res["pcf_FundNav"]) or 0) / 1e8,
                     num(res["pcf_Fundpnav"]), num(res["pcf_FundQissue"]),
                     holdings, "復華投信官網 /api/assets")
        if want and out["date"] != want.isoformat():
            continue
        return out
    raise RuntimeError("fhtrust no data")


# ---------- 安聯 00984A=E0001/00993A=E0002 ----------
ALLIANZ_ID = {"00984A": "E0001", "00993A": "E0002"}


def _allianz(code, pcf_date):
    c = Client()
    c.req("https://etf.allianzgi.com.tw/webapi/api/AntiForgery/GetAntiForgeryToken")
    tok = None
    for cookie in c.jar:
        if cookie.name == "X-XSRF-TOKEN":
            tok = cookie.value
    j = c.json("https://etf.allianzgi.com.tw/webapi/api/Fund/GetFundTradeInfo",
               {"FundNo": ALLIANZ_ID[code],
                "Date": pcf_date.isoformat() if pcf_date else None},
               headers={"X-XSRF-TOKEN": tok or ""})
    e = j.get("Entries")
    if not e:
        return None
    tbl = next(t for t in e["DynamicTableData"]
               if t["TableTitle"].startswith("股票"))
    return result(str(e["CNavDt"])[:10], (num(e["CAnceTotalAv"]) or 0) / 1e8,
                  num(e["CAnceNav"]), num(e["CAnceTotalIssues"]),
                  [{"code": r[1], "name": r[2], "shares": num(r[3]),
                    "weight": num(r[4])} for r in tbl["Rows"]],
                  "安聯投信官網 GetFundTradeInfo")


def fetch_allianz(code, want=None):
    if not want:
        out = _allianz(code, None)
        if out:
            return out
        raise RuntimeError("allianz no data")
    for i in range(1, 8):
        out = _allianz(code, want + timedelta(days=i))
        if out and out["date"] == want.isoformat():
            return out
    raise RuntimeError("allianz no disclosure for date")


# ---------- 台新 00987A/00416A ----------
def _taishin(code, pub):
    c = Client()
    t = c.text("https://www.tsit.com.tw/ETF/Home/Pcf",
               {"ETF_ID": code, "PUB_DATE": pub.isoformat(),
                "DATA_DATE": pub.isoformat(), "MAX_DATE": pub.isoformat(),
                "FUND_TYPE": "ALL"}, timeout=40)
    rows = re.findall(r"<td>([0-9A-Z]{4,6}) TT</td>\s*<td>([^<]+)</td>\s*"
                      r"<td>([\d,]+)</td>\s*<td>([\d.]+)%</td>", t)
    aum = re.search(r"基金淨資產價值\(元\)</th>\s*<td>TWD ([\d,]+)", t)
    if not rows or not aum or not num(aum.group(1)):
        return None
    nav = re.search(r"每受益權單位淨資產價值\(元\)</th>\s*<td>TWD ([\d.]+)", t)
    units = re.search(r"已發行受益權單位總數\s*</th>\s*<td>\s*([\d,]+)", t)
    actual = re.search(r"(\d{4}/\d{2}/\d{2})每基數實際申購總價金", t)
    return result(actual.group(1) if actual else None,
                  (num(aum.group(1)) or 0) / 1e8,
                  num(nav.group(1)) if nav else None,
                  num(units.group(1)) if units else None,
                  [{"code": a, "name": b, "shares": num(s), "weight": float(w)}
                   for a, b, s, w in rows],
                  "台新投信官網 /ETF/Home/Pcf")


def fetch_taishin(code, want=None):
    if want:
        for i in range(1, 8):
            out = _taishin(code, want + timedelta(days=i))
            if out and out["date"] == want.isoformat():
                return out
        raise RuntimeError("taishin no disclosure for date")
    for d in daterange_back(datetime.now(TPE).date()):
        out = _taishin(code, d)
        if out:
            return out
    raise RuntimeError("taishin no data")


# ---------- 第一金 00994A=182/00408A=183 ----------
FIRST_ID = {"00994A": "182", "00408A": "183"}


def _first(code, pcf_date):
    c = Client()
    fid = FIRST_ID[code]
    ds = pcf_date.isoformat() if pcf_date else ""

    def api(meth):
        j = c.json(f"https://www.fsitc.com.tw/WebAPI.aspx/{meth}",
                   {"pStrFundID": fid, "pStrDate": ds},
                   headers={"Referer": f"https://www.fsitc.com.tw/FundDetail.aspx?ID={fid}"},
                   timeout=40)
        d = j.get("d")
        return json.loads(d) if d else None

    a, hd = api("Get_BuySellA"), api("Get_hd")
    if not a or not hd:
        return None
    kv = {x["A"]: x["B"] for x in a}
    stocks = [x for x in hd if x.get("group") == "1"]
    return result(stocks[0]["sdate"],
                  (num(kv.get("基金淨資產價值(元)")) or 0) / 1e8,
                  num(kv.get("每受益權單位淨資產價值(元)-台幣交易")),
                  num(kv.get("已發行受益權單位總數-台幣交易")),
                  [{"code": x["A"], "name": x["B"], "shares": num(x["D"]),
                    "weight": num(x["C"])} for x in stocks],
                  "第一金投信官網 WebAPI Get_BuySellA+Get_hd")


def fetch_first(code, want=None):
    if not want:
        out = _first(code, None)
        if out:
            return out
        raise RuntimeError("first no data")
    for i in range(1, 8):
        out = _first(code, want + timedelta(days=i))
        if out and out["date"] == want.isoformat():
            return out
    raise RuntimeError("first no disclosure for date")


# ---------- 中信 00995A=E0036/00406A=E0038 ----------
CTBC_ID = {"00995A": "E0036", "00406A": "E0038"}


def fetch_ctbc(code, want=None):
    try:
        return _fetch_ctbc(code, want)
    except Exception as e:
        if "Token" in str(e):
            time.sleep(3)
            return _fetch_ctbc(code, want)
        raise


def _fetch_ctbc(code, want=None):
    c = Client()
    tok = c.json("https://www.ctbcinvestments.com.tw/API/home/AuthToken"
                 "?token=www.ctbcinvestments.com",
                 {"token": "www.ctbcinvestments.com"})["Data"]["token"]

    def post(path, body):
        j = c.json(f"https://www.ctbcinvestments.com.tw/API/{path}?token={tok}",
                   {"token": tok, **body})
        if j.get("ResultCode") != 0:
            raise RuntimeError(f"CTBC {j.get('ResultMsg')}")
        return j["Data"]

    # StartDate=公告日；want=持股日，公告日在其後
    starts = [want + timedelta(days=i) for i in range(1, 8)] if want \
        else list(daterange_back(datetime.now(TPE).date(), 10))
    for d in starts:
        data = post("etf/Buyback", {"FID": CTBC_ID[code],
                                    "StartDate": d.isoformat()})
        if not data.get("Data"):
            continue
        h = data["Data"][0]
        holdings = [{"code": x["code_"], "name": x["name_"],
                     "shares": num(x["qty_"]), "weight": num(x["weights_"])}
                    for g in data["Detail"] if g["Code"] == "STOCK"
                    for x in g["Data"]]
        out = result(h["淨值日期"], (num(h["基金淨資產價值"]) or 0) / 1e8,
                     num(h["每受益權單位淨資產價值"]),
                     num(h["已發行受益權單位總數"]), holdings,
                     "中信投信官網 API etf/Buyback")
        if want and out["date"] != want.isoformat():
            continue
        return out
    raise RuntimeError("ctbc no disclosure")


# ---------- 摩根 00401A（PCF xlsx，僅最新） ----------
JPM_PAGE = ("https://am.jpmorgan.com/tw/zh/asset-management/twetf/products/"
            "jpmorgan-taiwan-taiwan-equity-high-income-active-etf-tw00000401a1")
JPM_XLSX = ("https://am.jpmorgan.com/content/dam/jpm-am-aem/asiapacific/tw/zh/"
            "regulatory/etf-supplement/"
            "jpm_apac_tw_etf_pcf_updates_00401A_TW00000401A1.xlsx")


def _xlsx_rows(content):
    z = zipfile.ZipFile(io.BytesIO(content))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for si in root.findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter()
                                  if t.tag.endswith("}t")))
    sheet = [n for n in z.namelist()
             if n.startswith("xl/worksheets/sheet")][0]
    root = ET.fromstring(z.read(sheet))
    rows = []
    for row in root.iter():
        if not row.tag.endswith("}row"):
            continue
        cells = {}
        for c in row:
            if not c.tag.endswith("}c"):
                continue
            ref = c.get("r", "")
            col = re.match(r"([A-Z]+)", ref).group(1)
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v = next((x.text for x in c if x.tag.endswith("}v")), None)
            if c.get("t") == "s" and v is not None:
                v = shared[int(v)]
            elif c.get("t") == "inlineStr":
                v = "".join(t.text or "" for t in c.iter() if t.tag.endswith("}t"))
            cells[idx - 1] = v
        if cells:
            rows.append([cells.get(i) for i in range(max(cells) + 1)])
    return rows


def fetch_jpmorgan(code, want=None):
    if want:
        raise RuntimeError("jpmorgan PCF latest only")
    c = Client()
    content = c.req(JPM_XLSX, headers={"Referer": JPM_PAGE}, timeout=60)
    rows = _xlsx_rows(content)
    hdr = rows[1]  # EstNAV[10], NAVperShare[11], Outstanding[12], NAVDate[16]
    aum_yuan = float(hdr[10])
    holdings = [{"code": str(x[4]), "name": x[8], "shares": num(x[9]),
                 "weight": float(x[17]) / aum_yuan * 100}
                for x in rows[3:] if len(x) > 17 and x[7] == "Equity" and x[4]]
    nd = str(hdr[16]).replace("-", "")[:8]
    return result(f"{nd[:4]}-{nd[4:6]}-{nd[6:]}", aum_yuan / 1e8,
                  num(hdr[11]), num(hdr[12]), holdings,
                  "摩根投信官網 PCF Excel")


# ---------- 國泰 00400A（cwapi，WAF 可能擋） ----------
def fetch_cathay(code, want=None):
    c = Client()
    base = "https://cwapi.cathaysite.com.tw/api/"
    hdr = {"Referer": "https://www.cathaysite.com.tw/ETF/detail/EEA",
           "Origin": "https://www.cathaysite.com.tw",
           "Accept": "application/json"}
    p = {"FundCode": "EEA", "IsTest": "false"}
    if want:
        p["SearchDate"] = want.isoformat()
    ann = c.json(base + "BuySale/GetBuySale?" + urllib.parse.urlencode(p),
                 headers=hdr)["result"]
    sdate = want.isoformat() if want else str(
        ann.get("dataDate") or ann.get("preDate"))[:10]
    stk = c.json(base + "ETF/GetETFDetailStockList?" + urllib.parse.urlencode(
        {"FundCode": "EEA", "SearchDate": sdate}), headers=hdr)
    aum = num(ann.get("aum")) or 0
    return result(sdate, aum / 1e8 if aum > 1e7 else aum, num(ann.get("nav")),
                  num(ann.get("totUnit")),
                  [{"code": x["stockCode"], "name": x["stockName"],
                    "shares": num(x["volumn"]), "weight": num(x["weights"])}
                   for x in stk["result"]],
                  "國泰投信官網 cwapi")


# ---------- 兆豐 00996A（整站 WAF 可能擋） ----------
def fetch_mega(code, want=None):
    c = Client()
    url = "https://www.megafunds.com.tw/MEGA/etf/trade_pcf.aspx"
    page = c.text(url)
    if "Access Denied" in page:
        raise RuntimeError("megafunds Akamai 403")
    form = dict(re.findall(r'<input[^>]+name="(__\w+)"[^>]+value="([^"]*)"', page))
    for sel_name, sel_body in re.findall(
            r'<select[^>]+name="([^"]+)"[^>]*>(.*?)</select>', page, re.S):
        m = re.search(r'<option[^>]+value="([^"]+)"[^>]*>[^<]*00996A', sel_body)
        if m:
            form[sel_name] = m.group(1)
    if want:
        for name in re.findall(r'<input[^>]+name="([^"]*[Dd]ate[^"]*)"', page):
            form[name] = (want + timedelta(days=1)).strftime("%Y/%m/%d")
    btn = re.search(r'<input[^>]+type="submit"[^>]+name="([^"]+)"', page)
    if btn:
        form[btn.group(1)] = "查詢"
    page = c.text(url, form)
    text = clean(page)
    holdings = [{"code": a, "name": b.strip(), "shares": num(s), "weight": num(w)}
                for a, b, s, w in re.findall(
                    r"\b(\d{4}[A-Z]?)\b\s*([^\d<>]{2,20}?)\s*([\d,]{3,})\s*([\d.]+)\s*%",
                    text)]

    def grab(label):
        m = re.search(label + r"[^0-9]*([\d,]+\.?\d*)", text)
        return num(m.group(1)) if m else None

    m = re.search(r"(\d{4})/(\d{2})/(\d{2})\s*現金\s*申購買回清單公告", text)
    d = None
    if m:
        d = (date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
             - timedelta(days=1)).isoformat()
    return result(d, (grab("基金淨資產價值") or 0) / 1e8,
                  grab("每受益權單位淨資產價值"),
                  grab("已發行受益權單位總數"), holdings,
                  "兆豐投信官網 trade_pcf")


# ---------- 聯博 00404A / 富邦 00405A / 凱基 00407A ----------
def _html_rows(text):
    out = []
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I):
        cells = [clean(x) for x in
                 re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S | re.I)]
        if cells:
            out.append(cells)
    return out


def _holdings_rows(rows):
    seen, out = set(), []
    for c in rows:
        if len(c) < 4 or not re.fullmatch(r"[0-9]{4,6}[A-Z]?", c[0]) \
                or c[0] in seen:
            continue
        seen.add(c[0])
        out.append({"code": c[0], "name": c[1], "shares": num(c[2]),
                    "weight": num(c[-1])})
    return out


def fetch_ab(code, want=None):
    c = Client()
    base = "https://webapi.alliancebernstein.com/v2/funds/tw/zh-tw/investor/TW00000404A5"
    hdr = {"Referer": "https://www.abfunds.com.tw/zh-tw/etfs/pcf.TW00000404A5.html"}
    url = base + "/holdings" + (f"?date={want.isoformat()}" if want else "")
    j = c.json(url, headers=hdr)
    cats = [x for x in (j.get("domesticHoldings") or [])
            if x["holdingCategory"] == "holdings-section-equity"]
    if not cats:
        raise RuntimeError("00404A no holdings")
    holdings = [{"code": x["holdingCode"], "name": x["holding"],
                 "shares": num(x["holdingShares"]),
                 "weight": num(x["holdingPerc"])} for x in cats[0]["holdings"]]
    asof = datetime.strptime(cats[0]["asOfDate"], "%m/%d/%Y").date().isoformat()
    basket = None
    if not want:
        basket = c.json(base + "/basket", headers=hdr)
    else:
        for off in range(1, 8):
            b = c.json(base + "/basket?date="
                       + (want + timedelta(days=off)).isoformat(), headers=hdr)
            if b.get("asOfDate") == asof:
                basket = b
                break
    if not basket:
        raise RuntimeError("00404A basket not found")
    return result(asof, (num(basket["aum"]) or 0) / 1e8, num(basket["nav"]),
                  num(basket["shares"]), holdings, "聯博投信官網 webapi")


def fetch_fubon(code, want=None):
    c = Client()
    p = {"stkId": "00405A", "lan": "TW"}
    if want:
        p["ddate"] = want.strftime("%Y/%m/%d")
    t = c.text("https://websys.fsit.com.tw/FubonETF/Trade/Assets.aspx?"
               + urllib.parse.urlencode(p))
    txt = clean(t)
    d = re.search(r"資料日期：(\d{4}/\d{2}/\d{2})", txt).group(1)
    return result(d, (num(re.search(r"基金淨資產\(新台幣\)\s*([\d,]+)", txt)
                          .group(1)) or 0) / 1e8,
                  num(re.search(r"基金每單位淨值\(新台幣\)\s*([\d.]+)", txt).group(1)),
                  num(re.search(r"基金在外流通單位數\(單位\)\s*([\d,]+)", txt).group(1)),
                  _holdings_rows(_html_rows(t)), "富邦投信官網 Assets.aspx")


def _kgi(query_date=None):
    data = {"fundID": "J024"}
    if query_date:
        data["queryDate"] = query_date.strftime("%Y/%m/%d")
    out = subprocess.run(
        ["curl", "-sL", "--max-time", "40", "-A", UA["User-Agent"],
         "-H", "Referer: https://www.kgifund.com.tw/Fund/RedemptionList",
         "-H", "X-Requested-With: XMLHttpRequest",
         "--data", urllib.parse.urlencode(data),
         "https://www.kgifund.com.tw/Fund/RedemptionVC"],
        capture_output=True, timeout=60)
    t = out.stdout.decode("utf-8", "replace")
    if len(t) < 1000:
        raise RuntimeError(f"kgi curl short response {len(t)}")
    txt = clean(t)
    d = re.search(r"\((\d{4}/\d{2}/\d{2})\)每受益權單位淨資產價值", txt).group(1)
    return result(d, (num(re.search(r"基金淨資產價值\(元\)\s*TWD\$([\d,]+)", txt)
                          .group(1)) or 0) / 1e8,
                  num(re.search(r"每受益權單位淨資產價值\(元\)\s*TWD\$([\d.]+)", txt).group(1)),
                  num(re.search(r"已發行受益權單位總數\s*([\d,]+)", txt).group(1)),
                  _holdings_rows(_html_rows(t)), "凱基投信官網 RedemptionVC")


def fetch_kgi(code, want=None):
    if not want:
        return _kgi()
    for off in range(1, 8):
        r = _kgi(want + timedelta(days=off))
        if r["date"] == want.isoformat():
            return r
        if r["date"] > want.isoformat():
            break
    raise RuntimeError("00407A no disclosure for date")


# ---------- 永豐 00410A / 玉山 00413A / 施羅德 00419A ----------
def _sinopac(announce=None):
    c = Client()
    if announce is None:
        t = c.text("https://sitc.sinopac.com/SinopacEtfs/Etfs/SinglePcf/00410A")
    else:
        t = c.text("https://sitc.sinopac.com/SinopacEtfs/Etfs/Pcf",
                   {"fundId": "00410A", "hDate": announce.isoformat(), "op": ""})
    txt = clean(t)
    d = re.search(r"資料日期：(\d{4}/\d{2}/\d{2})", txt).group(1)
    return result(d, (num(re.search(r"基金淨資產價值\(元\)\s*NT\$\s*([\d,]+)", txt)
                          .group(1)) or 0) / 1e8,
                  num(re.search(r"基金每單位淨值\(元\)\s*NT\$\s*([\d.]+)", txt).group(1)),
                  num(re.search(r"基金在外流通單位數\s*([\d,]+)", txt).group(1)),
                  _holdings_rows(_html_rows(t)), "永豐投信官網 Pcf")


def fetch_sinopac(code, want=None):
    if not want:
        return _sinopac()
    for off in range(1, 8):
        r = _sinopac(want + timedelta(days=off))
        if r["date"] == want.isoformat():
            return r
        if r["date"] > want.isoformat():
            break
    raise RuntimeError("00410A no disclosure for date")


def _esun(announce=None):
    c = Client()
    j = c.json("https://www.esunam.com/ETFAPI/GetFundTradeInfo",
               {"FundNo": "54",
                "Date": announce.isoformat() + "T00:00:00.000Z" if announce else None},
               headers={"Referer": "https://www.esunam.com/ETF/etf-pcf"})
    e = j.get("Entries")
    if not e:
        raise RuntimeError("00413A no data")
    holdings = []
    for tbl in e["DynamicTableData"]:
        if tbl["TableTitle"] == "股票":
            holdings = [{"code": r[0], "name": r[1], "shares": num(r[2]),
                         "weight": num(r[3])} for r in tbl["Rows"]]
    return result(e["CNavDt"][:10], (num(e["CAnceTotalAv"]) or 0) / 1e8,
                  num(e["CAnceNav"]), num(e["CAnceTotalIssues"]), holdings,
                  "玉山投信官網 ETFAPI")


def fetch_esun(code, want=None):
    if not want:
        return _esun()
    for off in range(1, 8):
        try:
            r = _esun(want + timedelta(days=off))
        except Exception:
            continue
        if r["date"] == want.isoformat():
            return r
        if r["date"] > want.isoformat():
            break
    raise RuntimeError("00413A no disclosure for date")


def fetch_schroders(code, want=None):
    c = Client()
    url = ("https://fev2-vite.schdr.eu-central-1.isgdigital.com/api/v1/"
           "getEtfPcfAndFundHoldings?isin=TW00000419A3"
           "&externalId=SCHDR_F00002KHVY&location=tw&channel=etf&language=zh-tw")
    s = c.json(url, headers={"Referer": "https://www.schroders.com/"})
    s = s["fxPcfSubscriptionRedemptionSection"]
    items = {i["attribute"]: i for i in s["subscriptionRedemption"]["items"]}
    d = datetime.strptime(items["netAssets"]["asOfDate"], "%d.%m.%Y") \
        .date().isoformat()
    if want and want.isoformat() != d:
        raise RuntimeError("00419A latest only")
    holdings = []
    for g in s["holdings"]["groups"]:
        if clean(g["title"]) == "股票":
            holdings = [{"code": r[0].split(".")[0], "name": clean(r[1]),
                         "shares": num(r[2]), "weight": num(r[4])}
                        for r in g["rows"]]
    return result(d, (num(items["netAssets"]["value"]) or 0) / 1e8,
                  num(items["navPerUnitTMinus1"]["value"]),
                  num(items["totalOutstandingUnits"]["value"]), holdings,
                  "施羅德投信官網 API")


FETCHERS = {
    "00980A": fetch_nomura, "00985A": fetch_nomura, "00999A": fetch_nomura,
    "00981A": fetch_ezmoney_pcf, "00403A": fetch_ezmoney_pcf,
    "00982A": fetch_capital, "00992A": fetch_capital, "00415A": fetch_capital,
    "00991A": fetch_fhtrust, "00418A": fetch_fhtrust,
    "00984A": fetch_allianz, "00993A": fetch_allianz,
    "00987A": fetch_taishin, "00416A": fetch_taishin,
    "00994A": fetch_first, "00408A": fetch_first,
    "00995A": fetch_ctbc, "00406A": fetch_ctbc,
    "00401A": fetch_jpmorgan, "00400A": fetch_cathay, "00996A": fetch_mega,
    "00404A": fetch_ab, "00405A": fetch_fubon, "00407A": fetch_kgi,
    "00410A": fetch_sinopac, "00413A": fetch_esun, "00419A": fetch_schroders,
}


# ---------- 報價 / ALLS 收盤更新 ----------
def quotes_cnyes(codes):
    c = Client()
    out = {}
    codes = sorted(set(codes))
    for i in range(0, len(codes), 100):
        url = ("https://ws.api.cnyes.com/ws/api/v1/quote/quotes/"
               + ",".join(f"TWS:{x}:STOCK" for x in codes[i:i + 100]))
        try:
            data = c.json(url, timeout=20)
        except Exception as e:  # noqa: BLE001
            print("cnyes quotes failed:", e)
            continue
        for row in data.get("data", []):
            sym = row.get("0") or ""
            code = sym.split(":")[1] if sym.count(":") == 2 else None
            if not code or not row.get("6"):
                continue
            ts = row.get("200007")
            out[code] = {"price": float(row["6"]), "prev": num(row.get("21")),
                         "chg": num(row.get("56")),
                         "date": datetime.fromtimestamp(ts, TPE).strftime("%Y-%m-%d")
                         if ts else None}
    return out


def update_alls_close(now):
    """盤後把 ALLS 目錄收盤/漲跌%滾到最新交易日（修快照日期錯置）。"""
    if now.hour * 60 + now.minute < 13 * 60 + 40:
        return None
    alls = load("ALLS.json")
    if not alls:
        return None
    entries = [p.split("|") for p in alls["dir"].split(";") if p]
    quotes = quotes_cnyes([e[0] for e in entries])
    if len(quotes) < len(entries) * 0.8:
        print(f"ALLS quotes coverage {len(quotes)}/{len(entries)}, skip")
        return None
    qdate = max(q["date"] for q in quotes.values() if q["date"])
    updated = 0
    for e in entries:
        q = quotes.get(e[0])
        if q and q["date"] == qdate and len(e) >= 5:
            e[3] = str(q["price"])
            e[4] = str(q["chg"]) if q["chg"] is not None else e[4]
            updated += 1
    alls["dir"] = ";".join("|".join(e) for e in entries)
    alls["date"] = qdate
    save("ALLS.json", alls)
    print(f"ALLS close updated {updated} to {qdate}")
    return qdate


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


def name_map():
    m = {}
    try:
        for part in load("ALLS.json")["dir"].split(";"):
            p = part.split("|")
            if len(p) >= 2:
                m[p[0]] = p[1]
    except Exception:
        pass
    return m


def fetch_prev(code, latest_date):
    """往前找前一揭露日（最多退 7 天）。"""
    d = date.fromisoformat(latest_date)
    for back in range(1, 8):
        want = d - timedelta(days=back)
        try:
            out = FETCHERS[code](code, want)
        except Exception:
            continue
        if out["date"] == want.isoformat():
            return out
    return None


def main(now=None):
    now = now or datetime.now(TPE)
    state = load("ALLWSTATE.json", {"etfs": {}})
    names = name_map()
    sectors = sector_map()
    results = {}
    for code, ename in ALL_ETFS:
        cur = state["etfs"].get(code)
        try:
            disc = FETCHERS[code](code)
        except Exception as e:  # noqa: BLE001
            results[code] = {"ok": False, "error": str(e)[:160]}
            print(f"ALLW {code} fetch failed:", e)
            if cur:
                cur["error"] = str(e)[:160]
            continue
        # 名稱以 ALLS 目錄為準（投信常給全名/英文名）
        for h in disc["holdings"]:
            if names.get(h["code"]):
                h["name"] = names[h["code"]]
        if cur and disc["date"] <= cur["date"]:
            results[code] = {"ok": True, "date": cur["date"], "rolled": False}
            cur.pop("error", None)
            if not cur.get("prevHoldings"):
                prev = fetch_prev(code, cur["date"])
                if prev:
                    for h in prev["holdings"]:
                        if names.get(h["code"]):
                            h["name"] = names[h["code"]]
                    cur["prevDate"] = prev["date"]
                    cur["prevAum"] = prev["aum"]
                    cur["prevHoldings"] = prev["holdings"]
            continue
        prev = None
        if cur and cur["date"] < disc["date"]:
            prev = {"date": cur["date"], "aum": cur.get("aum"),
                    "holdings": cur["holdings"]}
        else:
            p = fetch_prev(code, disc["date"])
            if p:
                for h in p["holdings"]:
                    if names.get(h["code"]):
                        h["name"] = names[h["code"]]
                prev = {"date": p["date"], "aum": p["aum"],
                        "holdings": p["holdings"]}
        state["etfs"][code] = {
            "name": ename, "date": disc["date"], "aum": disc["aum"],
            "nav": disc["nav"], "holdings": disc["holdings"],
            "prevDate": prev["date"] if prev else None,
            "prevAum": prev["aum"] if prev else None,
            "prevHoldings": prev["holdings"] if prev else None,
            "source": disc["source"]}
        results[code] = {"ok": True, "date": disc["date"], "rolled": True,
                         "holdings": len(disc["holdings"]),
                         "prevDate": prev["date"] if prev else None}
        print(f"ALLW {code} {disc['date']} holdings={len(disc['holdings'])} "
              f"prev={prev['date'] if prev else None}")
    state["checkedAt"] = now.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    save("ALLWSTATE.json", state)

    # 合計權重（AUM 加權 ppAum 顯示 + 直接加總 pp 對照）
    included, missing = [], []
    for code, ename in ALL_ETFS:
        e = state["etfs"].get(code)
        if e and e.get("holdings"):
            included.append((code, ename, e))
        else:
            missing.append({"code": code, "name": ename,
                            "error": results.get(code, {}).get("error", "未取得")})
    codes = set()
    for _, _, e in included:
        codes |= {h["code"] for h in e["holdings"]}
        codes |= {h["code"] for h in (e.get("prevHoldings") or [])}
    quotes = quotes_cnyes(codes)
    total_aum = sum(e["aum"] or 0 for _, _, e in included)
    formal_aum = sum(e["aum"] or 0 for _, _, e in
                     [(c, n, e) for c, n, e in included if e.get("prevHoldings")])
    prev_total_aum = sum(e.get("prevAum") or e["aum"] or 0
                         for _, _, e in included if e.get("prevHoldings"))
    agg = {}
    formal = [(c, n, e) for c, n, e in included if e.get("prevHoldings")]
    for code, _, e in formal:
        for h in e["holdings"]:
            r = agg.setdefault(h["code"], {"code": h["code"], "name": h["name"],
                                           "weight": 0.0, "prevWeight": 0.0,
                                           "wAum": 0.0, "pwAum": 0.0,
                                           "etfs": []})
            r["weight"] += h["weight"] or 0
            if formal_aum and e["aum"]:
                r["wAum"] += (h["weight"] or 0) * e["aum"] / formal_aum
            r["etfs"].append(code)
        for h in (e.get("prevHoldings") or []):
            r = agg.setdefault(h["code"], {"code": h["code"], "name": h["name"],
                                           "weight": 0.0, "prevWeight": 0.0,
                                           "wAum": 0.0, "pwAum": 0.0,
                                           "etfs": []})
            r["prevWeight"] += h["weight"] or 0
            pa = e.get("prevAum") or e["aum"]
            if prev_total_aum and pa:
                r["pwAum"] += (h["weight"] or 0) * pa / prev_total_aum
    rows = []
    for r in agg.values():
        q = quotes.get(r["code"]) or {}
        rows.append({
            "code": r["code"], "name": names.get(r["code"], r["name"]),
            "sector": sectors.get(r["code"], ""),
            "weight": round(r["weight"], 4),
            "prevWeight": round(r["prevWeight"], 4),
            "pp": round(r["weight"] - r["prevWeight"], 4),
            "weightAum": round(r["wAum"], 4),
            "ppAum": round(r["wAum"] - r["pwAum"], 4),
            "chg": q.get("chg"), "etfCount": len(r["etfs"])})
    rows.sort(key=lambda x: -x["ppAum"])
    # 前端盤中估算用：各 ETF 揭露股數/權重/揭露日收盤
    etfs_out = []
    for code, ename, e in included:
        hs = []
        for h in e["holdings"]:
            q = quotes.get(h["code"]) or {}
            # 揭露日收盤：報價日>揭露日時昨收即揭露日收盤；同日用現價
            close = q.get("prev") if (q.get("date") or "") > e["date"] \
                else q.get("price")
            hs.append({"code": h["code"], "name": h["name"],
                       "shares": h["shares"], "weight": h["weight"],
                       "close": close})
        etfs_out.append({"code": code, "name": ename, "date": e["date"],
                         "prevDate": e.get("prevDate"), "aum": e["aum"],
                         "holdings": hs})
    dates = [e["date"] for _, _, e in included]
    save("ALLW.json", {
        "date": max(dates) if dates else None,
        "prevDate": max([e["prevDate"] for _, _, e in included
                         if e.get("prevDate")], default=None),
        "scope": f"台股主動式ETF共{len(ALL_ETFS)}檔（海外型/債券型排除）",
        "included": [{"code": c, "name": n, "date": e["date"],
                      "prevDate": e.get("prevDate"), "aum": e["aum"],
                      "holdings": len(e["holdings"])}
                     for c, n, e in included],
        "missing": missing,
        "totalAum": round(total_aum, 1),
        "method": "AUM加權（依各ETF規模加權合計，ppAum）；pp為各ETF權重直接加總對照",
        "formalIncluded": [c for c, _, e in included if e.get("prevHoldings")],
        "formalNote": "正式ppAum僅計已有前一揭露的ETF；僅最新揭露者（摩根/施羅德等）次日起納入，盤中估算含全部已納入ETF",
        "rows": rows, "etfs": etfs_out})
    print(f"ALLW included {len(included)}/{len(ALL_ETFS)} "
          f"missing={[m['code'] for m in missing]} rows={len(rows)}")
    for probe in ("7765", "2330"):
        r = next((x for x in rows if x["code"] == probe), None)
        print("ALLW probe", probe, r)
    update_alls_close(now)
    return results


if __name__ == "__main__":
    main()

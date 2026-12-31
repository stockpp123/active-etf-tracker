#!/usr/bin/env python3
"""權證通報掃描（19:45 full 模式滾動，update.py 整合呼叫 main(now)）。

候選：成交量 ≥300 張且成交金額 ≥50 萬元的上市＋上櫃權證。
  上市清單取證交所 MI_INDEX 認購（0999）／認售（0999P）／牛證（0999C）／
  熊證（0999B）每日收盤行情（不含可展延牛熊證，與 in-Muse 版一致；
  2026-12-24 上市候選 461+65+3+5=534 檔，與 Muse 版已掃 534 檔對上）。
  上櫃取櫃買中心 OpenAPI 上櫃權證收盤行情日報表
  （tpex_warrant_daily_quts）＋上櫃牛熊證日報表
  （tpex_warrant_wcb_daily_quts）；OpenAPI 僅最新一日可得，
  日期與掃描日不符（回補舊日期）時只掃上市並於 coverage 標明。
分點：MoneyDJ 券商分點進出明細（concords.moneydj.com/z/zc/zco/zco.djhtm，
  證交所／櫃買買賣日報表整理），每檔候選查買超／賣超前 15 大分點；
  2 線程＋全域限速（任兩請求至少間隔0.6秒）、失敗重試；403/429 不中止
  整包，改全域退避（暫停30→60→120秒）後重試該檔，最多4輪退避仍失敗
  才標 pending。已掃結果寫 data/WARRANT_CACHE.json 快取，中斷後下一班
  （22:45）續掃未完成部分，不重掃已完成（2026-12-31 限流修正）。
異常＝單一非發行商分點買超占成交量 ≥50%、買超 ≥300 張、
  買超金額 ≥150 萬元，且只買不賣／買賣比 ≥3／占成交量 ≥60% 居其一。
  買超金額＝買超張數 × MoneyDJ 平均買超成本 × 1000（推估均價即該成本）。
  異常分數＝round(占量% + min(30, 買超金額/50000) + 只買不賣 5 分)
  （以 2026-12-18／21 共 42 則既有通報逐則驗證吻合）。
  發行商由權證名稱解析（標的＋發行商2字＋期別＋購/售/牛/熊＋序號），
  發行商分點（造市）排除異常判定、於分點表標示，發行商淨買賣超為
  前 15 大買／賣超表中發行商分點淨額合計（不在表內回 null＝未取得）。
結果存 data/WARRANT.json：{pending, days:[{date, scanned, total,
  coverage, alerts}]}，保留近 10 個掃描日；alerts 陣列格式見 build_alert。
掃描未完成（分點抓取失敗）不寫半套通報：保留舊 days、pending 標
  {date, scanned, total}，前端顯示前一交易日通報。抓不到保留前值，不假造。
當日 17:00 前不掃分點（盤後分點尚未公布），只抓候選數標 pending；
掃描前先探測 MoneyDJ 最後更新日是否已到掃描日，未到就標 pending
中止（避免分點未更新時掃出假 0 則——2026-12-22／23 基準檔的
異常 0 則即為此假象，事後以同門檻複掃子集各有 18／21 則）。
"""
import json
import os
import random
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"

CAND_MIN_LOTS = 300
CAND_MIN_AMT = 500_000
ALERT_MIN_PCT = 50.0
ALERT_MIN_LOTS = 300
ALERT_MIN_AMT = 1_500_000
KEEP_DAYS = 10
WORKERS = 2  # 2026-12-31 MoneyDJ限流教訓：4線程42/915即403，降2線程

TWSE_TYPES = [("0999", "call"), ("0999P", "put"), ("0999C", "bull"), ("0999B", "bear")]
TPEX_DAILY = "https://www.tpex.org.tw/openapi/v1/tpex_warrant_daily_quts"
TPEX_WCB = "https://www.tpex.org.tw/openapi/v1/tpex_warrant_wcb_daily_quts"
NAME_TYPE = {"購": "call", "售": "put", "牛": "bull", "熊": "bear"}
# 發行商2字 → 分點名稱開頭（群益金鼎／永豐金證券等以2字開頭即可比對，
# 中信分點可能寫中國信託，另列別名）
ISSUER_ALIASES = {"中信": ("中信", "中國信託")}


class RateLimited(Exception):
    pass


# 全域限速：所有線程共用，任兩次 MoneyDJ 請求至少間隔 REQ_GAP 秒；
# 403/429 時全域退避 PAUSE_UNTIL，期間所有線程一起等，不硬闖也不中止整包。
REQ_GAP = 0.6
_rate_lock = threading.Lock()
_next_req = [0.0]
_pause_until = [0.0]


def throttle():
    while True:
        with _rate_lock:
            now = time.time()
            wait = max(_next_req[0], _pause_until[0]) - now
            if wait <= 0:
                _next_req[0] = now + REQ_GAP
                return
        time.sleep(min(wait, 5))


def backoff(round_no):
    """403/429 全域退避：第1~4輪暫停30/60/120/240秒。"""
    pause = 30 * (2 ** round_no)
    with _rate_lock:
        _pause_until[0] = max(_pause_until[0], time.time() + pause)
    print(f"warrant MoneyDJ rate-limited, global backoff {pause}s "
          f"(round {round_no + 1})", flush=True)
    time.sleep(pause)


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    tmp = os.path.join(DATA, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, os.path.join(DATA, name))


def num(s):
    try:
        return float(str(s).replace(",", "").replace("+", "").replace("%", "").strip())
    except Exception:
        return 0.0


def http_bytes(url, timeout=60):
    """curl 抓取，回傳 (status, bytes)；連線失敗回 (0, b'')。"""
    out = subprocess.run(
        ["curl", "-s", "--max-time", str(timeout), "-A", UA,
         "-w", "\n%{http_code}", url],
        capture_output=True)
    body, _, code = out.stdout.rpartition(b"\n")
    try:
        return int(code), body
    except Exception:
        return 0, out.stdout


def http_json(url, timeout=60, tries=3):
    last = None
    for a in range(tries):
        status, body = http_bytes(url, timeout=timeout)
        if status in (403, 429):
            raise RateLimited(f"{status} {url}")
        try:
            return json.loads(body.decode("utf-8", "ignore"))
        except Exception as e:
            last = e
            time.sleep(3 * (a + 1))
    raise RuntimeError(f"http_json failed {url}: {last}")


# ---------- 候選清單 ----------
def is_candidate(vol_shares, amount):
    return vol_shares >= CAND_MIN_LOTS * 1000 and amount >= CAND_MIN_AMT


def fetch_twse_candidates(ds):
    """ds=YYYYMMDD。回傳候選 list；非交易日／無資料回 None。"""
    cands = []
    seen_data = False
    for i, (typ, wtype) in enumerate(TWSE_TYPES):
        if i:
            time.sleep(1.5)
        d = http_json("https://www.twse.com.tw/exchangeReport/MI_INDEX"
                      f"?response=json&date={ds}&type={typ}")
        if d.get("stat") != "OK":
            continue
        for t in d.get("tables", []):
            rows = t.get("data") or []
            fields = t.get("fields") or []
            if not rows or "證券代號" not in fields:
                continue
            seen_data = True
            ix = {f: fields.index(f) for f in
                  ("證券代號", "證券名稱", "成交股數", "成交金額", "收盤價",
                   "標的代號", "標的名稱")}
            for r in rows:
                vol, amt = num(r[ix["成交股數"]]), num(r[ix["成交金額"]])
                if not is_candidate(vol, amt):
                    continue
                cands.append({
                    "code": r[ix["證券代號"]].strip(),
                    "name": r[ix["證券名稱"]].strip(),
                    "type": wtype,
                    "under_code": r[ix["標的代號"]].strip(),
                    "under_name": r[ix["標的名稱"]].strip(),
                    "vol_lots": round(vol / 1000),
                    "close": num(r[ix["收盤價"]]),
                    "amount": round(amt),
                    "market": "twse",
                })
    return cands if seen_data else None


def fetch_tpex_candidates(iso):
    """回傳 (候選 list 或 None, coverage 附註或 None)。

    OpenAPI 僅最新一日：日報表日期與 iso 不符回 (None, 'stale')，
    抓取失敗回 (None, 'error')；牛熊證日報表日期不符時只缺牛熊證，
    附註 'wcb_stale'（2026-12-24 實測該表日期停在 1150601 僅 1 列）。
    """
    roc = f"{int(iso[:4]) - 1911}{iso[5:7]}{iso[8:10]}"
    try:
        daily = http_json(TPEX_DAILY, timeout=90)
    except RateLimited:
        raise
    except Exception:
        return None, "error"
    if not isinstance(daily, list) or not daily or daily[0].get("Date") != roc:
        return None, "stale"
    note = None
    rows = list(daily)
    try:
        time.sleep(1.5)
        wcb = http_json(TPEX_WCB, timeout=60)
        if isinstance(wcb, list) and wcb and wcb[0].get("Date") == roc:
            rows += wcb
        else:
            note = "wcb_stale"
    except RateLimited:
        raise
    except Exception:
        note = "wcb_stale"
    cands = []
    for r in rows:
        if r.get("Date") != roc:
            continue
        vol, amt = num(r.get("TradeVol.")), num(r.get("TradeValue"))
        if not is_candidate(vol, amt):
            continue
        name = (r.get("Name") or "").strip()
        wtype = next((v for k, v in NAME_TYPE.items() if k in name[-4:]), None)
        if not wtype:
            continue
        cands.append({
            "code": (r.get("Code") or "").strip(),
            "name": name,
            "type": wtype,
            "under_code": (r.get("UnderlyingStockCode") or "").strip(),
            "under_name": (r.get("UnderlyingStock") or "").strip(),
            "vol_lots": round(vol / 1000),
            "close": num(r.get("Close")),
            "amount": round(amt),
            "market": "tpex",
        })
    return cands, note


# ---------- MoneyDJ 分點 ----------
def parse_branch_page(html, iso):
    """解析分點頁。回傳 (買超前15, 賣超前15, 平均買超成本)，
    分點列 [名稱, 買, 賣, 淨額(絕對值), 占量%]；日期不符／無資料回 None。"""
    m = re.search(r"最後更新日：(\d{4})/(\d{2})/(\d{2})", html)
    if not m or "-".join(m.groups()) != iso:
        return None
    buy_rows, sell_rows = [], []
    for tr in re.findall(r"<TR[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", "").strip()
                 for c in re.findall(r"<TD[^>]*>(.*?)</TD>", tr, re.S | re.I)]
        if len(cells) != 10:
            continue
        for side, rows in ((0, buy_rows), (5, sell_rows)):
            name = cells[side]
            if not name or name in ("買超券商", "賣超券商"):
                continue
            try:
                b, s, net = (int(num(cells[side + 1])), int(num(cells[side + 2])),
                             int(num(cells[side + 3])))
            except Exception:
                continue
            rows.append([name, b, s, net, num(cells[side + 4])])
    if not buy_rows and not sell_rows:
        return None
    m = re.search(r"平均買超成本(?:<[^>]+>|\s)*([0-9][0-9,.]*)", html)
    avg_cost = num(m.group(1)) if m else 0.0
    return buy_rows[:15], sell_rows[:15], avg_cost


def probe_branch_date(code, iso):
    """探測 MoneyDJ 該檔分點最後更新日（YYYY-MM-DD），抓不到回 None。"""
    url = (f"https://concords.moneydj.com/z/zc/zco/zco.djhtm"
           f"?a={code}&e={iso}&f={iso}")
    throttle()
    status, body = http_bytes(url, timeout=30)
    if status in (403, 429):
        backoff(0)
        throttle()
        status, body = http_bytes(url, timeout=30)
    if status in (403, 429):
        raise RateLimited(f"MoneyDJ {status}")
    if status != 200 or not body:
        return None
    m = re.search(r"最後更新日：(\d{4})/(\d{2})/(\d{2})",
                  body.decode("big5", "replace"))
    return "-".join(m.groups()) if m else None


def fetch_branch(code, iso, abort=None):
    """查單檔分點：全域限速、失敗重試、403/429 全域退避後重試（最多4輪）。

    不再因單檔限流中止整包；4輪退避仍失敗回 None，由呼叫端標 pending
    並靠快取下一班續掃。abort 參數保留相容舊呼叫，不再使用。
    """
    url = (f"https://concords.moneydj.com/z/zc/zco/zco.djhtm"
           f"?a={code}&e={iso}&f={iso}")
    rl_round = 0
    for a in range(8):
        throttle()
        status, body = http_bytes(url, timeout=30)
        if status in (403, 429):
            if rl_round >= 4:
                return None
            backoff(rl_round)
            rl_round += 1
            continue
        if status == 200 and body:
            parsed = parse_branch_page(body.decode("big5", "replace"), iso)
            if parsed:
                return parsed
        time.sleep(3 * (a + 1))
    return None


# ---------- 異常判定 ----------
def issuer_of(name):
    m = re.match(r"^(.+?)([0-9][0-9A-Z])(購|售|牛|熊)([0-9]{2})$", name)
    return m.group(1)[-2:] if m else ""


def is_issuer_branch(branch, issuer):
    if not issuer:
        return False
    return branch.startswith(ISSUER_ALIASES.get(issuer, (issuer,)))


def build_alert(cand, buy_rows, sell_rows, avg_cost):
    """符合異常回傳 alerts 陣列，否則 None。格式：
    [權證代號, 名稱, 類型, 標的代號, 標的名稱, 成交量張, 收盤, 成交金額,
     異常分數, 異常分點, 分點買, 分點賣, 買超, 占成交量%, 買超金額,
     推估均價, 發行商淨買賣超, 前15大買超分點, 前15大賣超分點]
    分點 [名稱, 買, 賣, 淨額(絕對值), 占成交量%, 是否發行商0/1]。"""
    vol = cand["vol_lots"]
    issuer = issuer_of(cand["name"])

    def fmt(rows):
        return [[r[0], r[1], r[2], r[3],
                 round(r[3] / vol * 100, 2) if vol else 0.0,
                 1 if is_issuer_branch(r[0], issuer) else 0] for r in rows]

    top_buy, top_sell = fmt(buy_rows), fmt(sell_rows)
    issuer_rows = [r for r in top_buy if r[5]] + [r for r in top_sell if r[5]]
    issuer_net = None
    if issuer_rows:
        issuer_net = (sum(r[3] for r in top_buy if r[5])
                      - sum(r[3] for r in top_sell if r[5]))

    non_issuer = [r for r in top_buy if not r[5]]
    if not non_issuer:
        return None
    top = max(non_issuer, key=lambda r: r[3])
    name, buy, sell, net, pct = top[0], top[1], top[2], top[3], top[4]
    avg = avg_cost or (cand["amount"] / vol / 1000 if vol else 0.0)
    net_amt = round(net * avg * 1000)
    if pct < ALERT_MIN_PCT or net < ALERT_MIN_LOTS or net_amt < ALERT_MIN_AMT:
        return None
    if not (sell == 0 or (sell > 0 and buy / sell >= 3) or pct >= 60):
        return None
    score = round(pct + min(30, net_amt / 50000) + (5 if sell == 0 else 0))
    return [cand["code"], cand["name"], cand["type"],
            cand["under_code"], cand["under_name"], vol,
            round(cand["close"], 2), cand["amount"], score,
            name, buy, sell, net, pct, net_amt, round(avg, 2),
            issuer_net, top_buy, top_sell]


# ---------- 主流程 ----------
def main(now=None, force=False, target_date=None):
    """掃描最近一個交易日（或 target_date 指定日）並滾動 WARRANT.json。

    回傳 info dict {date, scanned, total, alerts, coverage, listed, otc,
    skipped/incomplete/error...}；抓不到保留前值不覆寫 days。
    """
    now = now or datetime.now(TPE)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TPE)
    saved = load("WARRANT.json") or {"pending": None, "days": []}
    days = {d["date"]: d for d in saved.get("days", [])}

    # 決定掃描日：指定日，或由今天往回找第一個有上市權證行情的交易日
    if target_date:
        probe = [target_date]
    else:
        probe = []
        d = now.date()
        while len(probe) < 10:
            if d.weekday() < 5:
                probe.append(d)
            d -= timedelta(days=1)

    for day in probe:
        iso = day.isoformat()
        existing = days.get(iso)
        # 已掃完且涵蓋上市＋上櫃（或非最新日無從補上櫃）就不重掃
        if existing and not force and existing.get("scanned") == existing.get("total"):
            if "上市＋上櫃" in (existing.get("coverage") or "") or day != now.date():
                return {"date": iso, "skipped": True,
                        "scanned": existing["scanned"], "total": existing["total"],
                        "alerts": len(existing.get("alerts", [])),
                        "coverage": existing.get("coverage")}
        try:
            listed = fetch_twse_candidates(day.strftime("%Y%m%d"))
        except RateLimited as e:
            return {"date": iso, "error": str(e), "kept": True}
        except Exception as e:
            return {"date": iso, "error": f"TWSE {e}", "kept": True}
        if listed is None:
            if target_date:
                return {"date": iso, "error": "TWSE 無該日權證行情", "kept": True}
            continue

        # 上櫃：OpenAPI 僅最新一日，太舊的回補日不抓、直接標未涵蓋
        otc, otc_note = None, "stale"
        if (now.date() - day).days <= 4:
            try:
                otc, otc_note = fetch_tpex_candidates(iso)
            except RateLimited as e:
                return {"date": iso, "error": str(e), "kept": True}
        if otc is not None:
            coverage = "上市＋上櫃權證（上櫃候選取櫃買中心最新一日日報表）"
            if otc_note == "wcb_stale":
                coverage = ("上市＋上櫃權證（上櫃牛熊證日報表日期不符、"
                            "上櫃牛熊證未涵蓋）")
            cands = listed + otc
        else:
            coverage = ("只掃上市權證（上櫃未涵蓋：櫃買權證日報表抓取失敗）"
                        if otc_note == "error" else
                        "只掃上市權證（上櫃未涵蓋：上櫃候選清單僅最新一日可得）")
            cands = listed
        total = len(cands)
        info = {"date": iso, "total": total, "coverage": coverage,
                "listed": len(listed), "otc": len(otc) if otc is not None else 0}

        # 當日盤後分點未公布前不掃 MoneyDJ，只標 pending
        if day == now.date() and now.hour < 17 and not target_date:
            saved["pending"] = {"date": iso, "scanned": 0, "total": total}
            save("WARRANT.json", saved)
            return {**info, "scanned": 0, "alerts": 0, "incomplete": True,
                    "reason": "盤後分點未公布（17:00 後再掃）"}

        # 探測分點是否已更新到掃描日，未到就標 pending 中止，不掃假 0 則
        probe_date = None
        try:
            for cand in sorted(cands, key=lambda c: -c["amount"])[:3]:
                probe_date = probe_branch_date(cand["code"], iso)
                if probe_date == iso:
                    break
                time.sleep(1)
        except RateLimited as e:
            return {**info, "error": str(e), "kept": True}
        if probe_date != iso:
            saved["pending"] = {"date": iso, "scanned": 0, "total": total}
            save("WARRANT.json", saved)
            return {**info, "scanned": 0, "alerts": 0, "incomplete": True,
                    "reason": f"MoneyDJ 分點尚未更新到 {iso}"
                              f"（最後更新日 {probe_date}）"}

        # 續掃快取：上一班中斷時已掃的 code/alerts 存 WARRANT_CACHE.json，
        # 本班只掃未完成部分（快取日期/候選總數不符就丟棄重掃）
        cache = load("WARRANT_CACHE.json") or {}
        done = {}
        if cache.get("date") == iso and cache.get("total") == total:
            done = {c: a for c, a in cache.get("done", {}).items()}
            if done:
                print(f"warrant {iso} resume cache {len(done)}/{total}",
                      flush=True)
        todo = [c for c in cands if c["code"] not in done]
        alerts = [a for a in done.values() if a]
        scanned, failed = len(done), []
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(fetch_branch, c["code"], iso): c
                    for c in todo}
            for fut in as_completed(futs):
                cand = futs[fut]
                try:
                    parsed = fut.result()
                except Exception:
                    parsed = None
                if parsed is None:
                    failed.append(cand["code"])
                    continue
                scanned += 1
                alert = build_alert(cand, *parsed)
                done[cand["code"]] = alert
                if alert:
                    alerts.append(alert)
                if scanned % 50 == 0:
                    save("WARRANT_CACHE.json",
                         {"date": iso, "total": total, "done": done})
                    print(f"warrant {iso} scanned {scanned}/{total} "
                          f"alerts {len(alerts)}", flush=True)

        if failed:
            save("WARRANT_CACHE.json",
                 {"date": iso, "total": total, "done": done})
            saved["pending"] = {"date": iso, "scanned": scanned, "total": total}
            save("WARRANT.json", saved)
            return {**info, "scanned": scanned, "alerts": len(alerts),
                    "incomplete": True, "failed": len(failed),
                    "failed_codes": failed[:20],
                    "rate_limited": True}

        alerts.sort(key=lambda a: (-a[8], -a[13]))
        entry = {"date": iso, "scanned": scanned, "total": total,
                 "coverage": coverage, "alerts": alerts}
        if target_date and day < now.date():
            # 回補舊日期（取代先前分點未更新時的假 0 則），頁面 coverage 明標
            entry["backfilled"] = now.date().isoformat()
            entry["coverage"] = (coverage + f"（{entry['backfilled']} 回補掃描，"
                                 "取代原假 0 則）")
        days[iso] = entry
        saved["days"] = [days[k] for k in sorted(days, reverse=True)][:KEEP_DAYS]
        saved["pending"] = None
        save("WARRANT.json", saved)
        try:
            os.remove(os.path.join(DATA, "WARRANT_CACHE.json"))
        except OSError:
            pass
        print(f"warrant {iso} done scanned {scanned}/{total} "
              f"alerts {len(alerts)} coverage={coverage}", flush=True)
        return {**info, "scanned": scanned, "alerts": len(alerts)}

    return {"error": "近 10 個平日皆無上市權證行情", "kept": True}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="權證通報掃描")
    ap.add_argument("--date", help="指定掃描日 YYYY-MM-DD（回補）")
    ap.add_argument("--force", action="store_true", help="已掃完也重掃")
    args = ap.parse_args()
    target = (datetime.strptime(args.date, "%Y-%m-%d").date()
              if args.date else None)
    print(main(force=args.force, target_date=target))

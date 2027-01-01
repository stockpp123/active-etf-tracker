#!/usr/bin/env python3
"""集保大戶籌碼分層週增/週減（TDCC 集保戶股權分散表）。

官方 opendata 只給最新一週，本腳本把每週聚合快照存進 data/TDCCSTATE.json
（保留最近 4 週），與前一週比較算週變化，產出 data/TDCC.json：
  大戶 = 持股分級 12-15（400張以上）占集保庫存比例%，週變化以百分點計
  千張 = 分級 15（1000張以上），百分點
  中大戶 = 分級 12-14（400-1000張），百分點（判斷「中大戶升格」用）
  散戶Δ = 未達400張（分級1-11）持有股數週變化率%
  連2週 = 前一週400張以上占比也增加 >=0.1 個百分點
  回頭車 = 上週400張大戶占比減少 >=1pp、本週增加 >=1pp（2027-01-01 Su 依旺來圖指定；
           圖中標記者上週皆 <=-1.02pp、未標者 >-1pp，故門檻取 1pp 而非任意正負）
  中大戶升格 = 400-1000張占比下降 >=0.1pp 且千張占比上升（中大戶往千張移動）
Universe：ALLS 目錄上市櫃普通股（4位數、非00開頭ETF）。股本變動假變化排除
（2027-01-01 Su 指定加強，原僅排除總股數週變化 >5%，誠研 +4.22% 墊出全部
大戶Δ仍進榜）：總股數週變化絕對值 >=1% 直接排除；或股本墊高/墊低（新股全歸
大戶/減資全出大戶的極端估計）絕對值 >=0.3pp 且占大戶Δ一半以上（同方向）也排除。
前一週同樣判定，假變化不計連2週。被排除者列 excludedCapList 供查。
抓不到或資料不足時保留前值，不寫假資料。
"""
import csv
import io
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
URLS = ["https://opendata.tdcc.com.tw/getOD.ashx?id=1-5",
        "https://smart.tdcc.com.tw/opendata/getOD.ashx?id=1-5"]


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def parse_csv(text):
    """回傳 (date_iso, {code: [big%, k%, mid%, retail_shares, total_shares, people, k_people]})"""
    agg = {}
    date = None
    for r in csv.DictReader(io.StringIO(text)):
        try:
            code = (r.get("證券代號") or "").strip()
            lvl = int(r["持股分級"])
            shares = int(r["股數"])
            people = int(r["人數"])
        except (KeyError, ValueError, TypeError):
            continue
        date = (r.get("資料日期") or "").strip() or date
        a = agg.setdefault(code, [0, 0, 0, 0, 0, 0, 0])  # big_sh,k_sh,mid_sh,retail_sh,total_sh,people,k_people
        if 12 <= lvl <= 15:
            a[0] += shares
        if lvl == 15:
            a[1] = shares
            a[6] = people
        if 12 <= lvl <= 14:
            a[2] += shares
        if lvl <= 11:
            a[3] += shares
        if lvl == 17:
            a[4] = shares
            a[5] = people
    if not date or len(agg) < 1000:
        raise ValueError(f"TDCC csv 不完整 date={date} codes={len(agg)}")
    out = {}
    for code, a in agg.items():
        t = a[4]
        if not t:
            continue
        out[code] = [round(a[0] / t * 100, 6), round(a[1] / t * 100, 6),
                     round(a[2] / t * 100, 6), a[3], t, a[5], a[6]]
    return f"{date[:4]}-{date[4:6]}-{date[6:8]}", out


def fetch_latest():
    last = None
    for url in URLS:
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return parse_csv(r.read().decode("utf-8-sig", "replace"))
        except Exception as e:
            last = e
    raise last


def universe():
    alls = load("ALLS.json") or {}
    m = {}
    for part in (alls.get("dir") or "").split(";"):
        p = part.split("|")
        if len(p) >= 3 and len(p[0]) == 4 and p[0].isdigit() and not p[0].startswith("00"):
            m[p[0]] = {"name": p[1], "market": "上市" if p[2] == "1" else "上櫃"}
    return m


def build(state):
    snaps = state["snapshots"]  # [{date, data:{code:[...]}}] 舊->新
    cur, prev = snaps[-1], snaps[-2]
    prev2 = snaps[-3] if len(snaps) >= 3 else None
    uni = universe()
    def cap_fake(c, p):
        """股本變動是否足以製造假大戶Δ。回傳 (排除?, cap_chg%, pad_pp)。"""
        cap_chg = (c[4] / p[4] - 1) * 100
        pad = (p[0] / 100 * p[4] + (c[4] - p[4])) / c[4] * 100 - p[0] if c[4] else 0
        big_d = c[0] - p[0]
        fake = abs(cap_chg) >= 1 or (
            abs(pad) >= 0.3 and big_d * pad > 0 and abs(pad) >= 0.5 * abs(big_d))
        return fake, cap_chg, pad

    rows, excluded_list = [], []
    for code, meta in uni.items():
        c, p = cur["data"].get(code), prev["data"].get(code)
        if not c or not p or not p[4]:
            continue
        fake, cap_chg, cap_pad = cap_fake(c, p)
        if fake:
            excluded_list.append({
                "code": code, "name": meta["name"],
                "bigDelta": round(c[0] - p[0], 2),
                "capChg": round(cap_chg, 2), "capPadPp": round(cap_pad, 2)})
            continue
        big_d = c[0] - p[0]
        prev_d = None
        if prev2 and prev2["data"].get(code):
            p2 = prev2["data"][code]
            if p2[4] and not cap_fake(p, p2)[0]:
                prev_d = p[0] - p2[0]
        rows.append({
            "code": code, "name": meta["name"], "market": meta["market"],
            "bigPct": round(c[0], 2), "bigDelta": round(big_d, 2),
            "kDelta": round(c[1] - p[1], 2), "midDelta": round(c[2] - p[2], 2),
            "retailDelta": round((c[3] / p[3] - 1) * 100, 2) if p[3] else None,
            "prevDelta": round(prev_d, 2) if prev_d is not None else None,
            "streak2": bool(prev_d is not None and prev_d >= 0.1 and big_d >= 0.1),
            "turnaround": bool(prev_d is not None and prev_d <= -1 and big_d >= 1),
            "upgrade": bool(c[2] - p[2] <= -0.1 and c[1] - p[1] > 0),
            "capChg": round(cap_chg, 2),
            "people": c[5], "peopleDelta": c[5] - p[5],
            "kPeople": c[6], "kPeopleDelta": c[6] - p[6],
            "bigSharesDeltaLots": round((c[0] * c[4] - p[0] * p[4]) / 100 / 1000),
            # 股本變動說明用：總股數週增減張數；新股全歸大戶時最多墊高大戶占比的百分點
            "totalDeltaLots": round((c[4] - p[4]) / 1000),
            "capPadPp": round(cap_pad, 2),
        })
    gain = sorted(rows, key=lambda r: -r["bigDelta"])[:50]
    loss = sorted(rows, key=lambda r: r["bigDelta"])[:50]
    return {
        "date": cur["date"], "compareDate": prev["date"],
        "prevDate": prev2["date"] if prev2 else None,
        "source": "TDCC 集保戶股權分散表（opendata id=1-5）",
        "universe": len(rows), "excludedCapChange": len(excluded_list),
        "excludedCapList": sorted(excluded_list, key=lambda r: -abs(r["bigDelta"]))[:20],
        "gainCount1pp": sum(1 for r in rows if r["bigDelta"] >= 1),
        "lossCount1pp": sum(1 for r in rows if r["bigDelta"] <= -1),
        "gain": gain, "loss": loss,
    }


def main(now=None):
    now = now or datetime.now(TPE)
    state = load("TDCCSTATE.json") or {"snapshots": []}
    date, data = fetch_latest()
    snaps = [s for s in state.get("snapshots", []) if s["date"] != date]
    snaps.append({"date": date, "data": data})
    snaps.sort(key=lambda s: s["date"])
    state = {"snapshots": snaps[-4:]}
    save("TDCCSTATE.json", state)
    if len(state["snapshots"]) < 2:
        return {"date": date, "note": "僅一週快照，下週起可算週變化"}
    out = build(state)
    save("TDCC.json", out)
    return {"date": out["date"], "compareDate": out["compareDate"],
            "top": [r["code"] for r in out["gain"][:5]]}


if __name__ == "__main__":
    print(main())

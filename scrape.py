"""TipRanks səhifələrini oxuyub scores.json yaradır.

Səhifədə olmayan rəqəm yazılmır (açar çıxarılır). Səhifə tam oxunmazsa,
həmin səhmin köhnə qeydi öz köhnə "f" tarixi ilə qalır.
"""
import json
import re
import sys
import datetime
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

TICKERS = ["LTRX", "ONON", "ABNB", "MEDP", "MNST", "EW", "SBUX", "GLXY", "FTNT",
           "PINS", "FSLR", "TTD", "ANT", "BRK.B", "XOM", "JNJ", "ABBV", "CSCO"]
OUT = Path(__file__).with_name("scores.json")
TZ = ZoneInfo("Asia/Baku")
MONTHS = {m: i for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
NUM = r"([\d,]+(?:\.\d+)?)"


def num(x):
    d = D(x.replace(",", ""))
    return int(d) if d == d.to_integral() else float(d)


def billions(s):
    """'$51.46M' -> 0.05146, '$1.76T' -> 1760, '$0' -> 0, N/A -> None."""
    m = re.fullmatch(r"-?\$" + NUM + r"([KMBT]?)", s.strip())
    if not m:
        return None
    mult = {"K": D("0.000001"), "M": D("0.001"), "B": D(1), "T": D(1000), "": None}[m[2]]
    v = D(m[1].replace(",", ""))
    if mult is None:
        if v != 0:          # vahidsiz sıfırdan fərqli rəqəm: mənası aydın deyil
            return None
        mult = D(1)
    v *= mult
    return int(v) if v == v.to_integral() else float(v)


def parse(text, today):
    t = re.sub(r"\s*\n\s*", " | ", text)
    r, problems = {}, []

    m = re.search(r"Stock Smart Score \| (\d+) \|", t)
    if m: r["s"] = int(m[1])
    else: problems.append("s")

    m = re.search(r"Average Price Target \| \$" + NUM + r" \| [▲▼]\((-?[\d.]+)% (?:Upside|Downside)\)", t)
    m2 = re.search(r"\| High \| \$" + NUM + r" \| Average \| \$" + NUM + r" \| Low \| \$" + NUM, t)
    if m and m2:
        r.update(t=num(m2[2]), tl=num(m2[3]), th=num(m2[1]))
        upside = D(m[2])
    else:
        problems.append("t/tl/th"); upside = None

    for key, label in (("cash", "Total Cash"), ("debt", "Total Debt")):
        m = re.search(label + r" \(Recent Filing\) \| ([^|]+?) \|", t)
        v = billions(m[1]) if m else None
        if v is not None: r[key] = v
    m = re.search(r"Market Cap \| ([^|]+?) \|", t)
    v = billions(m[1]) if m else None
    if v is not None: r["cap"] = v

    m = re.search(r"Stock Chart & Stats \| \$?" + NUM + r" \| .*?At close: (\w{3}) (\d{1,2}) ", t)
    if m and m[2] in MONTHS:
        r["p"] = num(m[1])
        mon, day = MONTHS[m[2]], int(m[3])
        year = today.year - (1 if mon > today.month else 0)
        r["d"] = datetime.date(year, mon, day).isoformat()
    else:
        problems.append("p/d")

    m = re.search(r"52-Week Range \| \$" + NUM + r" - \$" + NUM, t)
    if m: r.update(lo=num(m[1]), hi=num(m[2]))
    else: problems.append("lo/hi")

    # Səhifənin öz faizi ilə yoxlama: oxuma səhvini tutur
    if upside is not None and "p" in r:
        tt, p = D(str(r["t"])), D(str(r["p"]))
        calc = (tt / p - 1) * 100
        tol = D("0.01") + D("0.5") * (1 + tt / p) / p
        if abs(calc - upside) > tol:
            problems.append(f"upside {calc:.2f}≠{upside}")
    if "t" in r and not (r["tl"] <= r["t"] <= r["th"]):
        problems.append("tl≤t≤th")

    r["f"] = today.isoformat()
    order = ["s", "t", "tl", "th", "cash", "debt", "cap", "p", "lo", "hi", "d", "f"]
    return {k: r[k] for k in order if k in r}, problems


def main():
    from playwright.sync_api import sync_playwright
    today = datetime.datetime.now(TZ).date()
    old = json.loads(OUT.read_text())["stocks"] if OUT.exists() else {}
    stocks, failed = {}, []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
            viewport={"width": 1536, "height": 900}, locale="en-US",
        ).new_page()
        for tk in TICKERS:
            rec, probs = None, ["açılmadı"]
            for attempt in range(3):
                try:
                    page.goto(f"https://www.tipranks.com/stocks/{tk.lower()}",
                              wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_selector("text=Average Price Target", timeout=30000)
                    page.wait_for_timeout(3000)
                    rec, probs = parse(page.inner_text("body"), today)
                    if not probs:
                        break
                except Exception as e:
                    probs = [type(e).__name__]
                page.wait_for_timeout(5000)
            if rec is not None and not probs:
                stocks[tk] = rec
                print(f"OK   {tk}: {rec}")
            else:
                failed.append(tk)
                print(f"FAIL {tk}: {probs}", file=sys.stderr)
                if tk in old:
                    stocks[tk] = old[tk]   # köhnə qeyd öz köhnə "f" tarixi ilə
        browser.close()

    if len(failed) == len(TICKERS):
        sys.exit("Heç bir səhifə oxunmadı (sayt bloklaya bilər). scores.json dəyişdirilmədi.")
    OUT.write_text('{"stocks":{\n' + ",\n".join(
        json.dumps(k) + ":" + json.dumps(v, separators=(",", ":"), ensure_ascii=False)
        for k, v in stocks.items()) + "\n}}\n")
    if failed:
        print("::warning::Oxunmayan səhmlər: " + ", ".join(failed))


if __name__ == "__main__":
    main()

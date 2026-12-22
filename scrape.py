"""TipRanks səhifələrini oxuyub scores.json yaradır.

Səhifədə olmayan rəqəm yazılmır (açar çıxarılır). Səhifə tam oxunmazsa,
həmin səhmin köhnə qeydi öz köhnə "f" tarixi ilə qalır.
"""
import base64
import json
import os
import random
import re
import sys
import time
import datetime
from decimal import Decimal as D
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

TICKERS = ["LTRX", "ONON", "ABNB", "MEDP", "MNST", "EW", "SBUX", "GLXY", "FTNT",
           "PINS", "FSLR", "TTD", "ANT", "BRK.B", "XOM", "JNJ", "ABBV", "CSCO"]
OUT = Path(__file__).with_name("scores.json")
# Axtarış: S&P 500 şirkətləri hissə-hissə yoxlanır, balı SCAN_MIN və yuxarı olanlar fayla əlavə olunur
SP500 = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
SCAN_MIN = 8
SCAN_PER_DAY = int(os.environ.get("SCAN_N", "150"))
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


def universe():
    """S&P 500 siyahısı: {ticker: {"n": ad, "ex": birja}}."""
    import csv
    import io
    with urlopen(Request(SP500, headers={"User-Agent": "tipranks-scores"}), timeout=30) as r:
        rows = list(csv.DictReader(io.StringIO(r.read().decode("utf-8"))))
    out = {}
    for x in rows:
        k = (x.get("Symbol") or "").strip().upper()
        if re.fullmatch(r"[A-Z][A-Z.\-]{0,9}", k):
            ex = (x.get("Exchange") or "").strip().upper()
            out[k] = {"n": (x.get("Security") or "").strip(), "ex": ex if ex in ("NYSE", "NASDAQ") else ""}
    if len(out) < 400:
        raise RuntimeError(f"S&P 500 siyahısı natamamdır ({len(out)} səhm)")
    return out


def push_to_github(text, today):
    """Faylı GitHub API ilə repoya yazır (git lazım deyil). Yalnız Actions içində işləyir."""
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not tok or not repo:
        print("GITHUB_TOKEN yoxdur: fayl yalnız lokal yazıldı.")
        return
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    url = f"https://api.github.com/repos/{repo}/contents/scores.json"
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
         "User-Agent": "tipranks-scores"}
    with urlopen(Request(f"{url}?ref={branch}", headers=h), timeout=30) as r:
        cur = json.load(r)
    if base64.b64decode(cur["content"]).decode("utf-8") == text:
        print("scores.json dəyişməyib, commit edilmədi.")
        return
    body = json.dumps({"message": f"scores.json {today.isoformat()}",
                       "content": base64.b64encode(text.encode("utf-8")).decode(),
                       "sha": cur["sha"], "branch": branch}).encode()
    with urlopen(Request(url, data=body, headers=h, method="PUT"), timeout=30) as r:
        print("Commit edildi:", json.load(r)["commit"]["sha"][:7])


def main():
    from playwright.sync_api import sync_playwright
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8"); sys.stderr.reconfigure(encoding="utf-8")
    today = datetime.datetime.now(TZ).date()
    old = json.loads(OUT.read_text(encoding="utf-8"))["stocks"] if OUT.exists() else {}
    # Radardan gələn siyahı (düymə ilə) və ya gündəlik: əsas siyahı + faylda olan bütün səhmlər
    req = [t.strip().upper() for t in os.environ.get("TICKERS_IN", "").split(",")]
    req = [t for t in dict.fromkeys(req) if re.fullmatch(r"[A-Z][A-Z.\-]{0,9}", t)]
    mode = "manual" if req else os.environ.get("MODE", "daily")
    meta = {}
    if req:
        tickers = req[:60]
    elif mode == "scan":
        meta = universe()
        allk = sorted(meta)
        parts = max(1, -(-len(allk) // SCAN_PER_DAY))
        i = today.toordinal() % parts
        tickers = [k for k in allk[i * SCAN_PER_DAY:(i + 1) * SCAN_PER_DAY] if k not in old]
        print(f"Axtarış: S&P 500-ün {i + 1}/{parts} hissəsi", flush=True)
    else:
        tickers = list(dict.fromkeys(TICKERS + list(old)))
    print(f"Rejim: {mode}. Oxunacaq {len(tickers)} səhm: {', '.join(tickers)}", flush=True)
    if not tickers:
        print("Oxunacaq səhm yoxdur.")
        return
    stocks, failed, found, dropped = dict(old), [], [], []
    channel = os.environ.get("PW_CHANNEL", "chrome") or None   # "chrome" = kompüterdəki Google Chrome
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel, headless=os.environ.get("PW_HEADLESS", "1") != "0",
                                     args=["--disable-blink-features=AutomationControlled"])
        for n, tk in enumerate(tickers):
            # Hər səhm üçün təmiz sessiya (cookie yoxdur) və səhifələr arasında fasilə
            if n:
                time.sleep(random.uniform(6, 10))
            ctx = browser.new_context(viewport={"width": 1536, "height": 900}, locale="en-US")
            page = ctx.new_page()
            # İlk 3 səhm tam alınmayıbsa, sayt bloklayır: vaxt itirmə
            if n == 3 and len(failed) == 3:
                sys.exit("İlk 3 səhifə oxunmadı (sayt bloklayır). scores.json dəyişdirilmədi.")
            rec, probs = None, ["açılmadı"]
            for attempt in range(2):
                try:
                    page.goto(f"https://www.tipranks.com/stocks/{tk.lower()}",
                              wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_selector("text=Average Price Target", timeout=25000)
                    page.wait_for_timeout(3000)
                    rec, probs = parse(page.inner_text("body"), today)
                    if not probs:
                        break
                except Exception as e:
                    try:
                        title = page.title()
                    except Exception:
                        title = "?"
                    probs = [f"{type(e).__name__} (səhifə başlığı: {title!r})"]
                page.wait_for_timeout(4000)
            ctx.close()
            if rec is not None and not probs:
                prev = old.get(tk, {})
                if mode == "scan":
                    if rec.get("s", 0) >= SCAN_MIN:
                        rec = {**rec, "n": meta[tk]["n"], "ex": meta[tk]["ex"], "src": "scan"}
                        stocks[tk] = rec
                        found.append(tk)
                elif prev.get("src") == "scan" and rec.get("s", 0) < SCAN_MIN:
                    stocks.pop(tk, None)       # avtomatik tapılmışdı, balı düşüb: çıxarılır
                    dropped.append(tk)
                else:
                    if prev.get("src") == "scan":
                        rec = {**rec, "n": prev.get("n", ""), "ex": prev.get("ex", ""), "src": "scan"}
                    stocks[tk] = rec
                print(f"OK   {tk}: {rec}", flush=True)
            else:
                failed.append(tk)
                print(f"FAIL {tk}: {probs}", flush=True)
        browser.close()

    if len(failed) == len(tickers):
        sys.exit("Heç bir səhifə oxunmadı. scores.json dəyişdirilmədi.")
    text = '{"stocks":{\n' + ",\n".join(
        json.dumps(k) + ":" + json.dumps(v, separators=(",", ":"), ensure_ascii=False)
        for k, v in stocks.items()) + "\n}}\n"
    OUT.write_text(text, encoding="utf-8", newline="\n")
    if failed:
        print("::warning::Oxunmayan səhmlər: " + ", ".join(failed))
    if mode == "scan":
        print(f"Tapılan yeni səhmlər (bal {SCAN_MIN}+): {', '.join(found) or 'yoxdur'}")
    if dropped:
        print(f"Balı {SCAN_MIN}-dən aşağı düşdüyü üçün çıxarılanlar: {', '.join(dropped)}")
    push_to_github(text, today)


if __name__ == "__main__":
    main()

// TipRanks səhifələrini başsız Chrome ilə oxuyub scores.json yaradır.
// GitHub Actions-da işləyir: node fetch-scores.mjs
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const TICKERS = ['ltrx', 'onon', 'abnb', 'medp', 'mnst', 'ew', 'sbux', 'glxy', 'ftnt',
  'pins', 'fslr', 'ttd', 'ant', 'brk.b', 'xom', 'jnj', 'abbv', 'csco'];
const OUT = 'scores.json';
const TZ = 'Asia/Baku';
const MONTHS = { Jan: 1, Feb: 2, Mar: 3, Apr: 4, May: 5, Jun: 6, Jul: 7, Aug: 8, Sep: 9, Oct: 10, Nov: 11, Dec: 12 };

// Səhifədə işləyən kod (Claude tapşırığındakı ilə eyni)
function extract() {
  const t = document.body.innerText.replace(/\s*\n\s*/g, ' | ');
  const g = (re, n) => { const i = t.search(re); return i < 0 ? 'NONE' : t.slice(i, i + n); };
  return [location.pathname, g(/Stock Chart & Stats/, 150), g(/52-Week Range/, 60),
    g(/Market Cap \|/, 30), g(/Total Cash/, 45), g(/Total Debt/, 45),
    g(/Stock Smart Score \|/, 45), g(/Average Price Target \|/, 220)].join('\n');
}

// ---------- köməkçilər ----------
export function todayInTz(tz = TZ, now = new Date()) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now);
}

// Onluq nöqtəni sətir səviyyəsində sürüşdürür (float xətası olmadan)
export function shiftDecimal(numStr, places) {
  let s = numStr.replace(/,/g, '').trim();
  const neg = s.startsWith('-');
  if (neg) s = s.slice(1);
  const [i, f = ''] = s.split('.');
  let digits = i + f;
  let point = i.length + places;
  if (point <= 0) { digits = '0'.repeat(1 - point) + digits; point = 1; }
  if (point > digits.length) digits += '0'.repeat(point - digits.length);
  let r = digits.slice(0, point) + '.' + digits.slice(point);
  r = r.replace(/^0+(?=\d)/, '').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  return Number((neg ? '-' : '') + (r || '0'));
}

const num = (s) => Number(String(s).replace(/,/g, ''));

// "$176.04M" -> 0.17604 (milyard dollar). N/A, ― və s. -> null
export function toBillions(value) {
  const m = String(value).trim().match(/^\$?\s*(-?[\d,]+(?:\.\d+)?)\s*([KMBT])?$/i);
  if (!m) return null;
  const shift = { K: -6, M: -3, B: 0, T: 3 }[(m[2] || '').toUpperCase()] ?? -9;
  return shiftDecimal(m[1], shift);
}

function afterLabel(snip, label) {
  if (!snip || snip === 'NONE') return null;
  const m = snip.match(new RegExp('^' + label + '\\s*\\|\\s*([^|]+)'));
  return m ? m[1].trim() : null;
}

export function closeDate(mon, day, today) {
  const [y, mNow] = today.split('-').map(Number);
  const m = MONTHS[mon];
  if (!m) return null;
  const year = m > mNow ? y - 1 : y;
  return `${year}-${String(m).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

// ---------- mətndən rəqəmləri çıxarmaq ----------
export function parse(raw, today) {
  const [path, chart, range, cap, cash, debt, smart, target] = raw.split('\n');
  const o = {};
  const notes = [];

  const sm = smart && smart.match(/Stock Smart Score \|\s*(\d{1,2})\b/);
  if (sm) o.s = Number(sm[1]);

  let upside = null;
  if (target && target !== 'NONE') {
    const av = target.match(/Average Price Target \|\s*\$\s*([\d,]+(?:\.\d+)?)/);
    const hi = target.match(/High[a-z ]*\|?\s*\$\s*([\d,]+(?:\.\d+)?)/i);
    const lo = target.match(/Low[a-z ]*\|?\s*\$\s*([\d,]+(?:\.\d+)?)/i);
    const up = target.match(/([▲▼])\s*\(\s*([\d,]+(?:\.\d+)?)%\s*(Upside|Downside)\)/i);
    if (av) o.t = num(av[1]);
    if (lo) o.tl = num(lo[1]);
    if (hi) o.th = num(hi[1]);
    if (up) upside = num(up[2]) * (/down/i.test(up[3]) ? -1 : 1);
  }

  for (const [key, snip, label] of [['cash', cash, 'Total Cash'], ['debt', debt, 'Total Debt'], ['cap', cap, 'Market Cap']]) {
    const v = afterLabel(snip, label);
    const b = v == null ? null : toBillions(v);
    if (b != null) o[key] = b; else if (v != null) notes.push(`${key}=${v}`);
  }

  if (chart && chart !== 'NONE') {
    const p = chart.match(/\$\s*([\d,]+(?:\.\d+)?)/);
    if (p) o.p = num(p[1]);
  }

  const rg = range && range.match(/52-Week Range\s*\|\s*\$?\s*([\d,]+(?:\.\d+)?)\s*[-–]\s*\$?\s*([\d,]+(?:\.\d+)?)/);
  if (rg) { o.lo = num(rg[1]); o.hi = num(rg[2]); }

  const dt = chart && chart.match(/At close:?\s*(?:\|\s*)?([A-Z][a-z]{2})\s+(\d{1,2})\b/);
  if (dt) { const d = closeDate(dt[1], dt[2], today); if (d) o.d = d; }

  o.f = today;

  const missingLabels = raw.split('\n').slice(1).filter((x) => x === 'NONE').length;
  return { path, data: o, upside, notes, missingLabels };
}

export function validate({ data: o, upside }) {
  const problems = [];
  if (o.p == null) problems.push('qiymət yoxdur');
  if (o.t != null && o.tl != null && o.th != null && !(o.tl <= o.t && o.t <= o.th)) problems.push('tl ≤ t ≤ th pozulub');
  if (o.t != null && o.p && upside != null) {
    const calc = (o.t / o.p - 1) * 100;
    if (Math.abs(calc - upside) > 0.6) problems.push(`upside uyğunsuz: hesab ${calc.toFixed(2)}%, səhifə ${upside}%`);
  }
  return problems;
}

function formatJson(stocks) {
  const lines = Object.entries(stocks).map(([k, v]) => `${JSON.stringify(k)}:${JSON.stringify(v)}`);
  return '{"stocks":{\n' + lines.join(',\n') + '\n}}\n';
}

// ---------- əsas axın ----------
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Hər səhifə üçün təmiz kontekst (cookie/localStorage yoxdur) — saytın limitinə düşməmək üçün
async function readPage(browser, url, waitMs) {
  const context = await browser.newContext({
    userAgent: UA, locale: 'en-US', timezoneId: 'America/New_York', viewport: { width: 1366, height: 900 },
  });
  const page = await context.newPage();
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    // Məzmun gələnə qədər gözlə (maks. 25 s), sonra əlavə gözləmə
    await page.waitForFunction(() => /Stock Smart Score/.test(document.body.innerText), null, { timeout: 25000 }).catch(() => {});
    await page.waitForTimeout(waitMs);
    const raw = await page.evaluate(extract);
    const debug = await page.evaluate(() => `title="${document.title}" | ` + document.body.innerText.replace(/\s+/g, ' ').slice(0, 400));
    return { raw, debug };
  } finally {
    await context.close();
  }
}

async function main() {
  const { chromium } = await import('playwright');
  const today = todayInTz();
  const prev = fs.existsSync(OUT) ? JSON.parse(fs.readFileSync(OUT, 'utf8')).stocks || {} : {};

  const browser = await chromium.launch({ headless: true, args: ['--disable-blink-features=AutomationControlled'] });

  const fresh = {}, failed = [], warnings = [];
  for (const t of TICKERS) {
    const T = t.toUpperCase();
    const url = `https://www.tipranks.com/stocks/${t}`;
    try {
      await sleep(6000 + Math.random() * 6000); // səhifələr arasında 6–12 s fasilə
      let { raw, debug } = await readPage(browser, url, 3000);
      let res = parse(raw, today);
      if (res.missingLabels > 0 || validate(res).length) {
        // bir dəfə yenidən yüklə, 8 saniyə gözlə
        await sleep(10000);
        ({ raw, debug } = await readPage(browser, url, 8000));
        res = parse(raw, today);
      }
      const problems = validate(res);
      if (res.data.p == null && res.data.s == null) {
        failed.push(T);
        console.log(`✗ ${T}: səhifə oxunmadı\n  ${debug}`);
        continue;
      }
      if (problems.length) warnings.push(`${T}: ${problems.join('; ')}`);
      if (res.notes.length) warnings.push(`${T}: çıxarılan sahələr (${res.notes.join(', ')})`);
      fresh[T] = res.data;
      console.log(`✓ ${T}: ${JSON.stringify(res.data)}`);
    } catch (e) {
      failed.push(T);
      console.log(`✗ ${T}: ${e.message}`);
    }
  }
  await browser.close();

  if (Object.keys(fresh).length === 0) {
    console.error('Heç bir səhifə oxunmadı (ehtimal ki, TipRanks bloklayıb). scores.json dəyişdirilmədi.');
    process.exit(1);
  }

  // Oxunmayan səhmlər üçün dünənki məlumat saxlanılır ("f" köhnə tarix qalır)
  const stocks = {};
  for (const t of TICKERS) {
    const T = t.toUpperCase();
    if (fresh[T]) stocks[T] = fresh[T];
    else if (prev[T]) stocks[T] = prev[T];
  }

  const changes = Object.keys(fresh)
    .filter((T) => prev[T] && prev[T].s != null && fresh[T].s != null && prev[T].s !== fresh[T].s)
    .map((T) => `${T}: ${prev[T].s} → ${fresh[T].s}`);

  const text = formatJson(stocks);
  JSON.parse(text); // yoxlama
  fs.writeFileSync(OUT, text);

  const summary = [
    `### scores.json — ${today}`,
    `Oxundu: ${Object.keys(fresh).length}/${TICKERS.length}`,
    failed.length ? `Oxunmadı (dünənki saxlanıldı): ${failed.join(', ')}` : '',
    changes.length ? `Smart Score dəyişikliyi: ${changes.join(', ')}` : 'Smart Score dəyişikliyi yoxdur',
    warnings.length ? '\n**Xəbərdarlıqlar:**\n' + warnings.map((w) => `- ${w}`).join('\n') : '',
  ].filter(Boolean).join('\n\n');
  console.log('\n' + summary);
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary + '\n');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((e) => { console.error(e); process.exit(1); });
}


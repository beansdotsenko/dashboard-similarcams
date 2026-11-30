#!/usr/bin/env python3
"""
"Пилот" dashboard -> public/pilot.html (and pilot_all.html with TRAFFIC=all)

Tracks the pages whose text was rewritten (pilot) against BongaCams pages whose text was NOT
changed (control group), day by day:
  entries   visitors who landed on the page (in Google mode: from Google search)
  visitors  visitors who viewed the page
  pageviews
  clicks    provider_clicked fired on the page (outbound to a partner)
  cards     model_card_clicked fired on the page (click into a model)

History is kept in pilot_memory[_google].json, so it survives Supermetry's 30-day raw retention.
Set PILOT_START (YYYY-MM-DD) to draw the launch date on the charts.
"""
import json
import os
from datetime import date, datetime, timedelta

from sm_main import TRAFFIC, TZ, breakdown, gate_script, mem_path, num, sparkline, timeseries, write_page

PILOT_START = os.environ.get("PILOT_START", "").strip()       # e.g. 2026-11-28; empty = no marker
DATA_START = date(2026, 11, 27)                                # first full day in Supermetry
REFRESH_DAYS = 3                                               # always re-fetch the last N days

GROUPS = [
    ("tags", "Теги · Girls (17)", "#2a78d6", [
        "/cams/female/anal", "/cams/female/asian", "/cams/female/bbw", "/cams/female/bdsm",
        "/cams/female/big-ass", "/cams/female/big-tits", "/cams/female/curvy", "/cams/female/ebony",
        "/cams/female/grannies", "/cams/female/indian", "/cams/female/latin", "/cams/female/lovense",
        "/cams/female/mature", "/cams/female/milfs", "/cams/female/petite", "/cams/female/squirt",
        "/cams/female/vr"]),
    ("prov", "Площадка × пол (8)", "#1baf7a", [
        "/cams/female/chaturbate", "/cams/male/chaturbate", "/cams/couple/chaturbate", "/cams/trans/chaturbate",
        "/cams/female/stripchat", "/cams/male/stripchat", "/cams/couple/stripchat", "/cams/trans/stripchat"]),
    ("ctrl", "Контроль: BongaCams, текст не менялся (4)", "#888780", [
        "/cams/female/bongacams", "/cams/male/bongacams", "/cams/couple/bongacams", "/cams/trans/bongacams"]),
]
METRICS = ("entries", "visitors", "pageviews", "clicks", "cards")
# Every page is tracked in each locale: "" = English (/cams/...), "/ru" = Russian (/ru/cams/...)
LOCALES = [("", "EN"), ("/ru", "RU")]


def paths(base):
    return [loc + base for loc, _ in LOCALES]
MEMORY_FILE = mem_path("pilot_memory")


# ── data ─────────────────────────────────────────────────────────────────
def daily(series):
    return {str(r.get("time", ""))[:10]: r for r in series}


def fetch_page(page, d_from, d_to):
    """{iso_day: {metric: n}} for one page and a date range."""
    out = {}
    ent = daily(timeseries(d_from, d_to, "day", "visitors", [f"entry:is:{page}"]))
    vis = daily(timeseries(d_from, d_to, "day", "visitors,pageviews", [f"page:is:{page}"]))
    d = d_from
    while d <= d_to:
        iso = d.isoformat()
        # events per day: breakdown rows are exact (timeseries with an extra event filter is not reliable)
        ev = {r["event"]: int(num(r.get("events"))) for r in
              breakdown("event", d, d, "events", [f"page:is:{page}"], 50)}
        out[iso] = {
            "entries": int(num(ent.get(iso, {}).get("visitors"))),
            "visitors": int(num(vis.get(iso, {}).get("visitors"))),
            "pageviews": int(num(vis.get(iso, {}).get("pageviews"))),
            "clicks": ev.get("provider_clicked", 0),
            "cards": ev.get("model_card_clicked", 0),
        }
        d += timedelta(days=1)
    return out


def update_memory(yd):
    try:
        with open(MEMORY_FILE, encoding="utf-8") as f:
            mem = json.load(f)
    except Exception:
        mem = {"days": {}}
    days = mem["days"]
    first_missing = None
    d = max(DATA_START, yd - timedelta(days=29))
    while d <= yd:
        have = days.get(d.isoformat(), {})
        if any(p not in have for _, _, _, pages in GROUPS for b in pages for p in paths(b)) \
                or d > yd - timedelta(days=REFRESH_DAYS):
            first_missing = first_missing or d
        d += timedelta(days=1)
    if first_missing:
        for _, _, _, pages in GROUPS:
            for base in pages:
                for page in paths(base):
                    for iso, vals in fetch_page(page, first_missing, yd).items():
                        days.setdefault(iso, {})[page] = vals
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(mem, f, indent=1, ensure_ascii=False, sort_keys=True)
    return mem


# ── aggregation ──────────────────────────────────────────────────────────
def page_sum(mem, page, d_from, d_to, metric):
    s, d = 0, d_from
    while d <= d_to:
        s += mem["days"].get(d.isoformat(), {}).get(page, {}).get(metric, 0)
        d += timedelta(days=1)
    return s


def group_sum(mem, pages, d_from, d_to, metric):
    return sum(page_sum(mem, p, d_from, d_to, metric) for p in pages)


def delta_html(cur, prev):
    if not prev:
        return '<span style="color:#c0bfba;">—</span>' if not cur else '<span style="color:#1baf7a;">new</span>'
    d = (cur - prev) / prev * 100
    if abs(d) < 0.5:
        return '<span style="color:#898781;">0%</span>'
    return f'<span style="color:{"#1baf7a" if d > 0 else "#e24b4a"};">{d:+.0f}%</span>'


def pct(a, b):
    return f"{a / b * 100:.1f}%" if b else "—"


# ── html ─────────────────────────────────────────────────────────────────
def loc_sum(mem, base, d_from, d_to, metric, locale=None):
    """Sum over locales of one base page; locale="" / "/ru" limits to one locale."""
    locs = [l for l, _ in LOCALES] if locale is None else [locale]
    return sum(page_sum(mem, l + base, d_from, d_to, metric) for l in locs)


def grp(mem, pages, d_from, d_to, metric, locale=None):
    return sum(loc_sum(mem, b, d_from, d_to, metric, locale) for b in pages)


def page_table(mem, days, cur, prev):
    """Pilot = English versions of the tag and platform pages (new text). RU versions and BongaCams = untouched."""
    (c0, c1), (p0, p1) = cur, prev
    ent = "входы" + (" из поиска" if TRAFFIC != "all" else "")

    def cells(bases, loc, pilot, link=None):
        e = sum(loc_sum(mem, b, c0, c1, "entries", loc) for b in bases)
        ep = sum(loc_sum(mem, b, p0, p1, "entries", loc) for b in bases)
        c = sum(loc_sum(mem, b, c0, c1, "clicks", loc) for b in bases)
        cls = "tdr pil" if pilot else "tdr"
        num_html = (f'<a href="https://similarcams.com{loc}{link}" target="_blank" rel="noopener" style="color:#0b0b0b;">'
                    f'<b>{e:,}</b></a>') if link else f"<b>{e:,}</b>"
        return (f'<td class="{cls}">{num_html}</td><td class="{cls}">{delta_html(e, ep)}</td>'
                f'<td class="{cls}" style="color:#c27c0e;">{c:,}</td>')

    def spark(bases, loc, color):
        return sparkline([sum(mem["days"].get(d, {}).get(loc + b, {}).get("entries", 0) for b in bases) for d in days],
                         color, 18, 70)

    body = ""
    for key, title, color, pages in GROUPS:
        pilot = key != "ctrl"
        tag = ('<span class="badge">пилот: EN</span>' if pilot else '<span class="badge ctl">контроль</span>')
        body += f'<tr><td colspan="9" class="grp" style="color:{color};">{title} {tag}</td></tr>'
        for b in sorted(pages, key=lambda x: -loc_sum(mem, x, c0, c1, "entries", "")):
            body += (f'<tr><td class="tdl">{b}</td>{cells([b], "", pilot, b)}{cells([b], "/ru", False, b)}'
                     f'<td class="tdr">{spark([b], "", color if pilot else "#888780")}</td>'
                     f'<td class="tdr">{spark([b], "/ru", "#c0bfba")}</td></tr>')
        body += (f'<tr class="tot"><td class="tdl">Итого по группе</td>{cells(pages, "", pilot)}{cells(pages, "/ru", False)}'
                 f'<td class="tdr">{spark(pages, "", color if pilot else "#888780")}</td>'
                 f'<td class="tdr">{spark(pages, "/ru", "#c0bfba")}</td></tr>')
    return (f'<div style="overflow-x:auto;"><table class="pt"><thead>'
            f'<tr><th></th><th colspan="3" class="hpil">EN /cams/… · новый текст в пилотных группах</th>'
            f'<th colspan="3" class="hru">RU /ru/cams/… · текст не менялся</th><th>EN по дням</th><th>RU по дням</th></tr>'
            f'<tr><th style="text-align:left;">страница</th><th>{ent} 7д</th><th>Δ</th><th>💰 клики</th>'
            f'<th>{ent} 7д</th><th>Δ</th><th>💰 клики</th><th></th><th></th></tr>'
            f'</thead><tbody>{body}</tbody></table></div>'
            f'<div class="sub"><span class="sw"></span> жёлтым — пилот: английские страницы, где поменяли текст. '
            f'Всё остальное (RU-версии тех же страниц и BongaCams) — без изменений, для сравнения. '
            f'Δ — к предыдущим 7 дням. Число входов — ссылка на страницу.</div>')


def write_html(mem, yd):
    days = sorted(d for d in mem["days"] if d <= yd.isoformat())
    cur = (yd - timedelta(days=6), yd)
    prev = (yd - timedelta(days=13), yd - timedelta(days=7))
    updated = datetime.now(TZ).strftime("%d.%m.%Y %H:%M МСК")
    start_note = (f'старт пилота: <b>{PILOT_START}</b>' if PILOT_START
                  else 'дата старта пилота не задана: добавь секрет/переменную PILOT_START=ГГГГ-ММ-ДД')

    html = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>similarcams — пилот</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}}
body{{background:#f1efe8;color:#0b0b0b;padding:20px 24px;max-width:1150px;margin:0 auto;}}
.hdr{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px;flex-wrap:wrap;gap:6px;}} h1{{font-size:16px;font-weight:600;}}
.meta{{font-size:12px;color:#898781;}} a{{color:#2a78d6;text-decoration:none;}}
.intro{{font-size:12px;color:#52514e;margin-bottom:18px;line-height:1.5;}}
.sec{{font-size:11px;font-weight:700;letter-spacing:.09em;text-transform:uppercase;color:#52514e;margin:26px 0 12px;padding-bottom:7px;border-bottom:1.5px solid #d5d4cd;}}
.g3{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-bottom:10px;}}
.card{{background:#fff;border-radius:10px;border:.5px solid rgba(11,11,11,.08);padding:14px 16px;margin-bottom:10px;}}
.g3 .card,.g2 .card{{margin-bottom:0;}} .g2{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:10px;}} .ct{{font-size:12px;font-weight:700;margin-bottom:8px;}}
.sub{{font-size:11px;color:#898781;margin-top:8px;}} .cl{{font-size:11px;color:#898781;margin-bottom:6px;}}
.leg{{display:flex;flex-wrap:wrap;gap:14px;font-size:11px;color:#52514e;margin-bottom:7px;}}
.dot{{width:10px;height:3px;border-radius:2px;display:inline-block;vertical-align:middle;margin-right:4px;}}
table{{width:100%;border-collapse:collapse;}} th{{padding:0 8px 7px;font-size:10px;font-weight:700;color:#898781;text-align:right;border-bottom:1.5px solid #d5d4cd;white-space:nowrap;}}
.tdl{{padding:5px 8px 5px 0;font-size:11px;border-bottom:.5px solid #eeeee8;white-space:nowrap;}}
.tdr{{padding:5px 6px;font-size:11px;text-align:right;white-space:nowrap;border-bottom:.5px solid #eeeee8;}}
.grp{{padding:14px 0 5px;font-size:11px;font-weight:700;}} .pt{{min-width:760px;}}
.pil{{background:#fff4cf;}} .hpil{{text-align:center;color:#8a6a00;background:#fff4cf;border-radius:6px 6px 0 0;}}
.hru{{text-align:center;color:#898781;}} .tot td{{font-weight:700;border-bottom:1.5px solid #d5d4cd;}}
.badge{{font-size:10px;font-weight:700;background:#fff4cf;color:#8a6a00;border-radius:5px;padding:2px 7px;margin-left:6px;}}
.badge.ctl{{background:#eeede7;color:#6b6a66;}}
.sw{{display:inline-block;width:10px;height:10px;background:#fff4cf;border:1px solid #e8d48f;border-radius:2px;vertical-align:middle;}}
@media(max-width:1000px){{.g3,.g2{{grid-template-columns:1fr;}}}}
</style>{gate_script()}</head><body>
<div class="hdr"><h1>similarcams.com · Пилот <span style="font-weight:400;color:#898781;">новые тексты (EN) vs контроль</span></h1>
<span class="meta">обновлено: {updated} · <a href="index.html">основной дашборд</a> · <a href="compare.html">Сравнения</a> · <a href="behavior.html">Поведение</a></span></div>
<div class="intro"><b>Пилот</b> — новые тексты только на <b>английских</b> страницах: 17 теговых (Girls) и 8 «площадка × пол».
<b>Контроль</b> — те же страницы на русском (/ru, текст не трогали) и BongaCams (текст не менялся).
Если пилот растёт быстрее контроля — эффект от текстов, а не от сезона. · {start_note} · история с {days[0] if days else "—"}</div>

<div class="sec">По страницам · последние 7 дней ({cur[0]:%d.%m} – {cur[1]:%d.%m}) против предыдущих 7</div>
<div class="card">{page_table(mem, days, cur, prev)}</div>

</body></html>"""
    print(f"✓ {write_page('pilot', html)} [{TRAFFIC}]  days={len(days)}")


def main():
    yd = datetime.now(TZ).date() - timedelta(days=1)
    mem = update_memory(yd)
    write_html(mem, yd)


if __name__ == "__main__":
    main()

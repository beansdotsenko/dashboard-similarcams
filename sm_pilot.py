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

from sm_main import TRAFFIC, TZ, breakdown, gate_script, mem_path, num, timeseries, write_page

PILOT_START = os.environ.get("PILOT_START", "").strip() or "2026-11-30"   # new EN texts went live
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


SHOW_DAYS = 14   # day columns in the table (most recent)


def day_tables(mem, days):
    """Four tables (EN/RU × входы/клики): one row per page, one column per day."""
    shown = days[-SHOW_DAYS:]
    start = PILOT_START

    def val(base, loc, d, m):
        return mem["days"].get(d, {}).get(loc + base, {}).get(m, 0)

    def row_cells(bases, loc, m, pilot):
        out, vals = "", []
        for d in shown:
            v = sum(val(b, loc, d, m) for b in bases)
            vals.append(v)
            cls = "tdr" + (" pil" if pilot else "") + (" st" if d == start else "")
            out += f'<td class="{cls}">{v if v else "<span class=z>0</span>"}</td>'
        avg = sum(vals) / len(vals) if vals else 0
        return out + f'<td class="tdr avg">{avg:.1f}</td>'

    head_days = "".join(f'<th class="{"st" if d == start else ""}">{d[8:10]}.{d[5:7]}'
                        f'{"<br><span class=stl>старт</span>" if d == start else ""}</th>' for d in shown)
    tables = ""
    for loc, lname in LOCALES:
        for m, mname in (("entries", "входы" + (" из поиска" if TRAFFIC != "all" else "")),
                         ("cards", "клики по моделям"), ("clicks", "💰 клики на партнёров")):
            body = ""
            for key, title, color, pages in GROUPS:
                pilot = key != "ctrl" and loc == ""
                tag = ('<span class="badge">пилот</span>' if pilot
                       else '<span class="badge ctl">без изменений</span>')
                body += f'<tr><td colspan="{len(shown) + 2}" class="grp" style="color:{color};">{title} {tag}</td></tr>'
                for b in sorted(pages, key=lambda x: -sum(val(x, loc, d, "entries") for d in shown)):
                    body += (f'<tr><td class="tdl"><a href="https://similarcams.com{loc}{b}" target="_blank" '
                             f'rel="noopener">{loc}{b}</a></td>{row_cells([b], loc, m, pilot)}</tr>')
                body += f'<tr class="tot"><td class="tdl">Итого по группе</td>{row_cells(pages, loc, m, pilot)}</tr>'
            tables += (f'<div class="tw" data-loc="{lname}" data-m="{m}" style="display:none;"><div style="overflow-x:auto;">'
                       f'<table class="pt"><thead><tr><th style="text-align:left;">страница · {lname} · {mname} по дням</th>'
                       f'{head_days}<th>сред./день</th></tr></thead><tbody>{body}</tbody></table></div></div>')
    switch = ('<div class="sw2"><span class="lbl2">Язык:</span>'
              '<button data-k="loc" data-v="EN" class="on">EN · пилот</button>'
              '<button data-k="loc" data-v="RU">RU · без изменений</button>'
              '<span class="lbl2" style="margin-left:14px;">Показатель:</span>'
              '<button data-k="m" data-v="entries" class="on">входы</button>'
              '<button data-k="m" data-v="cards">клики по моделям</button>'
              '<button data-k="m" data-v="clicks">💰 клики на партнёров</button></div>')
    note = ('<div class="sub"><span class="sw"></span> жёлтым — пилот (английские страницы с новым текстом). '
            'RU-версии и BongaCams — без изменений, для сравнения. Каждая колонка — один день; '
            '«сред./день» — среднее по показанным дням. На теговых страницах нет ссылок на площадки, '
            'поэтому для них смотри «клики по моделям» (переход с листинга в профиль); '
            '«клики на партнёров» есть только на страницах «площадка × пол» (кнопка в шапке).'
            + (' Красная колонка — день старта пилота.' if start else '') + '</div>')
    return switch + tables + note


def write_html(mem, yd):
    days = sorted(d for d in mem["days"] if d <= yd.isoformat())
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
.grp{{padding:14px 0 5px;font-size:11px;font-weight:700;}} .pt{{min-width:560px;}}
.z{{color:#d5d4cd;}} .avg{{font-weight:700;color:#52514e;border-left:1px solid #e1e0d9;}}
th.st,td.st{{box-shadow:inset 2px 0 0 #e24b4a;}} .stl{{color:#e24b4a;font-size:9px;}}
.sw2{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-bottom:12px;}} .lbl2{{font-size:11px;color:#898781;}}
.sw2 button{{font-size:12px;padding:5px 11px;border:1px solid #d5d4cd;background:#fff;border-radius:7px;cursor:pointer;color:#52514e;}}
.sw2 button.on{{background:#0b0b0b;color:#fff;border-color:#0b0b0b;}}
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

<div class="sec">По страницам · по дням</div>
<div class="card">{day_tables(mem, days)}</div>
<script>
const st={{loc:'EN',m:'entries'}};
function show(){{document.querySelectorAll('.tw').forEach(t=>t.style.display=(t.dataset.loc===st.loc&&t.dataset.m===st.m)?'':'none');
 document.querySelectorAll('.sw2 button').forEach(b=>b.classList.toggle('on',st[b.dataset.k]===b.dataset.v));}}
document.querySelectorAll('.sw2 button').forEach(b=>b.onclick=()=>{{st[b.dataset.k]=b.dataset.v;show();}});
show();
</script>

</body></html>"""
    print(f"✓ {write_page('pilot', html)} [{TRAFFIC}]  days={len(days)}")


def main():
    yd = datetime.now(TZ).date() - timedelta(days=1)
    mem = update_memory(yd)
    write_html(mem, yd)


if __name__ == "__main__":
    main()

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
        if d.isoformat() not in days or d > yd - timedelta(days=REFRESH_DAYS):
            first_missing = first_missing or d
        d += timedelta(days=1)
    if first_missing:
        for _, _, _, pages in GROUPS:
            for page in pages:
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
def group_card(mem, key, title, color, pages, cur, prev):
    (c0, c1), (p0, p1) = cur, prev
    rows = ""
    for m, label in (("entries", "Входы из поиска" if TRAFFIC != "all" else "Входы"), ("visitors", "Посетители"),
                     ("clicks", "💰 Клики на партнёров"), ("cards", "Клики по моделям")):
        a, b = group_sum(mem, pages, c0, c1, m), group_sum(mem, pages, p0, p1, m)
        rows += (f'<tr><td class="tdl">{label}</td><td class="tdr"><b>{a:,}</b></td>'
                 f'<td class="tdr">{b:,}</td><td class="tdr">{delta_html(a, b)}</td></tr>')
    vis = group_sum(mem, pages, c0, c1, "visitors")
    clk = group_sum(mem, pages, c0, c1, "clicks")
    return (f'<div class="card" style="border-top:3px solid {color};"><div class="ct" style="color:{color};">{title}</div>'
            f'<table><thead><tr><th style="text-align:left;"></th><th>7 дней</th><th>пред. 7</th><th>Δ</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>'
            f'<div class="sub">конверсия посетитель → партнёр: <b>{pct(clk, vis)}</b></div></div>')


def page_table(mem, days, cur, prev):
    (c0, c1), (p0, p1) = cur, prev
    body = ""
    for key, title, color, pages in GROUPS:
        body += f'<tr><td colspan="8" class="grp" style="color:{color};">{title}</td></tr>'
        rows = []
        for p in pages:
            e = page_sum(mem, p, c0, c1, "entries")
            rows.append((e, p))
        for e, p in sorted(rows, key=lambda x: -x[0]):
            ep = page_sum(mem, p, p0, p1, "entries")
            v = page_sum(mem, p, c0, c1, "visitors")
            pv = page_sum(mem, p, c0, c1, "pageviews")
            c = page_sum(mem, p, c0, c1, "clicks")
            k = page_sum(mem, p, c0, c1, "cards")
            spark = sparkline([mem["days"].get(d, {}).get(p, {}).get("entries", 0) for d in days], color, 20, 110)
            body += (f'<tr><td class="tdl"><a href="https://similarcams.com{p}" target="_blank" rel="noopener">{p}</a></td>'
                     f'<td class="tdr"><b>{e:,}</b></td><td class="tdr">{delta_html(e, ep)}</td>'
                     f'<td class="tdr">{v:,}</td><td class="tdr">{pv / v if v else 0:.1f}</td>'
                     f'<td class="tdr"><b style="color:#c27c0e;">{c:,}</b></td><td class="tdr">{k:,}</td>'
                     f'<td class="tdr">{spark}</td></tr>')
    ent = "входы из поиска" if TRAFFIC != "all" else "входы"
    return (f'<div style="overflow-x:auto;"><table class="pt"><thead><tr><th style="text-align:left;">страница</th>'
            f'<th>{ent} 7д</th><th>Δ к пред. 7д</th><th>посетители 7д</th><th>стр/посет.</th>'
            f'<th>💰 клики</th><th>клики по моделям</th><th>{ent} по дням</th></tr></thead><tbody>{body}</tbody></table></div>')


def write_html(mem, yd):
    days = sorted(d for d in mem["days"] if d <= yd.isoformat())
    cur = (yd - timedelta(days=6), yd)
    prev = (yd - timedelta(days=13), yd - timedelta(days=7))
    series = {m: {k: [sum(mem["days"][d].get(p, {}).get(m, 0) for p in pages) for d in days]
                  for k, _, _, pages in GROUPS} for m in ("entries", "visitors", "clicks")}
    updated = datetime.now(TZ).strftime("%d.%m.%Y %H:%M МСК")
    ent = "Входы из поиска Google" if TRAFFIC != "all" else "Входы (весь трафик)"
    cards = "".join(group_card(mem, k, t, c, p, cur, prev) for k, t, c, p in GROUPS)
    start_note = (f'старт пилота: <b>{PILOT_START}</b> (пунктир на графиках)' if PILOT_START
                  else 'дата старта пилота не задана: добавь секрет/переменную PILOT_START=ГГГГ-ММ-ДД')
    ds = lambda m: json.dumps([{"label": t, "data": series[m][k], "color": c} for k, t, c, _ in GROUPS],   # noqa: E731
                              ensure_ascii=False)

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
.g3{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:10px;}}
.card{{background:#fff;border-radius:10px;border:.5px solid rgba(11,11,11,.08);padding:14px 16px;margin-bottom:10px;}}
.g3 .card{{margin-bottom:0;}} .ct{{font-size:12px;font-weight:700;margin-bottom:8px;}}
.sub{{font-size:11px;color:#898781;margin-top:8px;}} .cl{{font-size:11px;color:#898781;margin-bottom:6px;}}
.leg{{display:flex;flex-wrap:wrap;gap:14px;font-size:11px;color:#52514e;margin-bottom:7px;}}
.dot{{width:10px;height:3px;border-radius:2px;display:inline-block;vertical-align:middle;margin-right:4px;}}
table{{width:100%;border-collapse:collapse;}} th{{padding:0 8px 7px;font-size:10px;font-weight:700;color:#898781;text-align:right;border-bottom:1.5px solid #d5d4cd;white-space:nowrap;}}
.tdl{{padding:5px 8px 5px 0;font-size:11px;border-bottom:.5px solid #eeeee8;white-space:nowrap;}}
.tdr{{padding:5px 8px;font-size:11px;text-align:right;white-space:nowrap;border-bottom:.5px solid #eeeee8;}}
.grp{{padding:12px 0 5px;font-size:11px;font-weight:700;}} .pt{{min-width:820px;}}
@media(max-width:900px){{.g3{{grid-template-columns:1fr;}}}}
</style>{gate_script()}</head><body>
<div class="hdr"><h1>similarcams.com · Пилот <span style="font-weight:400;color:#898781;">новые тексты vs контроль</span></h1>
<span class="meta">обновлено: {updated} · <a href="index.html">основной дашборд</a> · <a href="compare.html">Сравнения</a> · <a href="behavior.html">Поведение</a></span></div>
<div class="intro">29 страниц: 17 теговых (Girls) и 8 «площадка × пол» с новыми текстами + 4 страницы BongaCams, текст которых не менялся (контрольная группа).
Если пилотные группы растут быстрее контроля — эффект от текстов, а не от общего сезона. · {start_note} · история с {days[0] if days else "—"}</div>

<div class="sec">Последние 7 дней ({cur[0]:%d.%m} – {cur[1]:%d.%m}) против предыдущих 7</div>
<div class="g3">{cards}</div>

<div class="sec">По дням</div>
<div class="card"><div class="cl">{ent}</div><div class="leg" id="leg"></div>
  <div style="position:relative;height:240px;"><canvas id="c1"></canvas></div></div>
<div class="card"><div class="cl">Посетители страниц</div><div style="position:relative;height:200px;"><canvas id="c2"></canvas></div></div>
<div class="card"><div class="cl">💰 Клики на партнёров со страниц</div><div style="position:relative;height:200px;"><canvas id="c3"></canvas></div></div>

<div class="sec">По страницам</div>
<div class="card">{page_table(mem, days, cur, prev)}</div>

<script src="chart.umd.js"></script>
<script>
const L={json.dumps([d[5:] for d in days])}, START={json.dumps(PILOT_START[5:] if PILOT_START else "")};
const tk='#898781';
const startLine={{id:'start',afterDatasetsDraw(c){{const i=L.indexOf(START);if(i<0)return;const x=c.scales.x.getPixelForValue(i),a=c.chartArea,g=c.ctx;
 g.save();g.strokeStyle='#e24b4a';g.setLineDash([4,4]);g.beginPath();g.moveTo(x,a.top);g.lineTo(x,a.bottom);g.stroke();
 g.fillStyle='#e24b4a';g.font='10px sans-serif';g.fillText('старт',x+4,a.top+10);g.restore();}}}};
function chart(id,sets){{new Chart(document.getElementById(id),{{type:'line',plugins:[startLine],
 data:{{labels:L,datasets:sets.map(s=>({{label:s.label,data:s.data,borderColor:s.color,backgroundColor:s.color,borderWidth:2,pointRadius:2,tension:.3}}))}},
 options:{{responsive:true,maintainAspectRatio:false,plugins:{{legend:{{display:false}},tooltip:{{mode:'index',intersect:false}}}},
 scales:{{x:{{grid:{{display:false}},ticks:{{color:tk,font:{{size:10}},maxTicksLimit:12,maxRotation:0}}}},
 y:{{min:0,grid:{{color:'#e1e0d9',lineWidth:.5}},ticks:{{color:tk,font:{{size:11}},maxTicksLimit:5,precision:0}},border:{{display:false}}}}}}}}}});}}
const E={ds("entries")}, V={ds("visitors")}, C={ds("clicks")};
document.getElementById('leg').innerHTML=E.map(s=>`<span><span class="dot" style="background:${{s.color}}"></span>${{s.label}}</span>`).join('');
chart('c1',E); chart('c2',V); chart('c3',C);
</script></body></html>"""
    print(f"✓ {write_page('pilot', html)} [{TRAFFIC}]  days={len(days)}")


def main():
    yd = datetime.now(TZ).date() - timedelta(days=1)
    mem = update_memory(yd)
    write_html(mem, yd)


if __name__ == "__main__":
    main()

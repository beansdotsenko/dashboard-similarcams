#!/usr/bin/env python3
"""
Compare pages dashboard (/compare-cams/...) from Supermetry -> public/compare.html

Three page types:
  hub          /compare-cams/<gender>                 surface=compare_hub
  pair         /compare-cams/<gender>/<a>-vs-<b>      surface=compare_pair
  alternatives /compare-cams/alternatives/<brand>     surface=compare_alternatives

Events (see analytics-events.md):
  compare_clicked     any action on a compare page (prop action)
  provider_clicked    outbound click to a partner (surface=compare_*)
  model_card_clicked  click on a model card (surface=compare_pair / compare_alternatives)

Reuses helpers from sm_main.py. Keeps daily history in compare_memory.json
(Supermetry keeps raw data for 30 days only).
"""
import json
import os
import re
from datetime import datetime, timedelta

from sm_main import (PT_CSS, PT_JS, PUBLIC, ROOT, TZ, bars, breakdown, call, gate_script, num, pages_table, rng,
                     timeseries)

MEMORY_FILE = os.path.join(ROOT, "compare_memory.json")
PAGE_F = "page:contains:/compare-cams"
PARTNER_F = ["event:is:provider_clicked", "prop:surface:starts_with:compare_"]
ORGANIC = "Organic Search"

TYPES = [("hub", "Хаб сравнений", "compare_hub", "#2a78d6"),
         ("pair", "Пары «X vs Y»", "compare_pair", "#1baf7a"),
         ("alt", "Альтернативы", "compare_alternatives", "#c27c0e")]

ACTION_LABELS = {
    "open_pair": "открыл пару X vs Y", "pick_provider": "выбрал площадку", "visit": "💰 ушёл к партнёру",
    "switch_pair": "переключил пару", "provider_page": "открыл стр. площадки", "open_alternatives": "открыл альтернативы",
    "browse": "смотреть моделей", "open_tag": "открыл тег", "open_model": "открыл модель", "open_rating": "открыл рейтинг",
    "open_disclaimer": "открыл дисклеймер", "open_reviewer": "открыл автора", "show_more": "показать ещё",
}


def page_type(path):
    p = re.sub(r"^/[a-z]{2}(-[A-Za-z]{2,4})?(?=/)", "", str(path))   # strip locale: /ru, /zh-Hant
    if "/compare-cams/alternatives" in p:
        return "alt"
    if "-vs-" in p:
        return "pair"
    return "hub"


def unique_visitors(d_from, d_to, flt):
    data = call("/stats/summary", {**rng(d_from, d_to), "metrics": "visitors,visits,pageviews", "filter": [flt]})
    t = data.get("totals") or (data.get("rows") or [{}])[0]
    return {k: int(num(t.get(k))) for k in ("visitors", "visits", "pageviews")}


def period(d_from, d_to):
    out = {"from": d_from.isoformat(), "to": d_to.isoformat()}
    pages = breakdown("page", d_from, d_to, "visitors,visits,pageviews,events", [PAGE_F], 500)
    out["pages"] = pages
    out["total"] = unique_visitors(d_from, d_to, PAGE_F)
    t = {k: {"visitors": 0, "pageviews": 0, "search": 0, "actions": 0, "partner": 0, "models": 0} for k, *_ in TYPES}
    for r in pages:
        k = page_type(r["page"])
        t[k]["visitors"] += int(num(r.get("visitors")))
        t[k]["pageviews"] += int(num(r.get("pageviews")))
    entries = breakdown("entry", d_from, d_to, "visitors", ["entry:contains:/compare-cams", f"channel:is:{ORGANIC}"], 500)
    out["search_entries"] = [(r["entry"], int(num(r.get("visitors")))) for r in entries]
    for r in entries:
        t[page_type(r["entry"])]["search"] += int(num(r.get("visitors")))
    for k, _, surface, _ in TYPES:
        ev = {r["event"]: int(num(r.get("events"))) for r in
              breakdown("event", d_from, d_to, "events", [f"prop:surface:is:{surface}"], 20)}
        t[k]["actions"] = ev.get("compare_clicked", 0)
        t[k]["partner"] = ev.get("provider_clicked", 0)
        t[k]["models"] = ev.get("model_card_clicked", 0)
    out["types"] = t
    out["brands"] = [(r["prop:provider_slug"], int(num(r["events"])))
                     for r in breakdown("prop:provider_slug", d_from, d_to, "events", PARTNER_F, 30)]
    out["partner_pages"] = [(r["page"], int(num(r["events"])))
                            for r in breakdown("page", d_from, d_to, "events", PARTNER_F, 30)]
    out["actions"] = [(ACTION_LABELS.get(r["prop:action"], r["prop:action"]), int(num(r["events"])))
                      for r in breakdown("prop:action", d_from, d_to, "events", ["event:is:compare_clicked"], 30)]
    return out


def update_memory(d30_from, yd):
    try:
        with open(MEMORY_FILE, encoding="utf-8") as f:
            mem = json.load(f)
    except Exception:
        mem = {"days": {}}
    vis = {r["time"][:10]: int(num(r.get("visitors"))) for r in timeseries(d30_from, yd, "day", "visitors", [PAGE_F])}
    par = {r["time"][:10]: int(num(r.get("events"))) for r in timeseries(d30_from, yd, "day", "events", PARTNER_F)}
    act = {r["time"][:10]: int(num(r.get("events")))
           for r in timeseries(d30_from, yd, "day", "events", ["event:is:compare_clicked"])}
    d = d30_from
    while d <= yd:
        iso = d.isoformat()
        mem["days"][iso] = {"visitors": vis.get(iso, 0), "partner": par.get(iso, 0), "actions": act.get(iso, 0)}
        d += timedelta(days=1)
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(mem, f, indent=2, ensure_ascii=False)
    return mem


def pct(a, b):
    return f"{a / b * 100:.1f}%" if b else "—"


def type_table(p):
    t = p["types"]
    tot = {m: sum(t[k][m] for k, *_ in TYPES) for m in ("visitors", "pageviews", "search", "actions", "partner", "models")}
    rows = [("Посетители", "visitors", True), ("Просмотры", "pageviews", False), ("Входы из поиска", "search", False),
            ("Действия (compare_clicked)", "actions", False), ("Клики по моделям", "models", False),
            ("💰 Клики на партнёров", "partner", True)]
    head = "".join(f'<th style="color:{c};">{name}</th>' for _, name, _, c in TYPES) + "<th>Всего</th>"
    body = ""
    for label, m, bold in rows:
        cells = "".join(f'<td class="tdr">{"<b>" if bold else ""}{t[k][m]:,}{"</b>" if bold else ""}</td>' for k, *_ in TYPES)
        body += f'<tr><td class="tdl">{label}</td>{cells}<td class="tdr"><b>{tot[m]:,}</b></td></tr>'
    conv = "".join(f'<td class="tdr" style="color:#c27c0e;font-weight:600;">{pct(t[k]["partner"], t[k]["visitors"])}</td>'
                   for k, *_ in TYPES)
    body += (f'<tr><td class="tdl">Конверсия в партнёра</td>{conv}'
             f'<td class="tdr" style="color:#c27c0e;font-weight:600;">{pct(tot["partner"], p["total"]["visitors"])}</td></tr>')
    return (f'<table><thead><tr><th style="text-align:left;"></th>{head}</tr></thead><tbody>{body}</tbody></table>'
            f'<div class="sub" style="margin-top:6px;">уникальных посетителей всех страниц сравнений: '
            f'<b>{p["total"]["visitors"]:,}</b> (по типам сумма больше, если человек смотрел несколько типов)</div>')


def write_html(yest, week, month, mem):
    updated = datetime.now(TZ).strftime("%d.%m.%Y %H:%M МСК")
    days = sorted(mem["days"])[-90:]
    L = [d[5:] for d in days]
    V = [mem["days"][d]["visitors"] for d in days]
    A = [mem["days"][d]["actions"] for d in days]
    P = [mem["days"][d]["partner"] for d in days]
    w_par = sum(week["types"][k]["partner"] for k, *_ in TYPES)
    m_par = sum(month["types"][k]["partner"] for k, *_ in TYPES)
    m_search = sum(month["types"][k]["search"] for k, *_ in TYPES)
    pages_html = pages_table(month["pages"], None, month["total"]["visitors"], 100, "cmp_pages")

    html = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>similarcams — сравнения</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}}
body{{background:#f1efe8;color:#0b0b0b;padding:20px 24px;max-width:1100px;margin:0 auto;}}
.hdr{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:20px;flex-wrap:wrap;gap:6px;}} h1{{font-size:16px;font-weight:600;}}
.meta{{font-size:12px;color:#898781;}} a{{color:#2a78d6;}}
.sec{{font-size:11px;font-weight:700;letter-spacing:.09em;text-transform:uppercase;color:#52514e;margin:26px 0 12px;padding-bottom:7px;border-bottom:1.5px solid #d5d4cd;}}
.g3{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:10px;}}
.g2{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:10px;}}
.card{{background:#fff;border-radius:10px;border:.5px solid rgba(11,11,11,.08);padding:14px 16px;margin-bottom:10px;}}
.g3 .card,.g2 .card{{margin-bottom:0;}}
.lbl{{font-size:11px;color:#898781;margin-bottom:3px;}} .num{{font-size:22px;font-weight:600;}}
.sub{{font-size:11px;color:#898781;margin-top:3px;}} .cl{{font-size:11px;color:#898781;margin-bottom:8px;}}
.leg{{display:flex;flex-wrap:wrap;gap:12px;font-size:11px;color:#52514e;margin-bottom:7px;}}
.dot{{width:10px;height:3px;border-radius:2px;display:inline-block;vertical-align:middle;margin-right:3px;}}
table{{width:100%;border-collapse:collapse;}} th{{padding:0 8px 7px;font-size:10px;font-weight:700;color:#898781;text-align:right;border-bottom:1.5px solid #d5d4cd;}}
.tdl{{padding:6px 8px 6px 0;font-size:11px;color:#52514e;border-bottom:.5px solid #eeeee8;}}
.tdr{{padding:6px 8px;font-size:11px;text-align:right;white-space:nowrap;border-bottom:.5px solid #eeeee8;}}
{PT_CSS}
@media(max-width:800px){{.g3,.g2{{grid-template-columns:1fr;}}}}
</style>{gate_script()}</head><body>
<div class="hdr"><h1>similarcams.com · страницы сравнений <span style="font-weight:400;color:#898781;">(/compare-cams)</span></h1>
<span class="meta">обновлено: {updated} · <a href="index.html">основной дашборд</a> · <a href="reco.html">RecoDrawer</a></span></div>

<div class="g3">
  <div class="card"><div class="lbl">Посетители · 30 дней</div><div class="num">{month["total"]["visitors"]:,}</div>
    <div class="sub">7 дней: {week["total"]["visitors"]:,} · вчера: {yest["total"]["visitors"]:,}</div></div>
  <div class="card"><div class="lbl">Входы из поиска · 30 дней</div><div class="num">{m_search:,}</div>
    <div class="sub">люди, которые попали на сайт сразу на страницу сравнения</div></div>
  <div class="card"><div class="lbl">💰 Клики на партнёров · 30 дней</div><div class="num" style="color:#c27c0e;">{m_par:,}</div>
    <div class="sub">7 дней: {w_par:,} · конверсия {pct(m_par, month["total"]["visitors"])}</div></div>
</div>

<div class="sec">По типам страниц</div>
<div class="card"><div class="cl">30 дней ({month["from"]} – {month["to"]})</div>{type_table(month)}</div>
<div class="g2">
  <div class="card"><div class="cl">7 дней ({week["from"]} – {week["to"]})</div>{type_table(week)}</div>
  <div class="card"><div class="cl">Вчера ({yest["from"]})</div>{type_table(yest)}</div>
</div>

<div class="sec">Куда кликают · 30 дней</div>
<div class="g2">
  <div class="card"><div class="cl">💰 Клики на партнёров по брендам</div>{bars(month["brands"], "#c27c0e")}</div>
  <div class="card"><div class="cl">💰 С каких страниц уходят к партнёрам</div>{bars(month["partner_pages"], "#c27c0e", width=230)}</div>
</div>
<div class="g2">
  <div class="card"><div class="cl">Что нажимают (compare_clicked → action)</div>{bars(month["actions"], "#2a78d6", 15, width=150)}</div>
  <div class="card"><div class="cl">Входы из поиска по страницам</div>{bars(month["search_entries"], "#1baf7a", 15, width=230)}</div>
</div>

<div class="sec">По дням</div>
<div class="card"><div class="leg"><span><span class="dot" style="background:#2a78d6;"></span>посетители</span>
  <span><span class="dot" style="background:#1baf7a;"></span>действия</span>
  <span><span class="dot" style="background:#c27c0e;"></span>клики на партнёров</span></div>
  <div style="position:relative;height:220px;"><canvas id="ch"></canvas></div></div>

<div class="sec">Все страницы сравнений · 30 дней</div>
<div class="card">{pages_html}</div>

<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.js"></script>
<script>{PT_JS}
const tk='#898781';
new Chart(document.getElementById('ch'),{{type:'line',data:{{labels:{json.dumps(L)},datasets:[
 {{label:'посетители',data:{json.dumps(V)},borderColor:'#2a78d6',backgroundColor:'#2a78d610',fill:true,borderWidth:2,pointRadius:2,tension:.3}},
 {{label:'действия',data:{json.dumps(A)},borderColor:'#1baf7a',borderWidth:1.5,pointRadius:2,tension:.3}},
 {{label:'клики на партнёров',data:{json.dumps(P)},borderColor:'#c27c0e',borderWidth:2,pointRadius:3,tension:.3}}]}},
 options:{{responsive:true,maintainAspectRatio:false,plugins:{{legend:{{display:false}},tooltip:{{mode:'index',intersect:false}}}},
 scales:{{x:{{grid:{{display:false}},ticks:{{color:tk,font:{{size:10}},maxTicksLimit:10,maxRotation:0}}}},
 y:{{min:0,grid:{{color:'#e1e0d9',lineWidth:.5}},ticks:{{color:tk,font:{{size:11}},maxTicksLimit:5,precision:0}},border:{{display:false}}}}}}}}}});
</script></body></html>"""
    os.makedirs(PUBLIC, exist_ok=True)
    with open(os.path.join(PUBLIC, "compare.html"), "w", encoding="utf-8") as f:
        f.write(html)


def main():
    today = datetime.now(TZ).date()
    yd = today - timedelta(days=1)
    yest = period(yd, yd)
    week = period(today - timedelta(days=7), yd)
    month = period(today - timedelta(days=30), yd)
    mem = update_memory(today - timedelta(days=30), yd)
    write_html(yest, week, month, mem)
    print(f"✓ public/compare.html  visitors 30d={month['total']['visitors']}, "
          f"partner 30d={sum(month['types'][k]['partner'] for k, *_ in TYPES)}")


if __name__ == "__main__":
    main()  

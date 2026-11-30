#!/usr/bin/env python3
"""
"Поведение" dashboard from Supermetry -> public/behavior.html (and behavior_all.html with TRAFFIC=all)

Uses the product events that the other pages don't (see analytics-events.md):
  age_gate_confirmed, consent_granted / consent_denied   -> 18+ gate and GA4 consent
  model_viewed + provider_clicked by model / brand        -> which models and brands convert
  model_card_clicked by surface                           -> which site blocks move people
  search_performed (query), category_filter_applied (tag) -> what people look for
  short_opened, provider_clicked surface=shorts_player    -> shorts
  page_exited (exit_path)                                 -> where people leave
  preview_*, favorite_toggled, language_changed           -> small features
Period: last 7 full days.
"""
import html as _h
from datetime import datetime, timedelta

from sm_main import TRAFFIC, TZ, bars, breakdown, gate_script, num, summary, write_page

SURFACE_LABELS = {
    "gender_home_regional": "главная: по региону", "gender_home_tag": "главная: по тегу",
    "gender_home_favorites": "главная: избранное", "provider_page_grid": "страница площадки",
    "search_results": "результаты поиска", "tag_listing": "страница тега", "favorites": "избранное",
    "history": "история", "related": "похожие модели", "geo_blocked": "гео-блок", "compare_alternatives": "альтернативы",
    "compare_pair": "сравнение пары", "rating_review": "обзор рейтинга", "rating_card": "карточка рейтинга",
    "provider_page_header": "шапка стр. площадки", "model_stream_unmute": "включил звук стрима",
    "model_preview": "превью модели", "model_overlay": "оверлей на стриме", "model_stream": "стрим модели",
    "free_tokens": "бесплатные токены", "model_profile_sidebar": "сайдбар профиля", "shorts_player": "шорты",
    "compare_hub": "хаб сравнений", "provider_recommendation_drawer": "дравер рекомендаций", "other": "другое",
}


def ev_totals(d_from, d_to):
    return {r["event"]: (int(num(r.get("events"))), int(num(r.get("visitors"))))
            for r in breakdown("event", d_from, d_to, "events,visitors", (), 100)}


def by(dim, d_from, d_to, filters, metric="events", limit=50, labels=None):
    rows = breakdown(dim, d_from, d_to, metric, filters, limit)
    # values like search queries are typed by visitors -> escape before putting into HTML
    return [(_h.escape(str((labels or {}).get(r[dim], r[dim]))), int(num(r.get(metric)))) for r in rows]


def delay_buckets(d_from, d_to):
    """confirm_delay_ms values -> buckets (property is a string, so bucket in Python)."""
    b = {"< 2 сек": 0, "2–5 сек": 0, "5–15 сек": 0, "15–60 сек": 0, "> 1 мин": 0}
    for r in breakdown("prop:confirm_delay_ms", d_from, d_to, "events", ["event:is:age_gate_confirmed"], 1000):
        try:
            ms = float(r["prop:confirm_delay_ms"])
        except (TypeError, ValueError):
            continue
        n = int(num(r.get("events")))
        s = ms / 1000
        key = "< 2 сек" if s < 2 else "2–5 сек" if s < 5 else "5–15 сек" if s < 15 else "15–60 сек" if s < 60 else "> 1 мин"
        b[key] += n
    return [(k, v) for k, v in b.items() if v]


def pct(a, b):
    return f"{a / b * 100:.1f}%" if b else "—"


def model_table(views, clicks, limit=40):
    clk = dict(clicks)
    rows = ""
    for i, (slug, v) in enumerate(views[:limit], 1):
        c = clk.get(slug, 0)
        rate = c / v * 100 if v else 0
        col = "#1baf7a" if rate >= 5 else "#c27c0e" if rate >= 2 else "#898781"
        rows += (f'<tr><td class="tdn">{i}</td><td class="tdl">{slug}</td><td class="tdr">{v:,}</td>'
                 f'<td class="tdr"><b>{c:,}</b></td><td class="tdr" style="color:{col};font-weight:600;">{rate:.1f}%</td></tr>')
    return ('<table><thead><tr><th>#</th><th style="text-align:left;">модель</th><th>просмотры профиля</th>'
            f'<th>клики на партнёра</th><th>конверсия</th></tr></thead><tbody>{rows}</tbody></table>')


def brand_table(views, clicks):
    clk = dict(clicks)
    rows = ""
    for slug, v in views[:15]:
        c = clk.get(slug, 0)
        rows += (f'<tr><td class="tdl"><b>{slug}</b></td><td class="tdr">{v:,}</td><td class="tdr"><b>{c:,}</b></td>'
                 f'<td class="tdr" style="color:#c27c0e;font-weight:600;">{pct(c, v)}</td></tr>')
    return ('<table><thead><tr><th style="text-align:left;">бренд</th><th>просмотры профилей</th>'
            f'<th>клики на партнёра</th><th>конверсия</th></tr></thead><tbody>{rows}</tbody></table>')


def kpi(label, value, sub="", color="#0b0b0b"):
    return (f'<div class="card"><div class="lbl">{label}</div><div class="num" style="color:{color};">{value}</div>'
            f'<div class="sub">{sub}</div></div>')


def main():
    today = datetime.now(TZ).date()
    yd = today - timedelta(days=1)
    d0 = today - timedelta(days=7)
    s = summary(d0, yd, "visitors,visits,pageviews")
    vis = int(num(s.get("visitors")))
    ev = ev_totals(d0, yd)
    E = lambda name: ev.get(name, (0, 0))   # noqa: E731  (events, visitors)

    age_v = E("age_gate_confirmed")[1]
    c_ok, c_no = E("consent_granted")[1], E("consent_denied")[1]
    delays = delay_buckets(d0, yd)

    mv_brand = by("prop:provider_slug", d0, yd, ["event:is:model_viewed"], "events", 30)
    pc_brand = by("prop:provider_slug", d0, yd, ["event:is:provider_clicked"], "events", 30)
    mv_model = by("prop:model_slug", d0, yd, ["event:is:model_viewed"], "events", 200)
    pc_model = by("prop:model_slug", d0, yd, ["event:is:provider_clicked"], "events", 1000)
    pc_top = sorted(pc_model, key=lambda x: -x[1])[:15]
    mv_gender = by("prop:gender", d0, yd, ["event:is:model_viewed"], "events", 10)
    pc_gender = by("prop:gender", d0, yd, ["event:is:provider_clicked"], "events", 10)

    card_surf = by("prop:surface", d0, yd, ["event:is:model_card_clicked"], "events", 30, SURFACE_LABELS)
    card_surf_v = by("prop:surface", d0, yd, ["event:is:model_card_clicked"], "visitors", 30, SURFACE_LABELS)
    out_surf = by("prop:surface", d0, yd, ["event:is:provider_clicked"], "events", 30, SURFACE_LABELS)

    queries = by("prop:query", d0, yd, ["event:is:search_performed"], "visitors", 60)
    tags = by("prop:tag_slug", d0, yd, ["event:is:category_filter_applied"], "visitors", 30)

    sh_ev, sh_v = E("short_opened")
    sh_out = sum(v for k, v in by("prop:surface", d0, yd, ["event:is:provider_clicked", "prop:surface:is:shorts_player"],
                                  "events", 5))
    sh_gender = by("prop:gender", d0, yd, ["event:is:short_opened"], "visitors", 10)

    exits = by("prop:exit_path", d0, yd, ["event:is:page_exited"], "events", 25)
    lang = by("prop:to_locale", d0, yd, ["event:is:language_changed"], "events", 15)
    pv_o, pv_c, pv_p = E("preview_opened"), E("preview_closed"), E("preview_profile_clicked")
    fav = E("favorite_toggled")
    pc_ev, pc_v = E("provider_clicked")

    updated = datetime.now(TZ).strftime("%d.%m.%Y %H:%M МСК")
    gen_conv = ", ".join(f"{g}: {pct(dict(pc_gender).get(g, 0), v)}" for g, v in mv_gender[:4])

    html = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>similarcams — поведение</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}}
body{{background:#f1efe8;color:#0b0b0b;padding:20px 24px;max-width:1100px;margin:0 auto;}}
.hdr{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:20px;flex-wrap:wrap;gap:6px;}} h1{{font-size:16px;font-weight:600;}}
.meta{{font-size:12px;color:#898781;}} a{{color:#2a78d6;}}
.sec{{font-size:11px;font-weight:700;letter-spacing:.09em;text-transform:uppercase;color:#52514e;margin:26px 0 12px;padding-bottom:7px;border-bottom:1.5px solid #d5d4cd;}}
.g4{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:10px;}}
.g2{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:10px;}}
.card{{background:#fff;border-radius:10px;border:.5px solid rgba(11,11,11,.08);padding:14px 16px;margin-bottom:10px;}}
.g4 .card,.g2 .card{{margin-bottom:0;}}
.lbl{{font-size:11px;color:#898781;margin-bottom:3px;}} .num{{font-size:21px;font-weight:600;}}
.sub{{font-size:11px;color:#898781;margin-top:3px;line-height:1.45;}} .cl{{font-size:11px;color:#898781;margin-bottom:8px;}}
.note{{font-size:11px;color:#52514e;background:#f7f6f1;border-radius:7px;padding:8px 10px;margin-top:8px;line-height:1.5;}}
table{{width:100%;border-collapse:collapse;}} th{{padding:0 8px 7px;font-size:10px;font-weight:700;color:#898781;text-align:right;border-bottom:1.5px solid #d5d4cd;}}
.tdl{{padding:5px 8px 5px 0;font-size:11px;border-bottom:.5px solid #eeeee8;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}}
.tdr{{padding:5px 8px;font-size:11px;text-align:right;white-space:nowrap;border-bottom:.5px solid #eeeee8;}}
.tdn{{padding:5px 8px 5px 0;font-size:10px;color:#898781;border-bottom:.5px solid #eeeee8;}}
@media(max-width:900px){{.g4{{grid-template-columns:1fr 1fr;}}}} @media(max-width:640px){{.g2{{grid-template-columns:1fr;}}}}
</style>{gate_script()}</head><body>
<div class="hdr"><h1>similarcams.com · поведение <span style="font-weight:400;color:#898781;">7 дней ({d0:%d.%m} – {yd:%d.%m})</span></h1>
<span class="meta">обновлено: {updated} · <a href="index.html">основной дашборд</a> · <a href="reco.html">RecoDrawer</a> · <a href="compare.html">Сравнения</a> · <a href="pilot.html">Пилот</a></span></div>

<div class="sec">1 · Заглушка 18+ и согласие на cookies</div>
<div class="g4">
  {kpi("Посетители", f"{vis:,}", "все, кто открыл сайт")}
  {kpi("Подтвердили 18+", f"{age_v:,}", f"{pct(age_v, vis)} посетителей", "#1baf7a")}
  {kpi("Не подтвердили (оценка)", f"{max(vis - age_v, 0):,}", f"{pct(max(vis - age_v, 0), vis)} — см. оговорку ниже", "#e24b4a")}
  {kpi("Отказ от GA4", pct(c_no, c_ok + c_no), f"отказ {c_no:,} · согласие {c_ok:,} чел.", "#c27c0e")}
</div>
<div class="g2">
  <div class="card"><div class="cl">Сколько думают перед «мне есть 18»</div>{bars(delays, "#1baf7a")}</div>
  <div class="card"><div class="cl">Как читать</div><div class="note">
    <b>age_gate_confirmed</b> отправляется на <i>следующей</i> загрузке страницы после подтверждения. Кто подтвердил и ушёл,
    не открыв вторую страницу, сюда не попадает, поэтому «не подтвердили» — оценка сверху.<br><br>
    <b>Отказ от GA4</b>: GA4 видит только тех, кто нажал «Принять». Supermetry считает всех.</div></div>
</div>

<div class="sec">2 · Какие модели и бренды конвертируют</div>
<div class="g4">
  {kpi("Просмотры профилей", f"{E('model_viewed')[0]:,}", f"{E('model_viewed')[1]:,} чел.")}
  {kpi("Клики на партнёров", f"{pc_ev:,}", f"{pc_v:,} чел.", "#c27c0e")}
  {kpi("Клик / просмотр профиля", pct(pc_ev, E('model_viewed')[0]), "все клики на партнёров ÷ просмотры профилей")}
  {kpi("Конверсия по полу", "", gen_conv or "нет данных")}
</div>
<div class="card"><div class="cl">Бренды: просмотры профилей → клики на партнёра</div>{brand_table(mv_brand, pc_brand)}</div>
<div class="g2">
  <div class="card"><div class="cl">Топ-40 моделей по просмотрам профиля и их конверсия</div>{model_table(mv_model, pc_model)}
    <div class="sub" style="margin-top:6px;">зелёный ≥ 5% · оранжевый ≥ 2% · серый — смотрят, но не кликают</div></div>
  <div class="card"><div class="cl">Модели с наибольшим числом кликов на партнёра</div>{bars(pc_top, "#c27c0e", 15, width=170)}</div>
</div>

<div class="sec">3 · Какие блоки сайта работают</div>
<div class="g2">
  <div class="card"><div class="cl">Клики по карточкам моделей — по блокам (события)</div>{bars(card_surf, "#2a78d6", 15, width=150)}</div>
  <div class="card"><div class="cl">Клики по карточкам — по блокам (люди)</div>{bars(card_surf_v, "#4a90d9", 15, width=150)}</div>
</div>
<div class="card"><div class="cl">💰 Откуда уходят к партнёрам (provider_clicked → surface)</div>{bars(out_surf, "#c27c0e", 15, width=170)}</div>

<div class="sec">4 · Что ищут на сайте</div>
<div class="g2">
  <div class="card"><div class="cl">Поисковые запросы (люди) · всего {E('search_performed')[0]:,} поисков, {E('search_performed')[1]:,} чел.</div>
    {bars(queries, "#1baf7a", 40, width=170)}</div>
  <div class="card"><div class="cl">Популярные теги-фильтры (люди) · {E('category_filter_applied')[1]:,} чел.</div>
    {bars(tags, "#eda100", 30, width=170)}</div>
</div>

<div class="sec">5 · Шорты</div>
<div class="g4">
  {kpi("Открыто роликов", f"{sh_ev:,}", f"{sh_v:,} чел.")}
  {kpi("Роликов на человека", f"{sh_ev / sh_v:.1f}" if sh_v else "—")}
  {kpi("Клики на партнёра из шортов", f"{sh_out:,}", f"{pct(sh_out, sh_v)} от смотревших", "#c27c0e")}
  <div class="card"><div class="lbl">Кто смотрит (по полу модели)</div>{bars(sh_gender, "#4a90d9", 4, width=60)}</div>
</div>

<div class="sec">6 · Где уходят с сайта</div>
<div class="card"><div class="cl">Страницы, с которых закрыли вкладку или ушли (page_exited → exit_path)</div>{bars(exits, "#888780", 25, width=300)}</div>

<div class="sec">7 · Мелкие функции</div>
<div class="g4">
  {kpi("Превью: открыли", f"{pv_o[0]:,}", f"{pv_o[1]:,} чел. · закрыли {pv_c[0]:,}")}
  {kpi("Из превью в профиль", f"{pv_p[0]:,}", f"{pct(pv_p[0], pv_o[0])} открытий превью")}
  {kpi("Избранное", f"{fav[0]:,}", f"{fav[1]:,} чел.")}
  <div class="card"><div class="lbl">Смена языка → на какой</div>{bars(lang, "#888780", 6, width=50)}</div>
</div>
</body></html>"""
    print(f"✓ {write_page('behavior', html)} [{TRAFFIC}]  visitors={vis}, models={len(mv_model)}, queries={len(queries)}")


if __name__ == "__main__":
    main()

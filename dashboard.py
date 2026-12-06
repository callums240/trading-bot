"""Simple dashboard: one page, three questions.
  1. How is the real paper account doing?
  2. How did each strategy do with its OWN $200?
  3. Are we getting better? (win rate by day)

Reads only files in this repo. Usage: python3 dashboard.py [--no-open]
"""
import html
import json
import re
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
TOURN = ROOT / "state" / "tournament"
OUT = ROOT / "dashboard.html"


def read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def about():
    try:
        src = (ROOT / "tournament" / "strategies.py").read_text()
        return dict(re.findall(r'Strategy\("([^"]+)",\s*"([^"]+)"', src))
    except Exception:
        return {}


def round_trips(d):
    """Completed trades as (day, pnl). Partial sells are merged."""
    rows, open_buys, acc = [], {}, {}
    for t in d.get("trades", []):
        s = t["sym"]
        if t["side"] == "buy":
            open_buys.setdefault(s, t)
        elif s in open_buys:
            a = acc.setdefault(s, {"qty": 0.0, "pnl": 0.0})
            a["qty"] += t["qty"]
            a["pnl"] += t.get("pnl", 0)
            if a["qty"] >= open_buys[s]["qty"] * 0.999:
                open_buys.pop(s)
                acc.pop(s)
                rows.append((t["t"][:10], a["pnl"]))
    return rows


def live_account():
    """Ask the broker directly so the numbers are current. None if offline."""
    try:
        import os
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        from alpaca.trading.client import TradingClient
        tc = TradingClient(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], paper=True)
        a = tc.get_account()
        pos = {p.symbol: {"price": float(p.current_price), "entry": float(p.avg_entry_price),
                          "value": float(p.market_value), "pl": float(p.unrealized_pl)} for p in tc.get_all_positions()}
        return {"equity": float(a.equity), "cash": float(a.cash), "pos": pos}
    except Exception:
        return None


def real_account():
    live = live_account()
    if live:
        held = ", ".join(f"{k} ({v['price'] / v['entry'] - 1:+.1%})" for k, v in live["pos"].items()) or "nothing"
        rehearsal = re.search(r"Real-order profit so far: \*\*\$(-?[\d.]+)\*\*", (ROOT / "REAL.md").read_text()) \
            if (ROOT / "REAL.md").exists() else None
        return {"equity": live["equity"], "start": 200.0, "cash": live["cash"], "holding": held,
                "rehearsal": float(rehearsal.group(1)) if rehearsal else None, "live": live}
    text = ""
    try:
        text = (ROOT / "BRIEFING.md").read_text()
    except Exception:
        pass
    m = re.search(r"Equity \$([\d.,]+) \(started \$([\d.,]+)\), cash \$([\d.,]+)\. Holding: (.+)\.", text)
    rehearsal = re.search(r"Real-order profit so far: \*\*\$(-?[\d.]+)\*\*", (ROOT / "REAL.md").read_text()) \
        if (ROOT / "REAL.md").exists() else None
    if not m:
        return None
    return {"equity": float(m.group(1).replace(",", "")), "start": float(m.group(2).replace(",", "")),
            "cash": float(m.group(3).replace(",", "")), "holding": m.group(4),
            "rehearsal": float(rehearsal.group(1)) if rehearsal else None}


def agent_section(live):
    import json, csv
    try:
        st = json.loads((ROOT / "state" / "agent" / "state.json").read_text())
    except Exception:
        return "<h2>The agent</h2><div class='card mut'>Hasn't run yet.</div>"
    pos, realized = st["pos"]["live"], st["realized"]["live"]
    prices = {k: (live["pos"][k]["price"] if live and k in live["pos"] else v["entry"]) for k, v in pos.items()}
    unreal = sum((prices[k] - v["entry"]) * v["qty"] for k, v in pos.items())
    bal = 50 + realized + unreal
    o = [f"""<h2>The agent: its own $50</h2><div class="card">
<div class="big {cls(bal - 50)}">{money(bal)}</div>
<div>Since it started on {st['start_date']}: <b class="{cls(bal - 50)}">{money(bal - 50, True)}</b>
({money(realized, True)} from finished trades, {money(unreal, True)} on open ones).</div>
<div class="mut">Rule: buy a stock that opens 4%+ down with no company news. Sell at +8%, after 15 trading days, or at the stop-loss.</div></div>"""]
    if pos:
        o.append("<h2>What the agent holds</h2><table><tr><th>Stock</th><th>Bought</th><th>Paid</th><th>Now</th><th>Change</th><th class='hide'>Stop-loss</th></tr>")
        for k, v in pos.items():
            ch = prices[k] / v["entry"] - 1
            stop = v.get("stop")
            hit = stop and prices[k] <= stop
            o.append(f"<tr><td>{k}</td><td>{v['since']}</td><td>{money(v['entry'])}</td><td>{money(prices[k])}</td>"
                     f"<td class='{cls(ch)}'>{ch:+.1%}</td><td class='hide'>{money(stop) if stop else '-'}"
                     f"{' <b class=down>below: sells at next check</b>' if hit else ''}</td></tr>")
        o.append("</table>")
    rows = []
    try:
        rows = [r for r in csv.DictReader((ROOT / "agent" / "journal.csv").open())
                if r["book"] == "live" and r["side"] in ("buy", "sell", "sell-failed", "buy-failed")]
    except Exception:
        pass
    o.append("<h2>The agent's trades</h2>")
    if rows:
        o.append("<table><tr><th>When (ET)</th><th>Stock</th><th>Action</th><th>Amount</th><th>Profit</th></tr>")
        for r in reversed(rows[-15:]):
            pnl = float(r["pnl"]) if r["pnl"] else None
            o.append(f"<tr><td>{r['time_et']}</td><td>{r['ticker']}</td><td>{r['side']}</td><td>{money(float(r['usd'] or 0))}</td>"
                     f"<td class='{cls(pnl or 0)}'>{money(pnl, True) if pnl is not None else '-'}</td></tr>")
        o.append("</table>")
    else:
        o.append("<div class='card mut'>No trades yet.</div>")
    return "\n".join(o)


def money(x, sign=False):
    s = f"{abs(x):,.2f}"
    return ("+" if x > 0 else "-" if x < 0 else "") + "$" + s if sign else "$" + s


def cls(x):
    return "up" if x > 0 else "down" if x < 0 else ""


def build():
    desc = about()
    strategies, by_day = [], {}
    for f in sorted(TOURN.glob("*.json")):
        d = read_json(f)
        if not d:
            continue
        eq = d.get("equity", {})
        days = sorted(eq)
        value = eq[days[-1]] if days else d["start_cash"]
        trips = round_trips(d)
        for day, pnl in trips:
            w = by_day.setdefault(day, [0, 0])
            w[0] += pnl > 0
            w[1] += 1
        strategies.append({"name": f.stem, "value": value, "ret": value / d["start_cash"] - 1,
                           "pnl": value - d["start_cash"], "trades": len(trips),
                           "wins": sum(1 for _, p in trips if p > 0),
                           "holding": ", ".join(d["positions"]) or "cash"})
    strategies.sort(key=lambda s: s["ret"], reverse=True)

    acct = real_account()
    tw = sum(s["wins"] for s in strategies)
    tt = sum(s["trades"] for s in strategies)

    out = ["""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Trading Results</title>
<style>
:root{--bg:#fafafa;--fg:#1a1a1a;--mut:#6b6b6b;--card:#fff;--line:#e3e3e3;--up:#0a7d3c;--down:#c0272d}
@media(prefers-color-scheme:dark){:root{--bg:#121212;--fg:#eee;--mut:#9a9a9a;--card:#1c1c1c;--line:#333;--up:#4cc27a;--down:#f06267}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:860px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px}
p.sub{color:var(--mut);margin:0 0 16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.big{font-size:34px;font-weight:700}.up{color:var(--up)}.down{color:var(--down)}.mut{color:var(--mut)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{padding:8px 10px;text-align:right;border-bottom:1px solid var(--line);font-size:15px}
th:first-child,td:first-child{text-align:left}th{color:var(--mut);font-weight:500;font-size:13px}
tr:last-child td{border-bottom:0}
.bar{display:inline-block;height:10px;background:var(--up);border-radius:3px;vertical-align:middle}
.banner{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--down);border-radius:10px;padding:12px 16px;margin-bottom:16px}
@media(max-width:600px){.hide{display:none}}
</style></head><body><main>
<h1>Trading results</h1>
<p class="sub">Paper money only. Built """ + datetime.now().strftime("%a %d %b %Y, %H:%M") + """.</p>
<div class="banner"><b>Now running: the agent</b> (one strategy, its own $50, paper money). The old tournament ended 27 Nov 2026; its final numbers are further down.</div>
"""]

    if acct:
        pl = acct["equity"] - acct["start"]
        out.append(f"""<h2>The whole paper account (your NVDA, the agent, and leftovers from old tests)</h2><div class="card">
<div class="big {cls(pl)}">{money(acct['equity'])}</div>
<div>Started with {money(acct['start'])}: <b class="{cls(pl)}">{money(pl, True)}</b> ({pl / acct['start']:+.0%}).</div>
<div class="mut">Cash {money(acct['cash'])}. Holding: {html.escape(acct['holding'])}.""")
        if acct["rehearsal"] is not None:
            out.append(f" Options practice trades lost {money(acct['rehearsal'], True)} of that.")
        out.append("</div></div>")

    out.append(agent_section(acct.get("live") if acct else None))
    best, worst = strategies[0], strategies[-1]
    up = sum(1 for s in strategies if s["pnl"] > 0)
    out.append(f"""<h2>Old tournament: each strategy, on its own $200</h2>
<p class="sub">Every row is a separate $200 test. They are not added together. {up} of {len(strategies)} finished above $200.
Win rate overall: {tw}/{tt} trades ({tw / max(tt, 1):.0%}).</p>
<table><tr><th>Strategy</th><th>Now</th><th>Change</th><th>Trades</th><th class="hide">Win rate</th><th class="hide">Holding</th></tr>""")
    for s in strategies:
        wr = f"{s['wins'] / s['trades']:.0%}" if s["trades"] else "-"
        out.append(f"""<tr title="{html.escape(desc.get(s['name'], ''))}"><td>{s['name']}</td><td>{money(s['value'])}</td>
<td class="{cls(s['pnl'])}">{money(s['pnl'], True)} ({s['ret']:+.0%})</td><td>{s['trades']}</td>
<td class="hide">{wr}</td><td class="hide mut">{html.escape(s['holding'][:28])}</td></tr>""")
    out.append("</table>")

    out.append("""<h2>Old tournament: win rate by day</h2>
<p class="sub">Share of finished trades that made money, all strategies together. Bar = win rate.</p>
<table><tr><th>Day</th><th>Wins / trades</th><th>Win rate</th></tr>""")
    for day in sorted(by_day):
        w, n = by_day[day]
        r = w / n
        out.append(f"<tr><td>{day}</td><td>{w} / {n}</td><td><span class='bar' style='width:{r * 100:.0f}px'></span> {r:.0%}</td></tr>")
    out.append("</table></main></body></html>")
    return "".join(out)


def main():
    OUT.write_text(build())
    print(f"Wrote {OUT}")
    if "--no-open" not in sys.argv:
        webbrowser.open(OUT.as_uri())


if __name__ == "__main__":
    main()

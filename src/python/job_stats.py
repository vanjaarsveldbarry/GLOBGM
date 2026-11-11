import csv
import subprocess
import sys
from datetime import datetime
from html import escape
from pathlib import Path


def seconds(t):
    if not t:
        return 0.0
    days, _, t = t.rpartition("-")
    parts = [float(p) for p in t.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    return int(days or 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def gib(m):
    if not m:
        return 0.0
    scale = {"K": 1 / 2**20, "M": 1 / 2**10, "G": 1.0, "T": 2**10}
    return float(m[:-1]) * scale[m[-1]] if m[-1] in scale else float(m) / 2**30


logs = Path(sys.argv[1] if len(sys.argv) > 1 else "logs")
with open(logs / "trace.tsv") as f:
    tasks = [r for r in csv.DictReader(f, delimiter="\t") if r["native_id"].isdigit()]

fields = "JobID,JobName,NNodes,AllocCPUS,Elapsed,TotalCPU,MaxRSS,MaxRSSNode,ReqMem,State,ExitCode,Submit,Start,End"
out = subprocess.run(
    ["sacct", "-P", "-n", "-j", ",".join(t["native_id"] for t in tasks), f"--format={fields}"],
    capture_output=True, text=True, check=True).stdout

jobs = {}
for line in out.splitlines():
    r = dict(zip(fields.split(","), line.split("|")))
    jid, _, step = r["JobID"].partition(".")
    j = jobs.setdefault(jid, {"rss": 0.0, "node": ""})
    if not step:
        j.update(r)
    elif gib(r["MaxRSS"]) > j["rss"]:
        j["rss"], j["node"] = gib(r["MaxRSS"]), r["MaxRSSNode"]

cols = ["name", "status", "job_id", "state", "exit", "nodes", "alloc_cpus", "elapsed",
        "cpu_hours", "cores_used", "cpu_eff_pct", "max_rss_node_gib", "max_rss_node", "req_mem"]
rows = []
spans = []
for t in tasks:
    j = jobs.get(t["native_id"])
    if j is None or "Elapsed" not in j or not j["JobName"].startswith(t["name"].split(" ")[0].replace(":", ".") + "."):
        rows.append([t["name"], t["status"], t["native_id"]] + ["NA"] * (len(cols) - 3))
        continue
    el, cpu, n = seconds(j["Elapsed"]), seconds(j["TotalCPU"]), int(j["AllocCPUS"])
    rows.append([t["name"], t["status"], t["native_id"], j["State"], j["ExitCode"], j["NNodes"], n,
                 j["Elapsed"], f"{cpu / 3600:.2f}", f"{cpu / el:.1f}" if el else "NA",
                 f"{100 * cpu / (el * n):.1f}" if el and n else "NA",
                 f"{j['rss']:.1f}", j["node"], j["ReqMem"]])
    if j["Start"][:1].isdigit():
        spans.append((t["name"], t["name"].split(" ")[0].split(":")[-1], datetime.fromisoformat(j["Submit"]),
                      datetime.fromisoformat(j["Start"]),
                      datetime.fromisoformat(j["End"]) if j["End"][:1].isdigit() else datetime.now(),
                      j["NNodes"], j["State"]))

with open(logs / "job_stats.tsv", "w", newline="") as f:
    w = csv.writer(f, delimiter="\t")
    w.writerow(cols)
    w.writerows(rows)

ok = [r for r in rows if r[6] != "NA"]
cpu_h = sum(float(r[8]) for r in ok)
alloc_h = sum(r[6] * seconds(r[7]) / 3600 for r in ok)
cards = [("Tasks", f"{len(rows)}"), ("Slurm jobs", f"{len(ok)}"), ("CPU hours used", f"{cpu_h:,.1f}"),
         ("Core hours allocated", f"{alloc_h:,.1f}"),
         ("Overall CPU efficiency", f"{100 * cpu_h / alloc_h:.1f}%" if alloc_h else "NA"),
         ("Highest peak memory / node", f"{max((float(r[11]) for r in ok), default=0):.1f} GiB")]
trs = []
for r in rows:
    if r[6] == "NA":
        trs.append(f"<tr class='na'><td>{escape(r[0])}</td><td><span class='badge'>{escape(r[1])}</span></td>"
                   f"<td>{r[2]}</td><td colspan='9'>local task, no Slurm accounting</td></tr>")
        continue
    eff = float(r[10]) if r[10] != "NA" else 0.0
    req = gib(r[13].rstrip("nc")) / int(r[5])
    mem = 100 * float(r[11]) / req if req else 0.0
    trs.append(
        f"<tr><td>{escape(r[0])}</td><td><span class='badge {r[1].lower()}'>{escape(r[1])}</span></td>"
        f"<td>{r[2]}</td><td class='{'' if r[3] == 'COMPLETED' else 'bad'}'>{escape(r[3])} {escape(r[4])}</td>"
        f"<td class='n'>{r[5]}</td><td class='n'>{r[6]}</td><td class='n'>{r[7]}</td><td class='n'>{r[8]}</td>"
        f"<td class='n'>{r[9]}</td>"
        f"<td><div class='bar'><i style='width:{min(eff, 100):.1f}%'></i></div><span>{r[10]}%</span></td>"
        f"<td class='n'>{r[11]} GiB <small>{escape(r[12])}</small></td>"
        f"<td><div class='bar mem{' hot' if mem > 90 else ''}'><i style='width:{min(mem, 100):.1f}%'></i></div>"
        f"<span>{mem:.0f}% of {req:.0f} GiB</span></td></tr>")

spans.sort(key=lambda s: (s[3], s[0]))
svg = ""
if spans:
    t0 = min(s[2] for s in spans)
    total = max((max(s[4] for s in spans) - t0).total_seconds() / 60, 1)
    step = next((m for m in (1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 720, 1440) if total / m <= 12), 2880)
    lw, pw, rh, top = 230, 900, 22, 28
    x = lambda d: lw + pw * (d - t0).total_seconds() / 60 / total
    palette = ["#2f6fdb", "#1f9d6b", "#d98a1c", "#8a5cd1", "#d2462f", "#1aa3b5", "#c2459b", "#7a8a2a"]
    color = {}
    for s in spans:
        color.setdefault(s[1], palette[len(color) % len(palette)])
    h = top + rh * len(spans) + 8
    parts = [f"<svg class='tl' width='{lw + pw + 20}' height='{h}' viewBox='0 0 {lw + pw + 20} {h}'>"]
    for k in range(int(total // step) + 1):
        px = lw + pw * k * step / total
        parts.append(f"<line x1='{px:.1f}' x2='{px:.1f}' y1='{top - 6}' y2='{h - 8}' class='grid'/>"
                     f"<text x='{px:.1f}' y='{top - 12}' class='tick'>{k * step if step < 60 else f'{k * step / 60:g}h'}"
                     f"{'' if step >= 60 else ' min'}</text>")
    for i, (name, proc, sub, sta, end, nodes, state) in enumerate(spans):
        y = top + i * rh
        tip = (f"{name}\nqueued {sub:%H:%M:%S}, started {sta:%H:%M:%S}, ended {end:%H:%M:%S}\n"
               f"wait {(sta - sub).total_seconds() / 60:.1f} min, run {(end - sta).total_seconds() / 60:.1f} min, "
               f"{nodes} node(s), {state}")
        parts.append(
            f"<g><title>{escape(tip)}</title>"
            f"<text x='{lw - 10}' y='{y + rh / 2 + 4}' class='lbl'>{escape(name)}</text>"
            f"<rect x='{x(sub):.1f}' y='{y + 9}' width='{max(x(sta) - x(sub), 0):.1f}' height='4' rx='2' "
            f"fill='{color[proc]}' opacity='0.35'/>"
            f"<rect x='{x(sta):.1f}' y='{y + 4}' width='{max(x(end) - x(sta), 2):.1f}' height='{rh - 8}' rx='3' "
            f"fill='{color[proc]}'{' stroke=\"var(--hot)\" stroke-width=\"2\"' if state != 'COMPLETED' else ''}/></g>")
    parts.append("</svg>")
    legend = "".join(f"<span><i style='background:{c}'></i>{escape(p)}</span>" for p, c in color.items())
    svg = (f"<h2>Timeline</h2><p class='sub'>Minutes since the first submission. Thin bar: waiting in the queue; "
           f"thick bar: running. Hover a row for details.</p><div class='legend'>{legend}</div>"
           f"<div class='wrap tlwrap'>{''.join(parts)}</div>")

html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Job stats</title>
<style>
:root {{ --bg:#f7f7f5; --card:#fff; --fg:#1d1d1f; --mute:#6b6b70; --line:#e4e4e0; --cpu:#2f6fdb; --mem:#1f9d6b; --hot:#d2462f; --badge:#ececea; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#16171a; --card:#1f2024; --fg:#ececec; --mute:#9a9aa2; --line:#2e2f35; --cpu:#6b9cff; --mem:#4cc995; --hot:#ff7a62; --badge:#2c2d33; }} }}
body {{ margin:0; padding:32px 24px; background:var(--bg); color:var(--fg); font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:1400px; margin:0 auto; }}
h1 {{ font-size:22px; margin:0 0 4px; }}
p.sub {{ color:var(--mute); margin:0 0 24px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-bottom:24px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }}
.card b {{ display:block; font-size:22px; font-variant-numeric:tabular-nums; }}
.card span {{ color:var(--mute); font-size:12px; }}
.wrap {{ overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:10px; }}
table {{ border-collapse:collapse; width:100%; font-variant-numeric:tabular-nums; }}
th, td {{ padding:8px 12px; border-bottom:1px solid var(--line); text-align:left; white-space:nowrap; }}
th {{ font-size:12px; color:var(--mute); font-weight:600; position:sticky; top:0; background:var(--card); }}
tr:last-child td {{ border-bottom:0; }}
td.n {{ text-align:right; }}
td small {{ color:var(--mute); }}
tr.na td {{ color:var(--mute); }}
.bad {{ color:var(--hot); font-weight:600; }}
.badge {{ background:var(--badge); border-radius:99px; padding:2px 8px; font-size:12px; }}
.bar {{ display:inline-block; vertical-align:middle; width:90px; height:8px; border-radius:4px; background:var(--line); overflow:hidden; margin-right:8px; }}
.bar i {{ display:block; height:100%; background:var(--cpu); }}
.bar.mem i {{ background:var(--mem); }}
.bar.hot i {{ background:var(--hot); }}
footer {{ color:var(--mute); font-size:12px; margin-top:16px; }}
h2 {{ font-size:17px; margin:28px 0 4px; }}
.legend {{ display:flex; flex-wrap:wrap; gap:14px; margin-bottom:10px; color:var(--mute); font-size:12px; }}
.legend i {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:-1px; }}
.tlwrap {{ padding:8px 0; }}
.tl .grid {{ stroke:var(--line); }}
.tl .tick {{ fill:var(--mute); font-size:11px; text-anchor:middle; }}
.tl .lbl {{ fill:var(--fg); font-size:12px; text-anchor:end; }}
.tl g:hover .lbl {{ font-weight:600; }}
</style></head><body><main>
<h1>Job stats</h1>
<p class="sub">{escape(str(logs.resolve().parent))} &middot; generated {datetime.now():%Y-%m-%d %H:%M}</p>
<div class="cards">{"".join(f"<div class='card'><b>{v}</b><span>{k}</span></div>" for k, v in cards)}</div>
{svg}
<h2>Jobs</h2>
<div class="wrap"><table>
<tr><th>Task</th><th>Status</th><th>Job</th><th>Slurm state</th><th>Nodes</th><th>CPUs</th><th>Elapsed</th>
<th>CPU h</th><th>Cores used</th><th>CPU efficiency</th><th>Peak mem / node</th><th>Mem vs request / node</th></tr>
{"".join(trs)}
</table></div>
<footer>Source: sacct (PSS-based MaxRSS, sampled every 30 s). CPU efficiency = TotalCPU / (Elapsed &times; AllocCPUS).</footer>
</main></body></html>
"""
(logs / "job_stats.html").write_text(html)

width = [max(len(str(x)) for x in c) for c in zip(cols, *rows)]
for r in [cols, *rows]:
    print("  ".join(str(x).ljust(w) for x, w in zip(r, width)))

#!/usr/bin/env python3
"""
Builds the M365 Plans site (docs/index.html) from Microsoft's
official licensing reference CSV. Standard library only.

  python tools/build.py                 # download from Microsoft, build, update snapshot/changelog
  python tools/build.py --csv file.csv  # build from a local copy (testing)
"""
import argparse, csv, hashlib, html, io, json, re, sys, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
SNAPSHOT = ROOT / "data" / "snapshot.json"
CHANGELOG = ROOT / "data" / "changelog.json"
OUT = ROOT / "docs" / "index.html"
RIYADH = timezone(timedelta(hours=3))
CHANGELOG_KEEP = 300
E = html.escape
warnings = []


# ----------------------------------------------------------------- data ----

def assert_microsoft(url):
    host = (urlparse(url).hostname or "").lower()
    if not (host == "microsoft.com" or host.endswith(".microsoft.com")):
        sys.exit(f"Refusing non-Microsoft source: {url}")


def fetch_csv(local_path=None):
    if local_path:
        raw, last_mod = Path(local_path).read_bytes(), "local file"
    else:
        url = CONFIG["source"]["csv_url"]
        assert_microsoft(url)
        assert_microsoft(CONFIG["source"]["learn_url"])
        req = urllib.request.Request(url, headers={"User-Agent": "M365-Plans_ByGoldenBoy/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            assert_microsoft(r.geturl())          # also guard against redirects off microsoft.com
            raw, last_mod = r.read(), r.headers.get("Last-Modified", "unknown")
    text = raw.decode("utf-8-sig", errors="replace").replace("???", "")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "Service_Plan_Id" not in rows[0]:
        sys.exit("Licensing CSV format changed or download failed: 'Service_Plan_Id' column missing.")
    return rows, last_mod, hashlib.sha256(raw).hexdigest()


def categorize(view, plan):
    text = f"{plan['name']} | {plan['friendly']}"
    for cat, pattern in view["categories"].items():
        if re.search(pattern, text, re.I):
            return cat
    return None


def views():
    """Each view = one matrix tab. 'security' comes from the top-level config keys."""
    out = [{"id": "security", "title": "Security", "heading": "Security Matrix",
            "intro": CONFIG.get("security_intro", ""), "columns": CONFIG["columns"],
            "categories": CONFIG["categories"], "addon_only": set(CONFIG.get("addon_only_columns", []))}]
    for v in CONFIG.get("extra_views", []):
        out.append({**v, "addon_only": set(v.get("addon_only_columns", []))})
    return out


STALE_NAME = re.compile(r"^(RETIRED|DO NOT USE)\b", re.I)


def build_index(rows):
    skus, plans = {}, {}
    for r in rows:
        sid = (r.get("String_Id") or "").strip()
        pid = (r.get("Service_Plan_Id") or "").strip().lower()
        if not sid or not pid:
            continue
        sku = skus.setdefault(sid, {"id": sid, "name": (r.get("Product_Display_Name") or "").strip(), "all": set()})
        name = (r.get("Service_Plan_Name") or "").strip()
        friendly = (r.get("Service_Plans_Included_Friendly_Names") or "").strip() or name
        if pid not in plans:
            plans[pid] = {"id": pid, "name": name, "friendly": friendly}
        elif STALE_NAME.match(plans[pid]["friendly"]) and not STALE_NAME.match(friendly):
            plans[pid]["friendly"] = friendly   # same plan listed under several SKUs: prefer the current name
        sku["all"].add(pid)
    return skus, plans


def resolve(skus, selector):
    if selector.startswith("re:"):
        hits = [s for s in skus.values() if re.search(selector[3:], s["name"], re.I)]
        if not hits:
            return None
        if len(hits) > 1:
            warnings.append(f"Selector '{selector}' matched {len(hits)} SKUs ({', '.join(h['id'] for h in hits)}); using the shortest name.")
        return min(hits, key=lambda s: len(s["name"]))
    return skus.get(selector)


def resolve_columns(view, skus, plans):
    cols = {}
    for label, selectors in view["columns"].items():
        members = [resolve(skus, s) for s in selectors]
        if not all(members):
            missing = [re.sub(r"[\^$()?]", "", s[3:]) if s.startswith("re:") else s
                       for s, m in zip(selectors, members) if not m]
            warnings.append(f"{view['title']} — column '{label}' is hidden: Microsoft has not yet published {', '.join(missing)} in the official CSV. It will appear automatically once published.")
            continue
        all_ids = set().union(*(m["all"] for m in members))
        cols[label] = {"skus": members, "plans": {p for p in all_ids if view["cat"].get(p)}}
    return cols


def tracked_plans(sku, relevant):
    return {p for p in sku["all"] if p in relevant}


def detect_changes(skus, plans, tracked, relevant, prev):
    if prev is None:
        return []
    today = datetime.now(RIYADH).strftime("%Y-%m-%d")
    out = []
    for sid, sku in tracked.items():
        if sid not in prev:
            continue
        old, new = set(prev[sid]), tracked_plans(sku, relevant)
        for pid in sorted(new - old):
            out.append({"date": today, "type": "added", "sku": sku["name"], "detail": plans[pid]["friendly"]})
        for pid in sorted(old - new):
            name = plans[pid]["friendly"] if pid in plans else pid
            out.append({"date": today, "type": "removed", "sku": sku["name"], "detail": name})
    watch = CONFIG["watch_new_sku_regex"]
    for sid, sku in skus.items():
        if sid not in prev and re.search(watch, sku["name"], re.I):
            n = len(tracked_plans(sku, relevant))
            out.append({"date": today, "type": "new_sku", "sku": sku["name"], "detail": f"String_Id: {sid} — {n} security/AI plans"})
    for sid in prev:
        if sid not in skus and re.search(watch, sid, re.I):
            out.append({"date": today, "type": "retired_sku", "sku": sid, "detail": "No longer listed in Microsoft's CSV"})
    return out


# ----------------------------------------------------------------- html ----

CSS = """
:root{--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--bg:#f8fafc;--card:#fff;--brand:#0b5cad;--ok:#0a7d32;--warn:#b45309;--diff:#fffbeb;--cat:#eef2f7}
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",Tahoma,Arial,sans-serif;color:var(--ink);background:var(--bg);line-height:1.55}
.wrap{max-width:1500px;margin:0 auto;padding:28px 22px 60px}
header h1{margin:0 0 6px;font-size:26px;letter-spacing:-.2px}
header p{margin:0;color:var(--muted)}
.meta{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0 22px}
.chip{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:13px;color:var(--muted)}
.chip b{color:var(--ink);font-weight:600}
.chip a{color:var(--brand);text-decoration:none}
section{margin:0 0 22px}
h2{font-size:17px;margin:0 0 10px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.legend{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.legend > div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:13px}
.legend b{display:inline-block;min-width:44px;color:var(--brand);font-size:14px}
.changes li{margin:4px 0;font-size:14px}
.tag{display:inline-block;font-size:11px;font-weight:700;border-radius:6px;padding:1px 7px;margin-inline-end:6px}
.t-added{background:#dcfce7;color:#166534}.t-removed{background:#fee2e2;color:#991b1b}
.t-new_sku{background:#dbeafe;color:#1e40af}.t-retired_sku{background:#f1f5f9;color:#475569}
.warn{background:#fffbeb;border:1px solid #fcd34d;color:#78350f;border-radius:10px;padding:10px 14px;font-size:13px}
.controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 12px}
.controls input[type=search],.controls select{border:1px solid var(--line);border-radius:8px;padding:8px 10px;font:inherit;font-size:14px;background:#fff;min-width:240px}
.controls label{font-size:14px;display:flex;gap:6px;align-items:center;cursor:pointer}
.count{color:var(--muted);font-size:13px;margin-left:auto}
.tablebox{overflow:auto;border:1px solid var(--line);border-radius:12px;background:#fff;max-height:78vh}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;vertical-align:top}
thead th{text-align:left;position:sticky;top:0;background:#0f172a;color:#fff;font-weight:600;z-index:2;white-space:nowrap}
thead th.lic{text-align:center}
thead th small{display:block;font-weight:400;opacity:.7;font-size:11px}
td.plan{min-width:230px}
td.plan b{display:block}
td.plan code{color:var(--muted);font-size:11px}
td.desc{min-width:320px;max-width:430px;line-height:1.6}
.legend .name{font-size:13px}.legend .desc{color:var(--muted);font-size:13px;margin-top:3px}
td.mark{text-align:center;font-size:16px;width:92px}
.yes{color:var(--ok);font-weight:700}.no{color:#cbd5e1}
tr.cat td{background:var(--cat);font-weight:700;text-align:left}
thead th.add{background:#0f172a}
details summary{cursor:pointer;font-weight:600}
footer{color:var(--muted);font-size:12px;margin-top:26px}
.tabs{display:flex;gap:6px;margin:0 0 14px;border-bottom:1px solid var(--line)}
.tabs button{font:inherit;font-size:14px;font-weight:600;background:none;border:0;border-bottom:3px solid transparent;padding:8px 14px;color:var(--muted);cursor:pointer}
.tabs button.on{color:var(--brand);border-bottom-color:var(--brand)}
.intro{color:var(--muted);font-size:13px;margin:0 0 12px;max-width:1000px}
"""

JS = """
// Draw one outline around each group of adjacent included (tick) cells, per category, on visible rows only.
const EDGE='#dc2626';
function outline(box){
  box.querySelectorAll('tbody').forEach(tb=>{
    const rows=[...tb.querySelectorAll('tr.row')].filter(r=>!r.hidden).map(r=>[...r.querySelectorAll('td.mark')]);
    const yes=(i,j)=>i>=0&&i<rows.length&&j>=0&&j<rows[i].length&&rows[i][j].dataset.on==='1';
    rows.forEach((cells,i)=>cells.forEach((td,j)=>{
      if(!yes(i,j)){td.style.boxShadow='';return}
      const s=[];
      if(!yes(i-1,j))s.push('inset 0 2px 0 '+EDGE);
      if(!yes(i+1,j))s.push('inset 0 -2px 0 '+EDGE);
      if(!yes(i,j-1))s.push('inset 2px 0 0 '+EDGE);
      if(!yes(i,j+1))s.push('inset -2px 0 0 '+EDGE);
      td.style.boxShadow=s.join(',');
    }));
  });
}
function wire(box){
  const q=box.querySelector('.q'),diff=box.querySelector('.diff'),cat=box.querySelector('.cat'),cnt=box.querySelector('.count');
  function apply(){
    const term=q.value.trim().toLowerCase();let shown=0;
    box.querySelectorAll('tbody').forEach(tb=>{
      const okCat=!cat.value||tb.dataset.cat===cat.value;let any=false;
      tb.querySelectorAll('tr.row').forEach(tr=>{
        const v=okCat&&(!diff.checked||tr.classList.contains('diff'))&&(!term||tr.dataset.text.includes(term));
        tr.hidden=!v;if(v){any=true;shown++}
      });
      tb.querySelector('tr.cat').hidden=!any;
    });
    cnt.textContent=shown+' service plans';
    outline(box);
  }
  [q,diff,cat].forEach(el=>el.addEventListener('input',apply));apply();
}
document.querySelectorAll('.view').forEach(wire);
const tabs=document.querySelectorAll('.tabs button');
function show(id){
  document.querySelectorAll('.view').forEach(v=>v.hidden=v.id!==id);
  tabs.forEach(b=>b.classList.toggle('on',b.dataset.view===id));
}
tabs.forEach(b=>b.addEventListener('click',()=>{show(b.dataset.view);history.replaceState(null,'','#'+b.dataset.view)}));
show((location.hash||'').slice(1)&&document.getElementById(location.hash.slice(1))?location.hash.slice(1):tabs[0].dataset.view);
"""

FOOTER = """Red outlines group neighbouring licenses that share the same plan. "Differences only" hides plans that are included in every license in the table (standalone add-on columns are excluded from this check). The comparison is at service-plan level based on Microsoft's official data; SKUs Microsoft has not yet published in the CSV are not shown. Columns with "+" are a base license plus one or more add-ons, calculated as the union of their plans."""


TYPE_LABEL = {"added": "Added", "removed": "Removed", "new_sku": "New SKU", "retired_sku": "Retired SKU"}


def render_view(view, plans, cols, descs):
    p = []
    a = p.append
    cats = list(view["categories"].keys())
    addon_only = view["addon_only"]
    all_ids = set().union(*(c["plans"] for c in cols.values())) if cols else set()
    a(f'<div class="view" id="{view["id"]}"><h2>{E(view["heading"])}</h2>')
    if view.get("intro"):
        a(f'<p class="intro">{E(view["intro"])}</p>')
    a('<div class="controls"><input type="search" class="q" placeholder="Search plan or feature…">')
    a('<select class="cat"><option value="">All categories</option>' + "".join(f'<option value="{E(c)}">{E(c)}</option>' for c in cats) + "</select>")
    a('<label><input type="checkbox" class="diff"> Differences only</label><span class="count"></span></div>')
    a('<div class="tablebox"><table><thead><tr><th>Service plan</th><th>What it includes</th>')
    for label, c in cols.items():
        tag = " add" if label in addon_only else ""
        a(f'<th class="lic{tag}">{E(label)}<small>{len(c["plans"])} plans</small></th>')
    a("</tr></thead>")
    span = len(cols) + 2
    for cat in cats:
        ids = sorted((i for i in all_ids if view["cat"].get(i) == cat), key=lambda i: plans[i]["friendly"].lower())
        if not ids:
            continue
        a(f'<tbody data-cat="{E(cat)}"><tr class="cat"><td colspan="{span}">{E(cat)}</td></tr>')
        for i in ids:
            pl = plans[i]
            hits = [i in c["plans"] for c in cols.values()]
            base_hits = [i in c["plans"] for l, c in cols.items() if l not in addon_only]
            desc = descs.get(pl["name"], "—")
            klass = "row common" if all(base_hits) else "row diff"
            text = f"{pl['friendly']} {pl['name']} {desc}".lower()
            a(f'<tr class="{klass}" data-text="{E(text)}"><td class="plan"><b>{E(pl["friendly"])}</b><code>{E(pl["name"])}</code></td><td class="desc">{E(desc)}</td>')
            a("".join(f'<td class="mark" data-on="1"><span class=yes>&#10004;</span></td>' if h else '<td class="mark"><span class=no>&mdash;</span></td>' for h in hits))
            a("</tr>")
        a("</tbody>")
    a("</table></div></div>")
    return "".join(p)


def render(view_list, plans, all_cols, changelog, last_mod):
    now = datetime.now(RIYADH).strftime("%Y-%m-%d %H:%M")
    src = CONFIG["source"]
    descs = CONFIG["descriptions"]
    p = []
    a = p.append
    a(f"""<!DOCTYPE html><html lang="en" dir="ltr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>M365 Plans</title><style>{CSS}</style></head><body><div class="wrap">
<header><h1>M365 Plans</h1>
<p>M365 Comparison Plans</p></header>
<div class="meta">
<span class="chip">Source: <a href="{E(src['learn_url'])}" target="_blank" rel="noopener">Microsoft Learn — Product names and service plan identifiers for licensing</a></span>
<span class="chip">Last modified by Microsoft: <b>{E(last_mod)}</b></span>
<span class="chip">Last checked: <b>{now}</b> (Riyadh time, UTC+3)</span>
</div>""")

    if warnings:
        a('<section><div class="warn"><b>Notes</b><ul>' + "".join(f"<li>{E(w)}</li>" for w in warnings) + "</ul></div></section>")

    a('<section><h2>Recent changes</h2><div class="panel">')
    recent = changelog[:15]
    if not changelog:
        a('<p style="margin:0;color:var(--muted)">No changes recorded yet. The first run is the baseline; changes are logged from the next run on.</p>')
    else:
        a('<ul class="changes" style="margin:0;padding-inline-start:18px">')
        for c in recent:
            a(f"<li><span class='tag t-{c['type']}'>{TYPE_LABEL.get(c['type'], c['type'])}</span>{E(c['date'])} · <b>{E(c['sku'])}</b> · {E(c['detail'])}</li>")
        a("</ul>")
        if len(changelog) > len(recent):
            a(f"<details style='margin-top:10px'><summary>Full history ({len(changelog)})</summary><ul class='changes'>")
            for c in changelog[len(recent):]:
                a(f"<li><span class='tag t-{c['type']}'>{TYPE_LABEL.get(c['type'], c['type'])}</span>{E(c['date'])} · <b>{E(c['sku'])}</b> · {E(c['detail'])}</li>")
            a("</ul></details>")
    a("</div></section>")

    a('<section><h2>Abbreviations</h2><div class="legend">')
    for k, v in CONFIG["legend"].items():
        name, _, desc = v.partition(" - ")
        a(f'<div><div class="name"><b>{E(k)}</b> {E(name)}</div><div class="desc">{E(desc)}</div></div>')
    a("</div></section>")

    a('<section class="matrix"><div class="tabs">')
    for v in view_list:
        a(f'<button type="button" data-view="{v["id"]}">{E(v["title"])}</button>')
    a("</div>")
    for v in view_list:
        a(render_view(v, plans, all_cols[v["id"]], descs))
    a("</section>")
    a(f"""<footer>{E(FOOTER)}</footer>
</div><script>{JS}</script></body></html>""")
    return "".join(p)


# ----------------------------------------------------------------- main ----

SNAPSHOT_VERSION = 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="build from a local CSV instead of downloading")
    args = ap.parse_args()

    rows, last_mod, digest = fetch_csv(args.csv)
    skus, plans = build_index(rows)

    view_list = views()
    all_cols, relevant, tracked = {}, set(), {}
    for v in view_list:
        v["cat"] = {pid: c for pid, pl in plans.items() if (c := categorize(v, pl))}
        relevant |= set(v["cat"])
        all_cols[v["id"]] = resolve_columns(v, skus, plans)
        for c in all_cols[v["id"]].values():
            for m in c["skus"]:
                tracked[m["id"]] = m
    if not all_cols["security"]:
        sys.exit("No security columns could be resolved; refusing to publish an empty matrix.")

    prev = None
    if SNAPSHOT.exists():
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        if snap.get("version") == SNAPSHOT_VERSION:   # older snapshots tracked fewer plans: re-baseline silently
            prev = snap["skus"]
    changelog = json.loads(CHANGELOG.read_text(encoding="utf-8")) if CHANGELOG.exists() else []
    changes = detect_changes(skus, plans, tracked, relevant, prev)
    changelog = (changes + changelog)[:CHANGELOG_KEEP]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(view_list, plans, all_cols, changelog, last_mod), encoding="utf-8")
    CHANGELOG.write_text(json.dumps(changelog, ensure_ascii=False, indent=1), encoding="utf-8")
    SNAPSHOT.write_text(json.dumps({"version": SNAPSHOT_VERSION, "csv_sha256": digest, "last_modified": last_mod,
                                    "skus": {k: sorted(tracked_plans(v, relevant)) for k, v in sorted(skus.items())}},
                                   separators=(",", ":")), encoding="utf-8")
    cols_n = sum(len(c) for c in all_cols.values())
    print(f"Built {OUT} — {len(view_list)} views, {cols_n} columns, {len(changes)} change(s), {len(warnings)} warning(s).")


if __name__ == "__main__":
    main()

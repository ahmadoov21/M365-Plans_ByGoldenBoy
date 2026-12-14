#!/usr/bin/env python3
"""
Builds the M365 Security Licensing Matrix site (docs/index.html) from Microsoft's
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
        req = urllib.request.Request(url, headers={"User-Agent": "m365-security-matrix/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            assert_microsoft(r.geturl())          # also guard against redirects off microsoft.com
            raw, last_mod = r.read(), r.headers.get("Last-Modified", "unknown")
    text = raw.decode("utf-8-sig", errors="replace").replace("???", "")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "Service_Plan_Id" not in rows[0]:
        sys.exit("Licensing CSV format changed or download failed: 'Service_Plan_Id' column missing.")
    return rows, last_mod, hashlib.sha256(raw).hexdigest()


def categorize(text):
    for cat, pattern in CONFIG["categories"].items():
        if re.search(pattern, text, re.I):
            return cat
    return None


def build_index(rows):
    skus, plans = {}, {}
    for r in rows:
        sid = (r.get("String_Id") or "").strip()
        pid = (r.get("Service_Plan_Id") or "").strip().lower()
        if not sid or not pid:
            continue
        sku = skus.setdefault(sid, {"id": sid, "name": (r.get("Product_Display_Name") or "").strip(), "plans": set()})
        if pid not in plans:
            name = (r.get("Service_Plan_Name") or "").strip()
            friendly = (r.get("Service_Plans_Included_Friendly_Names") or "").strip()
            plans[pid] = {"id": pid, "name": name, "friendly": friendly or name, "cat": categorize(f"{name} | {friendly}")}
        if plans[pid]["cat"]:
            sku["plans"].add(pid)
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


def resolve_columns(skus):
    cols = {}
    for label, selectors in CONFIG["columns"].items():
        members = [resolve(skus, s) for s in selectors]
        if not all(members):
            missing = [re.sub(r"[\^$()?]", "", s[3:]) if s.startswith("re:") else s
                       for s, m in zip(selectors, members) if not m]
            warnings.append(f"العمود '{label}' مخفي: Microsoft لسا ما نشرت {', '.join(missing)} بالـ CSV الرسمي. رح يطلع لحالو أول ما تنشره.")
            continue
        plans = set().union(*(m["plans"] for m in members))
        cols[label] = {"skus": members, "plans": plans}
    return cols


def detect_changes(skus, plans, cols, prev):
    if prev is None:
        return []
    today = datetime.now(RIYADH).strftime("%Y-%m-%d")
    out = []
    tracked = {m["id"]: m for c in cols.values() for m in c["skus"]}
    for sid, sku in tracked.items():
        if sid not in prev:
            continue
        old = set(prev[sid])
        for pid in sorted(sku["plans"] - old):
            out.append({"date": today, "type": "added", "sku": sku["name"], "detail": plans[pid]["friendly"]})
        for pid in sorted(old - sku["plans"]):
            name = plans[pid]["friendly"] if pid in plans else pid
            out.append({"date": today, "type": "removed", "sku": sku["name"], "detail": name})
    watch = CONFIG["watch_new_sku_regex"]
    for sid, sku in skus.items():
        if sid not in prev and re.search(watch, sku["name"], re.I):
            out.append({"date": today, "type": "new_sku", "sku": sku["name"],
                        "detail": f"String_Id: {sid} — {len(sku['plans'])} security plans"})
    for sid in prev:
        if sid not in skus and re.search(watch, sid, re.I):
            out.append({"date": today, "type": "retired_sku", "sku": sid, "detail": "No longer listed in Microsoft's CSV"})
    return out


# ----------------------------------------------------------------- html ----

CSS = """
:root{--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--bg:#f8fafc;--card:#fff;--brand:#0b5cad;--ok:#0a7d32;--warn:#b45309;--diff:#fffbeb;--cat:#eef2f7}
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",Tahoma,"Noto Sans Arabic",Arial,sans-serif;color:var(--ink);background:var(--bg);line-height:1.55}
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
thead th{position:sticky;top:0;background:#0f172a;color:#fff;font-weight:600;z-index:2;white-space:nowrap}
thead th.lic{text-align:center}
thead th small{display:block;font-weight:400;opacity:.7;font-size:11px}
td.plan{direction:ltr;text-align:left;min-width:230px}
td.plan b{display:block}
td.plan code{color:var(--muted);font-size:11px}
td.desc{min-width:320px;max-width:430px;text-align:right;line-height:1.7}
.matrix{text-align:left}.matrix th{text-align:left}th.ar-h{text-align:right}
.legend .en{font-size:13px}.legend .ar{color:var(--muted);font-size:13px;margin-top:3px}
bdi{unicode-bidi:isolate}
td.mark{text-align:center;font-size:16px;width:92px}
.yes{color:var(--ok);font-weight:700}.no{color:#cbd5e1}
tr.diff td{background:var(--diff)}
tr.cat td{background:var(--cat);font-weight:700;text-align:left}
thead th.add{background:#334155}
details summary{cursor:pointer;font-weight:600}
footer{color:var(--muted);font-size:12px;margin-top:26px}
"""

JS = """
const q=document.getElementById('q'),diff=document.getElementById('diff'),cat=document.getElementById('cat'),cnt=document.getElementById('cnt');
function apply(){
  const term=q.value.trim().toLowerCase();let shown=0;
  document.querySelectorAll('tbody').forEach(tb=>{
    const okCat=!cat.value||tb.dataset.cat===cat.value;let any=false;
    tb.querySelectorAll('tr.row').forEach(tr=>{
      const v=okCat&&(!diff.checked||tr.classList.contains('diff'))&&(!term||tr.dataset.text.includes(term));
      tr.hidden=!v;if(v){any=true;shown++}
    });
    tb.querySelector('tr.cat').hidden=!any;
  });
  cnt.textContent=shown+' service plans';
}
[q,diff,cat].forEach(el=>el.addEventListener('input',apply));apply();
"""

LATIN_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .:/+&_'\"\-]*[A-Za-z0-9]|[A-Za-z0-9]")


def mixed(text):
    """Isolate each English run inside Arabic text as LTR (escaping each piece), so mixed sentences render in order."""
    out, pos = [], 0
    for m in LATIN_RUN.finditer(text):
        out.append(E(text[pos:m.start()]))
        out.append(f'<bdi dir="ltr">{E(m.group(0))}</bdi>')
        pos = m.end()
    out.append(E(text[pos:]))
    return "".join(out)


FOOTER = """الصفوف المظللة فيها plans مش موجودة بكل الرخص (أعمدة الـ add-on لحالها، الرمادية، ما بتنحسب بالمقارنة). المقارنة على مستوى الـ service plan حسب بيانات Microsoft الرسمية، والـ SKUs اللي Microsoft ما نشرتها بالـ CSV لسا ما بتبين هون.
الأعمدة اللي فيها "+" هي رخصة أساسية مع add-on، ومحسوبة كاتحاد الـ plans تبع الاتنين."""


TYPE_LABEL = {"added": "انضاف", "removed": "انشال", "new_sku": "SKU جديدة", "retired_sku": "SKU انشالت"}


def render(skus, plans, cols, changelog, last_mod):
    now = datetime.now(RIYADH).strftime("%Y-%m-%d %H:%M")
    src = CONFIG["source"]
    cats = list(CONFIG["categories"].keys())
    descs = CONFIG["descriptions"]
    addon_only = set(CONFIG.get("addon_only_columns", []))
    p = []
    a = p.append
    a(f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>M365 Security Licensing Matrix</title><style>{CSS}</style></head><body><div class="wrap">
<header><h1>{mixed("مصفوفة الأمان لرخص Microsoft 365")}</h1>
<p>{mixed("الفروقات الأمنية بين الرخص والإضافات، بتتحدث كل يوم من المصدر الرسمي تبع Microsoft بس.")}</p></header>
<div class="meta">
<span class="chip">المصدر: <a href="{E(src['learn_url'])}" target="_blank" rel="noopener">Microsoft Learn — Product names and service plan identifiers for licensing</a></span>
<span class="chip">آخر تعديل من Microsoft: <b dir="ltr">{E(last_mod)}</b></span>
<span class="chip">آخر فحص: <b dir="ltr">{now}</b> (توقيت الرياض)</span>
</div>""")

    if warnings:
        a('<section><div class="warn"><b>ملاحظات</b><ul>' + "".join(f"<li>{mixed(w)}</li>" for w in warnings) + "</ul></div></section>")

    # Changes
    a('<section><h2>آخر التغييرات</h2><div class="panel">')
    recent = changelog[:15]
    if not changelog:
        a('<p style="margin:0;color:var(--muted)">ما في تغييرات مسجلة لهلق. أول تشغيل بيكون baseline، والتغييرات بتنسجل من بعده.</p>')
    else:
        a('<ul class="changes" dir="ltr" style="margin:0;padding-inline-start:18px;text-align:left">')
        for c in recent:
            a(f"<li dir='ltr'><span class='tag t-{c['type']}' dir='rtl'>{TYPE_LABEL.get(c['type'], c['type'])}</span>{E(c['date'])} · <b>{E(c['sku'])}</b> · {E(c['detail'])}</li>")
        a("</ul>")
        if len(changelog) > len(recent):
            a(f"<details style='margin-top:10px'><summary>السجل الكامل ({len(changelog)})</summary><ul class='changes' dir='ltr' style='text-align:left'>")
            for c in changelog[len(recent):]:
                a(f"<li dir='ltr'><span class='tag t-{c['type']}' dir='rtl'>{TYPE_LABEL.get(c['type'], c['type'])}</span>{E(c['date'])} · <b>{E(c['sku'])}</b> · {E(c['detail'])}</li>")
            a("</ul></details>")
    a("</div></section>")

    # Legend
    a('<section><h2>الاختصارات</h2><div class="legend">')
    for k, v in CONFIG["legend"].items():
        name, _, ar = v.partition(" - ")
        a(f'<div><div class="en" dir="ltr"><b>{E(k)}</b> {E(name)}</div><div class="ar" dir="rtl">{mixed(ar)}</div></div>')
    a("</div></section>")

    # Matrix
    all_ids = set().union(*(c["plans"] for c in cols.values())) if cols else set()
    a('<section class="matrix" dir="ltr"><h2>Security Matrix</h2><div class="controls">')
    a('<input type="search" id="q" dir="auto" placeholder="Search plan / feature — دوّر…">')
    a('<select id="cat"><option value="">All categories</option>' + "".join(f'<option value="{E(c)}">{E(c)}</option>' for c in cats) + "</select>")
    a('<label><input type="checkbox" id="diff"> Differences only <span dir="rtl">(الفروقات بس)</span></label><span class="count" id="cnt"></span></div>')
    a('<div class="tablebox"><table><thead><tr><th>Service plan</th><th class="ar-h" dir="rtl">شو بتشمل</th>')
    for label, c in cols.items():
        tag = " add" if label in addon_only else ""
        a(f'<th class="lic{tag}" dir="ltr">{E(label)}<small>{len(c["plans"])} security plans</small></th>')
    a("</tr></thead>")
    span = len(cols) + 2
    for cat in cats:
        ids = sorted((i for i in all_ids if plans[i]["cat"] == cat), key=lambda i: plans[i]["friendly"].lower())
        if not ids:
            continue
        a(f'<tbody data-cat="{E(cat)}"><tr class="cat"><td colspan="{span}">{E(cat)}</td></tr>')
        for i in ids:
            pl = plans[i]
            hits = [i in c["plans"] for c in cols.values()]
            base_hits = [i in c["plans"] for l, c in cols.items() if l not in addon_only]
            desc = descs.get(pl["name"], "—")
            klass = "row" if all(base_hits) else "row diff"
            text = f"{pl['friendly']} {pl['name']} {desc}".lower()
            a(f'<tr class="{klass}" data-text="{E(text)}"><td class="plan"><b>{E(pl["friendly"])}</b><code>{E(pl["name"])}</code></td><td class="desc" dir="rtl">{mixed(desc)}</td>')
            a("".join(f'<td class="mark">{"<span class=yes>&#10004;</span>" if h else "<span class=no>&mdash;</span>"}</td>' for h in hits))
            a("</tr>")
        a("</tbody>")
    a("</table></div></section>")
    a(f"""<footer>{mixed(FOOTER)}</footer>
</div><script>{JS}</script></body></html>""")
    return "".join(p)


# ----------------------------------------------------------------- main ----

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="build from a local CSV instead of downloading")
    args = ap.parse_args()

    rows, last_mod, digest = fetch_csv(args.csv)
    skus, plans = build_index(rows)
    cols = resolve_columns(skus)
    if not cols:
        sys.exit("No columns could be resolved; refusing to publish an empty matrix.")

    prev = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["skus"] if SNAPSHOT.exists() else None
    changelog = json.loads(CHANGELOG.read_text(encoding="utf-8")) if CHANGELOG.exists() else []
    changes = detect_changes(skus, plans, cols, prev)
    changelog = (changes + changelog)[:CHANGELOG_KEEP]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(skus, plans, cols, changelog, last_mod), encoding="utf-8")
    CHANGELOG.write_text(json.dumps(changelog, ensure_ascii=False, indent=1), encoding="utf-8")
    SNAPSHOT.write_text(json.dumps({"csv_sha256": digest, "last_modified": last_mod,
                                    "skus": {k: sorted(v["plans"]) for k, v in sorted(skus.items())}},
                                   separators=(",", ":")), encoding="utf-8")
    print(f"Built {OUT} — {len(cols)} columns, {len(changes)} change(s), {len(warnings)} warning(s).")


if __name__ == "__main__":
    main()

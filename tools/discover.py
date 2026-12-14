#!/usr/bin/env python3
"""One-off: list every SKU / service plan mentioning Copilot or AI in Microsoft's CSV -> data/copilot_catalog.json"""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import build
rows, last_mod, _ = build.fetch_csv()
rx = re.compile(r"copilot|\bAI\b|DSPM|agent", re.I)
skus = {}
for r in rows:
    name, sid = r["Product_Display_Name"].strip(), r["String_Id"].strip()
    plan, friendly = r["Service_Plan_Name"].strip(), r["Service_Plans_Included_Friendly_Names"].strip()
    if rx.search(name) or rx.search(plan) or rx.search(friendly):
        skus.setdefault(sid, {"name": name, "plans": []})
        if rx.search(plan) or rx.search(friendly) or rx.search(name):
            skus[sid]["plans"].append([plan, friendly])
plans_ai = sorted({(p, f) for r in rows for p, f in [(r["Service_Plan_Name"].strip(), r["Service_Plans_Included_Friendly_Names"].strip())] if rx.search(p) or rx.search(f)})
Path(build.ROOT, "data", "copilot_catalog.json").write_text(json.dumps({"last_modified": last_mod, "skus": skus, "ai_plans": plans_ai}, indent=1), encoding="utf-8")
print(len(skus), len(plans_ai))

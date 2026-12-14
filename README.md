# M365 Licenses Plans

Security comparison between Microsoft 365 licenses and add-ons, rebuilt every day at 07:00 Riyadh time.

**Live site:** https://ahmadoov21.github.io/M365-Licenses-Plans/

**Source:** Microsoft's official licensing CSV, published with the Microsoft Learn article
*Product names and service plan identifiers for licensing*. The build refuses any non-`microsoft.com` source, including redirects.

## How it works
- `.github/workflows/update.yml` runs daily (and on changes to `tools/`, `config/` or the workflow), runs `tools/build.py`, and commits `docs/` and `data/`.
- GitHub Pages serves `docs/` from `main`.
- `data/snapshot.json` stores each SKU's security plans; `data/changelog.json` records what changed between runs.

## Configuration (`config/config.json`)
- `columns`: licenses / add-on bundles shown as columns. Use a String_Id, or `re:<regex>` on the product name.
- `addon_only_columns`: standalone add-on columns excluded from the "Differences only" comparison.
- `categories`: security categories and the regex that classifies each service plan.
- `descriptions`: "What it includes" text per service plan.
- `legend`: abbreviations.

If a column's SKU isn't in Microsoft's CSV yet, the site shows a note and keeps building.

## Local run
```bash
python tools/build.py                  # download from Microsoft
python tools/build.py --csv local.csv  # build from a local copy
```

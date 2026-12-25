"""Saves one real run of every sample for the page to show while the server is asleep: python samples/record.py https://API"""
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "public" / "recordings"
EXPECTED = {"desks": "auto_approved", "docks": "auto_approved", "chairs": "needs_review", "monitors": "auto_approved", "paper": "needs_review", "scan": "needs_review"}

OUT.mkdir(parents=True, exist_ok=True)
for name, expected in EXPECTED.items():
    with urllib.request.urlopen(urllib.request.Request(f"{sys.argv[1]}/runs/sample/{name}", method="POST"), timeout=120) as r:
        events = [json.loads(line[6:]) for line in r.read().decode().splitlines() if line.startswith("data: ")]
    done = events[-1]
    issues = [i["reason_code"] for e in events if e["type"] == "step" for i in e["data"].get("validation_issues", [])]
    print(name, done.get("status"), done.get("models"), issues, done.get("summary", {}).get("cost_usd"))
    if done.get("status") != expected or "DEGRADED_PIPELINE" in issues:
        sys.exit(f"{name}: expected {expected} without a fallback, not recorded")
    today = date.today()
    (OUT / f"{name}.json").write_text(json.dumps({"recorded": f"{today.day} {today:%B %Y}", "events": events}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

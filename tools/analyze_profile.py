import json
from pathlib import Path

profile_path = Path("docs/reports/logs/p1b_load_profile.json")
if not profile_path.exists():
    print("File not found")
    exit(1)

with open(profile_path, "r", encoding="utf-8") as f:
    data = json.load(f)

print(f"Total cold load duration: {data.get('coldLoadDurationSec')} s")
measures = data.get("performanceMeasures", [])

by_category = {}
for m in measures:
    name = m["name"]
    # categorise: fetch_<id>, frag_load_<id>, placement_<id>, space_map_<id>, tree_<id>, first_render_<id>
    cat = name.rsplit("_", 1)[0]
    by_category.setdefault(cat, []).append(m["duration"])

print("\n=== SUMMARY BY CATEGORY ===")
for cat, durs in sorted(by_category.items()):
    total_s = sum(durs) / 1000
    avg_s = total_s / len(durs)
    max_s = max(durs) / 1000
    print(f"{cat:20s}: count={len(durs):2d}, sum={total_s:6.2f}s, avg={avg_s:6.2f}s, max={max_s:6.2f}s")

print("\n=== TOP 20 LONGEST MEASURES ===")
sorted_m = sorted(measures, key=lambda x: x["duration"], reverse=True)
for m in sorted_m[:20]:
    name = m["name"]
    dur_s = m["duration"] / 1000
    start_s = m["startTime"] / 1000
    print(f"{name:25s}: {dur_s:6.2f}s (start at {start_s:6.2f}s)")

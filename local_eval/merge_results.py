"""Append rows of one experiment from a downloaded results.csv into experiments/results.csv (dedupe)."""
import csv
import sys

src, dst, exp = sys.argv[1], sys.argv[2], sys.argv[3]
with open(dst, encoding="utf-8", newline="") as f:
    reader = csv.DictReader(f)
    fields = reader.fieldnames
    have = {(r["experiment_id"], r["task_id"], r["seed"]) for r in reader}
try:
    with open(src, encoding="utf-8", newline="") as f:
        new = [r for r in csv.DictReader(f) if r.get("experiment_id") == exp
               and (r["experiment_id"], r["task_id"], r["seed"]) not in have]
except (OSError, KeyError) as e:
    print(f"merge skipped: {e!r}")
    sys.exit(0)
with open(dst, "a", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    for r in new:
        w.writerow({k: r.get(k, "") for k in fields})
print(f"merged {len(new)} new {exp} rows")

"""Load the external benchmark (published client/plan cases and our engine's runs on them) into the firm's Postgres.

Tables (created if missing, upserted on every run, so re-running after new cases or new runs is safe):
  benchmark_sources      one row per published source (source_registry.csv)
  benchmark_cases        one row per case: client facts (CI), published recommendation (PI), labels
  benchmark_runs         one row per engine run on a case (case, variant, engine commit, settings, summary)
  benchmark_comparison   stage-by-stage engine vs published differences

Usage:
  python3 scripts/load_benchmark.py                 # every dataset found under data/benchmark/
  python3 scripts/load_benchmark.py --dataset v1    # only data/benchmark/external
  DATABASE_URL from the environment or ~/.config/momo/database.env.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parent.parent
# dataset name -> (directory, clients file, recommendations file, registry file, comparison file, results dir)
DATASETS = {
    "v1": ("data/benchmark/external", "external_benchmark_clients.jsonl", "external_benchmark_recommendations.jsonl",
           "source_registry.csv", "benchmark_comparison.csv", "_work/results"),
    "v2": ("data/benchmark/external_v2", "clients.jsonl", "recommendations.jsonl",
           "source_registry.csv", "benchmark_comparison.csv", "_work/results"),
    "v3": ("data/benchmark/external_v3", "clients.jsonl", "recommendations.jsonl",
           "source_registry.csv", "benchmark_comparison.csv", "_work/results"),
    "v4": ("data/benchmark/external_v4", "clients.jsonl", "recommendations.jsonl",
           "source_registry.csv", "benchmark_comparison.csv", "_work/results"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS benchmark_sources (
  dataset text NOT NULL, source_id text NOT NULL, title text, publisher text, url text, publication_date text,
  access text, case_type text, row jsonb NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (dataset, source_id));
CREATE TABLE IF NOT EXISTS benchmark_cases (
  case_id text PRIMARY KEY, dataset text NOT NULL, source_id text, case_type text, jurisdiction text,
  completeness text, as_of_date text, title text, runnable boolean NOT NULL,
  client jsonb NOT NULL, recommendation jsonb, loaded_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS benchmark_runs (
  case_id text NOT NULL REFERENCES benchmark_cases(case_id) ON DELETE CASCADE, variant text NOT NULL,
  engine_commit text NOT NULL, config text NOT NULL, n_paths integer, settings jsonb, summary jsonb NOT NULL,
  loaded_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (case_id, variant, engine_commit, config));
CREATE TABLE IF NOT EXISTS benchmark_comparison (
  case_id text NOT NULL REFERENCES benchmark_cases(case_id) ON DELETE CASCADE, engine_commit text NOT NULL,
  config text NOT NULL, stage text NOT NULL, metric text NOT NULL, reference_value text, engine_value text,
  difference text, material boolean, explanation text, PRIMARY KEY (case_id, engine_commit, config, stage, metric));
"""


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    f = Path.home() / ".config/momo/database.env"
    if f.exists():
        for line in f.read_text().splitlines():
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().strip("'\"")
    sys.exit("DATABASE_URL not set (environment or ~/.config/momo/database.env)")


def read_jsonl(p: Path):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def load(cur, name: str, engine_commit: str):
    d, cf, rf, sf, cmpf, resd = DATASETS[name]
    base = ROOT / d
    if not base.exists():
        print(f"{name}: {d} not found, skipped")
        return
    n = {"sources": 0, "cases": 0, "runs": 0, "comparison": 0}
    if (base / sf).exists():
        for r in csv.DictReader(open(base / sf, newline="")):
            cur.execute(
                """INSERT INTO benchmark_sources (dataset, source_id, title, publisher, url, publication_date, access,
                   case_type, row) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (dataset, source_id) DO UPDATE SET title=EXCLUDED.title, publisher=EXCLUDED.publisher,
                   url=EXCLUDED.url, publication_date=EXCLUDED.publication_date, access=EXCLUDED.access,
                   case_type=EXCLUDED.case_type, row=EXCLUDED.row, loaded_at=now()""",
                (name, r.get("source_id"), r.get("title"), r.get("author_publisher") or r.get("publisher"),
                 r.get("url"), r.get("publication_date"), r.get("access"), r.get("case_type"), Jsonb(r)))
            n["sources"] += 1
    recs = {r["case_id"]: r for r in read_jsonl(base / rf)}
    for c in read_jsonl(base / cf):
        cur.execute(
            """INSERT INTO benchmark_cases (case_id, dataset, source_id, case_type, jurisdiction, completeness,
               as_of_date, title, runnable, client, recommendation) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (case_id) DO UPDATE SET dataset=EXCLUDED.dataset, source_id=EXCLUDED.source_id,
               case_type=EXCLUDED.case_type, jurisdiction=EXCLUDED.jurisdiction, completeness=EXCLUDED.completeness,
               as_of_date=EXCLUDED.as_of_date, title=EXCLUDED.title, runnable=EXCLUDED.runnable,
               client=EXCLUDED.client, recommendation=EXCLUDED.recommendation, loaded_at=now()""",
            (c["case_id"], name, c.get("source_id"), c.get("case_type"), c.get("jurisdiction"), c.get("completeness"),
             str(c.get("as_of_date") or ""), c.get("title"), bool(c.get("engine_ci")), Jsonb(c),
             Jsonb(recs[c["case_id"]]) if c["case_id"] in recs else None))
        n["cases"] += 1
    n["runs"], n["comparison"] = load_runs(cur, base / resd, base / cmpf, engine_commit, "v1-light" if name == "v1" else "default")
    print(f"{name}: " + ", ".join(f"{v} {k}" for k, v in n.items()))


def load_runs(cur, results_dir: Path, comparison_csv: Path, engine_commit: str, config: str):
    """Engine runs (distilled results/*.json) and their comparison rows, labelled with the run configuration."""
    nr = nc = 0
    for f in sorted(results_dir.glob("*.json")) if results_dir.exists() else []:
        r = json.loads(f.read_text())
        cur.execute(
            """INSERT INTO benchmark_runs (case_id, variant, engine_commit, config, n_paths, settings, summary)
               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (case_id, variant, engine_commit, config) DO UPDATE SET
               n_paths=EXCLUDED.n_paths, settings=EXCLUDED.settings, summary=EXCLUDED.summary, loaded_at=now()""",
            (r["case_id"], r.get("variant", "base"), r.get("engine_commit") or engine_commit, config, r.get("n_paths"),
             Jsonb(r.get("settings") or {}), Jsonb(r)))
        nr += 1
    if comparison_csv.exists():
        for r in csv.DictReader(open(comparison_csv, newline="")):
            cur.execute(
                """INSERT INTO benchmark_comparison (case_id, engine_commit, config, stage, metric, reference_value,
                   engine_value, difference, material, explanation) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (case_id, engine_commit, config, stage, metric) DO UPDATE SET
                   reference_value=EXCLUDED.reference_value, engine_value=EXCLUDED.engine_value,
                   difference=EXCLUDED.difference, material=EXCLUDED.material, explanation=EXCLUDED.explanation""",
                (r["case_id"], engine_commit, config, r["stage"], r["metric"], r.get("reference_value"),
                 r.get("engine_value"), r.get("difference"), (r.get("material") or "").lower() == "yes",
                 r.get("explanation")))
            nc += 1
    return nr, nc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=sorted(DATASETS), action="append")
    ap.add_argument("--runs", metavar="DIR", help="load only the runs in DIR (results/ and benchmark_comparison.csv), "
                    "labelled with --config, e.g. data/benchmark/external/step0/playbook")
    ap.add_argument("--config", help="label for --runs (default: the directory name)")
    ap.add_argument("--engine-commit", help="commit the runs were made with, when a result file does not say "
                    "(default: v1 runs predate recording it and are labelled 'unrecorded-89bffff')")
    a = ap.parse_args()
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout
    with psycopg.connect(database_url()) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        if a.runs:
            d = ROOT / a.runs
            sample = next(iter(sorted((d / "results").glob("*.json"))), None)
            commit = a.engine_commit or (json.loads(sample.read_text()).get("engine_commit") if sample else None) or head.strip()
            nr, nc = load_runs(cur, d / "results", d / "benchmark_comparison.csv", commit, a.config or d.name)
            print(f"{a.runs}: {nr} runs, {nc} comparison rows (config {a.config or d.name}, commit {commit})")
            print("committed")
            return
        for name in a.dataset or sorted(DATASETS):
            commit = a.engine_commit or ("unrecorded-89bffff" if name == "v1" else head.strip())
            load(cur, name, commit)
    print("committed")


if __name__ == "__main__":
    main()

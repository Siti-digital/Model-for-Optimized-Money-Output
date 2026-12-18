#!/usr/bin/env bash
# Build dist/momo_submission.zip for the Inter IIT Tech Meet 15.0 final submission.
#
#   scripts/build_submission.sh
#
# Contents of the outer ZIP:
#   source_code.zip     git-tracked files plus working-tree changes and new untracked (non-ignored) files,
#                       minus secrets, node_modules, .venv, traces, downloads, caches and non-redistributable data
#   dataset/            only files that may be redistributed (see DATA_LICENSES.md; data/DATA_RELIABILITY.csv
#                       'redistributable' column when that file exists)
#   README.md
#   results/results.csv, results/results.json
#   deliverables/       solution_design.pdf, technical_report.pdf, client_proposal.pdf, presentation.pdf
#                       (a missing PDF is skipped with a warning)
#
# The script FAILS (non-zero exit, nothing written to dist/) if any file that would be included matches a
# secrets pattern: a .env file, a file name containing "key", *.pem / *.p12 / *.pfx, a private-key block, a
# DATABASE_URL= value with credentials, or any value found in the local .env.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; else PY="$(command -v python3)"; fi
fi
command -v zip >/dev/null || { echo "ERROR: zip not found" >&2; exit 1; }

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/momo_submission.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/pkg"; SRC="$STAGE/src"; mkdir -p "$PKG/dataset" "$PKG/results" "$PKG/deliverables" "$SRC"
warn() { echo "WARNING: $*" >&2; }

# ---------------------------------------------------------------- 1. source code
# tracked files (HEAD + working-tree edits) and untracked files that .gitignore does not exclude
git ls-files --cached --others --exclude-standard -z | sort -zu > "$STAGE/all.lst"
"$PY" - "$STAGE/all.lst" "$STAGE/src.lst" <<'PYEOF'
import os, re, sys
src, out = sys.argv[1], sys.argv[2]
EXCLUDE = [
    r"(^|/)\.claude/", r"(^|/)\.git/", r"(^|/)node_modules/", r"(^|/)\.venv/", r"(^|/)venv/", r"(^|/)__pycache__/",
    r"(^|/)web/dist/", r"(^|/)\.mypy_cache/", r"(^|/)\.pytest_cache/", r"(^|/)\.cache/", r"\.pyc$", r"\.DS_Store$",
    r"^data/benchmark/.*/_work/dl/", r"^data/benchmark/.*/_work/pcv/",      # third-party downloads
    r"(^|/)traces/",                                                      # full engine traces
    r"^data/raw/", r"^data/official/raw/", r"^data/firm/",                # raw downloads, local database
    r"^data/universe/_agent_",                                            # agent run logs / sessions / memory
    r"^evaluation/\.deps/", r"^evaluation/logs/",
    # raw Yahoo daily prices and mutual-fund NAVs: not redistributable (DATA_LICENSES.md); the engine does not read them
    r"^data/processed/prices_daily\.csv$", r"^data/processed/prices_monthly\.csv$", r"^data/processed/rates_daily\.csv$",
    r"^dist/", r"^submission/", r"^deliverables/.*\.pdf$",                                 # PDFs go in deliverables/ of the outer ZIP
    r"\.log$", r"\.tsbuildinfo$",
]
rx = re.compile("|".join(EXCLUDE))
kept = skipped = 0
with open(src, "rb") as f, open(out, "wb") as o:
    for p in filter(None, f.read().split(b"\0")):
        p = p.decode()
        if not os.path.isfile(p) or os.path.islink(p):      # deleted in the working tree, or a link
            continue
        if rx.search(p):
            skipped += 1
            continue
        o.write(p.encode() + b"\0"); kept += 1
print(f"source: {kept} files kept, {skipped} excluded by pattern")
PYEOF
xargs -0 -I{} sh -c 'mkdir -p "$1/$(dirname "$2")" && cp -p "$2" "$1/$2"' _ "$SRC" {} < "$STAGE/src.lst"

# ---------------------------------------------------------------- 2. dataset
# dataset/ holds monthly derived series, public-domain publications and SEC fee tables (DATA_LICENSES.md: nothing
# there is a raw licensed price series). data/DATA_RELIABILITY.csv, when present, overrides per file.
"$PY" - "$ROOT" "$PKG/dataset" <<'PYEOF'
import csv, os, shutil, sys
root, out = sys.argv[1], sys.argv[2]
ddir = os.path.join(root, "dataset")
rel = os.path.join(root, "data", "DATA_RELIABILITY.csv")
no, yes = set(), set()
if os.path.exists(rel):
    with open(rel, newline="") as f:
        rd = csv.DictReader(f)
        cols = {c.lower().strip(): c for c in rd.fieldnames or []}
        if "redistributable" not in cols:
            sys.exit("ERROR: data/DATA_RELIABILITY.csv has no 'redistributable' column")
        key = next((cols[c] for c in ("file", "path", "dataset", "name", "series", "source") if c in cols), None)
        if key is None:
            sys.exit("ERROR: data/DATA_RELIABILITY.csv needs a file/path/dataset/name column to match files")
        for r in rd:
            ok = str(r[cols["redistributable"]]).strip().lower() in ("yes", "y", "true", "1")
            (yes if ok else no).add(os.path.basename(str(r[key]).strip()))
    print(f"dataset: using data/DATA_RELIABILITY.csv ({len(yes)} redistributable, {len(no)} not)")
else:
    print("dataset: no data/DATA_RELIABILITY.csv; using DATA_LICENSES.md (all files in dataset/ are derived monthly "
          "series, public-domain publications or SEC fee tables)")
n = 0
for name in sorted(os.listdir(ddir)):
    p = os.path.join(ddir, name)
    if not os.path.isfile(p):
        continue
    if name in no:
        print(f"WARNING: dataset/{name} excluded: not redistributable per DATA_RELIABILITY.csv", file=sys.stderr)
        continue
    if yes and name not in yes:
        print(f"WARNING: dataset/{name} is not listed in DATA_RELIABILITY.csv; included", file=sys.stderr)
    shutil.copy2(p, os.path.join(out, name)); n += 1
print(f"dataset: {n} files")
PYEOF

# ---------------------------------------------------------------- 3. README, results, deliverable PDFs
cp README.md "$PKG/README.md"
for f in results/results.csv results/results.json; do
  [ -f "$f" ] || { echo "ERROR: $f is missing (run python3 src/main.py or scripts/make_results.py)" >&2; exit 1; }
  cp -p "$f" "$PKG/$f"
done
for f in solution_design technical_report client_proposal presentation; do
  if [ -f "deliverables/$f.pdf" ]; then cp -p "deliverables/$f.pdf" "$PKG/deliverables/$f.pdf"
  else warn "deliverables/$f.pdf is missing; skipped"; fi
done
rmdir "$PKG/deliverables" 2>/dev/null || true

# ---------------------------------------------------------------- 4. secrets scan (everything that goes in)
"$PY" - "$ROOT" "$SRC" "$PKG" <<'PYEOF'
import os, re, sys
root, src, pkg = sys.argv[1:4]
NAME = [re.compile(p, re.I) for p in (r"^\.env$", r"^\.env\.(?!example$).+", r"key", r"\.pem$", r"\.p12$", r"\.pfx$",
                                      r"^id_(rsa|ed25519|ecdsa|dsa)$", r"credentials")]
DBURL = re.compile(r"DATABASE_URL\s*=\s*[\"']?[A-Za-z][\w+.-]*://([^:/\s@\"']+):([^@\s\"']+)@", re.I)
PRIV = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
TOKEN = re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16})\b")
secrets = []
envf = os.path.join(root, ".env")
if os.path.exists(envf):
    for line in open(envf, errors="ignore"):
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1); v = v.strip().strip("\"'")
            if len(v) >= 8 and k != "SEC_USER_AGENT" and not v.startswith(("http://", "https://")) and v.lower() not in ("true", "false"):
                secrets.append(v.encode())
bad = []
def scan(base, label):
    for d, _, files in os.walk(base):
        for f in files:
            p = os.path.join(d, f); rel = label + os.path.relpath(p, base)
            if any(r.search(f) for r in NAME):
                bad.append(f"{rel}: file name matches a secrets pattern"); continue
            if os.path.getsize(p) > 25_000_000:
                continue
            data = open(p, "rb").read()
            if b"\0" in data[:4096] and not f.endswith((".xlsx",)):
                pass  # binary: still check for literal secret values below
            if any(s in data for s in secrets):
                bad.append(f"{rel}: contains a value from the local .env")
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for m in DBURL.finditer(text):
                if (m.group(1), m.group(2)) != ("USER", "PASSWORD"):
                    bad.append(f"{rel}: DATABASE_URL with credentials")
            if PRIV.search(text):
                bad.append(f"{rel}: private key block")
            if TOKEN.search(text):
                bad.append(f"{rel}: API token pattern")
scan(src, "source_code/"); scan(pkg, "")
if bad:
    print("ERROR: secrets check failed, refusing to build:", *sorted(set(bad)), sep="\n  ", file=sys.stderr)
    sys.exit(1)
print(f"secrets check: ok ({len(secrets)} local .env values searched)")
PYEOF

# ---------------------------------------------------------------- 5. zip
(cd "$SRC" && zip -qr -X "$PKG/source_code.zip" .)
mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/momo_submission.zip"
rm -f "$OUT"
(cd "$PKG" && zip -qr -X "$OUT" .)

echo
echo "built $OUT ($(du -h "$OUT" | cut -f1))"
"$PY" - "$OUT" <<'PYEOF'
import sys, zipfile, collections
z = zipfile.ZipFile(sys.argv[1])
for i in z.infolist():
    if i.filename.endswith("/"): continue
    print(f"  {i.file_size/1024:10.1f} KB  {i.filename}")
s = zipfile.ZipFile(z.open("source_code.zip") if False else __import__("io").BytesIO(z.read("source_code.zip")))
c = collections.Counter(n.split("/")[0] for n in s.namelist() if not n.endswith("/"))
print("source_code.zip: %d files; by top folder: %s" % (sum(c.values()), dict(c.most_common())))
PYEOF

"""Fetchers for official and gated data sources.

Used ONLY by scripts/refresh_data.py. The engine and API never import these: they read data/snapshots/.
Each module has `fetch(ctx)` (live, writes data/raw/<source>/...) and loaders that read the raw files, so
`refresh_data.py --offline` can rebuild every snapshot from data/raw/ without network or keys.
"""

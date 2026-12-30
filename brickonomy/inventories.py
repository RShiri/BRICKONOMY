"""What is in the box: the parts and minifigures of every set.

  python -m brickonomy.inventories                       # download and build
  python -m brickonomy.inventories --from-dir downloads/ # use local files

Source: Rebrickable's free CSV downloads (https://rebrickable.com/downloads/).
They may be used for any purpose, and the pages that show them credit
Rebrickable. The part-by-part inventories scraped from BrickLink cover only
the few hundred sets that were price-scanned; these cover nearly all of them.

A million and a half rows are too many for one file or for the database, so
they are written as a few hundred small JSON files, split by set number. A page
reads the one file its set is in:

  sets/<n>.json   n = set number % 500
      {"colors": {id: [name, rgb]}, "names": {part: name},
       "sets": {"6080": {"parts": [[part, color, qty, image, spare?], …],
                         "figs":  [[fig, name, qty], …]}}}
  figs/<n>.json   n = figure number % 100
      {"fig-000001": {"name", "parts", "sets": [["6080", qty], …]}}
"""
import argparse
import csv
import gzip
import json
import re
import shutil
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import requests

from .compat import REPO_ROOT
from .rebrickable import CDN, USER_AGENT

FILES = ("inventories", "inventory_parts", "inventory_minifigs", "parts",
         "colors", "minifigs")
SET_SHARDS = 500
FIG_SHARDS = 100
IMG = "https://cdn.rebrickable.com/media/parts/"

# Built files live here; an export copies them into the site. A checkout that
# never built them still has the copy that was published last.
CACHE = Path(REPO_ROOT) / "cache" / "inventories"
PUBLISHED = Path(REPO_ROOT) / "docs" / "api" / "inventory"


def data_dir():
    """The newest complete copy there is, or None."""
    for path in (CACHE, PUBLISHED):
        if (path / "sets" / "0.json").exists():
            return path
    return None


def set_shard(set_id: str) -> int:
    return int(re.match(r"\d+", set_id).group()) % SET_SHARDS


def fig_shard(fig_id: str) -> int:
    return int(fig_id.removeprefix("fig-")) % FIG_SHARDS


@lru_cache(maxsize=4)
def _ids(path: str, mtime: float, kind: str):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return frozenset(data["sets"] if kind == "sets" else
                     (k for k, v in data.items() if v["sets"]))


def has(item_id: str) -> bool:
    """Whether there is anything to list for this set or minifigure."""
    root = data_dir()
    if root is None:
        return False
    if item_id.startswith("fig-"):
        path, kind = root / "figs" / f"{fig_shard(item_id)}.json", "figs"
    elif item_id[:1].isdigit():
        item_id = item_id.removesuffix("-1")
        path, kind = root / "sets" / f"{set_shard(item_id)}.json", "sets"
    else:
        return False                    # a BrickLink number of a minifigure
    return path.exists() and item_id in _ids(str(path), path.stat().st_mtime, kind)


def _rows(name, from_dir):
    """Dict rows of one CSV, streamed: inventory_parts is 1.5 million long."""
    path = Path(from_dir) / f"{name}.csv.gz"
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        yield from csv.DictReader(fh)


def download(to_dir, log=print):
    to_dir = Path(to_dir)
    to_dir.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        resp = requests.get(f"{CDN}/{name}.csv.gz", timeout=180,
                            headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        (to_dir / f"{name}.csv.gz").write_bytes(resp.content)
        log(f"  · {name}: {len(resp.content) / 1e6:.1f} MB")


def _image(url):
    """The image reference as short as it goes: most are elements/<number>.jpg."""
    ref = (url or "").removeprefix(IMG)
    m = re.fullmatch(r"elements/(\d+)\.jpg", ref)
    return int(m.group(1)) if m else ref


def _dump(path, data):
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False,
                               sort_keys=True), encoding="utf-8", newline="\n")


def build(from_dir, out=CACHE, log=print):
    """Write every shard. Returns {"sets": n, "figs": n}."""
    # A set number can have several versions of its inventory; the last is the
    # corrected one. Only "-1" is a set of ours: the catalog drops the suffix.
    newest = {}
    for r in _rows("inventories", from_dir):
        m = re.fullmatch(r"(\d+[a-zA-Z]?)-1", r["set_num"])
        if m and int(r["version"]) > newest.get(m.group(1), (0, ""))[0]:
            newest[m.group(1)] = (int(r["version"]), r["id"])
    set_of = {inv: sid for sid, (_, inv) in newest.items()}

    parts, figs = defaultdict(list), defaultdict(list)
    used = set()
    for r in _rows("inventory_parts", from_dir):
        sid = set_of.get(r["inventory_id"])
        if sid is None:
            continue
        row = [r["part_num"], int(r["color_id"]), int(r["quantity"]), _image(r["img_url"])]
        if r["is_spare"].lower().startswith("t"):
            row.append(1)
        parts[sid].append(row)
        used.add(r["part_num"])

    fig_info = {r["fig_num"]: {"name": r["name"], "parts": int(r["num_parts"] or 0),
                               "sets": []}
                for r in _rows("minifigs", from_dir)}
    for r in _rows("inventory_minifigs", from_dir):
        sid = set_of.get(r["inventory_id"])
        if sid is None or r["fig_num"] not in fig_info:
            continue
        info = fig_info[r["fig_num"]]
        figs[sid].append([r["fig_num"], info["name"], int(r["quantity"])])
        info["sets"].append([sid, int(r["quantity"])])

    names = {r["part_num"]: r["name"] for r in _rows("parts", from_dir)
             if r["part_num"] in used}
    colors = {int(r["id"]): [r["name"], r["rgb"]] for r in _rows("colors", from_dir)}

    set_files = [{"colors": {}, "names": {}, "sets": {}} for _ in range(SET_SHARDS)]
    for sid in parts.keys() | figs.keys():
        shard = set_files[set_shard(sid)]
        rows = sorted(parts[sid], key=lambda p: (-p[2], p[0], p[1], len(p)))
        shard["sets"][sid] = {"parts": rows, "figs": sorted(figs[sid])}
        for p in rows:
            shard["names"][p[0]] = names.get(p[0], "")
            shard["colors"][p[1]] = colors.get(p[1], ["", ""])
    fig_files = [{} for _ in range(FIG_SHARDS)]
    for fid, info in fig_info.items():
        info["sets"].sort()
        fig_files[fig_shard(fid)][fid] = info

    # Built beside the old copy and swapped in, so a build that dies half way
    # leaves the old one whole.
    out = Path(out)
    tmp = out.with_name(out.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    for kind, files in (("sets", set_files), ("figs", fig_files)):
        (tmp / kind).mkdir(parents=True)
        for n, data in enumerate(files):
            _dump(tmp / kind / f"{n}.json", data)
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)

    counts = {"sets": len(parts.keys() | figs.keys()), "figs": len(fig_info)}
    log(f"✔ inventories: {counts['sets']:,} sets, {counts['figs']:,} minifigures")
    return counts


def main():
    import tempfile

    ap = argparse.ArgumentParser(description="Build the parts list of every set")
    ap.add_argument("--from-dir", help="read the CSVs from a local directory instead")
    ap.add_argument("--out", default=str(CACHE))
    args = ap.parse_args()
    if args.from_dir:
        build(args.from_dir, args.out)
        return
    with tempfile.TemporaryDirectory() as tmp:
        download(tmp)
        build(tmp, args.out)


if __name__ == "__main__":
    main()

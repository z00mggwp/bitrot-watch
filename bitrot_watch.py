"""bitrot-watch: notice when files in an archive or backup silently change."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

__version__ = "0.1.0"
RECORD = ".bitrot-watch.json"


class WatchError(Exception):
    """A problem the person can fix; shown without a traceback."""


@dataclass
class Report:
    ok: int = 0
    damaged: list[str] = field(default_factory=list)  # content changed, date and size did not
    changed: list[str] = field(default_factory=list)  # edited normally: the date or size changed too
    missing: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    moved: list[tuple[str, str]] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)


def digest(path: Path) -> str:
    h = hashlib.blake2b(digest_size=20)
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def walk(root: Path) -> list[str]:
    out = []
    for here, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            p = Path(here, name)
            if not name.startswith(RECORD) and p.is_file() and not p.is_symlink():
                out.append(p.relative_to(root).as_posix())
    return out


def entry(path: Path) -> dict:
    st = path.stat()
    return {"size": st.st_size, "mtime": st.st_mtime_ns, "hash": digest(path)}


def load(root: Path) -> dict[str, dict]:
    path = root / RECORD
    if not path.exists():
        raise WatchError(f'no record in {root}; run "bitrot-watch start" there first')
    try:
        data = json.loads(path.read_text("utf-8"))
        files = data["files"]
        if hashlib.sha256(_body(files)).hexdigest() != data["check"]:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise WatchError(f"the record {path} is itself damaged; restore it from a backup") from None
    return files


def _body(files: dict[str, dict]) -> bytes:
    return json.dumps(files, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass")


def store(root: Path, files: dict[str, dict]) -> None:
    """Write next to the old record and swap, so an interruption never loses it."""
    path = root / RECORD
    tmp = path.with_name(RECORD + ".tmp")
    data = {"version": 1, "check": hashlib.sha256(_body(files)).hexdigest(), "files": files}
    tmp.write_text(json.dumps(data, indent=0), "utf-8")
    os.replace(tmp, path)


def compare(root: Path, record: dict[str, dict], progress=lambda done, total: None) -> tuple[Report, dict[str, dict]]:
    """Read every file and compare. Also returns the fresh entries."""
    r = Report()
    fresh: dict[str, dict] = {}
    names = walk(root)
    for i, name in enumerate(names, 1):
        progress(i, len(names))
        try:
            now = fresh[name] = entry(root / name)
        except OSError:
            r.unreadable.append(name)  # a failing disk often shows up as a read error
            continue
        old = record.get(name)
        if old is None:
            r.new.append(name)
        elif old["hash"] == now["hash"]:
            r.ok += 1
        elif old["size"] == now["size"] and old["mtime"] == now["mtime"]:
            r.damaged.append(name)
        else:
            r.changed.append(name)
    seen = set(names)
    r.missing = [n for n in record if n not in seen]
    by_hash = {fresh[n]["hash"]: n for n in reversed(r.new)}
    for old in list(r.missing):
        new = by_hash.pop(record[old]["hash"], None)
        if new:
            r.moved.append((old, new))
            r.missing.remove(old)
            r.new.remove(new)
    return r, fresh


def merge(record: dict[str, dict], r: Report, fresh: dict[str, dict]) -> dict[str, dict]:
    """The next record. Damaged and unreadable files keep their old, correct entry so they are reported until fixed."""
    keep = {n: record[n] for n in r.damaged + r.unreadable if n in record}
    return dict(sorted({**fresh, **keep}.items()))


def match(root: Path, other: Path) -> list[str]:
    """Check a second copy against the record of the first."""
    problems = []
    for name, old in load(root).items():
        p = other / name
        try:
            if not p.is_file():
                problems.append(f"missing    {name}")
            elif p.stat().st_size != old["size"] or digest(p) != old["hash"]:
                problems.append(f"different  {name}")
        except OSError:
            problems.append(f"unreadable {name}")
    return problems


def show(r: Report, limit: int) -> None:
    def part(title: str, rows: list[str]) -> None:
        if rows:
            print(f"\n{title} ({len(rows)})")
            for x in rows[:limit]:
                print(f"  {x}")
            if len(rows) > limit:
                print(f"  … and {len(rows) - limit} more")

    print(f"{r.ok} files are unchanged")
    part("DAMAGED: the content changed but the date did not", r.damaged)
    part("UNREADABLE: the disk could not read these", r.unreadable)
    part("Missing", r.missing)
    part("Edited", r.changed)
    part("Moved", [f"{a} -> {b}" for a, b in r.moved])
    part("New", r.new)


def _progress(done: int, total: int, state={"at": 0.0}) -> None:  # noqa: B006 - remembers the last print
    if sys.stderr.isatty() and (done == total or time.monotonic() - state["at"] > 0.2):
        state["at"] = time.monotonic()
        print(f"\r{done}/{total}", end="\n" if done == total else "", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")  # odd file names must not stop a check
    p = argparse.ArgumentParser(prog="bitrot-watch", description="Notice when files in an archive or backup silently change.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, text in (("start", "record every file in a folder"), ("check", "read every file and compare with the record"), ("update", "check, then accept new, edited, moved and deleted files")):
        s = sub.add_parser(name, help=text)
        s.add_argument("folder", type=Path)
        s.add_argument("--limit", type=int, default=50, help="most names to list per group (default 50)")
        if name in ("check", "update"):
            s.add_argument("--json", action="store_true", help="print the complete report as JSON")
    s = sub.add_parser("compare", help="check a second copy against the record of the first")
    s.add_argument("folder", type=Path)
    s.add_argument("copy", type=Path)
    args = p.parse_args(argv)
    try:
        for d in (args.folder, getattr(args, "copy", args.folder)):
            if not d.is_dir():
                raise WatchError(f"{d} is not a folder")
        if args.cmd == "compare":
            problems = match(args.folder, args.copy)
            print("\n".join(problems) if problems else "The copy matches.")
            return 1 if problems else 0
        if args.cmd == "start":
            if (args.folder / RECORD).exists():
                raise WatchError('this folder already has a record; use "check" or "update"')
            r, fresh = compare(args.folder, {}, _progress)
            store(args.folder, fresh)
            print(f"Recorded {len(fresh)} files.")
            for x in r.unreadable:
                print(f"  could not read {x}")
            return 1 if r.unreadable else 0
        record = load(args.folder)
        r, fresh = compare(args.folder, record, _progress)
        if not args.json:
            show(r, args.limit)
        if args.cmd == "update":
            store(args.folder, merge(record, r, fresh))
            if args.json:
                print(json.dumps(asdict(r)))
            else:
                print("\nRecord updated." + (" Damaged files stay listed until you restore them." if r.damaged or r.unreadable else ""))
            return 1 if r.damaged or r.unreadable else 0
        if args.json:
            print(json.dumps(asdict(r)))
        return 1 if r.damaged or r.unreadable or r.missing else 0
    except (WatchError, OSError) as e:
        print(f"bitrot-watch: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""CLI HotelOps.

Subcommand `scrape` ada sejak S2 (dibutuhkan acceptance live). Subcommand
`load`/`match`/`serve`/`pipeline`/`sync-motherduck` ditambahkan di S5.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from .config import load_settings
from .dates import checkin_checkout
from .scrapers.base import (
    OUTPUT_COLUMNS,
    ScrapeError,
    SearchQuery,
    describe_rows,
    run_scraper,
)

PLATFORM_MODULES = {
    "agoda": "hotelops.scrapers.agoda",
    "traveloka": "hotelops.scrapers.traveloka",
    "tiket": "hotelops.scrapers.tiket",
}


def city_slug(city: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", city.strip().lower()).strip("-")


def get_scrape_fn(platform: str):
    from importlib import import_module

    module = import_module(PLATFORM_MODULES[platform])
    return module.scrape


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def raw_csv_path(platform: str, city: str, scraped_on: date, out_dir: Path, run_id: str | None = None) -> Path:
    base = f"{scraped_on.isoformat()}-{platform}-{city_slug(city)}"
    if run_id:
        base = f"{base}-{run_id[:8]}"
    return out_dir / f"{base}.csv"


def _to_cell(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


class CsvSink:
    """Tulis baris tervalidasi secara incremental (append) dengan .tmp lalu rename atomik saat close."""

    def __init__(self, path: Path):
        self.path = path
        self.tmp_path = path.with_suffix(path.suffix + ".tmp")
        self._fh = None
        self._writer = None
        self._count = 0

    def open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.tmp_path.open("w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._fh, fieldnames=list(OUTPUT_COLUMNS), extrasaction="ignore")
        self._writer.writeheader()
        self._fh.flush()
        return self

    def write_rows(self, rows: list[dict]) -> None:
        if not rows or self._writer is None:
            return
        for row in rows:
            self._writer.writerow({k: _to_cell(row.get(k)) for k in OUTPUT_COLUMNS})
        assert self._fh is not None
        self._fh.flush()
        os.fsync(self._fh.fileno())
        self._count += len(rows)

    @property
    def count(self) -> int:
        return self._count

    def close(self, *, ok: bool) -> Path | None:
        if self._fh is None:
            return None
        self._fh.flush()
        os.fsync(self._fh.fileno())
        self._fh.close()
        self._fh = None
        if ok and self._count > 0:
            os.replace(self.tmp_path, self.path)
            return self.path
        if self._count == 0:
            self.tmp_path.unlink(missing_ok=True)
        # gagal tapi ada baris parsial: sisakan .tmp untuk inspeksi, jangan menimpa output valid
        return None

    def abort(self) -> None:
        if self._fh is None:
            return
        try:
            self._fh.close()
        except Exception:
            pass
        self._fh = None
        if self._count == 0:
            self.tmp_path.unlink(missing_ok=True)



def _platforms(value: str) -> list[str]:
    if value == "all":
        return list(PLATFORM_MODULES)
    if value not in PLATFORM_MODULES:
        raise argparse.ArgumentTypeError(f"platform tidak dikenal: {value}")
    return [value]


def cmd_scrape(args: argparse.Namespace) -> int:
    settings = load_settings()
    platforms = _platforms(args.platform)
    cities = [c.strip() for c in args.cities.split(",") if c.strip()] if args.cities else [args.city]
    if args.check_in:
        check_in = parse_date(args.check_in)
        check_out = check_in.fromordinal(check_in.toordinal() + 1)
    else:
        check_in, check_out = checkin_checkout()
    out_dir = Path(args.out_dir)
    headless = False if args.headed else settings.headless

    failures = 0
    for platform in platforms:
        for city in cities:
            q = SearchQuery(city=city, check_in=check_in, check_out=check_out)
            run_id = str(uuid4())
            path = raw_csv_path(platform, city, date.today(), out_dir, run_id=run_id)
            sink = CsvSink(path).open()
            try:
                rows = run_scraper(
                    platform,
                    get_scrape_fn(platform),
                    q,
                    headless=headless,
                    max_pages=args.max_pages,
                    run_id=run_id,
                    source_file=str(path),
                    on_rows=sink.write_rows,
                )
            except Exception as exc:
                sink.abort()
                print(f"[{platform}/{city}] GAGAL: {exc}", file=sys.stderr)
                if sink.count:
                    print(
                        f"[{platform}/{city}] {sink.count} baris tersimpan parsial di {sink.tmp_path} (bukan output final)",
                        file=sys.stderr,
                    )
                failures += 1
                continue

            final_path = sink.close(ok=True)
            out = final_path or path
            print(f"[{platform}/{city}] {describe_rows(rows)} -> {out}")

    return 1 if failures else 0


def cmd_placeholder(args: argparse.Namespace) -> int:
    print(f"subcommand '{args.command}' belum tersedia di versi ini", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hotelops", description="HotelOps — pembanding harga hotel")
    sub = parser.add_subparsers(dest="command", required=True)

    scrape = sub.add_parser("scrape", help="Scrape satu platform untuk satu/lebih kota")
    scrape.add_argument("--platform", default="all", help="agoda|traveloka|tiket|all")
    scrape.add_argument("--city", default=None, help="kota tunggal")
    scrape.add_argument("--cities", default=None, help="daftar kota dipisah koma")
    scrape.add_argument("--check-in", default=None, help="YYYY-MM-DD (default H+7)")
    scrape.add_argument("--max-pages", type=int, default=None, help="batas halaman hasil")
    scrape.add_argument("--headed", action="store_true", help="tampilkan browser")
    scrape.add_argument("--out-dir", default="data/raw", help="direktori CSV keluaran")
    scrape.add_argument("--no-load", action="store_true", help="jangan muat ke DuckDB")
    scrape.set_defaults(func=cmd_scrape)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "scrape" and not args.city and not args.cities:
        args.cities = ",".join(load_settings().cities)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

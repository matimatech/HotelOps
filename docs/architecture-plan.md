# HotelOps — Rencana Arsitektur End-to-End (Data Engineering → BI)

Dokumen ini adalah rencana arsitektur dan eksekusi untuk membangun pipeline
end-to-end: scraping → data warehouse → transformasi → dashboard BI.

## Ringkasan Keputusan

| Layer | Pilihan | Catatan |
|---|---|---|
| Extract | Playwright (sudah ada) | Reuse `hotelops/scrapers/base.py` |
| Bronze | CSV immutable + DuckDB `bronze.raw_prices` | Metadata run wajib |
| Transform | dbt-duckdb (sudah ada) | Silver → Gold |
| Identity | `hotel_xwalk` persisten + rapidfuzz | Inti nilai produk |
| BI | FastAPI + Jinja2 (baca marts saja) | Sesuai dependency terpasang |
| Storage | Local DuckDB, siap switch `md:` | Abstraksi di `db.py` |
| Orkestrasi | `hotelops pipeline` + cron/GitHub Actions | Tanpa Airflow |
| Waktu | Rolling multi-horizon | `HOTELOPS_HORIZONS` |

## Kondisi Saat Ini

- **Scraper punya fondasi bagus**: kontrak tunggal di `hotelops/scrapers/base.py`
  (`BRONZE_COLUMNS`, `SearchQuery`, `validate_row`, `run_scraper`, `browser_page`)
  + 3 modul platform yang hanya mengisi selector.
- **CLI `scrape`** (`hotelops/cli.py`) menulis CSV ke
  `data/raw/YYYY-MM-DD-platform-city.csv`.
- **Gap**: belum ada ingest ke DuckDB, entity resolution lintas platform, dbt,
  dashboard, dan orkestrasi.
- **Metadata hilang**: docstring `base.py` menjanjikan `scraped_at`, `run_id`,
  `source_file`, tetapi `write_csv` hanya menulis `BRONZE_COLUMNS` — perlu
  diperbaiki agar tren historis dan idempotensi mungkin.
- **Inkonsistensi rencana lama**: README menyebut Airflow + MotherDuck +
  Streamlit, tetapi `pyproject.toml` memasang `fastapi`/`uvicorn`/`jinja2`
  (bukan `streamlit`).

## Arsitektur Target — Medallion di DuckDB + dbt

```
[Bronze]  Playwright scraper → CSV/Parquet immutable (data/raw, ber-partisi tanggal)
              │  hotelops load (append + dedupe + metadata run_id/scraped_at)
              ▼
[Silver]  DuckDB/MotherDuck: bronze.raw_prices
              │  dbt staging per platform (cast, dedupe, normalize_name)
              │  int_hotels_unified
              ▼
[Identity] hotel_xwalk(canonical_hotel_id, platform, platform_hotel_id, confidence, method)
              │  hotelops match (rapidfuzz + blok lokasi, incremental, review queue)
              ▼
[Gold]    dbt marts: mart_rate_parity, mart_price_trend, mart_market
              ▼
[BI]      Dashboard baca gold saja (bukan raw)
```

Alasan:

1. **DuckDB + dbt sudah ada di dependency** — tidak menambah warehouse baru.
   Cukup untuk skala ratusan hotel × 3 kota × 3 platform × harian.
2. **Bronze immutable + metadata run** → bisa replay, audit, dan menjawab
   "data tanggal X di-scrape kapan". CSV tetap jadi backup sumber kebenaran.
3. **Entity resolution sebagai tabel crosswalk persisten** — inti produk.
   Resolve sekali, simpan `canonical_hotel_id` + confidence + review untuk
   pasangan ambigu; hanya id baru yang masuk proses match (incremental).
4. **Grain fakta benar**: satu baris =
   `(run_id, platform, platform_hotel_id, check_in_date, check_out_date)`.
   Dedupe pagination di staging.
5. **Orkestrasi tanpa Airflow** — satu `hotelops pipeline`
   (scrape → load → dbt run → dbt test) dijadwalkan cron/GitHub Actions.

## Model Waktu — Rolling Multi-Horizon

Tiap run scrape beberapa tanggal inap dari satu `SearchQuery` per tanggal.
Untuk tanggal inap `D` yang sama, ia teramati di banyak run saat `H-x` mengecil
→ inilah data pergerakan harga.

- Default horizon: **`1,3,7,14,21,28`** (6 tanggal; cukup untuk kurva H-x dan
  jauh lebih ringan dari 1..30), configurable via `.env`.
- Dimensi kunci turunan: `days_to_checkin = check_in_date - date(scraped_at)`.

## Risiko / Desain yang Diputuskan

- **Model pergerakan harga**: rolling window multi-horizon (bukan H+7 tunggal).
- **Bot blocking**: OTA sering memblokir IP datacenter. Scrape di VPS/lokal,
  lalu push hasil; jangan mengandalkan runner GitHub Actions untuk scrape.
- **Idempotensi**: `load` aman dijalankan ulang (dedupe by `run_id` + natural key).
- **Deploy storage**: local DuckDB dulu, MotherDuck menyusul. Desain `db.py`
  mendukung switch ke `md:` tanpa mengubah logika lain.

## Rencana Eksekusi Bertahap

### M1 — Bronze + metadata + ingest

- `hotelops/scrapers/base.py`: tambah kontrak metadata (`run_id`, `scraped_at`,
  `source_file`) ke kolom keluaran.
- `hotelops/cli.py`: stempel metadata per run; ganti logika `--check-in` tunggal
  → `build_queries(cities, horizons)`; tambah subcommand `load` + `pipeline`.
- `hotelops/config.py`: `horizons`, path raw/db.
- `hotelops/db.py` (baru): `connect()` lokal↔`md:` + `ensure_schema()`.
- `hotelops/ingest.py` (baru): baca `data/raw/*.csv` → append `bronze.raw_prices`
  (dedupe idempoten) + `meta.scrape_run`.
- `tests/test_ingest.py`.

### M2 — dbt Silver

- `dbt/dbt_project.yml`, `dbt/profiles.yml`, `models/sources.yml`.
- `stg_agoda/stg_traveloka/stg_tiket.sql` + `int_hotels_unified.sql`.
- `schema.yml`: unique/not_null; rentang `final_price > 0`, `hotel_stars 1..5`,
  `guest_score 0..10`, `check_out > check_in`.

### M3 — Identity + rate parity

- `hotelops/match.py`: incremental crosswalk (hanya id baru), blocking per
  `regency`, rapidfuzz `token_set_ratio`; ambang auto-match / review
  (`data/review/match_candidates.csv`) / no-match; `canonical_hotel_id` persisten.
- `dbt/models/marts/mart_rate_parity.sql` + tests.

### M4 — Mart tren & market

- `mart_price_trend.sql` (per canonical hotel × platform × tanggal inap ×
  `days_to_checkin`).
- `mart_market.sql` (agregasi kota/bintang/subdistrict).

### M5 — Dashboard FastAPI + Jinja2

- `dashboard/app.py` + `templates/` (Overview, Rate Parity, Price Trend),
  hanya membaca marts. Test pakai `httpx`.

### M6 — Orkestrasi + observability

- `hotelops pipeline` = scrape → load → dbt run → dbt test.
- `.github/workflows/daily.yml` (cron 07:00 WIB) + catatan risiko bot-blocking.
- Dashboard menampilkan freshness dari `meta.scrape_run`.

## Invariants yang Dijaga

- `load` idempoten (re-run tidak menggandakan).
- Raw CSV immutable; semua transformasi di dbt.
- Token MotherDuck hanya via `.env` (sudah gitignored).
- Scrape gagal / 0 baris tercatat di `meta.scrape_run` (bukan diam-diam).

## Bukti Minimal

```
uv run pytest
hotelops scrape --platform agoda --city Bali --max-pages 1
hotelops load
uv run dbt run && uv run dbt test
uvicorn dashboard.app:app
```

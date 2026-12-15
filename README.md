# 🏨 HotelOps — Platform Intelijen Harga Hotel Indonesia

> Memantau dan membandingkan harga hotel secara otomatis dari **Agoda**, **Traveloka**, dan **Tiket** untuk membantu pemilik hotel kecil-menengah Indonesia menganalisis harga kompetitor — insight yang selama ini hanya bisa diakses hotel besar dengan tools mahal.

---

## 🔗 Live Demo
> 🚧 Coming soon — Dashboard FastAPI + Jinja2 akan tersedia setelah pipeline selesai

---

## 📌 Latar Belakang

Pemilik hotel kecil-menengah di Indonesia seringkali tidak tahu:
- Apakah harga mereka kompetitif dibanding hotel sejenis di area yang sama?
- Platform mana (Agoda, Traveloka, Tiket.com) yang memberikan harga paling murah untuk hotel yang sama?
- Kapan kompetitor biasanya menurunkan harga?

Tools seperti **OTA Insight** atau **RateGain** memang bisa menjawab pertanyaan ini, tapi harganya jutaan rupiah per bulan — tidak terjangkau untuk hotel kecil.

**HotelOps hadir sebagai solusi open-source** yang melakukan hal yang sama: scraping harga hotel secara otomatis setiap hari, memproses datanya, dan menyajikannya dalam dashboard yang mudah dipahami.

---

## 🎯 Business Questions yang Dijawab

### 💰 Rate Parity Analysis
- Apakah hotel X menjual harga yang sama di semua platform?
- Platform mana yang paling sering memberikan harga lebih murah untuk hotel yang sama?
- Seberapa besar rata-rata selisih harga antar platform?

### 📉 Competitor Pricing Movement
- Kapan kompetitor biasanya menurunkan harga? (hari dalam seminggu, H-berapa sebelum check-in)
- Hotel mana di sekitar area tertentu yang paling agresif dalam memberikan diskon?
- Ada pola musiman harga di destinasi Bali, Jakarta, atau Yogyakarta?

### 📊 Market Positioning
- Dibanding kompetitor sekelas (bintang sama, area sama), apakah harga suatu hotel kompetitif?
- Apakah hotel dengan rating lebih tinggi selalu menetapkan harga lebih mahal?

---

## 🏗️ Arsitektur Sistem

```
┌─────────────────────────────────────────────────────────┐
│                    DATA SOURCES                         │
│         Agoda · Traveloka · Tiket.com                   │
└──────────────────────┬──────────────────────────────────┘
                       │ Playwright (browser automation)
                       ▼
┌─────────────────────────────────────────────────────────┐
│                BRONZE (IMMUTABLE RAW)                   │
│       data/raw/*.csv + DuckDB bronze.raw_prices         │
└──────────────────────┬──────────────────────────────────┘
                       │ hotelops load + dbt-duckdb
                       ▼
┌─────────────────────────────────────────────────────────┐
│            SILVER & IDENTITY RESOLUTION                 │
│     dbt staging → int_hotels_unified + hotel_xwalk      │
└──────────────────────┬──────────────────────────────────┘
                       │ rapidfuzz + dbt marts
                       ▼
┌─────────────────────────────────────────────────────────┐
│                   GOLD (MARTS)                          │
│   DuckDB lokal / MotherDuck (mart_rate_parity, trend)   │
└──────────────────────┬──────────────────────────────────┘
                       │ Read marts only
                       ▼
┌─────────────────────────────────────────────────────────┐
│                   DASHBOARD BI                          │
│                 FastAPI + Jinja2                        │
└─────────────────────────────────────────────────────────┘
```

Detail rancangan end-to-end tersedia di [`docs/architecture-plan.md`](docs/architecture-plan.md).

---

## ⚙️ Tech Stack

| Layer | Tool | Fungsi |
|---|---|---|
| Scraping | Python + Playwright | Otomasi browser untuk ambil data harga |
| CLI & Orkestrasi | `hotelops` CLI + cron / GitHub Actions | Eksekusi & penjadwalan pipeline harian |
| Data Warehouse | DuckDB (lokal) / MotherDuck (cloud) | Penyimpanan & query analitik |
| Transformasi | dbt-duckdb | Cleaning, modeling (Bronze → Silver → Gold), dan testing |
| Entity Resolution | RapidFuzz (`hotel_xwalk`) | Pencocokan hotel yang sama lintas platform |
| Dashboard | FastAPI + Jinja2 | Visualisasi & presentasi insight dari layer Gold |

---

## 📍 Cakupan Data

### Kota yang Dipantau
| Kota | Alasan |
|---|---|
| 🌴 Bali | Destinasi wisata terbesar, volume hotel paling tinggi |
| 🏙️ Jakarta | Pusat bisnis, segmen hotel korporat |
| 🏛️ Yogyakarta | Destinasi wisata budaya, harga sangat variatif |

### Platform yang Dipantau
- **Agoda** ✅ (scraper selesai)
- **Traveloka** 🚧 (dalam pengerjaan)
- **Tiket** 🚧 (dalam pengerjaan)

### Metodologi Pengambilan Data
- Scraping dilakukan **setiap hari pukul 07.00 WIB**
- Untuk setiap hotel, diambil harga untuk waktu:
  - **H+7** (check-in 7 hari ke depan) → representasi harga near-ter
- Check-out selalu **1 malam setelah check-in** untuk konsistensi perbandingan
- Data scraping dilakukan untuk **tujuan riset dan akademis**

---

## 🗂️ Struktur Data
 
### Kolom Output Scraper (Bronze Contract)

| Kolom | Tipe | Keterangan |
|---|---|---|
| `platform` | VARCHAR | Nama platform (`agoda` / `traveloka` / `tiket`) |
| `platform_hotel_id` | VARCHAR | ID unik hotel di platform terkait |
| `hotel_name` | VARCHAR | Nama hotel |
| `final_price` | BIGINT | Harga final per malam (IDR) |
| `list_price` | BIGINT | Harga coret / sebelum diskon (IDR, opsional) |
| `hotel_stars` | FLOAT | Klasifikasi bintang hotel (0.5–5.0) |
| `guest_score` | FLOAT | Nilai rata-rata ulasan tamu (0–10) |
| `review_count` | INTEGER | Jumlah ulasan tamu |
| `subdistrict` | VARCHAR | Kecamatan / area hotel |
| `regency` | VARCHAR | Kota / kabupaten hotel |
| `booking_url` | VARCHAR | URL kanonikal halaman hotel |
| `image_url` | VARCHAR | URL foto utama hotel |
| `city_search` | VARCHAR | Kota yang digunakan saat pencarian |
| `check_in_date` | DATE | Tanggal check-in yang di-scrape |
| `check_out_date` | DATE | Tanggal check-out (selalu H+1 dari check-in) |
| `scraped_at` | TIMESTAMP | Waktu scraping dijalankan |
| `run_id` | VARCHAR | UUID unik per eksekusi scrape |
| `source_file` | VARCHAR | Path file CSV sumber |

---

## 🗃️ Struktur dbt Models

```
dbt/
├── models/
│   ├── staging/                  ← bersihkan data mentah per platform
│   │   ├── stg_agoda.sql
│   │   ├── stg_traveloka.sql
│   │   └── stg_tiket.sql
│   ├── intermediate/             ← gabungkan & standardisasi
│   │   └── int_hotels_unified.sql
│   └── marts/                    ← siap untuk dashboard
│       ├── mart_price_comparison.sql
│       ├── mart_price_trend.sql
│       └── mart_rate_parity.sql
└── tests/
    └── schema.yml
```

---

## 📁 Struktur Proyek

```
HotelOps/
├── hotelops/
│   ├── cli.py                    ← CLI (`hotelops scrape`, dst.)
│   ├── config.py                 ← Konfigurasi dari `.env`
│   ├── dates.py                  ← Formatter tanggal per platform
│   ├── parse.py                  ← Parser harga, rating, ulasan, normalisasi nama
│   └── scrapers/
│       ├── base.py               ← Kontrak tunggal (BRONZE_COLUMNS, validasi, runner)
│       ├── stealth.py            ← Helper stealth & jeda interaksi
│       ├── agoda.py
│       ├── traveloka.py
│       └── tiket.py
├── docs/
│   └── architecture-plan.md      ← Rencana arsitektur & milestone M1–M6
├── tests/                        ← Unit test (`pytest`)
├── data/
│   └── raw/                      ← Output CSV mentah per run
├── pyproject.toml
└── README.md
```

---

## 🚀 Cara Menjalankan Proyek

### 1. Clone Repository
```bash
git clone https://github.com/matimatech/HotelOps.git
cd HotelOps
```

### 2. Install Dependencies
```bash
uv sync
uv run playwright install chromium
```

### 3. Setup Environment Variables
```bash
cp .env.example .env
# Sesuaikan konfigurasi (HOTELOPS_DB_PATH, HOTELOPS_HEADLESS, HOTELOPS_CITIES, MOTHERDUCK_TOKEN)
```

### 4. Jalankan Scraper via CLI
```bash
uv run hotelops scrape --platform agoda --city Bali --max-pages 1
```

### 5. Jalankan Unit Test
```bash
uv run pytest
```

---

## 📊 Dashboard Preview

> 🚧 Screenshot akan ditambahkan setelah dashboard selesai

Dashboard terdiri dari 3 halaman utama:

| Halaman | Deskripsi |
|---|---|
| 📍 Market Overview | Gambaran umum harga hotel per kota & platform |
| 🔍 Rate Parity Checker | Bandingkan harga satu hotel di semua platform |
| 📈 Price Trend | Tren harga historis per destinasi & periode |

---

## 📈 Progress

- [x] Kontrak scraper tunggal & CLI `hotelops scrape`
- [x] Scraper Agoda (v2)
- [ ] Stabilisasi scraper Traveloka & Tiket.com
- [ ] M1: DuckDB ingest (`db.py`, `ingest.py`) & `meta.scrape_run`
- [ ] M2: dbt Silver models (`staging` → `int_hotels_unified`)
- [ ] M3: Entity resolution (`hotel_xwalk`) & `mart_rate_parity`
- [ ] M4: Mart tren harga & market overview
- [ ] M5: Dashboard FastAPI + Jinja2
- [ ] M6: Pipeline otomatis & monitoring freshness

---

## ⚠️ Disclaimer

Proyek ini dibuat untuk **tujuan riset dan portofolio akademis**. Scraping dilakukan dengan memperhatikan:
- Jeda waktu antar request untuk menghindari beban server
- Tidak menyimpan data yang bersifat personal
- Data tidak digunakan untuk kepentingan komersial

---

## 👤 Author

**Muh. Afrizal Nur**


[![GitHub](https://img.shields.io/badge/GitHub-username-black?logo=github)](https://github.com/username)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-username-blue?logo=linkedin)](https://linkedin.com/in/username)

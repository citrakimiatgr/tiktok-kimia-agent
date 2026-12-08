# AI Agent TikTok Kimia Harian (Bahasa Indonesia)

Pipeline otomasi harian end-to-end berbasis **Python + Gemini API + FFmpeg + TikTok Content Posting API v2 (Mode Draft/Inbox)** yang menghasilkan minimal **1 video edukasi kimia vertikal (9:16)** berbahasa Indonesia setiap hari secara otomatis di Cloud (**GitHub Actions** atau **Docker/VPS**).

---

## Arsitektur Alur Kerja Harian

```text
Cron Harian (16:00 WIB / GitHub Actions)
  │
  ▼
1. Topic Manager (data/topic_seeds.json + data/history.json)
   - Rotasi kategori harian: Makanan → Skincare → Rumah Tangga → Unsur Unik → Mitos vs Fakta
   - Anti-duplikat: otomatis brainstorm topik baru via Gemini saat seed habis
  │
  ▼
2. Dual AI Script Agent (Gemini 4 Hydrogen)
   - Pass 1 (Scriptwriter): Naskah 35-50 detik Bahasa Indonesia (Hook 3 detik → Penjelasan → Twist → CTA)
   - Pass 2 (Fact-Checker): Audit akurasi senyawa/reaksi kimia & keamanan rumah tangga sebelum produksi
  │
  ▼
3. Media Generator (Per Scene agar sinkronisasi presisi)
   - Visual 9:16: Gemini Nano Banana 2.1 (ilustrasi 3D sains + makro sinematik tanpa teks)
   - Voiceover ID: Gemini 3.8 Flash-Lite TTS (atau opsi GRATIS: Edge-TTS `id-ID-ArdiNeural`)
  │
  ▼
4. FFmpeg Video Composer (1080×1920, 30fps, H.264/AAC)
   - Efek gerak halus Ken Burns (zoom/pan) pada setiap scene
   - Subtitle gaya karaoke TikTok (sorotan kata kuning) + badge judul di zona aman UI TikTok
   - Opsional musik latar bebas hak cipta (auto-ducking)
  │
  ▼
5. TikTok Content Posting API v2 (Mode Draft / Inbox)
   - Auto-refresh OAuth token + chunked binary upload
   - Video langsung masuk ke Kotak Masuk / Draft aplikasi TikTok Anda (tinggal 1 klik Publish + tambah trending sound!)
   - Caption & hashtag otomatis dicetak di GitHub Actions Summary & disimpan di `caption.txt`
```

---

## Langkah Setup Cepat (Sekali Saja)

### 1. Siapkan API Key Google Gemini
1. Buka [Google AI Studio](https://aistudio.google.com/apikey) dan buat API Key baru.
2. Catat nilainya sebagai `GEMINI_API_KEY`.

### 2. Siapkan Aplikasi TikTok Developer (Mode Draft/Inbox)
1. Login ke [TikTok for Developers](https://developers.tiktok.com/) lalu klik **Manage apps → Connect a new app**.
2. Tambahkan produk **Login Kit** dan **Content Posting API**.
3. Pastikan scope **`video.upload`** aktif (scope ini khusus untuk mengirim video ke *Inbox/Draft* dan jauh lebih mudah dipakai di mode Sandbox/unverified dibandingkan *Direct Post* publik).
4. Tambahkan **Redirect URI**: `http://localhost:8765/callback` pada pengaturan Login Kit.
5. Jika aplikasi masih di **Sandbox**, tambahkan akun TikTok kamu di menu *Sandbox → Target Users*.
6. Salin **Client Key** dan **Client Secret**.

### 3. Ambil `TIKTOK_REFRESH_TOKEN` (Sekali di Komputer Lokal)
Install Python 3.11+ dan FFmpeg di komputer kamu, lalu jalankan:

```bash
cp .env.example .env
# Edit .env dan isi GEMINI_API_KEY, TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET

pip install -r requirements.txt
python -m src.main --setup-tiktok-auth
```

Browser akan terbuka untuk login TikTok dan menyetujui izin `video.upload`. Setelah selesai, terminal akan mencetak `TIKTOK_REFRESH_TOKEN`.

### 4. Uji Coba Lokal (Sebelum Aktifkan Cloud)
- **Uji pipeline + FFmpeg tanpa biaya API sama sekali:**
  ```bash
  python -m src.main --dry-run
  ```
- **Uji generate 1 video kimia asli (tanpa upload ke TikTok dulu):**
  ```bash
  python -m src.main --skip-upload
  ```
- **Uji generate + kirim ke Draft TikTok:**
  ```bash
  python -m src.main
  ```

---

## Deployment Otomatis di Cloud (GitHub Actions — Gratis & Jalan 24/7)

1. Buat repository GitHub baru (bisa **Private**) dan push folder proyek ini ke sana.
2. Buka **Settings → Secrets and variables → Actions → New repository secret**, lalu tambahkan 4 secret:
   - `GEMINI_API_KEY`
   - `TIKTOK_CLIENT_KEY`
   - `TIKTOK_CLIENT_SECRET`
   - `TIKTOK_REFRESH_TOKEN`
3. *(Opsional)* Di tab **Variables**, kamu bisa atur:
   - `TTS_PROVIDER` = `gemini` (default) atau `edge` (gratis 100% pakai suara `id-ID-ArdiNeural` / `id-ID-GadisNeural`)
   - `GEMINI_TTS_VOICE` = `Puck` / `Kore` / `Zephyr`
   - `TARGET_SCENES` = `6`
4. Selesai! Workflow di [daily_tiktok_kimia.yml](.github/workflows/daily_tiktok_kimia.yml) akan:
   - Berjalan otomatis **setiap hari pukul 16:00 WIB** (`0 9 * * *` UTC).
   - Bisa dijalankan kapan saja secara manual lewat menu **Actions → Daily TikTok Kimia Agent → Run workflow** (bahkan bisa isi topik kustom!).
   - Otomatis memperbarui `data/history.json` agar topik tidak pernah terulang.
   - Menampilkan **Caption & Hashtag siap salin** di halaman *Job Summary* serta menyimpan file MP4 cadangan selama 14 hari.

---

## Opsi Deployment Alternatif (Docker / VPS / Cron)

```bash
docker build -t tiktok-kimia-agent .
docker run --rm --env-file .env \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/output:/app/output" \
  tiktok-kimia-agent
```

Jadwalkan perintah di atas memakai `crontab -e` pada VPS (misalnya `0 16 * * *`) atau panggil dari workflow **n8n**.

---

## Estimasi Biaya Harian
- **Mode Hemat (`TTS_PROVIDER=edge` + `gemini-4-hydrogen` + `gemini-nano-banana-2.1` 1K)**: sangat ekonomis (hanya biaya token teks + 5–6 gambar 1K per video, umumnya di kisaran beberapa ratus rupiah hingga ~Rp1.500–Rp3.000 per video).
- **Mode Full Gemini (`TTS_PROVIDER=gemini` dengan `gemini-3.8-flash-lite-tts`)**: suara bahasa Indonesia lebih ekspresif & natural dengan sedikit tambahan biaya TTS.

# MCP SMART Patrol

MCP lokal yang membaca **file patrol** (zip hasil Export Patrol SMART Desktop, satu zip per surat tugas/ST), membuat rekap per kegiatan, dan menyiapkan file yang perlu diunggah ke dashboard.

Alurnya: JSON mentah dari lapangan → impor ke SMART Desktop → **Export Patrol** per ST ke satu folder → MCP ini → unggah ke folder Drive `FilePatrol_SMART` → dashboard.

MCP ini tidak menjalankan SMART Desktop dan tidak membuka databasenya, jadi impor JSON dan Export Patrol tetap dilakukan di SMART Desktop.

## Pasang di Windows

1. Kumpulkan zip hasil Export Patrol di satu folder, misalnya `Documents\SMART_EXPORT`. Buat juga folder kosong untuk hasil, misalnya `Documents\SMART_HASIL`.
2. Klik dua kali `smart-patrol.mcpb`, atau di Claude Desktop buka Settings > Extensions, lalu seret file itu ke sana.
3. Pilih kedua folder tadi, lalu aktifkan ekstensinya. Pemakaian pertama perlu internet untuk mengunduh komponen Python.

Bila ekstensi tidak bisa berjalan, pasang [uv](https://docs.astral.sh/uv/) lalu tambahkan ini ke `claude_desktop_config.json` (Settings > Developer > Edit Config), dengan lokasi repositori dan folder disesuaikan:

```json
{
  "mcpServers": {
    "smart-patrol": {
      "command": "uv",
      "args": ["run", "--no-project", "--with", "mcp>=2.4,<3", "C:\\lokasi\\repo\\mcp-smart\\server.py"],
      "env": {
        "FOLDER_FILE_PATROL": "C:\\Users\\KOPLAK\\Documents\\SMART_EXPORT",
        "FOLDER_HASIL": "C:\\Users\\KOPLAK\\Documents\\SMART_HASIL"
      }
    }
  }
}
```

## Contoh perintah

| Perintah ke Claude | Fungsi yang dipakai |
|---|---|
| "Rekap kegiatan patroli bulan September 2026" | `daftar_kegiatan` |
| "Rekap ST 912" | `rekap_kegiatan` |
| "Periksa file patrol sebelum kuunggah" | `periksa_file_patrol` |
| "Kegiatan mana yang belum ada di dashboard?" | `bandingkan_dashboard` |
| "Simpan rekap semua kegiatan ke CSV" | `simpan_rekap` |
| "Siapkan file yang belum ada di dashboard" | `siapkan_unggahan` |

`siapkan_unggahan` menyalin zip ke `<folder hasil>\unggah`. Isi folder itu masih perlu diunggah sendiri ke Drive.

## Data yang terkirim ke Claude

Hanya rekap: ST, tanggal, mandat, resor, nama ketua, jarak, jumlah temuan, serta nama jenis satwa dan tumbuhan. Koordinat, komentar, foto, nama pelaku, dan nama masyarakat tidak dikirim. Zip yang disiapkan untuk diunggah tetap berisi data lengkap.

## Membuat ulang paket

Jalankan `python mcp-smart/buat_paket.py` setelah `data/kamus-smart.json`, `data/datamodel.xml`, `assets/resor.geojson`, atau `scripts/konversi_patroli.py` berubah, lalu pasang ulang paketnya.

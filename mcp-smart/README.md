# MCP SMART Patrol

MCP lokal yang membaca **file patrol** (zip hasil Export Patrol SMART Desktop, satu zip per surat tugas/ST), membuat rekap per kegiatan, dan menyiapkan file yang perlu diunggah ke dashboard.

Alurnya: JSON mentah dari lapangan → impor ke SMART Desktop → **Export Patrol** per ST ke satu folder → MCP ini → unggah ke folder Drive `FilePatrol_SMART` → dashboard.

MCP ini tidak menjalankan SMART Desktop dan tidak membuka databasenya, jadi impor JSON dan Export Patrol tetap dilakukan di SMART Desktop. Untuk ST yang belum sempat diimpor, `ubah_json` bisa membuat file patrol langsung dari JSON.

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
| "Folder mana yang masih JSON?" | `daftar_json` |
| "Ubah JSON ST 597 menjadi file patrol" | `ubah_json` |
| "Betulkan nomor ST. 1681.zip" | `betulkan_nomor_st` |

`siapkan_unggahan` menyalin zip ke `<folder hasil>\unggah`. Isi folder itu masih perlu diunggah sendiri ke Drive.

## JSON menjadi file patrol

JSON lapangan hanya berisi kode UUID. Artinya dibaca dari `data/kode-lapangan.json`, yang disusun dengan mencocokkan JSON dan Export Patrol dari ST yang sama. Yang perlu diketahui:

- Kode yang belum dikenal tidak ditebak. Atributnya dikosongkan, observasi yang kategorinya belum dikenal dilewati, dan semuanya dilaporkan di `kode_belum_dikenal`.
- Sebagian kode dikenali dari laporan .doc buatan SMART (tanggal dan koordinatnya sama dengan JSON). Bila nama itu belum pernah muncul di Export Patrol, kuncinya disusun dari namanya, didaftar di `turunan` pada `data/kode-lapangan.json`, dan dilaporkan di `kunci_disusun_dari_nama`. Dashboard menampilkan namanya dengan benar, tetapi SMART Desktop bisa menolak kunci itu saat impor.
- Suntingan yang dibuat di SMART Desktop setelah impor tidak ada di JSON. Bila ST sudah ada di SMART Desktop, pakai Export Patrol.
- Nomor ST tidak ada di JSON, jadi harus disebutkan.
- Hasilnya untuk dashboard. Mengimpornya ke SMART Desktop belum diuji.
- Nama dan NIP pegawai ada di `pegawai.json`, yang tidak boleh masuk ke repositori ini.

## Data yang terkirim ke Claude

Hanya rekap: ST, tanggal, mandat, resor, nama ketua, jarak, jumlah temuan, serta nama jenis satwa dan tumbuhan. Koordinat, komentar, foto, nama pelaku, dan nama masyarakat tidak dikirim. Zip yang disiapkan untuk diunggah tetap berisi data lengkap.

## Membuat ulang paket

Jalankan `python mcp-smart/buat_paket.py` setelah `data/kamus-smart.json`, `data/kode-lapangan.json`, `data/datamodel.xml`, `assets/resor.geojson`, atau `scripts/konversi_patroli.py` berubah, lalu pasang ulang paketnya. Supaya nama anggota terisi, sertakan `pegawai.json`: `python mcp-smart/buat_paket.py smart-patrol.mcpb lokasi/pegawai.json`.

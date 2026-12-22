"""Buat paket smart-patrol.mcpb untuk dipasang di Claude Desktop.

Susunan paket meniru repositori, sehingga server.py memakai skrip konversi, kamus, dan batas resor yang sama.
Pemakaian: python mcp-smart/buat_paket.py [file_keluaran] [pegawai.json]

pegawai.json (nama dan NIP) adalah data pribadi, jadi tidak ada di repositori. Tanpa file itu, anggota patroli dari
JSON tertulis "Belum dikenali".
"""
import sys
import zipfile
from pathlib import Path

SINI = Path(__file__).resolve().parent
ROOT = SINI.parent
ISI = {
    "manifest.json": SINI / "manifest.json",
    "pyproject.toml": SINI / "pyproject.toml",
    "mcp-smart/server.py": SINI / "server.py",
    "mcp-smart/json_patrol.py": SINI / "json_patrol.py",
    "scripts/konversi_patroli.py": ROOT / "scripts" / "konversi_patroli.py",
    "data/kamus-smart.json": ROOT / "data" / "kamus-smart.json",
    "data/kode-lapangan.json": ROOT / "data" / "kode-lapangan.json",
    "assets/resor.geojson": ROOT / "assets" / "resor.geojson",
}
if (ROOT / "data" / "datamodel.xml").exists():
    ISI["data/datamodel.xml"] = ROOT / "data" / "datamodel.xml"

if len(sys.argv) > 2:
    ISI["data/pegawai.json"] = Path(sys.argv[2])

keluaran = Path(sys.argv[1]) if len(sys.argv) > 1 else SINI / "smart-patrol.mcpb"
with zipfile.ZipFile(keluaran, "w", zipfile.ZIP_DEFLATED) as z:
    for nama, sumber in ISI.items():
        z.write(sumber, nama)
print(f"{keluaran} ({keluaran.stat().st_size // 1024} KB)")

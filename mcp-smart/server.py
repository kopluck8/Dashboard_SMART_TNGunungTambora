"""MCP server untuk file patrol SMART Desktop (zip hasil Export Patrol, satu zip per ST/kegiatan).

Membaca isi FOLDER_FILE_PATROL tanpa pernah mengubahnya. Hanya simpan_rekap, siapkan_unggahan, ubah_json, dan
betulkan_nomor_st yang menulis file, dan hanya ke FOLDER_HASIL. Pembacaan file patrol memakai scripts/konversi_patroli.py, sama
seperti GitHub Action dashboard, sehingga angkanya sama dengan yang nanti tampil di dashboard.

Yang dikirim ke Claude hanya rekap: tanpa koordinat, komentar, nama pelaku, atau nama masyarakat.
"""
import csv
import datetime as dt
import filecmp
import hashlib
import io
import os
import re
import shutil
import sys
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import quoteattr

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "mcp-smart")]
import json_patrol as jp  # noqa: E402
import konversi_patroli as kp  # noqa: E402

URL_RINGKASAN = os.environ.get("URL_RINGKASAN") or (
    "https://raw.githubusercontent.com/kopluck8/Dashboard_SMART_TNGunungTambora/main/data/patroli-ringkasan.csv")
KOLOM_JENIS = ("Jenis satwa", "Jenis tumbuhan")

mcp = MCPServer("smart-patrol", instructions=(
    "Membaca file patrol hasil Export Patrol SMART Desktop. Satu kegiatan = satu surat tugas (ST) = satu zip. "
    "Alur biasa: periksa_file_patrol, bandingkan_dashboard, lalu siapkan_unggahan. JSON lapangan yang belum punya "
    "file patrol: daftar_json, lalu ubah_json; selalu sampaikan kode yang belum dikenal dan peringatannya. File di folder hasil masih "
    "harus diunggah pengguna ke folder Google Drive FilePatrol_SMART. Jawab dalam bahasa Indonesia."))


class DataModelCatat(kp.DataModel):
    """DataModel yang mencatat kode SMART tanpa nama, karena kode itu akan tampil mentah di dashboard."""

    def __init__(self, *a):
        super().__init__(*a)
        self.asing = set()

    def nama_kategori(self, key):
        if key not in self.kategori:
            self.asing.add(f"kategori {key}")
        return super().nama_kategori(key)

    def nama_atribut(self, key):
        if key not in self.atribut:
            self.asing.add(f"atribut {key}")
        return super().nama_atribut(key)

    def nama_item(self, akey, ikey):
        if (akey, ikey) not in self.item:
            self.asing.add(f"pilihan {akey}: {ikey}")
        return super().nama_item(akey, ikey)


def folder_sumber():
    v = os.environ.get("FOLDER_FILE_PATROL", "")
    if not v or not Path(v).is_dir():
        raise ToolError(f"Folder file patrol tidak ditemukan: {v or '(belum diatur)'}. Atur di pengaturan ekstensi.")
    return Path(v)


def folder_hasil():
    v = os.environ.get("FOLDER_HASIL", "")
    if not v:
        raise ToolError("Folder hasil belum diatur di pengaturan ekstensi.")
    p = Path(v).resolve()
    if p.is_relative_to(folder_sumber().resolve()):  # salinan akan terbaca lagi sebagai ST ganda
        raise ToolError("Folder hasil harus berada di luar folder file patrol.")
    p.mkdir(parents=True, exist_ok=True)
    return p


_resor = None
_cache = {}


def baca_zip(path):
    """Baca satu zip menjadi dict kegiatan. Zip yang rusak menghasilkan {'galat': ...}."""
    global _resor
    stat = path.stat()
    tanda = (stat.st_mtime_ns, stat.st_size)
    if path in _cache and _cache[path][0] == tanda:
        return _cache[path][1]
    if _resor is None:
        _resor = kp.Resor(ROOT / "assets" / "resor.geojson")
    try:
        with zipfile.ZipFile(path) as z:
            nama = z.namelist()
            xml = [n for n in nama if n.lower().endswith(".xml") and "/" not in n]
            if len(xml) != 1:
                raise ValueError(f"berisi {len(xml)} file XML patroli, seharusnya 1")
            isi = z.read(xml[0])
        root = kp.ET.fromstring(isi)
        if root.tag != kp.NS + "patrol":
            raise ValueError("bukan file Export Patrol SMART")
        dm = DataModelCatat(ROOT / "data" / "datamodel.xml", ROOT / "data" / "kamus-smart.json")
        obs, legs = kp.baca_patroli(isi, path.name, dm, _resor)
        lampiran = {n.rsplit("/", 1)[-1].lower() for n in nama}
        hilang = sorted({a.get("filename", "") for a in root.iter(kp.NS + "attachments")
                         if a.get("filename", "").lower() not in lampiran})
        k = {"path": path, "st": root.get("id") or path.stem, "obs": obs, "legs": legs,
             "asing": sorted(dm.asing), "foto_hilang": hilang}
    except Exception as e:  # satu file bermasalah tidak boleh menggagalkan file lain
        k = {"path": path, "galat": f"{type(e).__name__}: {e}"}
    _cache[path] = (tanda, k)
    return k


def semua_file():
    return [baca_zip(f) for f in sorted(folder_sumber().rglob("*")) if f.suffix.lower() == ".zip"]


def kegiatan_sah():
    return [k for k in semua_file() if "galat" not in k]


def cari_kegiatan(st):
    """Cocokkan nomor ST lengkap, atau nomornya saja ("912" cocok dengan ST.912/T.41/...)."""
    semua = kegiatan_sah()
    hasil = [k for k in semua if kp.kunci(k["st"]) == kp.kunci(st)]
    if not hasil:
        no = re.fullmatch(r"\s*(?:st)?[\s.]*(\d+)\s*", st, re.I)
        hasil = [k for k in semua if no and nomor_st(k["st"]) == no[1]]
    if not hasil:
        raise ToolError(f"Kegiatan {st} tidak ada di folder file patrol.")
    if len({kp.kunci(k["st"]) for k in hasil}) > 1:
        raise ToolError(f"{st} cocok dengan beberapa ST: {', '.join(k['st'] for k in hasil)}. Pakai nomor lengkap.")
    return hasil


def nomor_st(st):
    m = re.search(r"\d+", st)
    return m[0] if m else ""


def unik(nilai):
    return ", ".join(dict.fromkeys(v for v in nilai if v))


def ringkas(k):
    legs = k["legs"]
    return {
        "ST": k["st"],
        "Tanggal mulai": min((g["Tanggal mulai"] for g in legs), default=""),
        "Tanggal selesai": max((g["Tanggal selesai"] for g in legs), default=""),
        "Mandat": unik(g["Mandat"] for g in legs),
        "SPTN": unik(g["SPTN"] for g in legs),
        "Resor": unik(g["Resor"] for g in legs),
        "Ketua": unik(g["Ketua"] for g in legs),
        "Jumlah leg": len(legs),
        "Hari patroli": sum(g["Hari patroli"] for g in legs),
        "Panjang jalur (km)": round(sum(g["Panjang jalur (km)"] for g in legs), 2),
        "Jumlah waypoint": sum(g["Jumlah waypoint"] for g in legs),
        "Jumlah observasi": len(k["obs"]),
        "File": k["path"].name,
    }


def per_kategori(obs):
    return dict(Counter(o["Observation Category 0"] for o in obs).most_common())


@mcp.tool()
def daftar_kegiatan(bulan: str = "", mandat: str = "", resor: str = "") -> dict:
    """Daftar kegiatan patroli (satu baris per file patrol/ST) dengan tanggal, mandat, resor, jarak, dan jumlah temuan.

    bulan: saring menurut bulan mulai, format YYYY-MM. mandat dan resor: saring menurut sebagian nama.
    """
    baris = [r for r in map(ringkas, kegiatan_sah())
             if r["Tanggal mulai"].startswith(bulan) and mandat.lower() in r["Mandat"].lower()
             and resor.lower() in r["Resor"].lower()]
    baris.sort(key=lambda r: (r["Tanggal mulai"], r["ST"]))
    gagal = {k["path"].name: k["galat"] for k in semua_file() if "galat" in k}
    return {"jumlah": len(baris), "kegiatan": baris, "file_tidak_terbaca": gagal}


@mcp.tool()
def rekap_kegiatan(st: str) -> dict:
    """Rekap lengkap satu kegiatan: ringkasan, tiap leg, temuan per kategori, serta jenis satwa dan tumbuhan.

    st: nomor ST lengkap, atau nomornya saja bila hanya ada satu, misalnya "912".
    """
    hasil = []
    for k in cari_kegiatan(st):
        sub = Counter((o["Observation Category 0"], o["Observation Category 1"]) for o in k["obs"])
        hasil.append({
            **ringkas(k),
            "Temuan per kategori": per_kategori(k["obs"]),
            "Temuan per sub-kategori": {" > ".join(filter(None, s)): n for s, n in sub.most_common()},
            **{f"{kol} (jumlah catatan)": dict(Counter(o[kol] for o in k["obs"] if o.get(kol)).most_common())
               for kol in KOLOM_JENIS},
            "Leg": [{x: g[x] for x in ("Leg", "Tanggal mulai", "Tanggal selesai", "Transportasi", "Resor",
                                       "Jumlah anggota", "Jumlah waypoint", "Panjang jalur (km)")} for g in k["legs"]],
        })
    return {"kegiatan": hasil}


@mcp.tool()
def periksa_file_patrol() -> dict:
    """Periksa semua file patrol sebelum diunggah: zip rusak, ST ganda, foto hilang, leg tanpa jalur, titik di luar resor, kode tanpa nama."""
    masalah, asing = {}, Counter()
    file = semua_file()
    ganda = Counter(kp.kunci(k["st"]) for k in file if "galat" not in k)
    for k in file:
        if "galat" in k:
            masalah[k["path"].name] = [f"tidak terbaca ({k['galat']})"]
            continue
        m = []
        if ganda[kp.kunci(k["st"])] > 1:
            m.append(f"ST {k['st']} ada di {ganda[kp.kunci(k['st'])]} file")
        if re.search(r"\s", k["st"]):
            m.append(f"nomor ST memuat spasi: '{k['st']}'")
        if not k["obs"]:
            m.append("tidak ada observasi")
        tanpa = [g["Leg"] for g in k["legs"] if "_geom" not in g]
        if tanpa:
            m.append(f"leg tanpa jalur (track): {', '.join(tanpa)}")
        if k["foto_hilang"]:
            m.append(f"{len(k['foto_hilang'])} foto/lampiran disebut di XML tetapi tidak ada di zip")
        luar = sum(1 for o in k["obs"] if not o["Resor"])
        if luar:
            m.append(f"{luar} observasi lebih dari 3 km di luar batas resor")
        if m:
            masalah[k["path"].name] = m
        asing.update(k["asing"])
    return {"jumlah_file": len(file), "file_bermasalah": masalah,
            "kategori_tanpa_nama": {a: n for a, n in asing.most_common() if a.startswith("kategori ")},
            "jumlah_kode_tanpa_nama": len(asing),
            "kode_tanpa_nama_tersering": dict(asing.most_common(20)),
            "catatan_kode": "Angka = jumlah file yang memakai kode itu. Kode tanpa nama tampil mentah di dashboard, dan "
                            "temuan dengan kategori tanpa nama tidak masuk ke halaman kategorinya, sampai "
                            "data/datamodel.xml (ekspor data model SMART) ditambahkan ke repositori." if asing else ""}


def banding():
    try:
        with urllib.request.urlopen(URL_RINGKASAN, timeout=30) as r:
            baris = list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))
    except OSError as e:
        raise ToolError(f"Data dashboard tidak bisa dibuka, periksa internet: {e}") from e
    di_dash = {}
    for b in baris:
        d = di_dash.setdefault(kp.kunci(b["ST"]), {"st": b["ST"], "leg": 0, "waypoint": 0})
        d["leg"] += 1
        d["waypoint"] += int(b["Jumlah waypoint"])
    lokal = {}
    for k in kegiatan_sah():
        d = lokal.setdefault(kp.kunci(k["st"]), {"st": k["st"], "legs": {}})
        # Dashboard membuang leg yang sama bila satu ST ada di beberapa file, jadi hitung dengan aturan yang sama.
        for g in k["legs"]:
            d["legs"].setdefault((g["Leg"], g["Tanggal mulai"]), g["Jumlah waypoint"])
    baru = [v["st"] for q, v in lokal.items() if q not in di_dash]
    beda = []
    for q, v in lokal.items():
        d = di_dash.get(q)
        n = (len(v["legs"]), sum(v["legs"].values()))
        if d and n != (d["leg"], d["waypoint"]):
            beda.append({"ST": v["st"], "laptop": {"leg": n[0], "waypoint": n[1]},
                         "dashboard": {"leg": d["leg"], "waypoint": d["waypoint"]}})
    return baru, beda, [d["st"] for q, d in di_dash.items() if q not in lokal], len(lokal)


@mcp.tool()
def bandingkan_dashboard() -> dict:
    """Bandingkan file patrol di laptop dengan data yang sudah ada di dashboard: mana yang baru dan mana yang isinya berbeda."""
    baru, beda, hanya, n = banding()
    return {"belum_ada_di_dashboard": baru, "isi_berbeda": beda, "hanya_ada_di_dashboard": hanya,
            "sudah_sama": n - len(baru) - len(beda)}


@mcp.tool()
def simpan_rekap(bulan: str = "") -> dict:
    """Simpan rekap semua kegiatan ke rekap-kegiatan.csv di folder hasil: satu baris per ST, dengan jumlah temuan per kategori.

    bulan: hanya kegiatan yang mulai pada bulan itu, format YYYY-MM. Rekap lama dengan nama sama diganti.
    """
    if not re.fullmatch(r"(\d{4}-\d{2})?", bulan):
        raise ToolError("Format bulan harus YYYY-MM.")
    pilih = [(ringkas(k), per_kategori(k["obs"])) for k in kegiatan_sah()]
    pilih = sorted((p for p in pilih if p[0]["Tanggal mulai"].startswith(bulan)),
                   key=lambda p: (p[0]["Tanggal mulai"], p[0]["ST"]))
    if not pilih:
        raise ToolError("Tidak ada kegiatan yang cocok.")
    kategori = sorted({c for _, t in pilih for c in t})
    tujuan = folder_hasil() / f"rekap-kegiatan{'-' + bulan if bulan else ''}.csv"
    with open(tujuan, "w", newline="", encoding="utf-8-sig") as fh:  # BOM agar Excel membaca UTF-8
        w = csv.DictWriter(fh, fieldnames=[*pilih[0][0], *kategori], restval=0)
        w.writeheader()
        w.writerows({**r, **t} for r, t in pilih)
    return {"file": str(tujuan), "jumlah_kegiatan": len(pilih)}


@mcp.tool()
def siapkan_unggahan(st: list[str] | None = None) -> dict:
    """Salin file patrol ke folder hasil/unggah, siap diunggah ke Google Drive FilePatrol_SMART.

    st: daftar nomor ST. Bila kosong, semua kegiatan yang belum ada di dashboard. File sumber tidak diubah,
    dan file yang sudah ada di folder unggah tidak ditimpa.
    """
    nomor = st if st else banding()[0]
    # Pastikan semua ST ditemukan sebelum menyalin satu pun.
    pilih = {k["path"]: k for s in nomor for k in cari_kegiatan(s)}
    tujuan = folder_hasil() / "unggah"
    tujuan.mkdir(exist_ok=True)
    disalin, sama, beda = [], [], []
    for path in pilih:
        t = tujuan / path.name
        if t.exists():
            (sama if filecmp.cmp(path, t, shallow=False) else beda).append(path.name)
        else:
            shutil.copy2(path, t)
            disalin.append(path.name)
    return {"folder": str(tujuan), "disalin": disalin, "sudah_ada": sama,
            "tidak_disalin_karena_versi_lain_sudah_ada": beda}


def isi_folder_json(folder):
    """Baca JSON lapangan satu folder: [(nama, isi, legs)], tanpa salinan yang isinya sama persis."""
    hasil, lihat, masalah = [], {}, []
    for f in sorted(folder.iterdir()):
        if f.suffix.lower() != ".json":
            continue
        isi = f.read_bytes()
        tanda = hashlib.md5(isi).hexdigest()
        if tanda in lihat:
            masalah.append(f"{f.name} sama persis dengan {lihat[tanda]}, dilewati")
            continue
        lihat[tanda] = f.name
        try:
            hasil.append((f.name, isi, jp.baca_json(isi)))
        except (ValueError, KeyError, TypeError) as e:
            masalah.append(f"{f.name} tidak terbaca ({e})")
    # Satu ST biasanya paling lama lima hari. Jarak lebih dari 7 hari dari tanggal tengah berarti kemungkinan salah folder.
    tengah = sorted(legs[0]["mulai"] for _, _, legs in hasil)
    for nama, _, legs in hasil:
        if abs(legs[0]["mulai"] - tengah[len(tengah) // 2]) > dt.timedelta(days=7):
            masalah.append(f"{nama} bertanggal {legs[0]['mulai']:%Y-%m-%d}, jauh dari file lain; mungkin salah folder")
    return hasil, masalah


@mcp.tool()
def daftar_json(folder: str = "") -> dict:
    """Daftar folder berisi JSON lapangan: tanggal, jumlah file, file kembar atau salah folder, dan apakah sudah ada zip di folder itu.

    folder: saring menurut sebagian nama folder, misalnya nomor ST. Kosong = semua folder.
    """
    sumber = folder_sumber()
    baris = []
    for d in sorted({f.parent for f in sumber.rglob("*") if f.suffix.lower() == ".json"}):
        nama = str(d.relative_to(sumber))
        if folder.lower() not in nama.lower():
            continue
        data, masalah = isi_folder_json(d)
        tanggal = sorted(g["mulai"] for _, _, legs in data for g in legs)
        baris.append({"folder": nama, "jumlah_json": len(data), "peringatan": masalah,
                      "tanggal": [f"{t:%Y-%m-%d}" for t in (tanggal[:1] + tanggal[-1:])],
                      "zip_di_folder": [f.name for f in d.iterdir() if f.suffix.lower() == ".zip"]})
    if not baris:
        raise ToolError("Tidak ada folder JSON yang cocok.")
    return {"jumlah_folder": len(baris), "folder": baris}


def tujuan_zip(st):
    if not re.fullmatch(r"ST\.\s?\d+/\S.*\d{4}", st):
        raise ToolError("Tulis nomor ST lengkap, misalnya ST.597/T.41/TU/DIPA/05/2026.")
    t = folder_hasil() / "file-patrol" / (re.sub(r"[^A-Za-z0-9]", "_", st) + ".zip")
    t.parent.mkdir(exist_ok=True)
    if t.exists():
        raise ToolError(f"{t} sudah ada. Pindahkan atau hapus dulu bila ingin membuat ulang.")
    return t


@mcp.tool()
def ubah_json(folder: str, st: str, tanggal_mulai: str = "", tanggal_selesai: str = "",
              sptn: str = "SPTN Wilayah II Pekat") -> dict:
    """Ubah JSON lapangan satu ST menjadi satu file patrol (zip) di folder hasil/file-patrol.

    folder: nama folder dari daftar_json. st: nomor ST lengkap; nomor ini tidak ada di JSON, jadi tanyakan bila belum pasti.
    tanggal_mulai, tanggal_selesai: format YYYY-MM-DD, untuk membuang JSON yang salah folder.
    sptn: nama SPTN seperti di SMART. Kode yang belum dikenal tidak ditebak dan dilaporkan di kode_belum_dikenal.
    """
    sumber = folder_sumber().resolve()
    d = (sumber / folder).resolve()
    if not d.is_dir() or not d.is_relative_to(sumber):
        raise ToolError(f"Folder {folder} tidak ada di folder file patrol. Pakai nama dari daftar_json.")
    for t in (tanggal_mulai, tanggal_selesai):
        if t and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            raise ToolError("Format tanggal harus YYYY-MM-DD.")
    data, masalah = isi_folder_json(d)
    pakai = [(n, isi) for n, isi, legs in data
             if (tanggal_mulai or "0") <= f"{legs[0]['mulai']:%Y-%m-%d}" <= (tanggal_selesai or "9")]
    if not pakai:
        raise ToolError("Tidak ada JSON lapangan pada folder dan tanggal itu.")
    kamus = jp.Kamus(ROOT / "data" / "kode-lapangan.json", ROOT / "data" / "pegawai.json")
    tujuan = tujuan_zip(st)
    hasil = jp.buat_zip(st, [isi for _, isi in pakai], kamus, tujuan, sptn)
    return {**hasil, "file": str(tujuan), "json_dipakai": [n for n, _ in pakai],
            "json_dibuang_karena_tanggal": sorted({n for n, _, _ in data} - {n for n, _ in pakai}), "peringatan": masalah}


@mcp.tool()
def betulkan_nomor_st(file: str, st: str) -> dict:
    """Salin zip Export Patrol yang masih bernomor otomatis (misalnya KSDAE_000077) ke folder hasil/file-patrol dengan nomor ST yang benar.

    file: nama zip di folder file patrol. st: nomor ST lengkap. Zip asli tidak diubah.
    """
    cocok = [k for k in kegiatan_sah() if k["path"].name == file]
    if len(cocok) != 1:
        raise ToolError(f"{file} ditemukan {len(cocok)} kali di folder file patrol, seharusnya 1.")
    tujuan = tujuan_zip(st)
    ganti_nomor(cocok[0]["path"], st, tujuan)
    return {"file": str(tujuan), "nomor_lama": cocok[0]["st"], "nomor_baru": st}


def ganti_nomor(asal, st, tujuan):
    with zipfile.ZipFile(asal) as a, zipfile.ZipFile(tujuan, "x", zipfile.ZIP_DEFLATED) as b:
        for i in a.infolist():
            isi = a.read(i)
            if i.filename.lower().endswith(".xml") and "/" not in i.filename:
                kepala = re.search(rb"<(?:\w+:)?patrol\b[^>]*>", isi)
                baru = re.sub(rb'\bid="[^"]*"', lambda _: f"id={quoteattr(st)}".encode(), kepala[0], count=1)
                b.writestr(tujuan.stem + ".xml", isi.replace(kepala[0], baru, 1))
            else:
                b.writestr(i, isi)


if __name__ == "__main__":
    mcp.run()

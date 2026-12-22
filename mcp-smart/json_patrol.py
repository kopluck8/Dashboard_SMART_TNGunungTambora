"""Ubah JSON lapangan (SMDATA_*.json dari SMART Mobile) menjadi file patrol SMART (zip berisi XML dan foto).

JSON lapangan hanya berisi UUID untuk kategori, atribut, pilihan, mandat, dan pegawai. Artinya dibaca dari:
  data/kode-lapangan.json   kode data model, mandat, transportasi, stasiun, dan tim
  data/pegawai.json         nama pegawai (data pribadi: hanya ada di paket pribadi, tidak disimpan di repositori)
Kunci pada daftar "turunan" disusun dari nama di laporan SMART (kode dan namanya pasti, ejaan kuncinya belum
dicocokkan dengan ekspor), jadi disebut di laporan hasil.
Kode yang belum dikenal tidak pernah ditebak: kode itu dilaporkan, dan observasinya dilewati atau atributnya dikosongkan.
"""
import base64
import datetime as dt
import json
import struct
import zipfile
from collections import Counter
from xml.sax.saxutils import escape, quoteattr

import konversi_patroli as kp

NS = "http://www.smartconservationsoftware.org/xml/1.3/patrol"


class Kamus:
    def __init__(self, path_kode, path_pegawai=None):
        k = json.loads(path_kode.read_text(encoding="utf-8"))
        self.atribut, self.nilai, self.angka = k["atribut"], k["nilai"], set(k["angka"])
        self.turunan = set(k.get("turunan", []))  # kunci yang disusun dari nama di laporan SMART, bukan dari ekspor
        self.pegawai, self.kelompok = {}, []
        if path_pegawai and path_pegawai.exists():
            p = json.loads(path_pegawai.read_text(encoding="utf-8"))
            self.pegawai, self.kelompok = p["pegawai"], p["kelompok"]
        self.asing, self.disusun = Counter(), Counter()

    def cari(self, kode, jenis):
        v = self.nilai.get(kode)
        if v is None and kode:
            self.asing[f"{jenis} {kode}"] += 1
        elif v in self.turunan:
            self.disusun[v] += 1
        return v

    def anggota(self, uuid, ketua):
        """Daftar (id pegawai, nama depan, nama belakang, ketua?). Kelompok = orang yang selalu patroli bersama,
        sehingga namanya pasti hanya bila seluruh kelompok hadir."""
        hasil, sisa = [], set(uuid)
        for u in uuid:
            if u in self.pegawai:
                hasil.append((*self.pegawai[u], u == ketua))
                sisa.discard(u)
        for g in self.kelompok:
            if set(g["uuid"]) <= sisa and ketua not in g["uuid"]:
                hasil += [(*o, False) for o in g["orang"]]
                sisa -= set(g["uuid"])
        for u in sorted(sisa):
            self.asing[f"pegawai {u}"] += 1
            hasil.append(("", "Belum dikenali", u[2:8], u == ketua))
        return hasil


def waktu(s):
    # Jam lokal seperti yang tampil di perangkat; zona waktunya tidak dipakai SMART.
    return dt.datetime.fromisoformat(s[:19])


def baca_json(isi):
    """Pecah satu JSON lapangan menjadi leg. ChangePatrol memulai leg baru di patroli yang sama."""
    d = json.loads(isi.decode("utf-8-sig") if isinstance(isi, bytes) else isi)
    fitur = d.get("features") if isinstance(d, dict) else None
    if not fitur or not any("sighting" in f.get("properties", {}) for f in fitur):
        raise ValueError("bukan JSON lapangan SMART")
    peristiwa, titik = [], []
    for f in fitur:
        p, xy = f["properties"], f["geometry"]["coordinates"]
        s = p.get("sighting") or {}
        t = waktu(p["dateTime"])
        if p.get("SMART_ObservationType") == "waypoint":
            titik.append((t, xy[0], xy[1]))
        elif s:
            peristiwa.append((int(s.get("SMART_ObsCounter", 0)), t, xy, s))
    peristiwa.sort(key=lambda e: e[0])
    legs = []
    for _, t, xy, s in peristiwa:
        jenis = s.get("SMART_ObservationType")
        if jenis in ("NewPatrol", "ChangePatrol") or not legs:
            if legs:
                legs[-1]["selesai"] = t
            legs.append({"info": s, "patroli": s.get("SMART_PatrolID"), "id": str(s.get("SMART_PatrolLegCounter", 1)),
                         "mulai": t, "selesai": t, "jeda": [], "obs": [], "titik": []})
        leg = legs[-1]
        if jenis == "PausePatrol":
            leg["jeda"].append([t, None])
        elif jenis == "ResumePatrol" and leg["jeda"] and leg["jeda"][-1][1] is None:
            leg["jeda"][-1][1] = t
        elif jenis == "Observation":
            leg["obs"].append((t, xy, s))
        leg["selesai"] = max(leg["selesai"], t)
    for t, x, y in sorted(titik):
        cocok = [g for g in legs if g["mulai"] <= t <= g["selesai"]]
        if cocok:
            cocok[-1]["titik"].append((t, x, y))
    return legs


def wkb_jalur(titik):
    """MultiLineString Z big-endian seperti ekspor SMART; Z berisi waktu (milidetik)."""
    b = struct.pack(">BIIBII", 0, 0x80000005, 1, 0, 0x80000002, len(titik))
    for t, x, y in titik:
        b += struct.pack(">3d", x, y, (t - dt.datetime(1970, 1, 1)).total_seconds() * 1000)
    return b.hex()


def km(titik):
    return sum(kp.jarak_m(a[1:], b[1:]) for a, b in zip(titik, titik[1:])) / 1000


def buat_zip(st, daftar_isi, kamus, tujuan, sptn):
    """Tulis satu file patrol dari beberapa JSON milik ST yang sama. Mengembalikan laporan isinya."""
    legs, lihat = [], set()
    for isi in daftar_isi:
        for leg in baca_json(isi):
            kunci = (leg["patroli"], leg["id"])  # file yang sama sering tersalin dua kali
            if kunci not in lihat:
                lihat.add(kunci)
                legs.append(leg)
    if not legs:
        raise ValueError("tidak ada data patroli di JSON")
    legs.sort(key=lambda g: g["mulai"])
    kamus.asing, kamus.disusun = Counter(), Counter()
    foto, x = [], []
    n_obs = n_lewat = 0

    def nilai(tag, v):
        if v:
            x.append(f'<ns2:{tag} languageCode="in" value={quoteattr(v)}/>')

    for leg in legs:
        s = leg["info"]
        x.append(f'<ns2:legs startDate="{leg["mulai"]:%Y-%m-%d}" endDate="{leg["selesai"]:%Y-%m-%d}" id={quoteattr(leg["id"])}>')
        nilai("transportType", kamus.cari(s.get("SMART_PatrolTransport"), "transportasi"))
        uuid = [k for k, v in s.items() if k.startswith("e:") and v]
        for nip, depan, belakang, ketua in kamus.anggota(uuid, s.get("SMART_Leader")):
            x.append(f'<ns2:members givenName={quoteattr(depan)} familyName={quoteattr(belakang)} '
                     f'employeeId={quoteattr(nip)} isPilot="false" isLeader="{str(ketua).lower()}"/>')
        hari = leg["mulai"].date()
        while hari <= leg["selesai"].date():
            awal = max(leg["mulai"], dt.datetime.combine(hari, dt.time()))
            akhir = min(leg["selesai"], dt.datetime.combine(hari, dt.time(23, 59, 59)))
            jeda = sum(round((min(b or leg["selesai"], akhir) - max(a, awal)).total_seconds() / 60)
                       for a, b in leg["jeda"] if a <= akhir and (b or leg["selesai"]) >= awal)
            x.append(f'<ns2:days date="{hari}" startTime="{awal:%H:%M:%S}" endTime="{akhir:%H:%M:%S}" restMinutes="{float(jeda)}">')
            grup = {}
            for t, xy, o in leg["obs"]:
                if t.date() == hari:
                    grup.setdefault(o.get("SMART_SightingGroupId") or id(o), []).append((t, xy, o))
            for isi_grup in grup.values():
                t, xy, o1 = isi_grup[0]
                baris = []
                for _, _, o in isi_grup:
                    b = observasi(o, kamus, foto)
                    n_obs, n_lewat = n_obs + bool(b), n_lewat + (not b)
                    baris += b
                if baris:
                    x.append(f'<ns2:waypoints id="{o1.get("SMART_ObsCounter")}" x="{xy[0]!r}" y="{xy[1]!r}" time="{t:%H:%M:%S}">'
                             "<ns2:groups>" + "".join(baris) + "</ns2:groups></ns2:waypoints>")
            jalur = [p for p in leg["titik"] if p[0].date() == hari]
            if len(jalur) > 1:
                x.append(f'<ns2:track geom="{wkb_jalur(jalur)}" distance="{km(jalur)}"/>')
            x.append("</ns2:days>")
            hari += dt.timedelta(days=1)
        nilai("mandate", kamus.cari(s.get("SMART_Mandate"), "mandat"))
        x.append("</ns2:legs>")

    senjata = str(any(g["info"].get("SMART_Armed") for g in legs)).lower()
    tim = next((v for g in legs if (v := kamus.nilai.get(g["info"].get("SMART_Team")))), "")
    kepala = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<ns2:patrol xmlns:ns2="{NS}" patrolType="GROUND" '
              f'startDate="{legs[0]["mulai"]:%Y-%m-%d}" endDate="{max(g["selesai"] for g in legs):%Y-%m-%d}" '
              f'isArmed="{senjata}" id={quoteattr(st)}><ns2:objective/>'
              + (f'<ns2:team languageCode="in" value={quoteattr(tim)}/>' if tim else "")
              + f'<ns2:station languageCode="in" value={quoteattr(sptn)}/>')
    with zipfile.ZipFile(tujuan, "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr(tujuan.stem + ".xml", kepala + "\n".join(x) + "</ns2:patrol>")
        for i, f in enumerate(foto, 1):
            z.writestr(f"attachments/ct_photo_{i}.JPEG", f, zipfile.ZIP_STORED)
    return {"file": tujuan.name, "ST": st, "leg": len(legs), "observasi": n_obs, "observasi_dilewati": n_lewat, "foto": len(foto),
            "tanggal": [f"{legs[0]['mulai']:%Y-%m-%d}", f"{max(g['selesai'] for g in legs):%Y-%m-%d}"],
            "kode_belum_dikenal": dict(kamus.asing), "kunci_disusun_dari_nama": dict(kamus.disusun)}


def observasi(o, kamus, foto):
    """XML satu observasi, atau [] bila kategorinya belum dikenal."""
    kategori = next((v for k, v in sorted(o.items()) if k.startswith("c:")), None)
    kat = kamus.cari(f"c:{kategori}", "kategori")
    if not kat:
        return []
    b = [f"<ns2:observations categoryKey={quoteattr(kat)}>"]
    for k, v in o.items():
        if not k.startswith("a:") or v in (None, ""):
            continue
        uuid = k.split(":")[2]
        key = kamus.atribut.get(uuid)
        if not key:
            kamus.asing[f"atribut {uuid}"] += 1
            continue
        if isinstance(v, bool):
            isi = f"<ns2:bValue>{str(v).lower()}</ns2:bValue>"
        elif isinstance(v, str) and v[:2] in ("l:", "t:"):
            item = kamus.cari(v, f"pilihan {key}")
            if not item:
                continue
            isi = f"<ns2:itemKey>{escape(item)}</ns2:itemKey>"
        elif key in kamus.angka:
            try:
                isi = f"<ns2:dValue>{float(v)}</ns2:dValue>"
            except ValueError:
                isi = f"<ns2:sValue>{escape(str(v))}</ns2:sValue>"
        else:
            isi = f"<ns2:sValue>{escape(str(v))}</ns2:sValue>"
        b.append(f"<ns2:attributes attributeKey={quoteattr(key)}>{isi}</ns2:attributes>")
    for k in sorted((k for k in o if k.startswith("SMART_Photo")), key=lambda k: (len(k), k)):
        if isinstance(o[k], str) and o[k]:
            foto.append(base64.b64decode(o[k].split(",", 1)[-1]))
            b.append(f'<ns2:attachments filename="ct_photo_{len(foto)}.JPEG"/>')
    b.append("</ns2:observations>")
    return ["".join(b)]


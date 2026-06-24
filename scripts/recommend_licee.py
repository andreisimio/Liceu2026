#!/usr/bin/env python3
"""
Sugerează ordinea liceelor (cu codul de specializare 2026) pe fișa de opțiuni,
pe baza istoricului mediilor de admitere din "LiceeB-*.xlsx".

Citește datele din Excel cu openpyxl și face toate calculele matematic,
ca să nu depindă de citirea/interpretarea manuală a unui fișier cu 300+ rânduri.

Exemplu:
    python3 recommend_licee.py --romana 9.20 --matematica 8.80 --profil Real
"""
import argparse
import glob
import math
import os
import sys

try:
    import openpyxl
except ImportError:
    sys.exit(
        "Modulul 'openpyxl' nu este instalat. Instalează-l cu:\n"
        "  pip install --break-system-packages openpyxl\n"
        "(sau într-un virtualenv: pip install openpyxl)"
    )

SHEET_NAME = "1.Profile licee B"

COL = {
    "tip": 1, "nume": 2, "profil": 3, "specializare": 4,
    "limba": 5, "bilingv": 6, "adresa": 8,
    "medie_2025": 16, "medie_2024": 17, "medie_2023": 18,
    "locuri_2026": 48, "locuri_2025": 49,
    "id_liceu": 56, "lat": 57, "lon": 58,
    "cod_2026": 60,
}

VOCATIONAL_HINTS = ("Teologic", "Program Sportiv", "Romano-Catolic", "Greco-Catolic", "Waldorf", "Militar")


def trunc2(x):
    """Trunchiere la 2 zecimale, fără rotunjire (cf. metodologiei oficiale)."""
    return math.floor(x * 100 + 1e-9) / 100


def find_default_file(base_dir):
    candidates = sorted(glob.glob(os.path.join(base_dir, "LiceeB-*.xlsx")))
    if not candidates:
        return None
    return candidates[-1]  # ex: "LiceeB-2026.06.xlsx" > "LiceeB-2025.v05.xlsx"


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def weighted_cutoff(m2025, m2024, m2023, weights=(0.5, 0.3, 0.2)):
    pairs = [(m2025, weights[0]), (m2024, weights[1]), (m2023, weights[2])]
    available = [(v, w) for v, w in pairs if v is not None]
    if not available:
        return None
    total_w = sum(w for _, w in available)
    return sum(v * w for v, w in available) / total_w


def load_rows(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[SHEET_NAME]
    rows = []
    for r in range(2, ws.max_row + 1):
        tip = ws.cell(row=r, column=COL["tip"]).value
        if tip is None:
            continue
        locuri_2026 = ws.cell(row=r, column=COL["locuri_2026"]).value
        if not locuri_2026:  # None sau 0 => specializare neplanificată pt. 2026
            continue
        row = {k: ws.cell(row=r, column=v).value for k, v in COL.items()}
        rows.append(row)
    return rows


def classify(diff, margin_safe, margin_risk):
    if diff >= margin_safe:
        return "SIGUR"
    if diff >= 0:
        return "ACCESIBIL"
    if diff >= -margin_risk:
        return "RISC ASUMAT"
    return "SUB NIVEL"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--romana", type=float, required=True, help="Nota la EN, proba de Limba și literatura română")
    ap.add_argument("--matematica", type=float, required=True, help="Nota la EN, proba de Matematică")
    ap.add_argument("--materna", type=float, default=None, help="Nota la EN, proba de limbă maternă (doar dacă e cazul)")
    ap.add_argument("--absolvire", type=float, default=None,
                     help="Media generală de absolvire V-VIII (informativ; criteriu de departajare, NU intră în medie)")
    ap.add_argument("--profil", default=None,
                     help="Filtru text (virgulă=OR), căutat în Profil/Specializare/Tip Liceu, ex: 'Real,Matematica-Informatica'")
    ap.add_argument("--lat", type=float, default=None, help="Latitudinea adresei de domiciliu")
    ap.add_argument("--lon", type=float, default=None, help="Longitudinea adresei de domiciliu")
    ap.add_argument("--max-distance", type=float, default=None, help="Distanță maximă în linie dreaptă (km)")
    ap.add_argument("--margin-safe", type=float, default=0.10, help="Marjă (puncte) peste cutoff estimat => SIGUR")
    ap.add_argument("--margin-risk", type=float, default=0.20, help="Marjă (puncte) sub cutoff estimat => RISC ASUMAT")
    ap.add_argument("--calibrare-shift", type=float, default=0.0,
                     help="Decalaj constant (puncte) aplicat peste estimarea istorică, calculat din distribuția "
                          "reală a anului curent (vezi scripts/fetch_ierarhie.py) vs. o referință istorică")
    ap.add_argument("--show-all", action="store_true", help="Arată și opțiunile SUB NIVEL (sub marja de risc)")
    ap.add_argument("--file", default=None, help="Cale către fișierul LiceeB-*.xlsx (implicit: cel mai recent găsit)")
    args = ap.parse_args()

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = args.file or find_default_file(base_dir)
    if not path or not os.path.isfile(path):
        sys.exit("Nu am găsit un fișier LiceeB-*.xlsx. Specifică --file <cale>.")

    grades = [args.romana, args.matematica] + ([args.materna] if args.materna is not None else [])
    media_admitere = trunc2(sum(grades) / len(grades))

    rows = load_rows(path)

    profil_terms = [t.strip().lower() for t in args.profil.split(",")] if args.profil else None

    results = []
    for row in rows:
        if profil_terms:
            haystack = " ".join(str(row.get(k) or "") for k in ("profil", "specializare", "tip", "nume")).lower()
            if not any(t in haystack for t in profil_terms):
                continue

        dist_km = None
        if args.lat is not None and args.lon is not None and row["lat"] and row["lon"]:
            dist_km = haversine_km(args.lat, args.lon, row["lat"], row["lon"])
            if args.max_distance is not None and dist_km > args.max_distance:
                continue

        cutoff_est = weighted_cutoff(row["medie_2025"], row["medie_2024"], row["medie_2023"])
        if cutoff_est is None:
            status = "FĂRĂ ISTORIC"
            diff = None
        else:
            cutoff_est = trunc2(cutoff_est + args.calibrare_shift)
            diff = trunc2(media_admitere - cutoff_est)
            status = classify(diff, args.margin_safe, args.margin_risk)

        if status == "SUB NIVEL" and not args.show_all:
            continue

        notes = []
        bilingv = row.get("bilingv") or "-"
        if bilingv != "-" and "cu examen" in bilingv.lower():
            notes.append("necesită probă de verificare lb. modernă (cu examen)")
        if any(h.lower() in str(row.get("tip") or "").lower() for h in VOCATIONAL_HINTS):
            notes.append("necesită probă de aptitudini/interviu (admitere vocațională)")
        if not row.get("cod_2026"):
            notes.append("cod 2026 indisponibil în fișier — verifică broșura")

        results.append({**row, "cutoff_est": cutoff_est, "diff": diff, "status": status,
                         "dist_km": dist_km, "notes": "; ".join(notes)})

    # Ordine: descrescător după cutoff estimat (cel mai "greu" feasible primul), apoi fără istoric la final.
    results.sort(key=lambda x: (x["cutoff_est"] is None, -(x["cutoff_est"] or 0)))

    print(f"Fișier date: {os.path.basename(path)}")
    print(f"Medie de admitere (EN, {len(grades)} probe, trunchiată la 2 zecimale): {media_admitere:.2f}")
    if args.absolvire is not None:
        print(f"Media de absolvire V-VIII (doar criteriu de departajare la egalitate): {args.absolvire:.2f}")
    if args.calibrare_shift:
        print(f"Calibrare aplicată: {args.calibrare_shift:+.2f} (cutoff-uri ajustate față de estimarea istorică brută)")
    print(f"Marjă SIGUR: +{args.margin_safe:.2f} | Marjă RISC ASUMAT: -{args.margin_risk:.2f}")
    print(f"Opțiuni găsite: {len(results)}\n")

    header = f"{'#':<3} {'Cod26':<6} {'Status':<14} {'Cutoff~26':<9} {'Diff':<6} {'Liceu':<38} {'Profil / Specializare':<32} {'Note'}"
    print(header)
    print("-" * len(header))
    for i, r in enumerate(results, 1):
        cutoff_s = f"{r['cutoff_est']:.2f}" if r["cutoff_est"] is not None else "  -  "
        diff_s = f"{r['diff']:+.2f}" if r["diff"] is not None else "  -  "
        liceu = f"{r['tip']} {r['nume']}"
        profspec = f"{r['profil']} - {r['specializare']}"
        if r["bilingv"] and r["bilingv"] != "-":
            profspec += f" ({r['bilingv']})"
        line = (f"{i:<3} {str(r['cod_2026'] or '?'):<6} {r['status']:<14} {cutoff_s:<9} {diff_s:<6} "
                f"{liceu[:38]:<38} {profspec[:32]:<32} {r['notes']}")
        print(line)

    print("\nATENȚIE: verifică obligatoriu codurile de mai sus cu broșura oficială de admitere 2026 "
          "înainte de a le scrie pe fișa de opțiuni (pot exista erori de transcriere în fișierul sursă).")


if __name__ == "__main__":
    main()

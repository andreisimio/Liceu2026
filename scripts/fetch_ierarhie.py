#!/usr/bin/env python3
"""
Descarcă paginat ierarhia (cod + medie, FĂRĂ nume/CNP) pentru un județ, de pe
pagina de rapoarte a ministerului, și calculează statistici agregate ale
distribuției reale a mediilor de admitere din anul curent.

ATENȚIE — citește înainte de a rula:
- Paginile de tip "CandFromJudIAD.aspx" sunt disponibile public DOAR în
  fereastra activă a sesiunii de admitere (ex: ~8-9 iulie, când se publică
  ierarhia). Înainte de acea dată vor da HTTP 404 — e normal, nu o eroare
  de script.
- Structura exactă a URL-ului (path, parametri) se poate schimba de la un
  an la altul. Caută mereu cu WebSearch URL-ul curent înainte de a rula
  acest script cu --base-url, nu presupune că cel din anul trecut e identic.
- Euristica de extragere a mediilor (extract_grades) e generică (caută
  numere izolate gen X.XX în celule de tabel) și NU a fost verificată
  contra paginii reale (inaccesibilă în afara sesiunii). Dacă nu găsește
  nimic, rulează cu --debug-dump pentru a inspecta HTML-ul brut și
  ajustează funcția.
- Nu extrage și nu salvează nume/CNP — doar valori numerice (medii).

Exemplu:
    python3 fetch_ierarhie.py --jud 4 \\
        --base-url "https://evaluare.edu.ro/Evaluare/CandFromJudIAD.aspx" \\
        --output ierarhie_2026_bucuresti.csv
"""
import argparse
import csv
import html
import re
import sys
import time
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "https://evaluare.edu.ro/Evaluare/CandFromJudIAD.aspx"
GRADE_RE = re.compile(r"^(10\.00|[0-9]\.[0-9]{2})$")


def fetch_page(base_url, jud, poz, page_n, timeout=20):
    url = f"{base_url}?Jud={jud}&Poz={poz}&PageN={page_n}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return url, resp.status, resp.read().decode(charset, errors="replace")


def extract_grades(page_html):
    """Euristică generică: caută în fiecare <td> un text care e EXACT o
    medie plauzibilă (1.00-10.00). Necesită reverificare contra paginii
    reale, vezi avertismentul din docstring-ul modulului."""
    grades = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page_html, re.S | re.I):
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I):
            text = html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
            m = GRADE_RE.match(text)
            if m:
                val = float(m.group(1))
                if 1.0 <= val <= 10.0:
                    grades.append(val)
    return grades


def percentile(sorted_vals, p):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * p
    f, c = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jud", default="4",
                     help="Codul județului în aplicația ministerului (Bucuresti ~ 4, văzut într-un URL din 2025 — "
                          "neconfirmat pentru ciclul curent, verifică cu WebSearch)")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="URL de bază al paginii de raport (fără query string)")
    ap.add_argument("--page-size", type=int, default=50, help="Pas presupus pentru --Poz la fiecare pagină nouă")
    ap.add_argument("--max-pages", type=int, default=1000, help="Plafon de siguranță pentru numărul de pagini parcurse")
    ap.add_argument("--delay", type=float, default=0.3, help="Pauză (secunde) între cereri")
    ap.add_argument("--output", default="ierarhie.csv", help="Fișier CSV de salvare a mediilor extrase")
    ap.add_argument("--debug-dump", default=None,
                     help="Dacă parsarea nu găsește nimic pe prima pagină, salvează HTML brut aici pentru inspecție")
    args = ap.parse_args()

    all_grades = []
    prev_grades = None
    page_n = 1
    poz = 0

    while page_n <= args.max_pages:
        try:
            url, status, page_html = fetch_page(args.base_url, args.jud, poz, page_n)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                sys.exit(
                    f"HTTP 404 la {e.url}.\n"
                    "Pagina nu e (încă) live — probabil ierarhia anului curent nu a fost publicată, "
                    "sau structura URL s-a schimbat. Caută din nou cu WebSearch URL-ul curent."
                )
            sys.exit(f"Eroare HTTP {e.code} la {e.url}.")
        except urllib.error.URLError as e:
            sys.exit(f"Eroare de rețea: {e.reason}")

        grades = extract_grades(page_html)

        if page_n == 1 and not grades:
            if args.debug_dump:
                with open(args.debug_dump, "w", encoding="utf-8") as f:
                    f.write(page_html)
                sys.exit(
                    f"Pagina a răspuns (HTTP {status}) dar euristica curentă n-a găsit nicio medie. "
                    f"HTML brut salvat în {args.debug_dump} — inspectează structura tabelului și "
                    "ajustează extract_grades() înainte de a relua."
                )
            sys.exit(
                f"Pagina a răspuns (HTTP {status}) dar euristica curentă n-a găsit nicio medie. "
                "Rulează din nou cu --debug-dump <fisier> pentru a inspecta HTML-ul brut."
            )

        if not grades or grades == prev_grades:
            break  # am trecut de ultima pagină cu date, sau paginarea se repetă

        all_grades.extend(grades)
        prev_grades = grades
        page_n += 1
        poz += args.page_size
        time.sleep(args.delay)

    if not all_grades:
        sys.exit("Nu s-a extras nicio medie. Verifică URL-ul și structura paginii.")

    all_grades.sort()
    n = len(all_grades)
    mean = sum(all_grades) / n
    median = percentile(all_grades, 0.5)

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["medie"])
        for g in all_grades:
            writer.writerow([f"{g:.2f}"])

    print(f"Pagini parcurse: {page_n - 1}")
    print(f"Candidați extrași: {n}")
    print(f"Medie oraș: {mean:.4f}")
    print(f"Mediană: {median:.2f}")
    for p in (0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99):
        print(f"Percentila {int(p * 100):>2}%: {percentile(all_grades, p):.2f}")
    print(f"Salvat în: {args.output}")
    print(
        "\nNOTĂ: ăsta e un calibraj STATISTIC pe baza distribuției reale a anului curent, "
        "nu cutoff-ul final per liceu — vezi secțiunea B din admitere-liceu.md pentru cutoff-ul real, "
        "disponibil abia după repartizarea computerizată."
    )


if __name__ == "__main__":
    main()

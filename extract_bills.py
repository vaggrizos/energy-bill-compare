"""Διαβάζει λογαριασμούς ΗΡΩΝ (PDF) και κρατά ΜΟΝΟ αριθμούς.

Δεν αποθηκεύει όνομα, διεύθυνση, ΑΦΜ, αριθμό παροχής, μετρητή ή κωδικούς πληρωμής.
Λειτουργεί με «λευκή λίστα»: κρατάει μόνο τα πεδία που φαίνονται παρακάτω, οπότε
τίποτε άλλο από το PDF δεν μπαίνει στο αρχείο.

Χρήση:
    python extract_bills.py <φάκελος με PDF> <φάκελος δεδομένων>
    π.χ. python extract_bills.py C:\\λογαριασμοί my_data

Γράφει το <φάκελος δεδομένων>/bills.json. Χρειάζεται: pip install pymupdf
"""
import json, re, sys
from datetime import datetime
from pathlib import Path


def num(s):
    """'1.067,50' -> 1067.5"""
    return float(s.replace(".", "").replace(",", "."))


def find(pattern, text, cast=num, group=1):
    m = re.search(pattern, text)
    return cast(m.group(group)) if m else None


def days_between(a, b):
    d1, d2 = (datetime.strptime(x, "%d/%m/%Y") for x in (a, b))
    return (d2 - d1).days + 1


def pdf_text(path):
    import pymupdf as fitz
    with fitz.open(path) as doc:
        t = "\n".join(page.get_text() for page in doc)
    # Οι λογαριασμοί χρησιμοποιούν το σύμβολο µ (micro) αντί για το ελληνικό μ, και ∆ αντί για Δ.
    return t.replace("µ", "μ").replace("∆", "Δ")


N = r"(-?[\d.]*\d,\d+|\d+)"  # αριθμός με ελληνική μορφή


def parse_power(t):
    period = re.search(r"(\d\d/\d\d/\d{4}) - (\d\d/\d\d/\d{4})", t)
    lines = [
        {"kwh": num(k), "price": num(p), "amount": num(a)}
        for k, p, a in re.findall(r"Χρέωση Προμήθειας (\d+) kWh X ([\d,]+) €/kWh\s*=\s*([\d,]+)", t)
    ]
    return {
        "type": "electricity",
        "provider": "ΗΡΩΝ",
        "plan": find(r"Εμπορικό Πρόγραμμα\s*\n([^\n]+)", t, str),
        "period_start": period.group(1), "period_end": period.group(2),
        "days": days_between(period.group(1), period.group(2)),
        "kwh": find(r"καταναλώθηκε\s*\n\s*" + N + r"\s*kWh", t),
        "kva": find(r"Συμφ\. Ισχύς\(kVA\)\s*\n(\d+)", t),
        "supply_lines": lines,
        "supply_total": find(r"Χρεώσεις Προμήθειας Ρεύματος\s*\nA\s*\n" + N, t),
        "regulated_total": find(r"Ρυθμιζόμενες Χρεώσεις\**\s*\nB\s*\n" + N, t),
        "supplementary_total": find(r"Συμπληρωματικές Χρεώσεις\s*\nΓ\s*\n" + N, t),
        "municipal_total": find(r"Χρεώσεις Δήμου\s*\nE\s*\n" + N, t),
        "ert": find(r"Τέλος υπέρ ΕΡΤ\s*\nΣΤ\s*\n" + N, t),
        "vat": find(r"Φόρος Προστιθέμενης Αξίας\s*\n" + N, t),
        "subsidy": find(r"Κρατική Επιδότηση Τ\.Ε\.Μ\.\s*\n" + N, t),
        "total": find(r"Σύνολο Τρέχοντος Λογαριασμού\s*=\s*" + N, t),
    }


def parse_gas(t):
    period = re.search(r"(\d\d/\d\d/\d{4}) - (\d\d/\d\d/\d{4})", t)
    sup = re.search(r"Χρέωση Προμήθειας περιόδου\s*\n[\d/]+\s*\n[\d/]+\s*\n\d+\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N, t)
    free = re.search(r"Δωρεάν Ποσότητα[^\n]*\n[\d/]+\s*\n[\d/]+\s*\n\d+\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N, t)
    nm3 = re.search(r"Κατανάλωση Nm³\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N, t)
    return {
        "type": "gas",
        "provider": "ΗΡΩΝ",
        "plan": find(r"Εμπορικό Πρόγραμμα\s*\n([^\n]+)", t, str),
        "period_start": period.group(1), "period_end": period.group(2),
        "days": days_between(period.group(1), period.group(2)),
        "kwh": find(r"καταναλώθηκε\s*\n\s*" + N + r"\s*kWh", t),
        "capacity_kwh_h": find(N + r"\s*kWh/h", t),
        "list_price": num(sup.group(2)) if sup else None,
        "supply_amount": num(sup.group(3)) if sup else None,
        "free_kwh": num(free.group(1)) if free else 0.0,
        "free_amount": num(free.group(3)) if free else 0.0,
        "fixed": find(r"\nΠάγιο\s*\n" + N, t) or 0.0,
        "supply_total": find(r"A\s*►\s*\n" + N, t),
        "regulated_total": find(r"B\s*►\s*\n" + N, t),
        "supplementary_total": find(r"Γ\s*►\s*\n" + N, t),
        "vat": find(r"Σύνολο Φ\.Π\.Α\. 6%\s*\n[\d.,]+ x 6 %\s*\n" + N, t),
        "subsidy": find(r"Κρατική Επιδότηση Τ\.Ε\.Μ\.\s*\n" + N, t),
        "kwh_per_nm3": num(nm3.group(1)) if nm3 else None,
        "nm3": num(nm3.group(4)) if nm3 else None,
        "total": find(r"Σύνολο Τρέχοντος Λογαριασμού\s*=\s*" + N, t),
    }


def parse(path):
    t = pdf_text(path)
    if "ΗΡΩΝ" not in t:
        raise ValueError("δεν είναι λογαριασμός ΗΡΩΝ")
    if "Enaon" in t or "Φυσικού Αερίου" in t:
        return parse_gas(t)
    if "ΔΕΔΔΗΕ" in t or "Ρεύματος" in t:
        return parse_power(t)
    raise ValueError("άγνωστος τύπος λογαριασμού")


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    bills = []
    for pdf in sorted(src.glob("*.pdf")):
        try:
            b = parse(pdf)
        except Exception as e:
            print(f"ΠΑΡΑΛΕΙΨΗ {pdf.name}: {e}")
            continue
        missing = [k for k, v in b.items() if v is None and not (b["kwh"] == 0 and k in ("list_price", "supply_amount", "kwh_per_nm3", "nm3"))]
        print(f"OK  {b['type']:11s} {b['period_start']}-{b['period_end']} {b['kwh']} kWh  {b['total']} €"
              + (f"   (δεν βρέθηκαν: {', '.join(missing)})" if missing else ""))
        bills.append(b)
    bills.sort(key=lambda b: (b["type"], datetime.strptime(b["period_start"], "%d/%m/%Y")))
    (out / "bills.json").write_text(json.dumps(bills, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nΓράφτηκαν {len(bills)} λογαριασμοί στο {out / 'bills.json'}")


if __name__ == "__main__":
    main()

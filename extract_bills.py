"""Διαβάζει λογαριασμούς ρεύματος και φυσικού αερίου (PDF) οποιουδήποτε παρόχου και κρατά ΜΟΝΟ αριθμούς.

Δεν αποθηκεύει όνομα, διεύθυνση, ΑΦΜ, αριθμό παροχής, μετρητή ή κωδικούς πληρωμής.
Λειτουργεί με «λευκή λίστα»: κρατά μόνο τα πεδία που φαίνονται παρακάτω (ημερομηνίες, kWh, ποσά).

Πώς δουλεύει:
  * Για παρόχους με «ειδικό αναγνώστη» (σήμερα: ΗΡΩΝ) διαβάζει όλες τις γραμμές του λογαριασμού.
  * Για όλους τους άλλους (ΔΕΗ, Protergia, nrg, Zenith, Enerwave, Volton, Φυσικό Αέριο ΕΕΕ κ.ά.)
    χρησιμοποιεί «γενικό αναγνώστη», που ψάχνει τις λέξεις που έχουν όλοι οι ελληνικοί λογαριασμοί
    (περίοδος, kWh, Δήμος, ΕΡΤ, ΦΠΑ, πληρωτέο ποσό). Ό,τι δεν βρει, το λέει, για να το
    συμπληρώσετε με το χέρι στο bills.csv.

Χρήση:
    python extract_bills.py <φάκελος με PDF> <φάκελος δεδομένων>
    π.χ. python extract_bills.py C:\\Λογαριασμοί my_data

Γράφει το <φάκελος δεδομένων>/bills.json. Χρειάζεται: pip install pymupdf
"""
import json, re, sys, unicodedata
from datetime import datetime
from pathlib import Path

PROVIDERS = {  # λέξη που εμφανίζεται στον λογαριασμό -> όνομα παρόχου
    "ΗΡΩΝ": "ΗΡΩΝ", "HERON": "ΗΡΩΝ", "ΔΗΜΟΣΙΑ ΕΠΙΧΕΙΡΗΣΗ ΗΛΕΚΤΡΙΣΜΟΥ": "ΔΕΗ", "ΔΕΗ": "ΔΕΗ", "PPC": "ΔΕΗ",
    "PROTERGIA": "Protergia", "NRG": "nrg", "ZENITH": "Zenith", "ZENIΘ": "Zenith", "ΖΕΝΙΘ": "Zenith",
    "ELPEDISON": "Enerwave", "ENERWAVE": "Enerwave", "VOLTON": "Volton", "ELIN": "Elin", "ΕΛΙΝ": "Elin",
    "EUNICE": "Eunice", "ΦΥΣΙΚΟ ΑΕΡΙΟ ΕΛΛΗΝΙΚΗ ΕΤΑΙΡΕΙΑ": "Φυσικό Αέριο ΕΕΕ", "WATT": "Watt+Volt",
    "VOLTERRA": "Volterra",
}


# ---------------------------------------------------------------- βοηθητικά

def num(s):
    """'1.067,50' -> 1067.5"""
    return float(s.replace(".", "").replace(",", "."))


def find(pattern, text, cast=num, group=1):
    m = re.search(pattern, text)
    return cast(m.group(group)) if m else None


def to_date(s):
    return datetime.strptime(s.replace(".", "/").replace("-", "/"), "%d/%m/%Y")


def days_between(a, b):
    return (to_date(b) - to_date(a)).days + 1


def plain(t):
    """Κεφαλαία χωρίς τόνους, για αναζήτηση λέξεων ανεξάρτητα από τη γραφή."""
    t = t.replace("µ", "μ").replace("∆", "Δ").replace("Ω", "Ω")
    t = "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")
    return t.upper()


def pdf_text(path):
    import pymupdf as fitz
    with fitz.open(path) as doc:
        t = "\n".join(page.get_text() for page in doc)
    return t.replace("µ", "μ").replace("∆", "Δ")


N = r"(-?[\d.]*\d,\d+|\d+)"     # αριθμός (ελληνική γραφή)
MONEY = r"(-?\d{1,3}(?:\.\d{3})*,\d{2})(?!\d)(?!\s*%)(?!\s*[XΧ×]\s*\d)"  # ποσό σε € με 2 δεκαδικά


# ---------------------------------------------------------------- γενικός αναγνώστης (όλοι οι πάροχοι)

def money_after(T, keywords, window=120):
    """Το πρώτο ποσό σε € μετά από μία από τις λέξεις-κλειδιά."""
    for k in keywords:
        for m in re.finditer(k, T):
            mm = re.search(MONEY, T[m.end():m.end() + window])
            if mm:
                return num(mm.group(1))
    return None


def parse_generic(t, kind, provider):
    T = plain(t)
    p = re.search(r"(\d{2}[/.]\d{2}[/.]\d{4})\s*[-–]\s*(\d{2}[/.]\d{2}[/.]\d{4})", T)
    if not p:
        raise ValueError("δεν βρέθηκε περίοδος κατανάλωσης")
    kwh = None
    for k in ("ΚΑΤΑΝΑΛΩΘΗΚΕ", "ΣΥΝΟΛΟ ΚΑΤΑΝΑΛΩΣΗΣ", "ΣΥΝΟΛΙΚΗ ΚΑΤΑΝΑΛΩΣΗ", "ΚΑΤΑΝΑΛΩΣΗ ΠΕΡΙΟΔΟΥ", "ΚΑΤΑΝΑΛΩΣΗ"):
        m = re.search(k + r"[\s\S]{0,80}?" + N + r"\s*KWH(?!/)", T)
        if m:
            kwh = num(m.group(1))
            break
    b = {
        "type": kind, "provider": provider, "plan": None, "reader": "γενικός (ελέγξτε τα νούμερα)",
        "period_start": p.group(1).replace(".", "/"), "period_end": p.group(2).replace(".", "/"),
        "days": days_between(p.group(1), p.group(2)),
        "kwh": kwh,
        "supply_total": money_after(T, [r"ΧΡΕΩΣΕΙΣ ΠΡΟΜΗΘΕΙΑΣ", r"ΑΝΤΑΓΩΝΙΣΤΙΚΕΣ ΧΡΕΩΣΕΙΣ", r"ΣΥΝΟΛΟ ΠΡΟΜΗΘΕΙΑΣ"]),
        "regulated_total": money_after(T, [r"ΡΥΘΜΙΖΟΜΕΝΕΣ ΧΡΕΩΣΕΙΣ"]),
        "vat": money_after(T, [r"Φ\.?Π\.?Α\.?"]),
        "total": money_after(T, [r"ΣΥΝΟΛΟ ΤΡΕΧΟΝΤΟΣ ΛΟΓΑΡΙΑΣΜΟΥ", r"ΤΡΕΧΟΝΤΟΣ ΛΟΓΑΡΙΑΣΜΟΥ", r"ΠΟΣΟ ΠΛΗΡΩΜΗΣ",
                                  r"ΠΛΗΡΩΤΕΟ ΠΟΣΟ", r"ΣΥΝΟΛΙΚΟ ΠΟΣΟ", r"ΠΟΣΟ ΠΡΟΣ ΠΛΗΡΩΜΗ"]),
    }
    if kind == "electricity":
        b["kva"] = find(r"(\d+(?:,\d+)?)\s*KVA", T)
        b["municipal_total"] = money_after(T, [r"ΧΡΕΩΣΕΙΣ ΔΗΜΟΥ", r"ΥΠΕΡ ΔΗΜΟΥ", r"ΔΗΜΟΤΙΚΑ ΤΕΛΗ"])
        b["ert"] = money_after(T, [r"ΤΕΛΟΣ ΥΠΕΡ ΕΡΤ", r"ΕΡΤ"])
    else:
        b["capacity_kwh_h"] = find(N + r"\s*KWH/H", T)
    return b


# ---------------------------------------------------------------- ειδικός αναγνώστης: ΗΡΩΝ

def heron_power(t):
    period = re.search(r"(\d\d/\d\d/\d{4}) - (\d\d/\d\d/\d{4})", t)
    lines = [{"kwh": num(k), "price": num(p), "amount": num(a)}
             for k, p, a in re.findall(r"Χρέωση Προμήθειας (\d+) kWh X ([\d,]+) €/kWh\s*=\s*([\d,]+)", t)]
    return {
        "type": "electricity", "provider": "ΗΡΩΝ", "reader": "ΗΡΩΝ",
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


def heron_gas(t):
    period = re.search(r"(\d\d/\d\d/\d{4}) - (\d\d/\d\d/\d{4})", t)
    sup = re.search(r"Χρέωση Προμήθειας περιόδου\s*\n[\d/]+\s*\n[\d/]+\s*\n\d+\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N, t)
    free = re.search(r"Δωρεάν Ποσότητα[^\n]*\n[\d/]+\s*\n[\d/]+\s*\n\d+\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N, t)
    nm3 = re.search(r"Κατανάλωση Nm³\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N + r"\s*\n" + N, t)
    return {
        "type": "gas", "provider": "ΗΡΩΝ", "reader": "ΗΡΩΝ",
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


SPECIAL = {("ΗΡΩΝ", "electricity"): heron_power, ("ΗΡΩΝ", "gas"): heron_gas}
# Για να προσθέσετε ειδικό αναγνώστη για άλλον πάροχο: γράψτε μια συνάρτηση σαν τις heron_* και βάλτε την εδώ.


# ---------------------------------------------------------------- αναγνώριση

def detect(t):
    T = plain(t)
    provider = next((name for key, name in PROVIDERS.items() if key in T), "άγνωστος")
    gas_words = ("ΦΥΣΙΚΟΥ ΑΕΡΙΟΥ", "ΦΥΣΙΚΟ ΑΕΡΙΟ", "ENAON", "ΕΔΑ ", "NM3", "NM³", "ΔΕΔΑ", "KWH/H")
    power_words = ("ΔΕΔΔΗΕ", "ΑΔΜΗΕ", "ΕΤΜΕΑΡ", "KVA", "ΥΚΩ")
    g = sum(w in T for w in gas_words)
    e = sum(w in T for w in power_words)
    if g == 0 and e == 0:
        raise ValueError("δεν μοιάζει με λογαριασμό ρεύματος ή αερίου")
    return provider, ("gas" if g > e else "electricity")


def parse(path, force_generic=False):
    t = pdf_text(path)
    provider, kind = detect(t)
    reader = SPECIAL.get((provider, kind))
    if reader and not force_generic:
        try:
            return reader(t)
        except Exception:
            pass  # αν αλλάξει η μορφή του λογαριασμού, πέφτουμε στον γενικό αναγνώστη
    return parse_generic(t, kind, provider)


REQUIRED = ("period_start", "period_end", "kwh", "total")
USEFUL = ("supply_total", "municipal_total", "ert")


def main():
    try:  # σωστά ελληνικά και σύμβολα και στα Windows
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--generic" in sys.argv
    if len(args) != 2:
        print(__doc__)
        sys.exit(1)
    src, out = Path(args[0]), Path(args[1])
    out.mkdir(parents=True, exist_ok=True)
    bills, todo = [], []
    for pdf in sorted(src.glob("*.pdf")):
        try:
            b = parse(pdf, force)
        except Exception as e:
            print(f"✖ ΠΑΡΑΛΕΙΨΗ {pdf.name}: {e}")
            continue
        miss = [k for k in REQUIRED + USEFUL if k in b and b[k] is None
                and not (b["type"] == "gas" and k in ("municipal_total", "ert"))]
        kind = "ρεύμα" if b["type"] == "electricity" else "αέριο"
        print(f"✔ {kind:6s} {b['provider']:10s} {b['period_start']}-{b['period_end']}  "
              f"{b['kwh']} kWh  {b['total']} €  [{b['reader']}]" + (f"  ⚠ λείπουν: {', '.join(miss)}" if miss else ""))
        if any(b.get(k) is None for k in REQUIRED):
            todo.append(pdf.name)
            continue
        bills.append(b)
    bills.sort(key=lambda b: (b["type"], to_date(b["period_start"])))
    (out / "bills.json").write_text(json.dumps(bills, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nΓράφτηκαν {len(bills)} λογαριασμοί στο {out / 'bills.json'}")
    if todo:
        print("\nΑυτοί οι λογαριασμοί δεν διαβάστηκαν πλήρως. Γράψτε τα νούμερά τους με το χέρι στο "
              f"{out / 'bills.csv'} (δείτε το example/bills.csv):\n  " + "\n  ".join(todo))


if __name__ == "__main__":
    main()

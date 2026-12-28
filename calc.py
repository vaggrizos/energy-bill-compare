"""Υπολογίζει πόσο θα πληρώνετε με κάθε πρόγραμμα ρεύματος και αερίου, με ΟΛΕΣ τις χρεώσεις
(ρυθμιζόμενες, Δήμος, ΕΡΤ, ΕΦΚ, ΦΠΑ 6%).

Χρήση (ο φάκελος δεδομένων έχει profile.json, offers.json και προαιρετικά bills.json):
    python calc.py                       # σύγκριση όλων των προσφορών (φάκελος: example)
    python calc.py --data my_data        # το ίδιο με τα δικά σας δεδομένα
    python calc.py --data my_data check  # έλεγχος: ο τύπος βγάζει τα ποσά των λογαριασμών σας;
    python calc.py --data my_data alerts [--save]  # σύντομη σύνοψη + ΕΙΔΟΠΟΙΗΣΗ: ΝΑΙ/ΟΧΙ (για τον αυτόματο έλεγχο)
    python calc.py --data my_data el 0.139 5              # ρεύμα: τιμή €/kWh, πάγιο €/μήνα
    python calc.py --data my_data el 0.139 12.9 0.189 200 # κλιμακωτό: τιμή, πάγιο, τιμή πάνω από όριο, όριο kWh
    python calc.py --data my_data gas 0.056 14.9          # αέριο: τελική τιμή €/kWh, πάγιο €/μήνα
    python calc.py --data my_data gas 0.10927 4.30 nosummer  # αέριο, χωρίς πάγιο Ιούνιο-Αύγουστο
"""
import json, os, sys
from pathlib import Path

HERE = Path(__file__).parent

# Ρυθμιζόμενες χρεώσεις (ίδιες σε όλους τους παρόχους). Τιμές 2026, ελεγμένες σε πραγματικούς λογαριασμούς.
# Αν αλλάξουν (π.χ. ΥΚΩ από 1/1/2027), αλλάζετε μόνο εδώ.
EL = {
    "network_per_kva_year": 6.766,  # δίκτυο διανομής, €/kVA/έτος
    "per_kwh": 0.01151 + 0.00349 + 0.017 + 0.0069,  # μεταφορά + διανομή + ΕΤΜΕΑΡ + ΥΚΩ (1η κλίμακα)
    "efk_per_kwh": 0.0022,  # Ειδικός Φόρος Κατανάλωσης
    "vat": 0.06,
}
GAS = {
    "per_kwh": 0.0021 + 0.0160903,  # μεταφορά + διανομή Enaon
    "capacity_rate": 0.93814,       # δυναμικότητα, € ανά kWh/h ανά έτος
    "efk_per_kwh": 0.00108 + 0.00051,  # ΕΦΚ + ειδικό τέλος (κατά προσέγγιση)
    "vat": 0.06,
}
DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


CSV_COLUMNS = ["είδος", "από", "έως", "kWh", "σύνολο_€", "προμήθεια_€", "δήμος_€", "ερτ_€"]


def load_csv(path):
    """Λογαριασμοί γραμμένοι με το χέρι (bills.csv). Ανοίγει και με Excel: διαχωριστικό ; ή , και δεκαδικά με κόμμα."""
    import csv
    from datetime import datetime
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines(), delimiter=";" if text.count(";") >= text.count(",") else ","))
    f = lambda x: float(str(x).replace(".", "").replace(",", ".")) if str(x or "").strip() else None
    out = []
    for r in rows:
        if not (r.get("είδος") or "").strip():
            continue
        a, b = r["από"].strip(), r["έως"].strip()
        days = (datetime.strptime(b, "%d/%m/%Y") - datetime.strptime(a, "%d/%m/%Y")).days + 1
        kind = "gas" if r["είδος"].strip().lower().startswith(("α", "a", "g")) else "electricity"
        out.append({"type": kind, "provider": "από bills.csv", "reader": "με το χέρι", "period_start": a, "period_end": b,
                    "days": days, "kwh": f(r["kWh"]), "total": f(r["σύνολο_€"]), "supply_total": f(r.get("προμήθεια_€")),
                    "municipal_total": f(r.get("δήμος_€")), "ert": f(r.get("ερτ_€"))})
    return out


def load(data_dir):
    d = Path(data_dir)
    j = lambda n: json.loads((d / n).read_text(encoding="utf-8")) if (d / n).exists() else None
    return j("profile.json"), j("offers.json"), (j("bills.json") or []) + load_csv(d / "bills.csv")


def municipal_per_day(profile, bills):
    """Δήμος + ΕΡΤ ανά ημέρα: από τους λογαριασμούς αν υπάρχουν, αλλιώς από το profile."""
    el = [b for b in bills if b["type"] == "electricity" and b.get("municipal_total") is not None and b.get("days")]
    if el:
        return sum(b["municipal_total"] + (b.get("ert") or 0) for b in el) / sum(b["days"] for b in el)
    return profile["electricity"]["municipal_and_ert_per_month"] / 30


def el_bill(kwh, supply, days, profile, mpd):
    """Λογαριασμός ρεύματος για «days» ημέρες, όταν η χρέωση προμήθειας (με πάγιο) είναι «supply» €."""
    kva = profile["electricity"].get("kva", 8)
    regulated = EL["network_per_kva_year"] * kva * days / 365 + EL["per_kwh"] * kwh
    efk = EL["efk_per_kwh"] * kwh
    special = 0.005 * (supply + regulated - 3.5)  # ειδικό τέλος 5‰
    return (supply + regulated + efk) * (1 + EL["vat"]) + special + mpd * days


def el_supply(kwh, price, fixed, price_above=None, tier_limit=None):
    if price_above is not None and tier_limit is not None:
        return min(kwh, tier_limit) * price + max(kwh - tier_limit, 0) * price_above + fixed
    return kwh * price + fixed


def gas_bill(kwh, supply, days, profile):
    """Λογαριασμός αερίου για «days» ημέρες, όταν η χρέωση προμήθειας (με πάγιο, μετά τις εκπτώσεις) είναι «supply» €."""
    cap = profile["gas"].get("capacity_kwh_h", 24)
    regulated = GAS["per_kwh"] * kwh + cap * GAS["capacity_rate"] * days / 365
    extra = GAS["efk_per_kwh"] * kwh + 0.01
    return (supply + regulated + extra) * (1 + GAS["vat"])


def el_row(p, profile, mpd):
    """Μέσος μηνιαίος λογαριασμός (τυπικός και μέγιστος μήνας) και σύνολο 1ου έτους."""
    args = (p["price"], p["fixed"], p.get("price_above"), p.get("tier_limit"))
    n = p.get("promo_months", 12)  # εισαγωγική τιμή για τους πρώτους n μήνες
    later = (p.get("price_after", p["price"]), p.get("fixed_after", p["fixed"]), None, None) if n < 12 else args
    e = profile["electricity"]
    months = e["kwh_by_month_jan_dec"]

    def year(kwh_of):
        return sum(el_bill(kwh_of(i), el_supply(kwh_of(i), *(args if i < n else later)), 30, profile, mpd)
                   for i in range(12))

    return year(lambda i: e["typical_kwh_per_month"]) / 12, year(lambda i: e["max_kwh_per_month"]) / 12, year(lambda i: months[i])


def gas_year(price, fixed, profile, no_summer_fixed=False):
    kwh = profile["gas"]["kwh_by_month_jan_dec"]
    total = 0.0
    for i in range(12):
        f = 0 if (no_summer_fixed and i in (5, 6, 7)) else fixed
        total += gas_bill(kwh[i], kwh[i] * price + f, DAYS[i], profile)
    return total


def check(profile, bills, mpd):
    print("Έλεγχος τύπου πάνω στους πραγματικούς λογαριασμούς (η χρέωση προμήθειας παίρνεται από τον λογαριασμό):\n")
    print(f"{'είδος':8s} {'περίοδος':23s} {'kWh':>8s} {'πραγματικό':>11s} {'τύπος':>8s} {'διαφορά':>8s}")
    for b in bills:
        if b.get("supply_total") is None or b.get("kwh") is None:
            print(f"{'-':8s} {b['period_start']}-{b['period_end']}   (παραλείπεται: λείπει η χρέωση προμήθειας)")
            continue
        if b["type"] == "electricity":
            model = el_bill(b["kwh"], b["supply_total"], b["days"], profile, mpd) - (b.get("subsidy") or 0)
        else:
            model = gas_bill(b["kwh"], b["supply_total"], b["days"], profile) - (b.get("subsidy") or 0)
        kind = "ρεύμα" if b["type"] == "electricity" else "αέριο"
        print(f"{kind:8s} {b['period_start']}-{b['period_end']} {b['kwh']:8.1f} {b['total']:9.2f} € "
              f"{model:6.2f} € {model - b['total']:+7.2f} €")


def months_of(p):
    """Διάρκεια δέσμευσης σε μήνες από το πεδίο duration («12μ, ...», «24M»). None = κυμαινόμενο/άγνωστο."""
    import re
    m = re.match(r"\s*(\d+)", str(p.get("duration", "")))
    return int(m.group(1)) if m else None


def alerts(profile, offers, mpd, data_dir, save):
    """Σύντομη σύνοψη για τον αυτόματο έλεγχο: οι καλύτερες προσφορές και ΕΙΔΟΠΟΙΗΣΗ: ΝΑΙ/ΟΧΙ."""
    al = profile.get("alerts", {})
    maxc = al.get("max_commitment_months", al.get("gas_max_commitment_months", 12))
    el, gas = [], []
    for p in offers["electricity"]:
        m, pk, y = el_row(p, profile, mpd)
        el.append({"name": p["name"], "month": m, "peak": pk, "year": y, "mo": months_of(p), "cur": p.get("current"),
                   "free": "χωρίς ρήτρα" in str(p.get("duration", ""))})
    for p in offers["gas"]:
        y = gas_year(p["price"], p["fixed"], profile, p.get("no_summer_fixed", False))
        import re
        req = p.get("requires") or (re.search(r"(?:με|απαιτεί) ρεύμα (\w+)", p["name"]) or [None, None])[1]
        gas.append({"name": p["name"], "month": y / 12, "year": y, "mo": months_of(p), "cur": p.get("current"), "req": req,
                    "free": "χωρίς ρήτρα" in str(p.get("duration", ""))})
    el.sort(key=lambda r: r["year"]); gas.sort(key=lambda r: r["year"])
    ok = lambda r: r["mo"] is not None and (r["mo"] <= maxc or r["free"])  # χωρίς ρήτρα = ευέλικτο
    mark = lambda r: ("✓" if ok(r) else " ") + f" {r['name'][:36]:36s}"
    dur = lambda r: f"{r['mo']}μ" if r["mo"] else "κυμ."

    print(f"ΡΕΥΜΑ  (✓ = έως {maxc} μήνες ή χωρίς ρήτρα)        τυπικός  μέγιστος  χρόνος")
    for r in el[:6]:
        print(f"{mark(r)} {r['month']:6.1f} € {r['peak']:7.1f} € {r['year']:6.0f} €  {dur(r)}")
    print("ΑΕΡΙΟ                                        χρόνος")
    for r in gas[:5]:
        print(f"{mark(r)} {r['year']:6.0f} €  {dur(r)}")
    be, bg = next((r for r in el if ok(r)), None), next((r for r in gas if ok(r) and not r["req"]), None)
    cur_el = sum(r["year"] for r in el if r["cur"]); cur_gas = sum(r["year"] for r in gas if r["cur"])
    if cur_el or cur_gas:
        print(f"Σήμερα: ρεύμα {cur_el:.0f} €/χρόνο, αέριο {cur_gas:.0f} €/χρόνο")
    # Συνδυασμός: ένα αέριο «με ρεύμα Χ» μετράει μόνο μαζί με ρεύμα του ίδιου παρόχου.
    pairs = [(e, g) for e in el if ok(e) for g in gas if ok(g) and (not g["req"] or e["name"].lower().startswith(g["req"].lower()))]
    if pairs:
        e, g = min(pairs, key=lambda t: t[0]["year"] + t[1]["year"])
        print(f"Καλύτερος συνδυασμός ✓: {e['name']} + {g['name']} = {e['year'] + g['year']:.0f} €/χρόνο"
              + (f", κέρδος {cur_el + cur_gas - e['year'] - g['year']:.0f} €" if cur_el and cur_gas else ""))

    why = []
    if be and be["month"] < al.get("electricity_typical_month_below_eur", 0) and be["peak"] < al.get("electricity_max_month_below_eur", 1e9):
        why.append(f"{be['name']}: {be['month']:.0f} €/μήνα (όριο {al['electricity_typical_month_below_eur']})")
    if bg and bg["year"] < al.get("gas_fixed_year_below_eur", 0):
        why.append(f"{bg['name']}: {bg['year']:.0f} €/χρόνο (όριο {al['gas_fixed_year_below_eur']})")
    gap = al.get("same_provider_gap_below_eur_per_month")
    home = {r["name"].split()[0] for r in el + gas if r["cur"]}
    for rows, best in ((el, be), (gas, bg)):
        same = next((r for r in rows if ok(r) and not r["cur"] and r["name"].split()[0] in home), None)
        if gap and best and same and same is not best and same["month"] - best["month"] < gap:
            why.append(f"{same['name']}: μόνο {same['month'] - best['month']:.1f} €/μήνα πάνω από το καλύτερο")
    state_f = Path(data_dir) / "best.json"
    prev = json.loads(state_f.read_text(encoding="utf-8")) if state_f.exists() else {}
    now = {"electricity_year": round(be["year"]) if be else None, "gas_year": round(bg["year"]) if bg else None}
    for k, best in (("electricity_year", be), ("gas_year", bg)):
        if prev.get(k) and now[k] and prev[k] - now[k] >= 36:
            why.append(f"{best['name']}: {(prev[k] - now[k]) / 12:.1f} €/μήνα φθηνότερο από τον προηγούμενο έλεγχο")
    if save:
        state_f.write_text(json.dumps(now, ensure_ascii=False) + "\n", encoding="utf-8")
    print("ΕΙΔΟΠΟΙΗΣΗ: " + ("ΝΑΙ · " + "; ".join(why) if why else "ΟΧΙ"))


def main():
    try:  # σωστά ελληνικά και σύμβολα και στα Windows
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    a = sys.argv[1:]
    data = os.environ.get("ENERGY_DATA", str(HERE / "example"))
    if a[:1] == ["--data"]:
        data, a = a[1], a[2:]
    profile, offers, bills = load(data)
    if profile is None:
        sys.exit(f"Δεν βρέθηκε το {Path(data) / 'profile.json'}")
    mpd = municipal_per_day(profile, bills)
    e = profile["electricity"]

    if a[:1] == ["alerts"]:
        return alerts(profile, offers, mpd, data, "--save" in a)
    if a[:1] == ["check"]:
        return check(profile, bills, mpd)
    if a[:1] == ["el"]:
        p = {"price": float(a[1]), "fixed": float(a[2])}
        if len(a) >= 5:
            p["price_above"], p["tier_limit"] = float(a[3]), float(a[4])
        m, pk, y = el_row(p, profile, mpd)
        print(f"{e['typical_kwh_per_month']} kWh: {m:.2f} €/μήνα | {e['max_kwh_per_month']} kWh: {pk:.2f} €/μήνα | χρόνος: {y:.0f} €")
        return
    if a[:1] == ["gas"]:
        ns = len(a) > 3 and a[3] == "nosummer"
        jan_kwh = profile["gas"]["kwh_by_month_jan_dec"][0]
        jan = gas_bill(jan_kwh, jan_kwh * float(a[1]) + float(a[2]), 31, profile)
        print(f"Ιανουάριος: {jan:.2f} € | χρόνος: {gas_year(float(a[1]), float(a[2]), profile, ns):.0f} €")
        return

    print(f"ΡΕΥΜΑ{'':43s} {e['typical_kwh_per_month']:>5} kWh  {e['max_kwh_per_month']:>5} kWh   χρόνος")
    rows = sorted(((el_row(p, profile, mpd), p) for p in offers["electricity"]), key=lambda r: r[0][2])
    for (m, pk, y), p in rows:
        print(f"{p['name'][:46]:48s} {m:8.1f} € {pk:8.1f} € {y:7.0f} €   {p.get('duration', '')}")
    print(f"\nΑΕΡΙΟ{'':43s}  χρόνος")
    rows = sorted(((gas_year(p["price"], p["fixed"], profile, p.get("no_summer_fixed", False)), p) for p in offers["gas"]),
                  key=lambda r: r[0])
    for y, p in rows:
        print(f"{p['name'][:46]:48s} {y:7.0f} €   {p.get('duration', '')}")


if __name__ == "__main__":
    main()

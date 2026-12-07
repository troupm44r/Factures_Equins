"""Extraction des données des factures PDF (format Crins des Vosges)."""
import io
import re
import unicodedata

import pdfplumber

LOCAL = {"88"}
PROCHE_LOCAL = {"68", "67", "52", "54", "70"}

ZONES = [
    "Local (88)",
    "Proche local (67, 68, 52, 54, 70)",
    "France (autres départements)",
    "France (code postal absent)",
    "Hors France",
]

RE_NUMERO = re.compile(r"N°\s*(F-\d{4}-\d+)")
RE_DATE = re.compile(r"Date d'émission\s+(\d{2}/\d{2}/\d{4})")
RE_CP = re.compile(r"\b(\d{5})\b")
RE_MONTANT = re.compile(r"-?[\d\s  ]+,\d{2}")


def _norm(txt):
    """Minuscules sans accents, pour comparer des textes."""
    txt = unicodedata.normalize("NFKD", txt)
    return "".join(c for c in txt if not unicodedata.combining(c)).lower().strip()


def _nombre(txt):
    txt = txt.replace("€", "").replace(" ", "").replace(" ", "").replace(" ", "")
    txt = txt.replace(",", ".")
    try:
        return float(txt)
    except ValueError:
        return None


def _lignes(mots, tolerance=3):
    """Regroupe des mots pdfplumber en lignes (liste de listes triées par x)."""
    lignes = []
    for m in sorted(mots, key=lambda m: (m["top"], m["x0"])):
        if lignes and abs(lignes[-1][0]["top"] - m["top"]) <= tolerance:
            lignes[-1].append(m)
        else:
            lignes.append([m])
    return [sorted(l, key=lambda m: m["x0"]) for l in lignes]


def _texte(mots):
    return " ".join(m["text"] for m in mots)


def zone_client(lignes_adresse):
    """Renvoie (zone, code_postal, pays) à partir des lignes d'adresse du client."""
    pays = "France"
    if lignes_adresse:
        derniere = lignes_adresse[-1].strip()
        # La dernière ligne est le pays si elle ne contient aucun chiffre
        if derniere and not re.search(r"\d", derniere):
            pays = derniere
    est_france = _norm(pays) in {"france", "france metropolitaine"}

    cp = None
    for l in lignes_adresse:
        trouve = RE_CP.findall(l)
        if trouve:
            cp = trouve[-1]

    if not est_france:
        return "Hors France", cp, pays
    if cp is None:
        return "France (code postal absent)", None, pays
    dep = cp[:2]
    if dep in LOCAL:
        return ZONES[0], cp, pays
    if dep in PROCHE_LOCAL:
        return ZONES[1], cp, pays
    return ZONES[2], cp, pays


def analyser_facture(data, nom_fichier=""):
    """Analyse un PDF (bytes). Renvoie un dict facture + la liste de ses lignes."""
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = list(pdf.pages)
        texte_p1 = pages[0].extract_text() or ""
        p1 = pages[0]
        mots_p1 = p1.extract_words(keep_blank_chars=False)

        # --- En-tête du tableau (pour connaître les colonnes) ---
        entete = next((m for m in mots_p1 if m["text"] == "Désignation"), None)
        haut_tableau = entete["top"] if entete else p1.height / 3

        # --- Bloc client : colonne de droite, au-dessus du tableau ---
        milieu = p1.width / 2
        mots_client = [m for m in mots_p1 if m["x0"] >= milieu - 20 and 80 < m["top"] < haut_tableau - 5]
        lignes_client = [_texte(l) for l in _lignes(mots_client)]
        nom_client = lignes_client[0] if lignes_client else ""
        adresse = lignes_client[1:]
        zone, cp, pays = zone_client(adresse)

        # --- Lignes d'articles (peuvent continuer sur plusieurs pages) ---
        articles = []
        cols = None
        for page in pages:
            mots = page.extract_words()
            en_tete = [m for m in mots if m["text"] in ("Désignation", "Unité", "Quantité", "Prix", "Montant")]
            noms = {m["text"]: m for m in en_tete}
            if "Quantité" in noms and "Unité" in noms:
                cols = {
                    "unite": noms["Unité"]["x0"] - 8,
                    "qte": noms["Quantité"]["x0"] - 8,
                    "prix": noms.get("Prix", noms["Quantité"])["x0"] - 8,
                    "montant": noms.get("Montant", noms["Quantité"])["x0"] - 8,
                }
                debut = noms["Quantité"]["top"] + 8
            elif cols is None:
                continue
            else:
                debut = 0
            # fin du tableau : "Conditions de paiement", "Total HT" ou pied de page
            fins = [m["top"] for m in mots if m["text"] in ("Conditions", "Total", "Généré") and m["top"] > debut]
            fin = min(fins) - 2 if fins else page.height

            zone_mots = [m for m in mots if debut <= m["top"] < fin]
            for ligne in _lignes(zone_mots):
                premier = ligne[0]
                nouvelle = premier["x0"] < 50 and premier["text"].isdigit()
                corps = ligne[1:] if nouvelle else ligne
                desig = [m for m in corps if m["x0"] < cols["unite"]]
                unite = [m for m in corps if cols["unite"] <= m["x0"] < cols["qte"]]
                qte = [m for m in corps if cols["qte"] <= m["x0"] < cols["prix"]]
                prix = [m for m in corps if cols["prix"] <= m["x0"] < cols["montant"]]
                montant = [m for m in corps if m["x0"] >= cols["montant"]]
                if nouvelle:
                    articles.append({
                        "designation": _texte(desig),
                        "description": "",
                        "unite": _texte(unite),
                        "quantite": _nombre(_texte(qte)) or 0,
                        "prix_unitaire": _nombre(_texte(prix)),
                        "montant_ht": _nombre(_texte(montant)),
                    })
                elif articles and desig:
                    # ligne de description sous la désignation
                    sep = " " if articles[-1]["description"] else ""
                    articles[-1]["description"] += sep + _texte(desig)

        texte_complet = "\n".join((p.extract_text() or "") for p in pages)

    num = RE_NUMERO.search(texte_p1)
    date = RE_DATE.search(texte_p1)
    total = re.search(r"Total HT\s+(" + RE_MONTANT.pattern + ")", texte_complet)

    facture = {
        "fichier": nom_fichier,
        "numero": num.group(1) if num else "",
        "date": date.group(1) if date else "",
        "client": nom_client,
        "adresse": " / ".join(adresse),
        "code_postal": cp or "",
        "departement": (cp[:2] if cp and zone != "Hors France" else ""),
        "pays": pays,
        "zone": zone,
        "total_ht": _nombre(total.group(1)) if total else None,
        "nb_lignes": len(articles),
    }
    for a in articles:
        a["numero"] = facture["numero"]
        a["zone"] = zone
    return facture, articles

"""Application Streamlit : analyse des factures du centre de tourisme équestre.

Lancement :  streamlit run app.py
"""
import io
import zipfile

import pandas as pd
import streamlit as st

from extraction import ZONES, analyser_facture

st.set_page_config(page_title="Analyse des factures", page_icon="🐴", layout="wide")
st.title("🐴 Analyse des factures")
st.caption("Déposez un fichier ZIP contenant les factures PDF.")


@st.cache_data(show_spinner=False)
def traiter_zip(contenu: bytes):
    factures, lignes, erreurs = [], [], []
    with zipfile.ZipFile(io.BytesIO(contenu)) as z:
        noms = [
            n for n in z.namelist()
            if n.lower().endswith(".pdf") and not n.startswith("__MACOSX") and "/._" not in n
        ]
        for nom in sorted(noms):
            try:
                f, a = analyser_facture(z.read(nom), nom.split("/")[-1])
                factures.append(f)
                lignes.extend(a)
            except Exception as e:  # PDF illisible ou format inattendu
                erreurs.append({"fichier": nom, "erreur": str(e)})
    return pd.DataFrame(factures), pd.DataFrame(lignes), pd.DataFrame(erreurs)


fichier = st.file_uploader("Fichier ZIP des factures", type="zip")
if not fichier:
    st.stop()

with st.spinner("Lecture des factures…"):
    df_fact, df_lignes, df_err = traiter_zip(fichier.getvalue())

if df_fact.empty:
    st.error("Aucune facture PDF lisible dans ce ZIP.")
    st.stop()

# Doublons éventuels (même numéro de facture présent deux fois)
doublons = df_fact[df_fact["numero"].ne("") & df_fact.duplicated("numero", keep="first")]
if not doublons.empty:
    st.warning(f"{len(doublons)} facture(s) en double ignorée(s) : {', '.join(doublons['numero'])}")
    df_fact = df_fact.drop(doublons.index)
    df_lignes = df_lignes.drop_duplicates()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Factures", len(df_fact))
c2.metric("Prestations vendues", f"{df_lignes['quantite'].sum():g}" if not df_lignes.empty else 0)
c3.metric("Clients distincts", df_fact["client"].nunique())
c4.metric("Total HT", f"{df_fact['total_ht'].sum():,.2f} €".replace(",", " ").replace(".", ","))

if not df_err.empty:
    st.error(f"{len(df_err)} fichier(s) n'ont pas pu être lus.")
    st.dataframe(df_err, width="stretch", hide_index=True)

onglet1, onglet2, onglet3 = st.tabs(["Prestations par article", "Origine des clients", "Détail"])

# ---------------------------------------------------------------- Articles
with onglet1:
    if df_lignes.empty:
        st.info("Aucune ligne d'article trouvée.")
    else:
        regrouper_desc = st.toggle(
            "Distinguer les articles selon leur description", value=False,
            help="Par défaut, les articles sont regroupés par désignation seule.",
        )
        cles = ["designation", "description"] if regrouper_desc else ["designation"]
        par_article = (
            df_lignes.groupby(cles, dropna=False)
            .agg(quantite=("quantite", "sum"), nb_factures=("numero", "nunique"), montant_ht=("montant_ht", "sum"))
            .reset_index()
            .sort_values("quantite", ascending=False)
        )
        par_article.columns = [c.replace("_", " ").capitalize() for c in par_article.columns]
        st.dataframe(
            par_article, width="stretch", hide_index=True,
            column_config={"Montant ht": st.column_config.NumberColumn("Montant HT", format="%.2f €")},
        )
        st.bar_chart(par_article.set_index(par_article.columns[0])["Quantite"], horizontal=True)

# ---------------------------------------------------------------- Zones
with onglet2:
    par_zone = (
        df_fact.groupby("zone")
        .agg(nb_factures=("numero", "count"), nb_clients=("client", "nunique"), total_ht=("total_ht", "sum"))
        .reindex(ZONES).fillna(0)
    )
    presta_zone = df_lignes.groupby("zone")["quantite"].sum() if not df_lignes.empty else pd.Series(dtype=float)
    par_zone.insert(2, "prestations", presta_zone.reindex(ZONES).fillna(0))
    par_zone["% factures"] = (par_zone["nb_factures"] / par_zone["nb_factures"].sum() * 100).round(1)
    par_zone = par_zone.reset_index().rename(columns={
        "zone": "Zone", "nb_factures": "Factures", "nb_clients": "Clients",
        "prestations": "Prestations", "total_ht": "Total HT",
    })
    st.dataframe(
        par_zone, width="stretch", hide_index=True,
        column_config={
            "Total HT": st.column_config.NumberColumn(format="%.2f €"),
            "% factures": st.column_config.NumberColumn(format="%.1f %%"),
        },
    )
    st.bar_chart(par_zone.set_index("Zone")["Factures"], horizontal=True)

    sans_cp = df_fact[df_fact["zone"] == "France (code postal absent)"]
    if not sans_cp.empty:
        st.warning(
            f"{len(sans_cp)} facture(s) n'ont pas de code postal dans l'adresse du client : "
            "impossible de savoir si le client est local. Elles sont comptées à part."
        )
        st.dataframe(sans_cp[["numero", "date", "client", "adresse"]], width="stretch", hide_index=True)

    hors_fr = df_fact[df_fact["zone"] == "Hors France"]
    if not hors_fr.empty:
        st.markdown("**Clients hors France par pays**")
        st.dataframe(hors_fr.groupby("pays").size().rename("Factures").reset_index(), hide_index=True)

    par_dep = df_fact[df_fact["departement"] != ""].groupby("departement").size().rename("Factures")
    if not par_dep.empty:
        with st.expander("Détail par département"):
            st.dataframe(par_dep.sort_values(ascending=False).reset_index(), hide_index=True)

# ---------------------------------------------------------------- Détail
with onglet3:
    st.markdown("**Factures**")
    st.dataframe(df_fact, width="stretch", hide_index=True)
    st.markdown("**Lignes d'articles**")
    st.dataframe(df_lignes, width="stretch", hide_index=True)

# ---------------------------------------------------------------- Export
buf = io.BytesIO()
with pd.ExcelWriter(buf, engine="openpyxl") as xw:
    par_article.to_excel(xw, sheet_name="Par article", index=False) if not df_lignes.empty else None
    par_zone.to_excel(xw, sheet_name="Par zone", index=False)
    df_fact.to_excel(xw, sheet_name="Factures", index=False)
    df_lignes.to_excel(xw, sheet_name="Lignes", index=False)
st.download_button(
    "📥 Télécharger les résultats (Excel)", buf.getvalue(),
    file_name="analyse_factures.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)

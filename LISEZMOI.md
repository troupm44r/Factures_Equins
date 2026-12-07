# Analyse des factures – Crins des Vosges

## Installation
    pip install -r requirements.txt

## Lancement
    streamlit run app.py

Le navigateur s'ouvre ; déposez le ZIP contenant les factures PDF.

## Fichiers
- app.py : l'interface Streamlit
- extraction.py : la lecture des PDF (numéro, date, client, adresse, articles)

## Règles de classement des clients
- Local : code postal commençant par 88
- Proche local : 67, 68, 52, 54, 70
- France : tout autre code postal français
- France (code postal absent) : adresse sans code postal (ex. « France » seul)
- Hors France : la dernière ligne de l'adresse est un pays autre que la France

Les zones se modifient en haut de extraction.py (LOCAL, PROCHE_LOCAL).

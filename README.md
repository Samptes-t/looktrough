# Looktrough

**Ce que vous détenez vraiment, derrière vos ETF.** Un logiciel de suivi de patrimoine pour
Windows et Mac, avec une application mobile, qui ouvre chaque ETF et additionne les actions qu'il contient.

*In short: a personal wealth tracker that looks through ETFs down to individual stocks. Python standard
library only, SQLite, vanilla JavaScript, end-to-end encrypted mobile PWA on Cloudflare Workers.*

![Tableau de bord, portefeuille fictif](docs/captures/tableau-de-bord.jpg)

> Toutes les captures montrent l'édition démo : le portefeuille est **fictif**, les cours sont réels.

## Ce qu'il fait

| | |
|---|---|
| **Transparence des ETF** | Remonte aux titres détenus par chaque fonds, cumule les doublons, puis donne l'exposition réelle par société, secteur, pays et devise |
| **Performance** | TWR, XIRR, gain sur versements, comparaison aux indices, courbes de 1 jour à l'origine |
| **Risque** | Volatilité (EWMA, 12 mois glissants), contributions d'Euler, corrélations, pertes maximales, frontière de Markowitz |
| **Imports** | Exports de Trade Republic, BoursoBank, Revolut et format CSV libre, avec contrôle des doublons |
| **Entreprises** | États financiers officiels : SEC (XBRL) et rapports européens ESEF |
| **Mobile** | Application installable, chiffrée de bout en bout, qui fonctionne PC éteint |

<p>
<img src="docs/captures/transparence.jpg" width="49%" alt="Transparence des ETF">
<img src="docs/captures/risque.jpg" width="49%" alt="Risque du patrimoine">
</p>
<img src="docs/captures/mobile.jpg" width="240" alt="Application mobile">

## Trois règles de conception

1. **Ne jamais inventer un chiffre.** Une donnée absente s'affiche « n.d. », une valeur inconnue laisse un
   trou dans la courbe, et chaque nombre indique sa source.
2. **Prouver les calculs.** Le gain est calculé par deux méthodes indépendantes, qui doivent tomber
   d'accord au centime.
3. **Garder les données chez soi.** Le patrimoine reste dans une base locale. Le téléphone reçoit une copie
   chiffrée (AES-256-GCM) que l'hébergeur ne peut pas lire.

## Quelques problèmes résolus

* **Divisions d'actions** : les cours publiés sont corrigés après coup, pas les relevés des courtiers. Les
  quantités sont réexprimées avec les mêmes ratios, et les prix réellement payés servent de contrôle.
* **Dividendes** : le cours baisse au détachement, l'argent arrive des semaines plus tard. Chaque paiement
  est rattaché à son détachement si les montants concordent, ce qui évite une fausse perte puis un faux gain.
* **Variation du jour** : une seule règle, de minuit à minuit à Paris, pour des places aux horaires différents,
  la crypto et les devises. Le PC et le téléphone donnent le même résultat.
* **Source de cours défaillante** : clôtures manquantes, livres et pence mêlés, dividendes en double, titres
  radiés. Les cours sont confrontés à la BCE, à Kraken et, avec une clé gratuite, à Alpha Vantage ou EODHD.
* **Serveur local exposé au navigateur** : un site malveillant pouvait lui envoyer des ordres. L'origine de
  chaque requête est vérifiée, et des tests rejouent ces attaques.

L'organisation du code est décrite dans [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Télécharger

| | |
|---|---|
| **Windows 10 ou 11** | [Looktrough-Windows.zip](https://github.com/Samptes-t/looktrough/releases/latest/download/Looktrough-Windows.zip) : extraire tout, puis double-cliquer sur `INSTALLER.bat` |
| **Mac à puce Apple** | [Looktrough-Mac.zip](https://github.com/Samptes-t/looktrough/releases/latest/download/Looktrough-Mac.zip) : glisser l'application dans Applications |

Le logiciel n'est pas signé par un certificat payant : Windows et macOS demandent une confirmation à la première
ouverture. La marche à suivre est dans le fichier `LIRE-MOI` de chaque paquet.

* **Vos données sont à vous.** Le logiciel démarre vide et crée sa base dans votre session, sur votre ordinateur.
* **Mises à jour en un clic.** Looktrough prévient quand une version paraît. Le paquet est vérifié (SHA-256) puis essayé
  à part avant de remplacer l'ancien ; la base est sauvegardée et reste en place.

Ce qui change d'une version à l'autre : [NOUVEAUTES.md](NOUVEAUTES.md).

## Essayer depuis le code

Python 3.10 ou plus récent suffit, sans aucune bibliothèque à installer.

```
python code/main.py --edition=demo
```

L'édition démo s'ouvre avec un portefeuille fictif. Sans `--edition=demo`, le logiciel démarre vide.
Le mode d'emploi complet est dans [LISEZ-MOI.md](LISEZ-MOI.md).

```
python -m unittest discover -s code/tests
```

Les tests n'utilisent que des données fictives et ne se connectent pas à Internet.

## Limites

* Les cours viennent d'abord de Yahoo Finance, sans contrat de service : ils sont différés et parfois
  incomplets. Les secondes sources gratuites ne donnent que des clôtures pour les actions et les ETF.
* Certaines familles d'ETF ne publient que leurs dix premières lignes ; la part non détaillée est affichée.
* Rien de ce que montre le logiciel n'est un conseil en investissement.

## Auteur et licence

Conçu par Samuel Perrier, développé avec l'assistance de Claude (Anthropic).

Le code est publié **pour être consulté**. Il n'est pas libre : tous droits réservés, voir
[LICENCE.txt](LICENCE.txt).

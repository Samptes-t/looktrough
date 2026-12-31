# Architecture

Looktrough est un serveur HTTP local écrit avec la seule bibliothèque standard de Python, une interface
en JavaScript sans framework, et une base SQLite. Rien ne s'installe à côté.

```
navigateur (code/web)  ──►  serveur.py  ──►  patrimoine.py  ──►  base.py (SQLite)
                                 │                │
                                 │                └──►  marche.py ──►  reseau.py ──►  Internet
                                 └──►  transparence, risque, entreprises
                                 └──►  mobile.py  ──►  Cloudflare Worker  ──►  téléphone
```

Deux règles tiennent dans tout le code : **seul `reseau.py` accède à Internet**, et **seul `chemins.py`
connaît l'emplacement des fichiers**.

## Modules principaux

| Module | Rôle |
|---|---|
| `base.py` | Schéma SQLite versionné, migrations, écritures transactionnelles, sauvegardes |
| `patrimoine.py` | Comptes et transactions, prix de revient, TWR, XIRR, variation du jour, courbes, réconciliation du gain |
| `marche.py` | Cotations, historiques, changes, divisions et dividendes ; comble ou signale les trous de la source |
| `controles.py` | Écarte les cotations et taux invraisemblables, tient le journal des anomalies |
| `secours.py`, `controle_cours.py` | Secondes sources de cours : BCE, Kraken, Alpha Vantage, EODHD |
| `maj.py` | Versions publiées sur GitHub : vérification, essai, échange du programme, ménage |
| `securite.py` | Origine des requêtes, politique de contenu, fichiers servis, archives démesurées |
| `composition.py`, `indices.py` | Ouvrent un ETF et retrouvent la composition de son indice |
| `risque.py`, `calculs.py` | Volatilité, contributions au risque, corrélations, scénarios de baisse, frontière efficiente |
| `import_courtiers.py` | Un adaptateur par courtier vers un format commun, avec prévisualisation et dédoublonnage |
| `entreprises.py`, `esef.py` | États financiers officiels américains (SEC) et européens (ESEF) |
| `mobile.py`, `mobile/worker.js` | Instantané chiffré, publication du Worker, relais des cours |
| `mobile/public/` | Application mobile installable ; `chiffrement.js` est partagé avec le PC |

## Calculs qui méritent une explication

**Variation du jour.** `calcul_jour()` applique une formule unique : valeur actuelle, moins valeur à minuit
(heure de Paris), moins argent placé dans la journée. La valeur à minuit utilise la clôture officielle de la
veille pour un titre, et le cours de minuit pour ce qui cote la nuit. `mobile.js` refait le même calcul avec
des cours plus frais.

**Divisions d'actions.** La source corrige ses cours passés à chaque division. Les quantités enregistrées ne
changent pas en base : elles sont réexprimées à la lecture avec les mêmes ratios. `recalages_cours()` compare
ensuite chaque cours au prix réellement payé, et repère les corrections que la source n'a pas publiées.

**Dividendes.** `rattacher_dividendes()` associe un paiement à son détachement si la quantité détenue la
veille, multipliée par le montant publié, concorde avec la somme reçue. Le TWR et les courbes suivent la date
de détachement ; le XIRR garde la date de l'argent reçu.

**Preuve du gain.** `preuve_gain()` calcule le gain par la trésorerie (titres + espèces − versements), puis
ligne par ligne (latent + réalisé + dividendes − frais). Un écart est affiché, jamais masqué.

## Application mobile

Le navigateur du PC chiffre l'instantané avec une clé dérivée d'une phrase secrète (PBKDF2, 600 000
itérations, puis AES-256-GCM). Cloudflare ne stocke que le bloc chiffré. Le téléphone le déchiffre et
demande des cours récents au Worker.

## Sécurité

Le serveur n'écoute que sur `127.0.0.1`, mais tout site ouvert dans le même navigateur peut tenter de le joindre.
`securite.py` vérifie donc `Host`, `Origin` et `Sec-Fetch-Site`, et répond 403 au reste. `reseau.py` n'accepte que
HTTPS et ne transmet jamais un jeton à un autre site. La base locale n'est pas chiffrée : cela relève du
chiffrement du disque.

## Tests et fabrication

* `code/tests` : plus de 300 tests unitaires, sur données fictives, sans accès réseau.
* `code/outils/creer_executable.py` : exécutable Windows, compilé avec Nuitka.
* `code/outils/publier_version.py` : pose l'étiquette d'une version. `.github/workflows/version.yml` lance alors les
  tests, fabrique les paquets Windows et Mac sur les machines de GitHub et les publie.
* `code/maj.py` : mise à jour intégrée. Le paquet doit venir de ce dépôt et correspondre à l'empreinte publiée ; la
  nouvelle version est lancée sur une base jetable avant de remplacer l'ancienne, par simple renommage.

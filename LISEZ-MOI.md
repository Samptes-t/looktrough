# Looktrough

**Ce que vous détenez vraiment, derrière vos ETF.**

---

## 1. À quoi sert ce logiciel

Quand vous possédez trois ETF, vous ne possédez pas trois lignes : vous possédez
plusieurs milliers d'actions, dont certaines sont détenues **plusieurs fois sans
que vous le sachiez**.

Looktrough ouvre chaque ETF, retrouve les actions qu'il contient réellement, et
additionne le tout. Vous découvrez alors votre exposition véritable : quelles
sociétés, quels secteurs, quels pays, quelles devises — et surtout, où se
concentre le risque.

Le logiciel est spécialisé sur ce seul sujet. Il ne cherche pas à remplacer un
outil de suivi de performance : il répond à la question *« qu'est-ce qu'il y a
vraiment dedans ? »*.

---

## 2. Démarrer

**La première fois, double-cliquez sur `INSTALLER_LOOKTROUGH.bat`.** Il crée une
icône **Looktrough** sur le Bureau et dans le menu Démarrer. Rien n'est installé
ailleurs ; relancez-le si vous déplacez le dossier ou changez de version de Python.

**Ensuite, double-cliquez sur l'icône Looktrough.** Le logiciel s'ouvre dans sa
propre fenêtre, avec son icône dans la barre des tâches, sans fenêtre noire.
Fermer la fenêtre arrête le logiciel (la sauvegarde de fermeture est faite). Un
second double-clic ouvre une fenêtre de plus, jamais un second logiciel.

> La fenêtre est une fenêtre Microsoft Edge en mode application (Edge est fourni
> avec Windows) : pas de barre d'adresse, pas d'onglets. Pour épingler Looktrough
> à la barre des tâches, faites-le depuis le menu Démarrer (clic droit sur
> Looktrough → « Épingler à la barre des tâches ») : épingler la fenêtre elle-même
> ouvrirait l'interface sans démarrer le logiciel.

**Papers, le logiciel de paper trading.** Le même installateur crée une seconde
icône, **Papers** (trois barres orange) : un logiciel à part, avec ses propres
données (`%LOCALAPPDATA%\Papers`), réduit au **tableau de bord**, au **patrimoine**
(lignes, positions et transactions, risque, réconciliation du gain) et aux
**imports**. On y importe le journal du compte de paper trading
(`Date;Opération;Valeur;Prix;Quantité;Frais`) et on y saisit les nouvelles
transactions dans *Patrimoine → Positions et transactions*. Le journal ne donne
que le nom des titres : chacun n'est rattaché à une cotation Yahoo que si son
cours du jour de l'opération, converti en euros, concorde (à 10 % près) avec le
prix payé. Les autres sont à choisir à l'écran, ou « non cotés » (valorisés au
dernier prix payé, signalés).

**Ancienne méthode, toujours disponible :** `LANCER_LOOKTROUGH.bat` ouvre une
fenêtre noire puis votre navigateur habituel.

> **La première fois**, si Windows affiche un avertissement de sécurité,
> cliquez sur « Informations complémentaires » puis « Exécuter quand même ».
> Le fichier est un simple script texte, vous pouvez l'ouvrir avec le
> Bloc-notes pour vérifier son contenu.

**Pour quitter :** fermez la fenêtre Looktrough (ou la fenêtre noire avec l'ancienne méthode).

### Si Python n'est pas installé

Le lanceur vous le dira et vous guidera. L'installation prend deux minutes sur
[python.org/downloads](https://www.python.org/downloads/). Un seul point
d'attention : **cochez la case « Add python.exe to PATH »** sur le premier écran
de l'installateur.

Aucune autre installation n'est nécessaire. Looktrough n'utilise **aucune
bibliothèque externe** — ni pandas, ni numpy, ni rien à télécharger.

---

## 3. Utiliser le logiciel

> **Version 2 (en cours de construction).** Le logiciel s'ouvre désormais sur
> votre patrimoine réel, enregistré. Onglets : **Tableau de bord** (valeur,
> variation du jour, évolution du capital, répartitions, positions, stock
> picks), **Patrimoine** (lignes détaillées, positions et transactions,
> réconciliation, sauvegardes), **Transparence** (par enveloppe ou sur
> l'ensemble), **Watchlists** (listes de valeurs), **Entreprises** (page société : cours et comparaison,
> chiffres clés, ratios, chiffre d'affaires par segment, graphiques en un clic,
> états financiers SEC ou Yahoo, export Excel), **Imports**, **Macro** et
> **Simulateur**. L'ancienne saisie libre décrite ci-dessous est devenue le
> *Simulateur* : rien de ce qui y est saisi n'est enregistré.
>
> **Premier lancement** : le logiciel démarre **vide**, rien n'est préenregistré.
> Trois enveloppes existent déjà (CTO, PEA, CRYPTO). Pour y mettre votre
> portefeuille, page *Imports* :
> 1. **Trade Republic** : export CSV des transactions ;
> 2. **BoursoBank** : export CSV des opérations ;
>    **Revolut** : relevé de compte (« Account Statement ») en PDF, tout l'historique
>    et les titres détenus (contrôle des quantités) ; à défaut, relevé de plus-values
>    (« Profit and Loss Statement ») en PDF ou CSV, qui ne liste que les titres vendus ;
> 3. **Autre courtier** : un fichier CSV au format Looktrough (colonnes décrites
>    sur la page Imports), ou la saisie à la main dans *Patrimoine → Positions et
>    transactions* (une position avec sa quantité et son prix de revient suffit) ;
> 4. le **classeur Excel** n'est utile qu'avec le modèle de classeur d'origine
>    (feuille « Portefeuille ») : ignorez-le sinon.
>
> Avant chaque import, le logiciel montre la liste des titres reconnus : vérifiez,
> puis confirmez. Ensuite, *Patrimoine → Réconciliation des quantités* signale les
> écarts entre vos imports et ce que vous détenez réellement.
>
> **Pour quitter**, préférez le bouton **⏻ Quitter** : il garantit la
> sauvegarde de fermeture.
>
> **Cours actualisés automatiquement.** Tant que la fenêtre est visible, le
> tableau de bord, les marchés et les watchlists se mettent à jour **toutes les
> 15 secondes**, sans bouton : un prix qui change clignote en vert ou en rouge
> (point vert à côté de la date). Ce sont des cours **différés** (Yahoo Finance,
> jusqu'à 15 minutes de retard selon la place) : le temps réel est payant. Les
> taux de change sont relus toutes les 30 minutes. Fenêtre réduite : aucun appel.
>
> **Variation « aujourd'hui » = la séance du jour seulement.** Une place qui n'a
> pas encore ouvert aujourd'hui (avant l'ouverture, le week-end) compte pour 0 :
> la perte d'hier n'est pas affichée une seconde fois. Le week-end, seule la
> crypto bouge. L'infobulle du 0 % rappelle la variation de la dernière séance.
> Watchlists et marchés gardent, eux, la variation de la dernière séance.

### Saisir votre portefeuille (Simulateur)

Chaque ligne se compose d'un **code** (le « ticker ») et d'une **valeur**.

| Vous connaissez… | Choisissez le mode | Vous saisissez |
|---|---|---|
| La répartition souhaitée | *Répartition en %* | `40`, `30`, `30` |
| Ce que vous détenez vraiment | *Nombre de parts détenues* | `12`, `45`, `8` |

En mode « nombre de parts », le logiciel récupère les cours, convertit tout dans
votre devise de référence et calcule les poids lui-même.

**Trouver un code :** tapez le nom du fonds (par exemple `MSCI World`) dans la
case de gauche, une liste de suggestions apparaît. Cliquez sur la bonne. La
colonne **Type d'actif** vous confirme ce que le logiciel a reconnu : Action,
ETF, Indice…

**Saisir un indice directement.** Les indices ont leur propre code, reconnaissable
à son accent circonflexe. Le logiciel les identifie comme tels et va chercher leur
composition, au lieu de les traiter comme un titre ordinaire :

| Code | Indice |
|---|---|
| `^GSPC` | S&P 500 |
| `^FCHI` | CAC 40 |
| `^GDAXI` | DAX 40 |
| `^NDX` | Nasdaq-100 |
| `^STOXX50E` | EURO STOXX 50 |
| `^DJI` | Dow Jones |
| `^N225` | Nikkei 225 |

Quelques codes courants pour un PEA :

| Code | Fonds |
|---|---|
| `CW8.PA` | Amundi MSCI World |
| `ESE.PA` | BNP Paribas Easy S&P 500 |
| `PANX.PA` | Amundi PEA US Tech |
| `PAEEM.PA` | Amundi PEA Émergents |
| `PE500.PA` | Amundi PEA S&P 500 |

Le bouton **« Charger un exemple »** remplit un portefeuille type pour découvrir
l'outil immédiatement.

### Choisir comment le portefeuille vit dans le temps

C'est le réglage le plus important, et il change la performance affichée du tout
au tout. Il sert à mesurer le **biais du survivant** : quand vous testez un
portefeuille sur le passé, vous choisissez vos lignes en sachant déjà lesquelles
ont gagné, et les entreprises qui ont fait faillite ne sont plus sélectionnables.
La performance obtenue est donc mécaniquement flatteuse.

| Mode | Ce que vous saisissez | Ce que fait l'outil |
|---|---|---|
| **Poids de départ** | La répartition initiale | Achat puis conservation. Les poids dérivent librement. |
| **Poids maintenus** | La répartition cible | Chaque ligne reste dans une bande de ± N points. Dès qu'elle en sort, tout est ramené aux cibles. |
| **Poids d'arrivée** | La répartition d'aujourd'hui | L'outil retrouve les poids de départ qui y auraient abouti. |

Sur un même portefeuille (Nvidia, Apple, TotalEnergies, MSCI World), l'écart est
frappant :

| Mode | Performance | Poids de Nvidia |
|---|---|---|
| Poids de départ | **+279 %** | 20 % → 52 % |
| Poids maintenus (± 3 pts) | **+255 %** | 20 % → 21 % |
| Poids d'arrivée | **+159 %** | **5 %** → 20 % |

Les 120 points d'écart entre le premier et le dernier mode, c'est précisément le
biais du survivant. Pour détenir 20 % de Nvidia aujourd'hui, il ne fallait en
mettre que 5 % au départ — un pari minuscule, qui ne paraît raisonnable qu'avec
le recul.

Un **graphique d'évolution des poids** accompagne chaque mode dans l'onglet
Synthèse : une bande qui gonfle toute seule signale une ligne dont la performance
a pris le contrôle du portefeuille.

**Les sociétés introduites en bourse récemment sont gérées.** Une ligne qui
n'était pas encore cotée au début de la période pèse zéro jusqu'à sa première
cotation, puis entre au poids voulu, financée au prorata des autres lignes —
exactement comme un achat réel. Votre portefeuille garde donc tout son
historique même s'il contient une introduction de l'an dernier.

### Lire les résultats

Cinq onglets se débloquent après l'analyse.

**Synthèse** — performance, volatilité, pire perte subie.
- un **graphique de performance** avec huit temporalités (1 mois à tout
  l'historique), rebasé à 100 au début de la période choisie ;
- en dessous, un **graphique des pertes** : à chaque instant, l'écart au plus
  haut atteint auparavant. C'est ce que vous auriez vu sur votre relevé ;
- les **points d'attention**, calculés à partir de vos chiffres : concentration
  réelle, diversification sectorielle, exposition au change, corrélations,
  répartition du risque. Chaque constat cite la valeur qui le déclenche et
  change de ton selon son ampleur.

> **Tous les tableaux du logiciel sont triables.** Cliquez sur un en-tête de
> colonne : un premier clic trie, un second inverse l'ordre. Les cellules vides
> restent toujours en bas, dans les deux sens.

> **L'exposition affichée est celle d'aujourd'hui, pas celle du départ.**
> C'est essentiel. Une ligne achetée à 5 % qui a atteint 65 % du portefeuille
> vous expose bien à 65 %, pas à 5 % — et les compositions d'ETF téléchargées
> sont elles aussi celles d'aujourd'hui. Un bouton de période, en haut de
> l'onglet, permet de choisir le point de départ (1 mois, 6 mois, depuis
> janvier, 1 an, 3 ans, 5 ans, tout l'historique). Changer de période relance
> l'analyse : les poids d'arrivée, donc toute la transparence, en dépendent.

**Transparence** — le cœur de l'outil, dans cet ordre :
1. **votre exposition réelle** et les **titres détenus via plusieurs lignes** —
   le tableau qui révèle les doublons invisibles ;
1bis. **ce que votre exposition est devenue** : la même exposition mesurée au
   début et à la fin de la période, sans qu'aucun ordre n'ait été passé ;
2. les **répartitions** par secteur, zone géographique et devise, en diagrammes
   en secteurs ;
3. le **détail de tous les titres** que vous détenez réellement ;
4. l'**origine de chaque composition**, avec la possibilité de corriger un
   rattachement d'indice.

**Risque**
- **Qui porte le risque** : le poids d'une ligne et sa part du risque sont deux
  choses différentes. Une ligne à 20 % peut porter 30 % du risque.
- **Risques qualitatifs ligne par ligne.** Pour les actions détenues en direct,
  ce sont les **facteurs de risque que la société déclare elle-même** dans son
  rapport annuel déposé auprès du régulateur américain — section « Risk Factors »
  du formulaire 10-K ou 20-F. Ils sont reproduits tels quels, en anglais, avec un
  lien vers le document original : les traduire reviendrait à réécrire un texte
  officiel. Apple en déclare 27, Nvidia 25.
  Cette source ne couvre que les sociétés cotées aux États-Unis ; les sociétés
  européennes déposent auprès de leur régulateur national, sans équivalent gratuit
  et structuré. Pour les ETF et les indices, qui ne déposent pas de rapport annuel,
  ce sont les risques de structure qui sont analysés : réplication, contrepartie,
  change, frais, encours.
- **Corrélations** sur 1 mois, 3 mois, 1 an, 3 ans et 5 ans. Au-dessus de 0,85,
  vos lignes bougent ensemble : la diversification est illusoire.
  Chaque case est calculée **paire par paire**, sur les seules séances où les
  deux lignes concernées ont réellement coté — survolez-la pour voir combien.
  Une case grisée signale moins de 20 séances communes : le chiffre n'aurait pas
  de sens. C'est ce qui permet d'analyser un portefeuille contenant une société
  introduite en bourse récemment sans rogner tout le reste de la matrice.
- **Pertes maximales** : ampleur, date du creux, et surtout **combien de temps
  il a fallu pour revenir à l'équilibre**.

**Fondamentaux** — limité aux **actions détenues en direct**. Les ETF, indices,
obligations et matières premières en sont exclus : un ratio cours/bénéfice n'a pas
de sens pour un panier de centaines de sociétés, ni pour de l'or.

Deux tableaux. Le premier donne le **profil de votre poche actions**, mesure par
mesure, avec la moyenne pondérée, la médiane, le minimum et le maximum. La moyenne
pondérée décrit ce que vous détenez réellement — une grosse ligne y pèse lourd ;
la médiane décrit la société typique de votre portefeuille. Un écart marqué entre
les deux signale qu'une seule position tire tout le profil.

Le second détaille chaque société :

| Colonne | Ce qu'elle dit |
|---|---|
| Croissance du CA | Variation du chiffre d'affaires sur douze mois |
| Croissance des bénéfices | Croissance annualisée du résultat net, sur cinq ans quand la donnée existe |
| Marge brute | Ce qui reste après le coût direct des ventes |
| Marge opérationnelle | Rentabilité de l'exploitation courante |
| Marge nette | Bénéfice net rapporté au chiffre d'affaires |
| Marge de free cash flow | Trésorerie réellement dégagée, rapportée au CA |
| P/E | Cours rapporté au bénéfice par action |
| Dette nette / FCF | Années de trésorerie libre pour rembourser la dette nette |

> **Pourquoi pas la marge d'EBITDA ?** Elle est très proche de la marge
> opérationnelle — elle n'ajoute que les amortissements. Afficher les deux côte à
> côte n'apprend rien. La marge opérationnelle est retenue parce qu'elle est
> définie par les normes comptables, là où l'EBITDA est un agrégat non normalisé
> que chaque entreprise calcule à sa façon.

La croissance des bénéfices porte sur **cinq ans** pour les sociétés déposant
auprès du régulateur américain (dont les données remontent une dizaine
d'exercices) et sur **trois ans** ailleurs, Yahoo ne publiant que quatre
exercices. L'horizon réel est indiqué sous chaque valeur.

**Macro** — croissance du PIB (dernier trimestre et sur un an), inflation,
chômage et taux à 10 ans, pour six zones : États-Unis, Chine, Japon, France,
Allemagne et zone euro. Toutes les valeurs sont en pourcentage, avec leur
période de référence.

Le **taux à 10 ans américain est lu directement sur le marché** (cotation du jour),
puisqu'un rendement obligataire se forme en continu sur le marché secondaire et
n'est pas une statistique mensuelle. Les autres pays n'ont pas de code public
équivalent chez Yahoo : leurs taux restent servis par l'OCDE, en moyenne mensuelle.

---

## 4. Comment le logiciel reconnaît vos ETF

C'est le mécanisme central, et il mérite d'être compris.

**Le problème.** `iShares S&P 500 PEA Swap Acc` et `VanEck S&P 500 UCITS ETF Dist`
suivent le même indice. Ils contiennent donc **les mêmes actions**. Mais ils
n'ont pas la même performance : frais différents, réplication différente,
fiscalité différente, devise de part différente.

**La solution.** Le logiciel sépare les deux questions :

- **la composition** vient de l'indice → identique pour les deux ;
- **la performance et le risque** viennent de la cotation propre de chaque ETF
  → différentes pour les deux.

**La méthode.** Un nom d'ETF se lit toujours de la même façon :

```
   Amundi        MSCI World      UCITS ETF      EUR Acc
  ─────────     ────────────    ───────────    ─────────
  émetteur      INDICE SUIVI     structure     type de part
```

Le logiciel retire l'émetteur, la structure et les attributs de part, puis
compare ce qui reste à un registre d'indices. Des règles d'exclusion évitent les
confusions : « S&P 500 **Equal Weight** » ne doit pas être confondu avec le
S&P 500 classique.

**Le niveau de confiance** est toujours affiché :

| Mention | Signification |
|---|---|
| **Certaine** | Le nom correspond sans ambiguïté à un indice du registre |
| **Bonne** | Correspondance solide |
| **Approchante** | Variante filtrée (ESG, SRI, climat) rattachée à son indice parent, faute de composition publiée pour la variante |
| **Moyenne** / **Faible** | À vérifier |

**En cas d'erreur**, allez dans l'onglet *Transparence*, dépliez la ligne
concernée, et choisissez le bon indice dans la liste « Rattacher à ». La
correction est enregistrée et réutilisée pour toutes vos analyses suivantes.

---

## 5. D'où viennent les données

| Donnée | Source | Qualité |
|---|---|---|
| Cours et historiques | Yahoo Finance | Quotidienne |
| Composition S&P 500, Dow, monde, émergents, Europe, secteurs | Fichiers officiels **SPDR / State Street** | **Intégrale**, poids exacts, mise à jour quotidienne |
| Composition CAC 40, DAX, EURO STOXX 50 | Wikipedia + pondération par capitalisation | Intégrale, poids approchés |
| ETF thématiques et Nasdaq-100 | Top 10 publié par Yahoo | **Partielle** |
| Macroéconomie | **OCDE**, service SDMX public | Mensuelle / trimestrielle |

Le logiciel indique toujours si une composition est **intégrale** ou **partielle**.
Une composition partielle n'est pas une erreur : c'est la limite de ce qui est
publié gratuitement, et mieux vaut le savoir que l'ignorer.

### Sur les données macro

Trading Economics n'est pas utilisable : leur API gratuite a été fermée (elle
renvoie une erreur définitive) et leur offre commerciale interdit la
redistribution. Mais Trading Economics est un **agrégateur** : pour ces cinq
indicateurs, la source d'origine est l'OCDE, qui publie tout gratuitement et sans
inscription. Le logiciel va donc directement à la source.

**Limite à connaître :** les instituts nationaux ne publient pas au même rythme.
La période de référence est affichée sous chaque valeur, et un symbole ⚠ signale
une donnée de plus de six mois. L'inflation de certains pays européens accuse
plusieurs mois de retard dans ce flux — la date affichée vous évite de comparer
des périodes différentes sans le voir.

---

## 6. Partager le logiciel

### Avec les mises à jour (recommandé)

Envoyez simplement ce lien : <https://github.com/Samptes-t/looktrough/releases/latest>. La personne
télécharge `Looktrough-Windows.zip` (ou `Looktrough-Mac.zip`), l'extrait et lance `INSTALLER.bat`. Son Looktrough
démarre vide, garde ses données dans sa propre session, et propose chaque nouvelle version en un clic.
Aucun compte GitHub n'est nécessaire.

### Par un fichier, sans donner le code

Double-cliquez sur `code\outils\Creer_Executable.bat` (10 à 40 minutes). Il compile le
logiciel en code machine et fabrique **`partage\Looktrough-a-envoyer.zip`** :
`Looktrough.exe`, l'installateur, la licence et le mode d'emploi. C'est ce fichier qu'on
envoie : la personne dézippe et lance `INSTALLER.bat`. Ni Python, ni bibliothèque ;
Windows 10 ou 11 seulement. Le logiciel démarre vide.

> Il faut Internet la première fois, pour télécharger le compilateur dans un dossier
> temporaire. Les fichiers Python ne sont pas inclus ; l'interface (HTML, CSS,
> JavaScript) reste lisible par nature. La compilation rend la copie difficile, la
> licence la rend illicite : aucune des deux n'est absolue.

### À quelqu'un à qui vous confiez le code

`code\outils\Preparer_Partage.bat` fabrique
`partage\Looktrough-SOURCES-ne-pas-envoyer.zip` : **il contient tout le code**, sans vos
données, exports ni notes. Ne copiez jamais votre dossier tel quel.

---

## 7. Vie privée et sécurité

Ce qui a changé avec la version 2 : **votre patrimoine est désormais enregistré**,
pour que vous n'ayez jamais à le ressaisir.

- Le logiciel tourne **entièrement sur votre ordinateur**.
- Le serveur n'écoute que sur `127.0.0.1` : il est **invisible depuis Internet et
  depuis votre réseau local**. Cela ne change pas.
- Vos comptes, positions, transactions, notes et réglages sont enregistrés dans
  une base locale : `%LOCALAPPDATA%\Looktrough\looktrough.db`. Elle est
  volontairement **hors de OneDrive** (une base ouverte peut y être corrompue
  pendant une synchronisation) et **n'est envoyée nulle part**.
- Une **sauvegarde JSON** est écrite à chaque ouverture, à chaque fermeture et
  après chaque import (les 10 dernières sont gardées), dans
  `%LOCALAPPDATA%\Looktrough\sauvegardes` par défaut. Ce dossier est modifiable
  dans *Patrimoine → Contrôles et sauvegardes → Données et sauvegardes* ; ces fichiers sont lisibles en clair
  par quiconque accède au dossier choisi.
- Le serveur refuse les ordres venus d'un autre site ouvert dans votre navigateur.
- Les connexions sortantes vont chercher des données **publiques** : cours (Yahoo ;
  BCE et Kraken en contrôle ; Alpha Vantage et EODHD si vous ajoutez une clé),
  compositions (State Street, Wikipedia), macro (OCDE), rapports annuels (SEC).
  Elles contiennent les codes des titres consultés, jamais vos quantités ni vos
  montants.
- La base et les sauvegardes ne sont **pas chiffrées sur le disque** : activez le
  chiffrement de l'appareil dans Windows (ou FileVault sur Mac) si le PC peut être volé.
- **Accès mobile** (facultatif, *Imports → Accès mobile*) : le PC n'est jamais
  ouvert sur Internet. Un instantané est **chiffré dans le navigateur du PC**
  (AES-256-GCM, clé tirée de votre phrase secrète) puis déposé chez Cloudflare,
  qui ne peut pas le lire. La phrase secrète n'est transmise à personne ; le
  téléphone en garde une clé non exportable. Cloudflare voit un bloc chiffré, sa
  date et sa taille, les adresses IP qui s'y connectent et les codes des titres
  dont le téléphone demande le cours. Guide : `code/mobile/GUIDE_DEPLOIEMENT.md`.
- Le cache des données de marché est dans `%LOCALAPPDATA%\Looktrough\cache`. Le
  bouton **« ↻ Actualiser les données »** le vide (vos saisies ne sont pas touchées).

---

## 8. Organisation des fichiers

```
Looktrough/
│
├── INSTALLER_LOOKTROUGH.bat   ← crée l'icône (une fois)
├── LANCER_LOOKTROUGH.bat      ← ancienne méthode (fenêtre noire)
├── LISEZ-MOI.md               ← ce document
│
├── code/                      ← le programme
│   ├── DOCUMENTATION_CODE.md  ← explication du code, module par module
│   ├── main.py                ← point d'entrée
│   ├── … (16 modules)
│   ├── tests/                 ← tests automatiques
│   ├── web/                   ← l'interface affichée dans le navigateur
│   └── outils/
│       └── Creer_Executable.bat
│
└── donnees/
    ├── indices.json                     ← registre des indices (modifiable)
    ├── correspondances_manuelles.json   ← anciennes corrections (reprises dans la base)
    └── tests/                           ← jeux de données fictifs des tests

%LOCALAPPDATA%\Looktrough\              ← hors du dossier, hors OneDrive
    ├── looktrough.db                    ← VOTRE PATRIMOINE (base SQLite)
    ├── sauvegardes/                     ← copies JSON automatiques
    └── cache/                           ← données de marché (supprimable)
```

**Le dossier `code` et le dossier `donnees` doivent rester côte à côte.**

Le fichier `donnees/indices.json` est modifiable au Bloc-notes : c'est là que
sont décrits les indices reconnus. Pour en ajouter un, copiez un bloc existant
et adaptez-le — le format est documenté en tête du fichier.

---

## 9. Problèmes courants

| Symptôme | Cause probable | Solution |
|---|---|---|
| « Python n'est pas installé » | Python absent, ou case *Add to PATH* non cochée | Réinstaller Python en cochant la case |
| Une ligne affiche « Composition inconnue » | ETF thématique sans donnée publiée | Rattacher manuellement l'indice dans l'onglet *Transparence* |
| « Historique indisponible » | Code erroné, ou fonds trop récent | Vérifier le code via la recherche par nom |
| Chiffres qui semblent figés | Cache encore valide | Cliquer sur « ↻ Actualiser les données » |
| L'analyse échoue entièrement | Pas de connexion Internet | Vérifier la connexion — la première analyse en a besoin |
| Le navigateur ne s'ouvre pas | Navigateur par défaut mal configuré | Ouvrir manuellement l'adresse affichée dans la fenêtre noire |

---

## 10. Limites à garder en tête

Un outil honnête annonce ce qu'il ne sait pas faire.

- **Les compositions ont un décalage.** Les fonds publient leurs positions avec
  quelques jours de retard. La date d'arrêté est affichée.
- **Le MSCI World est reconstitué**, faute de composition publiée gratuitement :
  environ 71,5 % d'actions américaines et 28,5 % d'autres pays développés. Les
  grandes lignes sont fiables, les poids exacts sont approchés. Cette répartition
  est modifiable dans `donnees/indices.json`.
- **Les variantes ESG sont rattachées à leur indice parent.** Une variante ESG
  exclut typiquement d'un quart à la moitié des composants : la répartition
  sectorielle reste proche, la liste exacte diffère. Ces lignes sont signalées
  « Approchante ».
- **Les ETF thématiques se limitent au top 10.** Personne ne publie leur
  composition intégrale gratuitement.
- **Le pays d'un titre est souvent déduit de sa devise**, faute de mieux pour les
  titres non américains.
- **Les performances passées ne préjugent pas des performances futures.** La
  volatilité et les corrélations décrivent ce qui s'est produit, pas ce qui va
  se produire — et les corrélations ont la mauvaise habitude de converger vers 1
  précisément lors des krachs.

---

**Looktrough est un outil personnel d'analyse. Ce n'est pas un conseil en
investissement.** Les données proviennent de sources publiques susceptibles de
comporter des erreurs ou des retards. Vérifiez toujours une information
importante auprès du document d'information clé (DIC) du fonds concerné.

# Looktrough mobile — système de design

Référence visuelle : `docs/design/looktrough-reference.webp`. Implémentation :
`code/mobile/public/mobile.css` (jetons et composants) et `mobile.js` (rendu).

Direction : terminal financier sobre. Bleu nuit, surfaces peu contrastées, **cyan pour ce
qui se touche**, **vert / rouge réservés aux hausses / baisses**. Pas de dégradé décoratif,
pas d'effet lumineux. Mêmes palettes que le tableau de bord du PC : sombre « Executive Flow »
(défaut) et clair « Warm Ledger » (`:root[data-theme="clair"]`, bouton lune de l'en-tête, choix
gardé sur le téléphone, appliqué avant le premier affichage par `theme.js`). Au changement, seuls
toutes les couleurs (fonds, textes, traits) glissent ensemble en 1 s (classe `theme-en-transition`).

## Jetons (`:root`)

| Famille | Jetons |
|---|---|
| Fonds | `--fond` (application), `--surface` (cartes, barres), `--surface-2` (champs, puces), `--surface-3` (appui) |
| Bords | `--bord`, `--bord-fort` |
| Texte | `--texte`, `--doux` (secondaire), `--faible` (légendes) |
| Sens | `--cyan` / `--cyan-fond` (action, actif), `--vert` / `--vert-fond` (hausse), `--rouge` / `--rouge-fond` (baisse), `--orange` (avertissement, n.s.) |
| Texte | `--t-xs` 11 px, `--t-s` 13 px, `--t-m` 15 px, `--t-l` 18 px, `--t-xl` 28 px ; police du système |
| Espaces | `--e1` 4 · `--e2` 8 · `--e3` 12 · `--e4` 16 · `--e5` 24 px |
| Rayons | `--r-s` 8 · `--r-m` 12 · `--r-l` 16 px · `--r-plein` |
| Tactile | `--toucher` 44 px : hauteur minimale de toute zone touchable |

Un composant n'écrit jamais une couleur en dur (exception : les teintes des monogrammes).
Aucune ressource externe (police, icônes) : la CSP du Worker ne l'autorise pas. Les icônes
sont des SVG en ligne (trait 1,8, `currentColor`).

## Composants

| Composant | Classe | Usage |
|---|---|---|
| Carte | `.carte`, `.carte.compacte` (liste bord à bord) | regrouper |
| Titre d'écran | `.tete-ecran` + `.bouton-icone` | titre et actions de l'écran |
| Onglets | `.onglets` (listes), `.onglets.puces` (filtres) | navigation horizontale défilante |
| Recherche | `.recherche` | champ avec loupe, 16 px (pas de zoom iOS) |
| Ligne d'actif | `.ligne-actif` (+ `.gerer`, `.sans-courbe`, `.en-attente`) | monogramme · nom seul (15 px) · mini-courbe · cours + variation, 56 px |
| Ligne compacte | `.ligne-compacte` | indices, classements, 44 px |
| Variation | `.var` (listes), `.pastille-var` (montants) | `.hausse` / `.baisse` / `.neutre` |
| Monogramme | `.monogramme` (+ `img`) | couleur stable tirée du ticker ; le logo de la société (joint à l'instantané par le PC, `logos.py`) se pose dessus |
| Mini-courbe | `.mini-courbe` | 1 mois de clôtures, couleur selon la tendance du mois |
| États | `.etat-vide`, `.note-liste`, `.squelette`, `.avert`, `.erreur-etat`, `.nd`, `.ns` | vide, chargement, erreur, absence de donnée |
| Navigation | `.navigation` | 5 onglets fixes en bas : Accueil, Répartition, Positions, Transparence, Watchlists |

## Règles de données affichées

* Variation : toujours depuis la clôture de la veille ; « n.d. » si inconnue.
* Un cours venant de l'instantané (pas du cours frais) porte un astérisque.
* Mini-courbe : clôtures du dernier mois calculées par le PC à la synchronisation.
* Pré / après-marché : « n.d. » quand la place ne les publie pas.
* Section Marchés : indices choisis sur le PC (*Accès mobile → Indices*), cours réels.
* Meilleures / pires : vos titres (watchlists + portefeuille), jamais une liste inventée.

## Version PC (`code/web/style.css`, section « v3 — Coque »)

Mêmes couleurs que le mobile, appliquées par `:root[data-theme="sombre"]` (défaut) ; le thème
clair d'origine reste disponible (bouton lune, choix gardé dans le navigateur). Les autres pages
héritent des couleurs sans changer de structure.

| Élément | Implémentation |
|---|---|
| Coque | `.coque` : `.barre-laterale` (navigation verticale à icônes SVG, enveloppes avec valeur et variation du jour) + `.principal` (barre du haut, contenu) |
| Barre du haut | recherche globale (Yahoo, ouvre la page Entreprises ; raccourci « / »), thème, actualiser, quitter |
| Largeurs | > 1100 px : barre latérale complète ; 761–1100 px : icônes seules ; ≤ 760 px : navigation en bas (comportement d'origine) |
| Composants | `.monogramme`, `.var-pastille`, `.segment` (onglets), `.titre-carte`, `.liste-tdb`, `.kpi`, `.indicateurs-tdb`, `.top-flop` |

Tableau de bord (`web/tableau.js`) et sources de chaque bloc :

| Bloc | Données |
|---|---|
| Valeur totale | `/api/patrimoine` ; courbe : historique reconstitué |
| Gain (ex-Performance) | en grand : gain / capital engagé (depuis le début : (valeur − apports nets) / apports nets ; sur une période : gain de la période / (valeur la veille + apports de la période)) ; montant en € ; TWR en secondaire |
| Gains / pertes latents | Σ (valeur − coût) des lignes au PRU connu ; lignes sans PRU signalées |
| Répartition | répartition par classe d'actifs |
| Évolution | valeur et apports ; base 100 (performance pure, TWR) ; gain cumulé en € ; dividendes par mois (transactions DIVIDENDE × change) |
| Variation des enveloppes | variation du jour (% et €) de chaque enveloppe et du total, TWR / XIRR de chacune |
| Positions | lignes du patrimoine, filtre par enveloppe et recherche ; courbe 1 an : `/api/patrimoine/courbes` (clôtures ajustées, cache 5 ans des corrélations) |
| Indicateurs | P/E harmonique et médian de la poche actions, bêta, concentration, rendement estimé |
| Top / Flop | variations du jour de vos titres |
| Marchés | `/api/marches` : indices suivis (même réglage que le mobile) |

Non reproduits faute de source fiable : logos, actualités, historique des ratios, avatar et
notifications (aucun compte ni alerte dans le logiciel).

## Harmonisation de toutes les pages (étape 3)

* **PC** : en-tête de page (titre + sous-titre) sur chaque page ; tous les onglets (sous-onglets du
  Patrimoine, onglets de la Transparence, listes des watchlists) au format « segment » ; champs,
  boutons, tableaux, étiquettes et fenêtres sur les mêmes jetons (`style.css`, « v3 bis »). Les
  watchlists PC affichent monogrammes et pastilles de variation.
* **Mobile** : Accueil (valeur totale et courbe par période, performance de la période, gains
  latents recalculés au cours frais, enveloppes, répartition en anneau), Positions (onglets par
  enveloppe, total, lignes avec plus-value depuis le PRU), Transparence (indicateurs, exposition en
  lignes compactes), Watchlists. Plus d'onglet Sociétés (11/12/2026) : la fiche s'ouvre depuis une
  ligne, avec un bouton retour vers l'écran d'origine.
* **Répartition** (2e onglet, 11/12/2026) : anneaux par classe et par enveloppe (cours frais),
  devises, pays (calcul du PC, `pays` de l'instantané), 10 premières lignes.
* **Base 100** : indice de référence en pointillés (mêmes ETF que le PC, `references` de
  l'instantané, MSCI World par défaut), choix « Comparer à » gardé sur le téléphone.

## Ajustements (20/10/2026)

* Courbe du capital, PC et mobile : vue **Base 100** (performance pure, `patrimoine.indice_performance` :
  r(t) = (V(t) − F(t)) / V(t−1) − 1, même convention que `twr()`), à côté de « Valeur et apports » et
  « Gain (€) ». L'indicateur Performance utilise ce même TWR.
* Watchlists mobiles : tri par ordre de la liste, nom (A→Z) ou variation (second appui : sens inverse),
  mémorisé ; sans effet sur l'ordre enregistré (désactivé en mode Gérer).

## Nom des actifs dans les listes (21/10/2026)

Sur PC comme sur mobile, une liste d'actifs affiche le **nom seul**, plus grand (15 px), sans
ligne ticker / place / devise : l'utilisateur connaît ses titres. Le ticker reste au survol
(attribut `title`, PC). Exceptions volontaires, là où le ticker sert à choisir ou vérifier :
résultats de recherche (plusieurs cotations d'une même société), table des instruments,
aperçu d'import. Une information qui n'est pas d'identité (« hors calcul », « en attente du
PC », valeur et poids d'une position mobile) garde sa ligne.
* **Transparence** (11/12/2026) : plus chaleureuse — dégradé discret d'en-tête, tuiles à liseré de
  couleur, jauge de concentration (vert → orange → rouge), barres de poids et anneau des secteurs
  aux couleurs `COULEURS_REPARTITION`, logos des expositions.
* **Enveloppes** : icône de la banque ou du courtier (`pastilleEnveloppe`, logo joint sous
  `logos["courtier:<cle>"]`), nom du courtier devant la valeur.
* **Réglages du graphique** (12/12/2026) : bouton ⚙ de l'en-tête (entre thème et actualiser), feuille
  qui monte du bas (`.feuille-reglages`, puces `.choix-reglage`). Le graphique d'accueil ne garde que
  les périodes, l'étiquette de vue (`.etiquette-vue`) et le bouton d'agrandissement (icône SVG).


# Accès mobile : guide de mise en service

Objectif : consulter votre patrimoine sur le téléphone, **même PC éteint**, gratuitement,
sans que l'hébergeur puisse lire vos données.

Durée : environ 15 minutes, une seule fois. Rien à installer sur le PC.

---

## Comment ça marche (en 4 lignes)

1. Looktrough, sur le PC, prépare un **instantané** (patrimoine, transparence, watchlists,
   fiches des sociétés suivies).
2. Le navigateur du PC le **chiffre** avec votre phrase secrète (AES-256-GCM, clé tirée de la
   phrase par PBKDF2, 600 000 itérations), puis le dépose chez Cloudflare.
3. Cloudflare ne garde que ce bloc chiffré. Il ne connaît ni la phrase ni la clé.
4. Le téléphone le télécharge, le déchiffre avec la même phrase, et recalcule les valeurs avec des
   cours frais (différés). PC éteint : l'analyse est celle de la dernière synchronisation, datée.

Le téléphone est en **lecture seule** : on n'y modifie rien (pas de conflit de synchronisation).

---

## Étape 0 — Avant Cloudflare : vérifier sur le PC

Dans Looktrough : **Imports → Accès mobile**.

1. Choisissez la **phrase secrète** (au moins 5 mots ou 20 caractères). Elle n'est enregistrée nulle
   part. Notez-la dans un endroit sûr : perdue, elle ne se récupère pas (il suffit alors d'en
   choisir une autre et de reconfigurer le téléphone).
2. Cliquez sur **« Préparer l'aperçu et l'ouvrir »** : c'est l'application mobile, servie par le PC.
   Si elle vous convient, passez à la suite.

## Étape 1 — Créer le compte Cloudflare (gratuit)

1. Allez sur <https://dash.cloudflare.com/sign-up>, créez un compte avec votre adresse e-mail,
   puis validez l'e-mail reçu. **Aucune carte bancaire n'est demandée** pour l'offre gratuite des
   Workers.
2. Dans le menu de gauche, ouvrez **« Workers & Pages »** (rubrique *Compute*). À la première
   visite, Cloudflare demande de choisir votre **sous-domaine `workers.dev`** (par exemple
   `prenom-lt`). Choisissez-le : l'adresse de l'application sera
   `https://looktrough.<sous-domaine>.workers.dev`.
   *(Inutile de créer une application vous-même : Looktrough la publiera.)*

## Étape 2 — Récupérer deux informations

1. **Identifiant du compte (Account ID)** : page *Workers & Pages*, section **« Account Details »**,
   bouton de copie à côté de « Account ID ». Autre méthode : depuis l'accueil du compte,
   `Ctrl + K`, tapez « Copy account ID ».
2. **Jeton d'API** : en haut à droite, icône de profil → **My Profile → API Tokens →
   Create Token → Create Custom Token**, puis :
   - *Token name* : `Looktrough`
   - *Permissions* (deux lignes ; type de groupe, groupe, niveau d'accès) :
     - `Account` — `Workers Scripts` — `Edit`
     - `Account` — `Workers KV Storage` — `Edit`
     (ce sont les permissions « Workers Scripts Write » et « Workers KV Storage Write » exigées
     par l'API ; si un libellé diffère légèrement, choisissez ces deux groupes en `Edit`)
   - *Account Resources* : `Include` — votre compte
   - *TTL* : facultatif (vous pouvez lui donner une date de fin)
   - **Continue to summary → Create Token**, puis copiez le jeton (il n'est affiché qu'une fois).

## Étape 3 — Publier depuis Looktrough

**Imports → Accès mobile → Publication** : collez l'identifiant du compte et le jeton, puis
**Publier**. Looktrough, par l'API officielle de Cloudflare :

- crée l'espace de stockage `looktrough-instantane` (KV) ;
- tire au hasard deux jetons (écriture pour le PC, lecture pour le téléphone) ;
- publie l'application (un seul « Worker » nommé `looktrough`) ;
- l'active sur votre sous-domaine, puis dépose un premier instantané chiffré.

Le jeton d'API **n'est pas enregistré** : il ne sert qu'à publier. Vous pouvez le supprimer
ensuite dans Cloudflare (*API Tokens → … → Delete*) et en recréer un le jour où vous voudrez
republier (mise à jour de l'application mobile).

Cliquez ensuite sur **« Tester les cours depuis Cloudflare »** : il dit si Yahoo répond depuis les
serveurs de Cloudflare. Si non, le téléphone affichera les cours de la dernière synchronisation,
datés (rien n'est inventé).

## Étape 4 — Configurer le téléphone

1. Toujours dans *Accès mobile*, **copiez le lien de configuration** et envoyez-le-vous (note
   personnelle, message à vous-même). Il contient le jeton de lecture : ne le partagez pas.
2. Ouvrez-le sur le téléphone, tapez la **phrase secrète** (une seule fois : une clé non exportable
   est gardée sur le téléphone).
3. Menu du navigateur → **« Ajouter à l'écran d'accueil »**. L'application s'ouvre ensuite comme
   une app, y compris hors connexion (dernière copie gardée, datée).

---

## Synchronisation

- À l'ouverture de Looktrough sur le PC, puis toutes les 15 minutes tant qu'il est ouvert
  (désactivable), et par le bouton **« Synchroniser maintenant »**.
- PC éteint : le téléphone montre la dernière synchronisation (date affichée en haut) ; les
  **valeurs** sont recalculées avec les cours frais, l'**analyse** (transparence, ratios) date du
  PC.

## Modifier les watchlists depuis le téléphone

Onglet **Listes → Modifier** : ajouter (recherche), retirer (✕), réordonner (▲ ▼). Les
changements sont chiffrés sur le téléphone et déposés dans un bloc à part ; le PC les
intègre à sa prochaine synchronisation. En cas de modification de la même liste des deux
côtés, **la plus récente l'emporte** (heure de l'appareil) ; le PC signale celles qu'il écarte.

**Si vous aviez déjà publié avant cette version** : republiez le Worker depuis le PC
(*Accès mobile → Publier*), puis rouvrez sur le téléphone le **nouveau lien de
configuration** (il ajoute le jeton qui autorise la modification). Sans cela, le
téléphone reste en lecture seule et le dit.

## Limites de l'offre gratuite (lues sur la documentation officielle le 18/10/2026)

| Service | Limite | Usage de Looktrough |
|---|---|---|
| Workers | 100 000 requêtes/jour, 10 ms de calcul par requête | quelques centaines |
| Workers KV | 1 000 écritures/jour, 100 000 lectures/jour, 25 Mio par valeur | 1 écriture par synchronisation (≤ 96/jour), instantané ≈ 50 à 100 Ko, + 1 écriture par modification faite sur le téléphone |

Ces limites changent parfois : vérifiez-les sur <https://developers.cloudflare.com/workers/platform/limits/>
et <https://developers.cloudflare.com/kv/platform/limits/>.

## Sécurité : ce que voit qui

| Qui | Voit |
|---|---|
| Cloudflare | un bloc chiffré, sa date de génération, sa taille ; l'adresse IP des appareils qui s'y connectent ; les codes des titres dont le téléphone demande le cours |
| Yahoo (via Cloudflare) | les codes des titres demandés, pas vos quantités |
| Quelqu'un qui obtient le lien | rien sans la phrase secrète (le bloc reste chiffré) |

**Téléphone perdu** : *Accès mobile → Révoquer ce lien*, puis republiez (nouveau jeton de lecture)
et, si la phrase a pu être vue, choisissez-en une nouvelle.

## En cas de problème

| Message | Cause | Solution |
|---|---|---|
| « Authentication error » à la publication | jeton d'API erroné ou permissions manquantes | recréer le jeton avec les deux permissions `Edit` |
| « pas encore de sous-domaine workers.dev » | étape 1.2 non faite | ouvrir *Workers & Pages* et choisir le sous-domaine |
| « Lien de configuration invalide » sur le téléphone | lien révoqué ou mal copié | recopier le lien depuis le PC |
| « Phrase incorrecte » | phrase différente de celle du PC | retaper ; en cas de changement de phrase sur le PC, le téléphone la redemande |
| « Yahoo Finance est injoignable depuis Cloudflare » | Yahoo refuse les serveurs de Cloudflare (ou panne) | cours de la dernière synchronisation affichés, datés ; réessayer plus tard |
| « Modification impossible : ancien lien » | téléphone configuré avant cette version | republier le Worker, rouvrir le nouveau lien |

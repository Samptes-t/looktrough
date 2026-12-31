/* Looktrough — écrans du patrimoine (phase 1).
   Tableau de bord, positions et transactions, imports, réconciliation,
   sauvegardes, et transparence par périmètre. Même style que app.js :
   JavaScript sans bibliothèque, fonctions nommées en français, toutes les
   valeurs venant du serveur passent par echapper(). */

'use strict';

invaliderPatrimoine();
etat.comptes = [];
etat.positions = [];
etat.instruments = [];
etat.importExcel = null;
etat.importCourtier = null;
etat.pageActive = 'patrimoine';

/* ===============================================================
   1. Outils
   =============================================================== */

/* Donnée absente : « n.d. ». Donnée non significative : « n.s. ».
   Jamais 0 à la place d'une absence. */
function nd(raison) {
  return '<span class="nd" title="' + echapper(raison || 'Donnée non disponible') + '">n.d.</span>';
}
function ns(raison) {
  return '<span class="nd ns" title="' + echapper(raison || 'Non significatif') + '">n.s.</span>';
}
function vide(v) { return v === null || v === undefined || (typeof v === 'number' && isNaN(v)); }
function euros(v, dec) { return vide(v) ? nd() : nb(v, dec === undefined ? 2 : dec) + ' €'; }
function pctNd(v, dec) { return vide(v) ? nd() : pct(v, dec); }
function signeNd(v, dec, unite) { return vide(v) ? nd() : signe(v, dec, unite); }
function quantite(v) {
  if (vide(v)) return nd();
  return Number(v).toLocaleString('fr-FR', { maximumFractionDigits: 6 });
}
function millions(v) { return vide(v) ? nd() : nb(v / 1e6, 0) + ' M€'; }

function notifier(texte, type) {
  var zone = q('#notification');
  if (!zone) {
    zone = document.createElement('div');
    zone.id = 'notification';
    document.body.appendChild(zone);
  }
  zone.textContent = texte;
  zone.className = 'notification visible ' + (type || '');
  clearTimeout(notifier.minuteur);
  notifier.minuteur = setTimeout(function () { zone.classList.remove('visible'); }, type === 'erreur' ? 9000 : 4500);
}

function poster(url, corps) {
  return appel(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(corps || {}) });
}

function lireFichier(fichier) {
  return new Promise(function (ok, ko) {
    var lecteur = new FileReader();
    lecteur.onload = function () { ok(lecteur.result); };
    lecteur.onerror = function () { ko(new Error('Lecture du fichier impossible')); };
    lecteur.readAsDataURL(fichier);
  });
}

function memoriser(cle, valeur) { try { localStorage.setItem('looktrough.' + cle, valeur); } catch (e) { /* stockage indisponible */ } }
/* Une préférence peut être imposée par l'adresse (?page=patrimoine&sous=risque&theme=clair) :
   sert aux captures d'écran de démonstration ; sinon, la préférence mémorisée. */
function relire(cle) {
  try {
    var v = new URLSearchParams(location.search).get(cle);
    if (v !== null) return v;
    return localStorage.getItem('looktrough.' + cle);
  } catch (e) { return null; }
}

function ouvrirModale(html) {
  q('#modale-contenu').innerHTML = html;
  q('#modale').classList.add('visible');
}
function fermerModale() { q('#modale').classList.remove('visible'); }

function dateHeure(horodatage) {
  if (!horodatage) return null;
  return new Date(horodatage * 1000).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function infoCours(l) {
  if (l.prix_estime) return l.source_cours;
  if (l.cours_perime) return 'Hors ligne : dernier cours connu (cache du ' + (dateHeure(l.horodatage_cache) || '?') + ')';
  if (!l.source_cours) return 'Aucun cours disponible';
  var t = 'Yahoo Finance';
  if (l.heure_cotation) t += ', cotation du ' + dateHeure(l.heure_cotation);
  if (l.differe_minutes) t += ' (différé ' + l.differe_minutes + ' min)';
  return t;
}

/* ===============================================================
   2. Navigation entre pages
   =============================================================== */

var TITRES_PAGES = {
  patrimoine: ['Patrimoine', 'Enveloppes, actions, risque, variations, positions et transactions, contrôles et sauvegardes'],
  transparence: ['Transparence', 'Exposition réelle de vos fonds, titre par titre, et risque du portefeuille'],
  watchlists: ['Watchlists', 'Vos listes de valeurs suivies · cours différés depuis la clôture de la veille'],
  entreprises: ['Entreprises', 'Analyse d\'une société : cours, chiffres clés, états financiers, ratios'],
  decouvrir: ['Discover', 'Plus fortes hausses et baisses du jour sur les grands indices'],
  imports: ['Imports', 'Exports de courtiers, classeur Excel et accès mobile']
};

function activerPage(nom, sansDefilement) {
  if (window.nouvelleVue && etat.pageActive !== nom) nouvelleVue();
  etat.pageActive = nom;
  var t = TITRES_PAGES[nom], en = q('#entete-page');
  if (en) {
    en.hidden = !t;
    if (t) { q('#titre-page').textContent = t[0]; q('#sous-titre-page').textContent = t[1]; }
  }
  qq('.nav-page').forEach(function (b) { b.classList.toggle('actif', b.dataset.page === nom); });
  qq('.page').forEach(function (p) { p.classList.toggle('active', p.id === 'page-' + nom); });
  if (nom === 'transparence') ouvrirTransparence();
  if (nom === 'tableau' && !etat.patrimoine) chargerPatrimoine();
  if (nom === 'patrimoine') {
    // Clé renouvelée le 12/12/2026 (nouveaux sous-onglets) : on rouvre d'abord sur Enveloppes
    var sous = relire('sousPatrimoine') || 'enveloppes', b = q('#sous-patrimoine [data-sous="' + sous + '"]');
    activerSousVue(b && b.offsetParent !== null ? sous : 'enveloppes');        // sous-onglet masqué (Papers)
  } else etat.sousPatrimoine = null;
  if (nom === 'imports') activerOngletImports(relire('ongletImports') || 'fichiers');
  if (nom === 'entreprises' && window.ouvrirEntreprises) ouvrirEntreprises();
  if (nom === 'decouvrir' && window.ouvrirDecouvrir) ouvrirDecouvrir();
  if (nom !== 'decouvrir' && window.quitterDecouvrir) quitterDecouvrir();
  if (nom === 'watchlists' && window.ouvrirWatchlists) ouvrirWatchlists();
  if (nom !== 'watchlists' && window.quitterWatchlists) quitterWatchlists();
  memoriser('page', nom);
  if (!sansDefilement) window.scrollTo(0, 0);
}

/* Les trois réconciliations (gain, trésorerie, quantités) partagent un sous-onglet :
   « gain », « tresorerie » et « reconciliation » y ouvrent directement la bonne vue. */
var VUES_RECONCILIATION = {        // fonctions définies dans des fichiers chargés après celui-ci
  gain: function () { dessinerReconciliationGain(); }, tresorerie: function () { dessinerTresorerie(); },
  reconciliation: function () { chargerReconciliation(); }, base: function () { dessinerBase(); } };

/* Imports : deux sous-onglets, les fichiers des courtiers et l'accès mobile (publication vers le téléphone). */
function activerOngletImports(nom) {
  if (nom !== 'mobile' || q('[data-edition="papers"]')) nom = 'fichiers';
  qq('#sous-imports .sous-onglet').forEach(function (b) { b.classList.toggle('actif', b.dataset.imports === nom); });
  q('#pat-imports').classList.toggle('active', nom === 'fichiers');
  q('#pat-mobile').classList.toggle('active', nom === 'mobile');
  memoriser('ongletImports', nom);
  if (nom === 'mobile') dessinerMobile(); else dessinerImports();
}

function activerSousVue(nom) {
  if (nom === 'mobile') { activerPage('imports'); activerOngletImports('mobile'); return; }   // l'accès mobile est dans Imports
  if (nom === 'reconciliations') nom = relire('reco') || 'gain';
  var reco = VUES_RECONCILIATION[nom] ? nom : null;
  if (reco) {
    var bouton = q('#choix-reconciliation [data-reco="' + reco + '"]');
    if (bouton && bouton.classList.contains('hors-papers') && q('[data-edition="papers"]')) reco = 'gain';   // masqué dans Papers
    nom = 'reconciliations';
  }
  if (!q('#pat-' + nom) || nom === 'imports') nom = 'enveloppes';
  etat.sousPatrimoine = nom;
  qq('#sous-patrimoine .sous-onglet').forEach(function (b) { b.classList.toggle('actif', b.dataset.sous === nom); });
  qq('#page-patrimoine .sous-vue').forEach(function (v) { v.classList.toggle('active', v.id === 'pat-' + nom); });
  memoriser('sousPatrimoine', nom);
  if (reco) {
    qq('#choix-reconciliation [data-reco]').forEach(function (b) { b.classList.toggle('actif', b.dataset.reco === reco); });
    qq('#pat-reconciliations .vue-reco').forEach(function (v) { v.hidden = v.id !== 'pat-' + reco; });
    memoriser('reco', reco);
    VUES_RECONCILIATION[reco]();
    return;
  }
  if (etat.patrimoine) dessinerLateral(etat.patrimoine);          // enveloppe en surbrillance dans la barre latérale
  ({ enveloppes: dessinerEnveloppes,
     detail: function () { if (etat.patrimoine) dessinerDetail(); else chargerPatrimoine(); },
     variations: dessinerVariationsJour,
     positions: dessinerPositions, risque: function () { dessinerRisquePatrimoine(); } })[nom]();
}

/* ===============================================================
   3. Tableau de bord
   =============================================================== */

/* Un seul chargement à la fois : deux clics rapprochés partagent le même.
   Mais une modification faite PENDANT un chargement le rend périmé : il est
   alors relancé, sinon on afficherait l'état d'avant la modification. */
function chargerPatrimoine() {
  if (!chargerPatrimoine.enCours) {
    chargerPatrimoine.enCours = (async function () {
      do {
        chargerPatrimoine.perime = false;
        await _chargerPatrimoine();
      } while (chargerPatrimoine.perime);
    })().finally(function () { chargerPatrimoine.enCours = null; });
  }
  return chargerPatrimoine.enCours;
}

function invaliderPatrimoine() {
  etat.patrimoine = null;
  chargerPatrimoine.perime = true;
}

async function _chargerPatrimoine() {
  var zone = q('#tdb-contenu');
  if (!etat.patrimoine) zone.innerHTML = '<p class="attente">Valorisation en cours (cours et changes)…</p>';
  try {
    etat.patrimoine = await appel('/api/patrimoine');
    dessinerTableauBord();
    dessinerDetail();
    if (q('#pat-enveloppes.active') && q('#page-patrimoine.active')) dessinerEnveloppes();
    var P = etat.patrimoine;
    q('#etat-entete').textContent = P.valeur_totale !== null
      ? 'Patrimoine ' + nb(P.valeur_totale, 2) + ' € · ' + P.date : 'Patrimoine';
  } catch (e) {
    zone.innerHTML = '<div class="carte"><p class="message erreur">Valorisation impossible : ' +
                     echapper(e.message) + '</p></div>';
  }
}

function badgeMode(mode) {
  return {
    positions: '<span class="etiq grise" title="Quantités saisies ou importées, sans historique">Positions</span>',
    transactions: '<span class="etiq bleue" title="Positions reconstituées à partir des transactions">Transactions</span>',
    mixte: '<span class="etiq violette" title="Position initiale à une date, puis transactions">Mixte</span>',
    vide: '<span class="etiq grise">Vide</span>'
  }[mode] || '';
}

/* ---------------------------------------------------------------
   Lignes : un seul tableau, colonnes au choix (enregistrées).
   Cours et position viennent du patrimoine (instantané) ; croissance,
   marges et ratios de /api/patrimoine/lignes (SEC d'abord, Yahoo
   ensuite, contrôle croisé quand les deux existent).
   --------------------------------------------------------------- */

var GROUPES_LIGNES = ['Cours', 'Croissance et marges', 'Valorisation', 'Montants 12 mois', 'Position', 'Description'];

/* Une cellule d'indicateur : valeur, source (S = SEC, Y = Yahoo), écart signalé. */
function celluleIndicateur(l, cle, format) {
  var A = etat.lignesAnalyse;
  if (!A) return '<span class="aide" title="Chargement des fondamentaux">…</span>';
  if (l.categorie !== 'Actions en direct') return '<span class="aide">—</span>';
  var r = A.lignes[l.ticker] || {};
  if (r.erreur) return nd('Fondamentaux illisibles : ' + r.erreur);
  var c = (r.indicateurs || {})[cle];
  if (!c) return nd();
  if (c.statut === 'n.s.') return ns('Non significatif (dénominateur négatif ou nul)');
  if (vide(c.valeur)) return nd('Ni la SEC ni Yahoo ne publient cette donnée');
  var libelle = (A.libelles || {})[cle] || '';
  var t = [libelle, 'Source affichée : ' + (c.source === 'SEC' ? 'SEC EDGAR (dépôts officiels)' : 'Yahoo Finance') +
    (c.fin ? ', arrêté au ' + dateFr(c.fin) : '')];
  if (c.methode) t.push('Calcul : ' + c.methode);
  if (c.controle === 'concorde') t.push('Contrôle : SEC ' + format(c.sec, true) + ' · Yahoo ' + format(c.yahoo, true) + ' → concordant');
  else if (c.controle === 'ecart') t.push('⚠ ÉCART ENTRE SOURCES : SEC ' + format(c.sec, true) + ' · Yahoo ' + format(c.yahoo, true) +
    '. Souvent une différence de définition (dettes locatives, logiciels capitalisés, éléments exceptionnels…) : la valeur SEC est celle déposée par la société.');
  else if (c.controle === 'periodes_differentes') t.push('Contrôle impossible : Yahoo est arrêté au ' + dateFr(c.fin_yahoo) + ' (' + format(c.yahoo, true) + ')');
  else if (c.controle === 'source_unique') t.push('Une seule source publie cette donnée : pas de contrôle croisé');
  var marque = '<sup class="source-ind ' + (c.source === 'SEC' ? 'sec' : 'yahoo') + '">' + (c.source === 'SEC' ? 'S' : 'Y') + '</sup>';
  return '<span class="cellule-ind' + (c.controle === 'ecart' ? ' ecart-sources' : '') + (c.controle === 'concorde' ? ' concorde' : '') +
    '" title="' + echapper(t.join('\n')) + '">' + format(c.valeur) + marque + (c.controle === 'ecart' ? '<sup class="alerte-ind">!</sup>' : '') + '</span>';
}

function dateFr(iso) { return iso ? iso.slice(8, 10) + '/' + iso.slice(5, 7) + '/' + iso.slice(0, 4) : '?'; }
function triIndicateur(cle) {
  return function (l) {
    var r = etat.lignesAnalyse && etat.lignesAnalyse.lignes[l.ticker];
    var c = r && r.indicateurs && r.indicateurs[cle];
    return c && !vide(c.valeur) ? c.valeur : null;
  };
}
function valeurCours(l, cle) {
  var r = etat.lignesAnalyse && etat.lignesAnalyse.lignes[l.ticker];
  return r ? r[cle] : undefined;
}

function fmtPct(dec) { return function (v, brut) { return vide(v) ? 'n.d.' : (brut ? nb(v, dec) + ' %' : cellulePct(v, 15, 0, dec)); }; }
function fmtSignePct(v, brut) { return vide(v) ? 'n.d.' : (brut ? (v > 0 ? '+' : '') + nb(v, 1) + ' %' : signe(v, 1)); }
function fmtMultiple(dec) { return function (v) { return vide(v) ? 'n.d.' : nb(v, dec); }; }
function fmtMontant(l) {
  return function (v) {
    if (vide(v)) return 'n.d.';
    var r = etat.lignesAnalyse && etat.lignesAnalyse.lignes[l.ticker];
    return grosNombre(v) + ' ' + echapper((r && r.devise_comptes) || '');
  };
}

function colonneIndicateur(cle, titre, groupe, format, aide, montant) {
  return { cle: cle, titre: titre, groupe: groupe, num: true, aide: aide, tri: triIndicateur(cle),
           rendu: function (l) { return celluleIndicateur(l, cle, montant ? fmtMontant(l) : format); } };
}

function colonneCours(cle, titre, aide) {
  return { cle: cle, titre: titre, groupe: 'Cours', num: true, aide: aide,
           tri: function (l) { var v = valeurCours(l, cle); return vide(v) ? null : v; },
           rendu: function (l) {
             if (l.est_especes) return '<span class="aide">—</span>';
             var v = valeurCours(l, cle);
             if (v === undefined) return '<span class="aide">…</span>';
             return vide(v) ? nd('Historique de cours trop court') : signe(v, 1); } };
}

var DEFINITIONS_COLONNES = {};
function definitionsColonnesLignes() {
  var liste = [
    { cle: 'prix', titre: 'Prix', groupe: 'Cours', num: true, rendu: function (l) {
        if (l.est_especes) return '<span class="aide">—</span>';
        if (l.prix_estime) return '<span class="perime" title="' + echapper(l.source_cours) + '">' + nb(l.prix, 2) + ' *</span>';
        return vide(l.prix) ? nd(infoCours(l)) : '<span title="' + echapper(infoCours(l)) + '"' + (l.cours_perime ? ' class="perime"' : '') +
          attributCours(l.ticker, l.prix) + '>' + nb(l.prix, decimalesCours(l.ticker, l.prix)) + ' ' + echapper(l.devise || '') + '</span>'; } },
    { cle: 'variation_jour_pct', titre: 'Var. jour', groupe: 'Cours', num: true, tri: variationSeance,
      aide: 'Variation de la dernière séance. Point vert : place ouverte. Grisée : séance passée, non comptée dans la variation du jour',
      rendu: function (l) { return l.est_especes ? '—' : celluleVariation(l, function (v) { return signeNd(v, 2); }); } },
    colonneCours('variation_30j', 'Var. 30 j', 'Cours du moment contre la clôture d\'il y a 30 jours (cours réels, Yahoo)'),
    colonneCours('variation_annee', 'Depuis le 1er janv.', 'Cours du moment contre la dernière clôture de l\'année précédente'),
    colonneCours('ecart_plus_haut_52s', 'Vs + haut 52 s', 'Écart au plus haut des 52 dernières semaines (clôtures)'),
    { cle: 'volatilite_30j', titre: 'Vol. 30 j', groupe: 'Cours', num: true, aide: 'Volatilité annualisée des 30 dernières séances (cours ajustés, Yahoo)',
      rendu: function (l) { return l.categorie === 'Actions en direct' ? pctNd(l.volatilite_30j, 1) : '<span class="aide">—</span>'; } },
    { cle: 'beta', titre: 'Bêta', groupe: 'Cours', num: true, aide: 'Bêta de marché publié par Yahoo', rendu: function (l) { return vide(l.beta) ? nd() : nb(l.beta, 2); } },

    colonneIndicateur('croissance_ca_trim', 'Croiss. CA (trim.)', 'Croissance et marges', fmtSignePct, 'Chiffre d\'affaires du dernier trimestre contre le même trimestre un an plus tôt (Revenue growth YoY)'),
    colonneIndicateur('croissance_ca_12m', 'Croiss. CA (12 m)', 'Croissance et marges', fmtSignePct, 'Chiffre d\'affaires des 12 derniers mois contre les 12 mois précédents'),
    colonneIndicateur('marge_brute', 'Marge brute', 'Croissance et marges', fmtPct(1), 'Résultat brut / chiffre d\'affaires, 12 mois glissants'),
    colonneIndicateur('marge_operationnelle', 'Marge op.', 'Croissance et marges', fmtPct(1), 'Résultat opérationnel / chiffre d\'affaires, 12 mois glissants (operating margin)'),
    colonneIndicateur('marge_nette', 'Marge nette', 'Croissance et marges', fmtPct(1), 'Résultat net part du groupe / chiffre d\'affaires, 12 mois glissants (net margin)'),
    colonneIndicateur('marge_fcf', 'Marge FCF', 'Croissance et marges', fmtPct(1), '(Flux d\'exploitation − investissements corporels) / chiffre d\'affaires, 12 mois glissants (FCF margin)'),
    colonneIndicateur('roe', 'ROE', 'Croissance et marges', fmtPct(1), 'Résultat net des 12 derniers mois / capitaux propres du dernier bilan'),

    colonneIndicateur('per', 'P/E', 'Valorisation', fmtMultiple(1), 'Cours / bénéfice par action dilué des 12 derniers mois'),
    colonneIndicateur('per_prevu', 'P/E prévu', 'Valorisation', fmtMultiple(1), 'Cours / bénéfice attendu (consensus des analystes, Yahoo)'),
    colonneIndicateur('ps', 'P/S', 'Valorisation', fmtMultiple(1), 'Capitalisation / chiffre d\'affaires des 12 derniers mois'),
    colonneIndicateur('dette_nette_ebitda', 'Dette nette / EBITDA', 'Valorisation', fmtMultiple(1), '(Dette financière − trésorerie) / (résultat opérationnel + amortissements, 12 mois). Négatif : trésorerie nette'),
    { cle: 'capitalisation_eur', titre: 'Capi.', groupe: 'Valorisation', num: true, rendu: function (l) {
        return l.categorie === 'Actions en direct' || l.categorie === 'Crypto' ? (vide(l.capitalisation_eur) ? nd() : grosNombre(l.capitalisation_eur) + ' €') : '<span class="aide">—</span>'; } },
    { cle: 'rendement_dividende', titre: 'Rdt div.', groupe: 'Valorisation', num: true, rendu: function (l) { return pctNd(l.rendement_dividende, 2); } },

    colonneIndicateur('ca_12m', 'CA 12 m', 'Montants 12 mois', fmtMontant, 'Chiffre d\'affaires des 12 derniers mois, devise des comptes', true),
    colonneIndicateur('resultat_net_12m', 'Résultat net 12 m', 'Montants 12 mois', fmtMontant, 'Résultat net part du groupe des 12 derniers mois, devise des comptes', true),
    colonneIndicateur('fcf_12m', 'FCF 12 m', 'Montants 12 mois', fmtMontant, 'Free cash flow des 12 derniers mois, devise des comptes', true),

    { cle: 'compte', titre: 'Enveloppe', groupe: 'Position' },
    { cle: 'quantite', titre: 'Qté', groupe: 'Position', num: true, rendu: function (l) { return l.est_especes ? '<span class="aide">—</span>' : quantite(l.quantite); } },
    { cle: 'valeur', titre: 'Valeur €', groupe: 'Position', num: true, rendu: function (l) { return '<b>' + euros(l.valeur, 2) + '</b>'; } },
    { cle: 'poids_global', titre: 'Poids', groupe: 'Position', num: true, rendu: function (l) { return pctNd(l.poids_global, 1); } },
    { cle: 'poids_compte', titre: 'Poids env.', groupe: 'Position', num: true, rendu: function (l) { return pctNd(l.poids_compte, 1); } },
    { cle: 'pru', titre: 'PRU €', groupe: 'Position', num: true, rendu: function (l) { return vide(l.pru) ? nd('PRU non renseigné') : nb(l.pru, 2); } },
    { cle: 'pv_latente', titre: '+/- latente €', groupe: 'Position', num: true, rendu: function (l) {
        return vide(l.pv_latente) ? nd('Nécessite un PRU ou des transactions') : signe(l.pv_latente, 2, ' €'); } },
    { cle: 'pv_latente_pct', titre: '+/- latente %', groupe: 'Position', num: true, rendu: function (l) { return signeNd(l.pv_latente_pct, 1); } },

    { cle: 'secteur', titre: 'Secteur', groupe: 'Description', rendu: function (l) { return l.secteur ? echapper(l.secteur) : '<span class="aide">—</span>'; } },
    { cle: 'industrie', titre: 'Industrie', groupe: 'Description', rendu: function (l) { return l.industrie ? echapper(l.industrie) : '<span class="aide">—</span>'; } },
    { cle: 'categorie', titre: 'Catégorie', groupe: 'Description' },
    { cle: 'devise', titre: 'Devise', groupe: 'Description' }
  ];
  DEFINITIONS_COLONNES = {};
  liste.forEach(function (c) { DEFINITIONS_COLONNES[c.cle] = c; });
  return liste;
}

var COLONNES_LIGNES_DEFAUT = ['prix', 'variation_jour_pct', 'variation_30j', 'croissance_ca_trim', 'marge_operationnelle',
                              'marge_nette', 'marge_fcf', 'per'];

function colonnesLignesChoisies() {
  if (!Object.keys(DEFINITIONS_COLONNES).length) definitionsColonnesLignes();   // tableau.js est chargé après ce fichier
  var c = etat.colonnesLignes || COLONNES_LIGNES_DEFAUT;
  c = c.filter(function (k) { return DEFINITIONS_COLONNES[k]; });
  return c.length ? c : COLONNES_LIGNES_DEFAUT;
}

function colonnesLignes() {
  var nom = { cle: 'nom', titre: 'Nom', rendu: function (l) {
    if (l.est_especes) return '<b>' + echapper(l.nom) + '</b>';
    return '<span class="cellule-titre">' + monogramme(l.ticker) + '<span>' +
      '<a href="#" class="lien-titre nom" data-societe="' + echapper(l.ticker) + '" title="' + echapper(l.nom + ' — ' + l.ticker + ' · ' + l.compte +
        (l.source_fondamentaux ? ' · ' + l.source_fondamentaux : '')) + '">' + echapper(l.nom) + '</a>' +
      '<span class="tick">' + echapper(l.ticker) + (etat.perimetreLignes === 'toutes' ? ' · ' + echapper(l.compte) : '') +
      ' <button class="bouton-note mini' + (l.a_une_note ? ' rempli' : '') + '" data-note="' + echapper(l.ticker) + '" data-nom="' + echapper(l.nom) +
      '" title="Thèse et détails (pays, objectifs de cours…)">📝</button>' + marqueObjectifs(l) + '</span></span></span>'; } };
  return [nom].concat(colonnesLignesChoisies().map(function (k) { return DEFINITIONS_COLONNES[k]; }));
}

/* Onglet « Actions » : les actions détenues en direct (les ETF n'y sont plus depuis le 12/12/2026 :
   leurs fondamentaux n'ont pas de sens ; leur composition est dans Transparence). */
function lignesAffichees(P) {
  return P.lignes.filter(function (l) { return l.categorie === 'Actions en direct'; });
}

function dessinerDetail() {
  var P = etat.patrimoine, zone = q('#pat-detail');
  if (!P.lignes.length) {
    zone.innerHTML = '<div class="carte accueil"><h2>Bienvenue</h2>' +
      '<p>Aucune position enregistrée. Importez les exports de vos courtiers (Trade Republic, BoursoBank ' +
      'ou fichier CSV), ou saisissez vos positions à la main.</p>' +
      '<div class="barre-boutons"><button class="bouton principal" data-page-aller="imports">Aller aux imports</button>' +
      '<button class="bouton" data-aller="positions">Saisir une position</button></div></div>';
    brancherAller(zone);
    return;
  }
  etat.perimetreLignes = 'actions';
  var h = '';
  if (P.alertes.length || P.cotations_perimees.length) {
    h += '<div class="carte alerte">';
    if (P.cotations_perimees.length) {
      h += '<p><strong>Données non rafraîchies</strong> : pas de connexion aux cours pour ' +
           echapper(P.cotations_perimees.join(', ')) + '. Le dernier cours connu est affiché, avec sa date en infobulle.</p>';
    }
    P.alertes.forEach(function (a) { h += '<p>' + echapper(a) + '</p>'; });
    h += '</div>';
  }
  var S = P.stock_picking || {}, pe = S.per || {};
  var lignes = lignesAffichees(P);
  h += '<div class="carte"><div class="titre-carte"><div><h2>Actions en direct</h2>' +
    '<span class="aide">' + (S.nombre ? '<b>' + S.nombre + '</b> actions en direct · <b>' + pctNd(S.poids, 1) + '</b> du capital · P/E moyen pondéré <b>' +
      (vide(pe.valeur) ? 'n.d.' : nb(pe.valeur, 1)) + '</b> <span title="Moyenne harmonique pondérée : Σ poids / Σ (poids / P/E), actions au P/E significatif. ' +
      'Calculé sur ' + (vide(pe.couverture) ? '?' : nb(pe.couverture, 0)) + ' % de la poche.">ⓘ</span> · bêta <b>' +
      (S.beta && !vide(S.beta.valeur) ? nb(S.beta.valeur, 2) : 'n.d.') + '</b>' : 'Aucune action en direct') + '</span></div>' +
    '<div class="outils-graphe"><button class="bouton fantome" id="btn-colonnes-lignes">☰ Colonnes</button>' +
    '<button class="bouton fantome" id="btn-rafraichir-patrimoine" title="Revalorise et relit les fondamentaux">↻</button></div></div>' +
    (lignes.length ? tableauTriable(colonnesLignes(), lignes, { cle: 'poids_global', sens: -1 }, 'compact petit table-lignes') +
      _noterTableauLignes() : '<p class="attente">Aucune action détenue en direct.</p>') +
    '<p class="aide" id="etat-lignes">' + legendeLignes() + '</p></div>';
  zone.innerHTML = h;
  brancherAller(zone);
  q('#btn-rafraichir-patrimoine').addEventListener('click', function () { etat.lignesAnalyse = null; etat.lignesAnalyseCle = null; chargerPatrimoine(); });
  q('#btn-colonnes-lignes').addEventListener('click', ouvrirColonnesLignes);
  if (!zone.dataset.branche) {
    zone.dataset.branche = '1';
    zone.addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-note]');
      if (b) ouvrirNotes(b.dataset.note, b.dataset.nom);
    });
  }
  chargerLignesAnalyse();
}

function _noterTableauLignes() { etat.idTableauLignes = 'tbl' + compteurTableau; return ''; }

function legendeLignes() {
  var A = etat.lignesAnalyse;
  return '<sup class="source-ind sec">S</sup> SEC EDGAR (comptes déposés, chiffre affiché en priorité) · <sup class="source-ind yahoo">Y</sup> Yahoo Finance · ' +
    '<span class="cellule-ind concorde">souligné vert</span> : les deux sources concordent · <span class="cellule-ind ecart-sources">orange<sup class="alerte-ind">!</sup></span> : ' +
    'écart de plus de ' + (A ? nb(A.tolerances.points, 0) + ' point (marges, croissance) ou ' + nb(A.tolerances.relative * 100, 0) + ' % (ratios, montants)' : '1 point ou 3 %') +
    ', détail au survol. Marges et ratios sur 12 mois glissants. n.d. = non publié ; n.s. = non significatif. ' +
    (etat.lignesAnalyseErreur ? '<span class="texte-orange">Fondamentaux indisponibles : ' + echapper(etat.lignesAnalyseErreur) + '</span>' :
     (A ? '' : '<span class="aide">Lecture des fondamentaux (SEC, Yahoo)…</span>'));
}

/* Fondamentaux : une lecture par ensemble de lignes (gardée 15 min dans la page ; le serveur les garde 12 h). */
async function chargerLignesAnalyse() {
  var P = etat.patrimoine;
  if (!P) return;
  var actions = Array.from(new Set(P.lignes.filter(function (l) { return l.categorie === 'Actions en direct'; }).map(function (l) { return l.ticker; })));
  var tickers = actions;                    // seules les actions sont affichées
  var cle = tickers.join(',') + '|' + actions.join(',');
  if (etat.lignesAnalyse && etat.lignesAnalyseCle === cle && Date.now() - etat.lignesAnalyseHeure < 15 * 60 * 1000) return;
  if (chargerLignesAnalyse.enCours === cle) return;
  chargerLignesAnalyse.enCours = cle;
  etat.lignesAnalyseErreur = null;
  try {
    var A = await appel('/api/patrimoine/lignes?tickers=' + encodeURIComponent(tickers.join(',')) + '&actions=' + encodeURIComponent(actions.join(',')));
    etat.lignesAnalyse = A; etat.lignesAnalyseCle = cle; etat.lignesAnalyseHeure = Date.now();
  } catch (e) {
    etat.lignesAnalyseErreur = e.message;
  } finally {
    chargerLignesAnalyse.enCours = null;
  }
  if (etat.idTableauLignes && etat.patrimoine) majTableau(etat.idTableauLignes, lignesAffichees(etat.patrimoine));
  var leg = q('#etat-lignes');
  if (leg) leg.innerHTML = legendeLignes();
}

async function ouvrirColonnesLignes() {
  var choisies = colonnesLignesChoisies();
  var liste = definitionsColonnesLignes();
  var h = '<h2>Colonnes du tableau des lignes</h2><p class="aide">Le nom est toujours affiché. Choix enregistré dans votre base.</p>';
  GROUPES_LIGNES.forEach(function (g) {
    h += '<h3>' + g + '</h3><div class="choix-colonnes">' + liste.filter(function (c) { return c.groupe === g; }).map(function (c) {
      return '<label class="case" title="' + echapper(c.aide || '') + '"><input type="checkbox" value="' + c.cle + '"' + (choisies.indexOf(c.cle) >= 0 ? ' checked' : '') + '> ' +
        echapper(c.titre) + '</label>'; }).join('') + '</div>';
  });
  h += '<div class="barre-boutons"><button class="bouton" id="col-lignes-defaut">Colonnes par défaut</button><span class="espaceur"></span>' +
    '<button class="bouton principal" id="col-lignes-ok">Enregistrer</button></div>';
  ouvrirModale(h);
  q('#col-lignes-defaut').addEventListener('click', function () {
    qq('.choix-colonnes input').forEach(function (i) { i.checked = COLONNES_LIGNES_DEFAUT.indexOf(i.value) >= 0; });
  });
  q('#col-lignes-ok').addEventListener('click', async function () {
    // ordre : celui de la liste de définitions (cohérent d'un choix à l'autre)
    var cles = liste.map(function (c) { return c.cle; }).filter(function (k) { return q('.choix-colonnes input[value="' + k + '"]').checked; });
    if (!cles.length) { notifier('Choisissez au moins une colonne.', 'erreur'); return; }
    try {
      await poster('/api/reglages', { cle: 'colonnes_patrimoine', valeur: cles });
      etat.colonnesLignes = cles;
      fermerModale();
      dessinerDetail();
    } catch (e) { notifier(e.message, 'erreur'); }
  });
}

/* Colonnes enregistrées : lues une fois au démarrage. */
(async function () {
  try {
    var r = await appel('/api/reglages');
    if (Array.isArray(r.reglages.colonnes_patrimoine)) {
      etat.colonnesLignes = r.reglages.colonnes_patrimoine;
      if (etat.patrimoine && q('#pat-detail .table-lignes')) dessinerDetail();
    }
  } catch (e) { /* colonnes par défaut */ }
})();

/* Performance d'une enveloppe (carte « Enveloppes » du tableau de bord). */
function blocPerformance(e) {
  var p = e.performance || {};
  if (!p.disponible) {
    return '<span class="aide perf" title="' + echapper(p.raison || '') + '">Performance : ' + nd(p.raison) + '</span>';
  }
  var xirr = p.xirr_annualise ? 'XIRR ' + signeNd(p.xirr, 2) + ' /an'
    : '<span title="Moins d\'un an d\'historique : rendement de la période, non annualisé">rendement ' + signeNd(p.xirr, 2) + ' (non annualisé)</span>';
  var V = p.sur_versements;
  var banque = V ? '<br><span title="' + echapper('Calcul des banques : (valeur des titres + espèces ' + nb(V.especes, 2) + ' € − versements nets ' +
      nb(V.versements, 2) + ' €) ÷ versements nets. Il dépend du moment où l\'argent a été versé ; le TWR non. ' +
      'Hors intérêts des espèces : ' + (V.pct_hors_interets >= 0 ? '+' : '') + nb(V.pct_hors_interets, 2) + ' %.') + '">Gain / versements ' +
      signeNd(V.pct, 2) + ' (' + signeNd(V.gain, 2, ' €') + ') ⓘ</span>' : '';
  return '<span class="aide perf">Depuis le ' + echapper(p.depuis) + ' : TWR ' + signeNd(p.twr, 2) +
         ' <span title="Rendement pondéré dans le temps, cumulé depuis cette date : la qualité des placements, sans effet des versements">ⓘ</span> · ' + xirr +
         banque + (V ? '' : '<br>Gain ' + signeNd(p.gain, 2, ' €') + (p.note ? ' <span title="' + echapper(p.note) + '">ⓘ</span>' : '')) + '</span>';
}

function brancherAller(zone) {
  qq('[data-aller]', zone).forEach(function (b) {
    b.addEventListener('click', function () {
      if (b.dataset.aller === 'tableau') { activerPage('tableau'); return; }
      activerPage('patrimoine'); activerSousVue(b.dataset.aller);
    });
  });
  qq('[data-page-aller]', zone).forEach(function (b) {
    b.addEventListener('click', function () { activerPage(b.dataset.pageAller); });
  });
}

/* ===============================================================
   4. Notes (thèses d'investissement)
   =============================================================== */

async function ouvrirNotes(ticker, nom) {
  ouvrirModale('<p class="attente">Chargement…</p>');
  var d;
  try { d = await appel('/api/notes?ticker=' + encodeURIComponent(ticker)); }
  catch (e) { ouvrirModale('<p class="message erreur">' + echapper(e.message) + '</p>'); return; }
  dessinerNotes(ticker, nom, d);
}

/* Détails optionnels d'un titre : champs communs à la saisie d'une transaction et à la fenêtre
   « Thèse et détails ». `p` : préfixe des identifiants. */
function nomPaysCode(code) {
  if (!/^[A-Za-z]{2}$/.test(code || '')) return '';
  try { return new Intl.DisplayNames(['fr'], { type: 'region' }).of(code.toUpperCase()) || ''; } catch (e) { return ''; }
}

function champsDetails(p, info, avecThese) {
  info = info || {};
  var D = info.details || {}, devise = info.devise ? ' (' + echapper(info.devise) + ')' : '';
  function val(x) { return vide(x) ? '' : echapper(String(x)); }
  return '<div class="formulaire-details">' +
    '<label title="Pays auquel vous rattachez la société dans la répartition géographique (en direct et dans vos fonds). Vide : pays du siège publié par Yahoo.">' +
      'Pays rattaché <input id="' + p + '-pays" maxlength="2" size="3" placeholder="ex. FR" value="' + val(D.pays) + '">' +
      '<small class="aide" id="' + p + '-pays-nom">' + echapper(nomPaysCode(D.pays)) +
      (info.siege_nom ? (D.pays ? ' · ' : '') + 'siège publié : ' + echapper(info.siege_nom) : '') + '</small></label>' +
    '<label title="Cours visé à la hausse. Un « ! » apparaît à côté du titre quand le cours en est à moins de 5 %, rouge quand il est atteint.">' +
      'Objectif à la hausse' + devise + ' <input id="' + p + '-haut" inputmode="decimal" value="' + val(D.objectif_haut) + '"></label>' +
    '<label title="Seuil à la baisse (stop mental, point de réévaluation). Même signal « ! ».">' +
      'Seuil à la baisse' + devise + ' <input id="' + p + '-bas" inputmode="decimal" value="' + val(D.objectif_bas) + '"></label>' +
    '<label>Conviction <select id="' + p + '-conviction"><option value="">—</option>' +
      [1, 2, 3, 4, 5].map(function (n) { return '<option value="' + n + '"' + (D.conviction === n ? ' selected' : '') + '>' + '★'.repeat(n) + '</option>'; }).join('') +
      '</select></label>' +
    '<label title="Date à laquelle relire la thèse. Passée, un « ! » le rappelle.">Revoir la thèse le <input id="' + p + '-revue" type="date" value="' + val(D.date_revue) + '"></label>' +
    (avecThese ? '<label class="pleine-largeur">Thèse d\'investissement <small class="aide">(ajoutée, datée, au journal de thèse du titre)</small>' +
      '<textarea id="' + p + '-these" placeholder="Pourquoi j\'achète, ce qui me ferait vendre…"></textarea></label>' : '') +
  '</div>';
}

function lireChampsDetails(p) {
  return { pays: q('#' + p + '-pays').value.trim(), objectif_haut: q('#' + p + '-haut').value.trim(),
           objectif_bas: q('#' + p + '-bas').value.trim(), conviction: q('#' + p + '-conviction').value,
           date_revue: q('#' + p + '-revue').value };
}

function brancherChampsDetails(p, info) {
  var champ = q('#' + p + '-pays');
  if (!champ) return;
  champ.addEventListener('input', function () {
    var n = nomPaysCode(champ.value);
    q('#' + p + '-pays-nom').textContent = (n || (champ.value ? 'code inconnu' : '')) +
      (info && info.siege_nom ? ((n || champ.value) ? ' · ' : '') + 'siège publié : ' + info.siege_nom : '');
  });
}

/* Met à jour le « ! » d'un titre dans les tableaux affichés, sans tout recharger */
function marquerDetails(ticker, info) {
  if (etat.patrimoine) etat.patrimoine.lignes.forEach(function (l) {
    if (l.ticker === ticker) { l.details = info.details; l.alertes_details = info.alertes_details; }
  });
  qq('[data-note="' + ticker + '"]').forEach(function (b) {
    var suivant = b.nextElementSibling;
    if (suivant && suivant.classList.contains('marque-objectif')) suivant.remove();
    b.insertAdjacentHTML('afterend', marqueObjectifs({ alertes_details: info.alertes_details }));
  });
}

function dessinerNotes(ticker, nom, d) {
  var notes = d.notes || [], A = d.alertes_details || [];
  var h = '<h2>Thèse et détails</h2><p class="aide">' + echapper(nom) + ' · ' + echapper(ticker) + '</p>' +
    (A.length ? '<div class="alertes-details">' + A.map(function (a) { return '<b>!</b> ' + echapper(a.texte); }).join('<br>') + '</div>' : '') +
    '<h3>Détails optionnels</h3>' + champsDetails('md', d, false) +
    '<div class="barre-boutons"><button class="bouton principal" id="md-enregistrer">Enregistrer les détails</button>' +
    (d.details ? '<button class="bouton" id="md-effacer">Effacer les détails</button>' : '') + '</div>' +
    '<h3>Journal de thèse</h3>' +
    '<textarea id="note-texte" rows="5" placeholder="Pourquoi je détiens cette ligne, ce qui me ferait vendre…"></textarea>' +
    '<div class="barre-boutons"><button class="bouton principal" id="note-enregistrer">Ajouter la note</button></div>';
  if (notes.length) {
    h += '<h3>Notes précédentes</h3>';
    notes.forEach(function (n) {
      h += '<div class="note-item"><div class="note-entete"><span class="aide">' +
        echapper(n.date.replace('T', ' ')) + '</span><button class="bouton-suppr" data-suppr-note="' + n.id +
        '" title="Supprimer">×</button></div><p>' + echapper(n.texte).replace(/\n/g, '<br>') + '</p></div>';
    });
  } else {
    h += '<p class="attente">Aucune note pour cette ligne.</p>';
  }
  ouvrirModale(h);
  brancherChampsDetails('md', d);
  q('#md-enregistrer').addEventListener('click', async function () {
    try {
      var r = await poster('/api/details', { ticker: ticker, details: lireChampsDetails('md') });
      notifier(r.details ? 'Détails enregistrés.' : 'Aucun détail : rien à garder.', 'succes');
      marquerDetails(ticker, r); invaliderPatrimoine();
      dessinerNotes(ticker, nom, Object.assign({}, d, r));
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  var eff = q('#md-effacer');
  if (eff) eff.addEventListener('click', async function () {
    if (!confirm('Effacer le pays rattaché, les objectifs, la conviction et la date de revue de ce titre ?')) return;
    try {
      var r = await poster('/api/details', { action: 'supprimer', ticker: ticker });
      marquerDetails(ticker, r); invaliderPatrimoine();
      dessinerNotes(ticker, nom, Object.assign({}, d, r));
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  q('#note-enregistrer').addEventListener('click', async function () {
    try {
      var r = await poster('/api/notes', { ticker: ticker, texte: q('#note-texte').value });
      dessinerNotes(ticker, nom, Object.assign({}, d, { notes: r.notes }));
      marquerNote(ticker, true);
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  qq('[data-suppr-note]').forEach(function (b) {
    b.addEventListener('click', async function () {
      if (!confirm('Supprimer cette note ?')) return;
      var r = await poster('/api/notes', { action: 'supprimer', id: b.dataset.supprNote, ticker: ticker });
      dessinerNotes(ticker, nom, Object.assign({}, d, { notes: r.notes }));
      marquerNote(ticker, r.notes.length > 0);
    });
  });
}

function marquerNote(ticker, rempli) {
  if (!etat.patrimoine) return;
  etat.patrimoine.lignes.forEach(function (l) { if (l.ticker === ticker) l.a_une_note = rempli; });
  qq('[data-note="' + ticker + '"]').forEach(function (b) { b.classList.toggle('rempli', rempli); });
}

/* ===============================================================
   5. Positions et transactions
   =============================================================== */

async function chargerComptes() {
  var d = await appel('/api/comptes');
  etat.comptes = d.comptes;
  etat.positions = d.positions;
  etat.statutsComptes = d.statuts || [];
  etat.courtiers = d.courtiers || [];
  etat.instruments = (await appel('/api/instruments')).instruments;
}

function compteCourant(id) {
  return etat.comptes.filter(function (c) { return String(c.id) === String(id); })[0] || {};
}

function statutCompte(id) {
  return (etat.statutsComptes || []).filter(function (s) { return String(s.id) === String(id); })[0] || {};
}

function optionsComptes(choisi) {
  function option(c) {
    return '<option value="' + c.id + '"' + (String(c.id) === String(choisi) ? ' selected' : '') + '>' +
           echapper(c.code + ' — ' + c.nom) + '</option>';
  }
  var actives = etat.comptes.filter(function (c) { return !statutCompte(c.id).cloturee; });
  var closes = etat.comptes.filter(function (c) { return statutCompte(c.id).cloturee; });
  return actives.map(option).join('') +
    (closes.length ? '<optgroup label="Clôturées">' + closes.map(option).join('') + '</optgroup>' : '');
}

/* ---------------------------------------------------------------
   Enveloppe vidée (tout vendu ou transféré) : la clôturer garde ses
   transactions, donc sa part de l'historique et de la performance passée ;
   la supprimer efface tout, y compris son passé dans les courbes.
   --------------------------------------------------------------- */
function blocEnveloppesCloturees() {
  var closes = (etat.statutsComptes || []).filter(function (s) { return s.cloturee; });
  if (!closes.length) return '';
  return '<div class="enveloppes-cloturees"><h3>Enveloppes clôturées <span class="aide">(' + closes.length + ')</span></h3>' +
    '<p class="aide">Plus aucun titre ni espèce : elles ne figurent plus parmi les enveloppes actives, mais leurs transactions sont gardées. ' +
    'Leur contribution reste donc dans l\'historique du capital, le TWR et les variations passées. Un nouvel import les rend actives d\'elles-mêmes.</p>' +
    '<table class="compact petit"><thead><tr><th>Enveloppe</th><th>Clôturée le</th><th class="num">Transactions</th><th></th></tr></thead><tbody>' +
    closes.map(function (s) {
      return '<tr><td><b>' + echapper(s.code) + '</b> <span class="aide">' + echapper(s.nom || '') + '</span></td>' +
        '<td>' + echapper(dateFr(s.cloture_le)) + '</td><td class="num">' + s.nb_transactions + '</td>' +
        '<td class="num"><button class="bouton-mini" data-rouvrir-compte="' + s.id + '">Rouvrir</button> ' +
        '<button class="bouton-mini danger" data-supprimer-compte="' + s.id + '" data-code="' + echapper(s.code) + '">Supprimer définitivement</button></td></tr>';
    }).join('') + '</tbody></table></div>';
}

async function cloturerEnveloppe(id, code) {
  try {
    await poster('/api/comptes', { action: 'cloturer', id: id });
    notifier('Enveloppe ' + code + ' clôturée : son historique est gardé (Patrimoine → Positions et transactions → Enveloppes clôturées).', 'succes');
  } catch (e) { notifier(e.message, 'erreur'); return; }
  invaliderPatrimoine();
  if (q('#pat-positions') && q('#pat-positions').offsetParent) dessinerPositions();
  if (typeof chargerPatrimoine === 'function') chargerPatrimoine();
}

async function supprimerEnveloppe(id, code) {
  if (!confirm('Supprimer l\'enveloppe ' + code + ' avec TOUTES ses positions et transactions ?\n\n' +
               'Son passé disparaîtra aussi de l\'historique du capital et de la performance (TWR, variations). ' +
               'Pour garder ce passé, choisissez plutôt « Clôturer ».\n\nUne sauvegarde automatique permet de revenir en arrière.')) return;
  try {
    await poster('/api/base/sauvegarder');
    await poster('/api/comptes', { action: 'supprimer', id: id });
    notifier('Enveloppe ' + code + ' supprimée.', 'succes');
  } catch (e) { notifier(e.message, 'erreur'); return; }
  invaliderPatrimoine(); memoriser('compte', '');
  if (q('#pat-positions') && q('#pat-positions').offsetParent) dessinerPositions();
  if (typeof chargerPatrimoine === 'function') chargerPatrimoine();
}

function champTicker(id, valeur) {
  return '<div class="champ-recherche"><input type="text" id="' + id + '" value="' + echapper(valeur || '') +
    '" placeholder="Ticker Yahoo ou nom" autocomplete="off"><div class="suggestions" id="' + id + '-sugg"></div></div>';
}

/* Autocomplétion branchée sur la recherche existante (/api/recherche). */
function brancherRecherche(id) {
  var champ = q('#' + id), boite = q('#' + id + '-sugg'), minuteur = null;
  if (!champ) return;
  champ.addEventListener('input', function () {
    clearTimeout(minuteur);
    var texte = champ.value.trim();
    minuteur = setTimeout(async function () {
      if (texte.length < 2) { boite.classList.remove('visible'); return; }
      try {
        var d = await appel('/api/recherche?q=' + encodeURIComponent(texte));
        boite.innerHTML = d.resultats.map(function (r) {
          return '<div class="suggestion" data-code="' + echapper(r.ticker) + '"><span class="code">' +
            echapper(r.ticker) + '</span> ' + echapper(r.nom) + '<div class="detail">' +
            echapper((r.classe || r.type || '') + ' · ' + (r.place || '')) + '</div></div>';
        }).join('');
        boite.classList.toggle('visible', d.resultats.length > 0);
      } catch (e) { boite.classList.remove('visible'); }
    }, 280);
  });
  boite.addEventListener('click', function (ev) {
    var s = ev.target.closest('.suggestion');
    if (!s) return;
    champ.value = s.dataset.code;
    boite.classList.remove('visible');
  });
}

async function dessinerPositions() {
  var zone = q('#pat-positions');
  zone.innerHTML = '<p class="attente">Chargement…</p>';
  try { await chargerComptes(); }
  catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
  var compteId = relire('compte') || (etat.comptes[0] && etat.comptes[0].id);
  if (!etat.comptes.some(function (c) { return String(c.id) === String(compteId); })) {
    compteId = etat.comptes[0] && etat.comptes[0].id;
  }
  var aujourdhui = new Date().toISOString().slice(0, 10);

  var h = '<div class="carte"><div class="titre-avec-action"><h2>Enveloppes</h2>' +
    '<label class="en-ligne">Enveloppe affichée <select id="choix-compte">' + optionsComptes(compteId) + '</select></label></div>' +
    '<p class="aide">Les espèces ne comptent dans aucune enveloppe : la valeur et la performance portent sur les titres seuls ' +
      '(achats = apports, ventes et dividendes = retraits). Elles sont tenues à part, dans la trésorerie ' +
      '(<a href="#" data-voir-tresorerie>Patrimoine → Trésorerie et gain réel</a>).</p>' +
    '<details><summary>Créer, renommer ou supprimer une enveloppe</summary>' +
    '<div class="formulaire">' +
      '<label>Code <input id="cpt-code" placeholder="ex. AV, PEA-PME"></label>' +
      '<label>Nom <input id="cpt-nom" placeholder="ex. Assurance vie"></label>' +
      '<label>Type <select id="cpt-type"><option>CTO</option><option>PEA</option><option>CRYPTO</option><option selected>AUTRE</option></select></label>' +
      '<label>Banque / courtier ' + champCourtier('id="cpt-courtier"') + '</label>' +
      '<button class="bouton" id="cpt-creer">Créer</button>' +
    '</div><div class="barre-boutons">' +
      '<button class="bouton fantome" id="cpt-renommer">Renommer l\'enveloppe affichée</button>' +
      (statutCompte(compteId).vide && !statutCompte(compteId).cloturee
        ? '<button class="bouton fantome" id="cpt-cloturer" title="Garde ses transactions : sa part de la performance passée reste comptée">Clôturer l\'enveloppe affichée (garder l\'historique)</button>' : '') +
      '<button class="bouton fantome danger" id="cpt-supprimer">Supprimer l\'enveloppe affichée</button>' +
    '</div></details>' + blocEnveloppesCloturees() + '</div>';

  // --- Saisie d'une transaction : en tête, mise en évidence ---
  h += '<div class="carte carte-saisie" id="carte-saisie"><div class="titre-carte"><h2>＋ Saisir une transaction</h2>' +
    '<span class="aide">dans l\'enveloppe affichée ci-dessus : achat, vente, dividende, dépôt…</span></div><div class="formulaire">' +
      '<label>Type <select id="tr-type">' + ['ACHAT', 'VENTE', 'DIVIDENDE', 'DEPOT', 'RETRAIT', 'FRAIS', 'TAXE', 'INTERETS']
        .map(function (t) { return '<option>' + t + '</option>'; }).join('') + '</select></label>' +
      '<label>Date <input id="tr-date" type="date" value="' + aujourdhui + '"></label>' +
      '<label title="Heure d\'exécution, heure de Paris. Facultative : elle place l\'opération au bon moment dans la courbe à plusieurs points par jour. Sans heure, l\'opération compte dès le début de la journée.">' +
        'Heure <small class="aide">(facultatif)</small> <input id="tr-heure" type="time"></label>' +
      '<label class="tr-titre">Titre ' + champTicker('tr-ticker') + '<span class="classe-saisie" id="tr-classe"></span></label>' +
      '<label class="tr-qte"><span id="tr-qte-libelle">Quantité</span> <input id="tr-qte" inputmode="decimal"></label>' +
      '<label class="tr-unite">Vendre en <select id="tr-unite"><option value="quantite">quantité</option>' +
        '<option value="pct">% de la position</option></select></label>' +
      '<span class="aide tr-detenu" id="tr-detenu"></span>' +
      '<label class="tr-prix">Prix unitaire <input id="tr-prix" inputmode="decimal"></label>' +
      '<label class="tr-montant">Montant <input id="tr-montant" inputmode="decimal"></label>' +
      '<label>Frais <input id="tr-frais" inputmode="decimal" placeholder="0"></label>' +
      '<label>Taxe <input id="tr-taxe" inputmode="decimal" placeholder="0"></label>' +
      '<label>Devise <input id="tr-devise" value="EUR" maxlength="3" size="4"></label>' +
      '<label>Taux → € <input id="tr-taux" inputmode="decimal" placeholder="si devise ≠ EUR"></label>' +
      '<button class="bouton principal" id="tr-ajouter">Enregistrer</button>' +
    '</div><p class="aide">Taux de change : nombre d\'euros pour une unité de devise. Laissé vide, il est ' +
    'estimé au cours de clôture du jour de la transaction, et signalé comme tel.</p>' +
    '<details class="details-optionnels" id="tr-details"><summary>Détails optionnels : pays rattaché, thèse, objectifs de cours…</summary>' +
      '<p class="aide">Propres au titre (pas à cette transaction) : enregistrés avec elle, modifiables ou supprimables ensuite ' +
      'par le bouton 📝 de la ligne. Tous facultatifs.</p><div id="tr-details-champs">' + champsDetails('trd', null, true) + '</div></details></div>';

  // --- Positions initiales ---
  var mesPos = etat.positions.filter(function (p) { return String(p.compte_id) === String(compteId); });
  var colPos = [
    { cle: 'nom_instrument', titre: 'Titre', rendu: function (p) { return '<b class="nom-actif" title="' + echapper(p.ticker) + '">' + echapper(p.nom_instrument) + '</b>'; } },
    { cle: 'quantite', titre: 'Quantité', num: true, rendu: function (p) { return quantite(p.quantite); } },
    { cle: 'pru', titre: 'PRU €', num: true, rendu: function (p) { return vide(p.pru) ? nd('Non renseigné') : nb(p.pru, 4); } },
    { cle: 'date_reference', titre: 'Au' },
    { cle: 'source', titre: 'Source' },
    { cle: 'id', titre: '', rendu: function (p) {
        return '<button class="bouton-mini" data-modif-pos="' + p.id + '">Modifier</button> ' +
               '<button class="bouton-suppr" data-suppr-pos="' + p.id + '" title="Supprimer">×</button>'; } }
  ];
  h += '<div class="carte"><h2>Positions</h2><p class="aide">Quantités détenues à une date. Seules, elles suffisent ' +
    'à valoriser et analyser l\'enveloppe ; la performance réelle demande un PRU ou des transactions. ' +
    'Les transactions postérieures à la date sont ajoutées par-dessus (mode mixte).</p>' +
    tableauTriable(colPos, mesPos, { cle: 'nom_instrument', sens: 1 }, 'compact') +
    '<h3>Ajouter ou mettre à jour une position</h3><div class="formulaire">' +
      '<label>Titre ' + champTicker('pos-ticker') + '</label>' +
      '<label>Quantité <input id="pos-qte" inputmode="decimal"></label>' +
      '<label>PRU en € <input id="pos-pru" inputmode="decimal" placeholder="facultatif"></label>' +
      '<label>Date <input id="pos-date" type="date" value="' + aujourdhui + '"></label>' +
      '<button class="bouton principal" id="pos-ajouter">Enregistrer</button>' +
    '</div></div>';

  // --- Transactions ---
  h += '<div class="carte"><h2>Transactions</h2><div id="liste-transactions"><p class="attente">Chargement…</p></div></div>';

  // --- Instruments ---
  var colInstr = [
    { cle: 'nom', titre: 'Instrument', rendu: function (i) { return '<b>' + echapper(i.nom) + '</b><br><small>' + echapper(i.ticker) + (i.code_externe ? ' · Excel : ' + echapper(i.code_externe) : '') + '</small>'; } },
    { cle: 'devise', titre: 'Devise' },
    { cle: 'isin', titre: 'ISIN', rendu: function (i) { return '<input class="champ-instr" data-instr="' + i.id + '" data-champ="isin" value="' + echapper(i.isin || '') + '" size="13">'; } },
    { cle: 'exclu', titre: 'Exclu des calculs', aide: 'Conservé et visible, mais hors valeur, poids, performance et transparence',
      rendu: function (i) { return '<input type="checkbox" class="champ-instr" data-instr="' + i.id + '" data-champ="exclu"' + (i.exclu ? ' checked' : '') + '>'; } },
    { cle: 'cours_importes', titre: 'Cours hors Yahoo', aide: 'Titre radié ou non coté : importer ses cours (fichier date ; cours d\'un site ou du courtier)',
      tri: function (i) { return i.cours_importes ? i.cours_importes.nombre : 0; },
      rendu: function (i) {
        var c = i.cours_importes;
        return (c ? '<small>' + c.nombre + ' cours, ' + echapper(c.debut) + ' → ' + echapper(c.fin) + '<br>' + echapper(c.sources) + '</small><br>' : '') +
          '<button class="bouton-mini" data-cours-importes="' + echapper(i.ticker) + '" data-nom="' + echapper(i.nom) + '">' +
          (c ? 'Compléter / supprimer' : 'Importer des cours…') + '</button>'; } },
    { cle: 'ticker_fondamentaux', titre: 'Ticker des fondamentaux', aide: 'À renseigner quand la cotation détenue n\'est pas celle de la société (GDR, ADR, autre place)',
      rendu: function (i) { return '<input class="champ-instr" data-instr="' + i.id + '" data-champ="ticker_fondamentaux" value="' + echapper(i.ticker_fondamentaux || '') + '" size="11" placeholder="ex. 005930.KS">'; } }
  ];
  h += '<div class="carte"><h2>Instruments</h2><p class="aide">Le « ticker des fondamentaux » sert quand la ligne ' +
    'détenue n\'est pas la cotation principale de la société : sa capitalisation et son P/E seraient faux. ' +
    'Modification enregistrée en quittant le champ.</p>' +
    tableauTriable(colInstr, etat.instruments, { cle: 'nom', sens: 1 }, 'compact') + '</div>';

  zone.innerHTML = h;
  brancherRecherche('pos-ticker');
  brancherRecherche('tr-ticker');
  // Classe d'actif détectée, affichée dès que le titre est choisi (rouge si elle est douteuse)
  ['change', 'blur'].forEach(function (ev) { q('#tr-ticker').addEventListener(ev, function () { afficherClasseSaisie(); preremplirDetails(); }); });
  q('#tr-ticker-sugg').addEventListener('click', function () { setTimeout(function () { afficherClasseSaisie(); preremplirDetails(); }, 50); });
  brancherChampsDetails('trd', null);
  chargerTransactions(compteId);
  ajusterFormulaireTransaction();

  q('#choix-compte').addEventListener('change', function () { memoriser('compte', this.value); dessinerPositions(); });
  q('#tr-type').addEventListener('change', ajusterFormulaireTransaction);
  q('#tr-unite').addEventListener('change', ajusterFormulaireTransaction);
  ['input', 'change', 'blur'].forEach(function (ev) {
    q('#tr-qte').addEventListener(ev, function () { afficherQuantiteVente(compteId); });
    q('#tr-ticker').addEventListener(ev, function () { setTimeout(function () { afficherQuantiteVente(compteId); }, 50); });
  });
  q('#tr-ticker-sugg').addEventListener('click', function () { setTimeout(function () { afficherQuantiteVente(compteId); }, 50); });
  q('#cpt-creer').addEventListener('click', async function () {
    try {
      await poster('/api/comptes', { action: 'creer', code: q('#cpt-code').value, nom: q('#cpt-nom').value,
                                      type: q('#cpt-type').value, courtier: q('#cpt-courtier').value });
      notifier('Enveloppe créée.', 'succes'); invaliderPatrimoine(); dessinerPositions();
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  q('#cpt-renommer').addEventListener('click', async function () {
    var c = etat.comptes.filter(function (x) { return String(x.id) === String(compteId); })[0];
    var nom = prompt('Nouveau nom de l\'enveloppe ' + c.code, c.nom);
    if (!nom) return;
    await poster('/api/comptes', { action: 'modifier', id: compteId, nom: nom });
    invaliderPatrimoine(); dessinerPositions();
  });
  q('#cpt-supprimer').addEventListener('click', function () {
    var c = etat.comptes.filter(function (x) { return String(x.id) === String(compteId); })[0];
    supprimerEnveloppe(c.id, c.code);
  });
  var bc = q('#cpt-cloturer');
  if (bc) bc.addEventListener('click', function () {
    var c = etat.comptes.filter(function (x) { return String(x.id) === String(compteId); })[0];
    cloturerEnveloppe(c.id, c.code);
  });
  qq('[data-rouvrir-compte]', zone).forEach(function (b) {
    b.addEventListener('click', async function () {
      try { await poster('/api/comptes', { action: 'rouvrir', id: b.dataset.rouvrirCompte }); notifier('Enveloppe rouverte.', 'succes'); }
      catch (e) { notifier(e.message, 'erreur'); }
      invaliderPatrimoine(); dessinerPositions();
    });
  });
  qq('[data-supprimer-compte]', zone).forEach(function (b) {
    b.addEventListener('click', function () { supprimerEnveloppe(b.dataset.supprimerCompte, b.dataset.code); });
  });
  q('#pos-ajouter').addEventListener('click', async function () {
    voile(true, 'Vérification du titre…');
    try {
      await poster('/api/positions', { action: 'definir', compte_id: compteId, ticker: q('#pos-ticker').value,
        quantite: q('#pos-qte').value, pru: q('#pos-pru').value || null, date: q('#pos-date').value });
      notifier('Position enregistrée.', 'succes'); invaliderPatrimoine(); dessinerPositions();
    } catch (e) { notifier(e.message, 'erreur'); }
    voile(false);
  });
  zone.addEventListener('click', async function (ev) {
    var b = ev.target.closest('[data-suppr-pos]');
    if (b && confirm('Supprimer cette position ?')) {
      await poster('/api/positions', { action: 'supprimer', id: b.dataset.supprPos });
      invaliderPatrimoine(); dessinerPositions();
    }
    var m = ev.target.closest('[data-modif-pos]');
    if (m) {
      var p = etat.positions.filter(function (x) { return String(x.id) === m.dataset.modifPos; })[0];
      q('#pos-ticker').value = p.ticker; q('#pos-qte').value = p.quantite;
      q('#pos-pru').value = p.pru === null ? '' : p.pru; q('#pos-date').value = p.date_reference;
      q('#pos-qte').focus();
    }
    var t = ev.target.closest('[data-suppr-tr]');
    if (t && confirm('Supprimer cette transaction ?')) {
      await poster('/api/transactions', { action: 'supprimer', id: t.dataset.supprTr });
      invaliderPatrimoine(); chargerTransactions(compteId);
    }
  });
  qq('.champ-instr', zone).forEach(function (champ) {
    champ.addEventListener('change', async function () {
      var champs = {}; champs[champ.dataset.champ] = champ.type === 'checkbox' ? champ.checked : champ.value;
      try {
        await poster('/api/instruments', { id: champ.dataset.instr, champs: champs });
        notifier('Instrument mis à jour.', 'succes'); invaliderPatrimoine();
      } catch (e) { notifier(e.message, 'erreur'); }
    });
  });
  q('#tr-ajouter').addEventListener('click', async function () {
    var qte = q('#tr-qte').value;
    if (q('#tr-type').value === 'VENTE' && q('#tr-unite').value === 'pct') {
      var V = quantiteVente(compteId);
      if (!V.ok) { notifier(V.message, 'erreur'); return; }
      qte = String(V.quantite);
    }
    var t = { type: q('#tr-type').value, date: q('#tr-date').value, ticker: q('#tr-ticker').value,
              quantite: qte, prix: q('#tr-prix').value, montant: q('#tr-montant').value,
              frais: q('#tr-frais').value, taxe: q('#tr-taxe').value,
              devise: q('#tr-devise').value, taux_change: q('#tr-taux').value, heure: q('#tr-heure').value };
    voile(true, 'Enregistrement…');
    try {
      await poster('/api/transactions', { action: 'ajouter', compte_id: compteId, transaction: t });
      var extra = await enregistrerDetailsSaisie(t);
      notifier('Transaction enregistrée' + extra + '.', 'succes'); invaliderPatrimoine(); chargerTransactions(compteId);
    } catch (e) { notifier(e.message, 'erreur'); }
    voile(false);
  });
}

/* Détails optionnels de la saisie : chargés au choix du titre, enregistrés avec la transaction
   s'ils ont été modifiés (jamais d'effacement implicite), la thèse ajoutée au journal. */
var detailsSaisie = { ticker: null, initial: null };

async function preremplirDetails() {
  var t = (q('#tr-ticker').value || '').trim().toUpperCase();
  if (!t || t === detailsSaisie.ticker) return;
  detailsSaisie.ticker = t;
  try {
    var d = await appel('/api/notes?ticker=' + encodeURIComponent(t));
    if (detailsSaisie.ticker !== t) return;
    var these = q('#trd-these') ? q('#trd-these').value : '';
    q('#tr-details-champs').innerHTML = champsDetails('trd', d, true);
    q('#trd-these').value = these;
    brancherChampsDetails('trd', d);
    detailsSaisie.initial = JSON.stringify(lireChampsDetails('trd'));
    if (d.details) q('#tr-details').open = true;
  } catch (e) { /* détails indisponibles : la saisie de la transaction reste possible */ }
}

async function enregistrerDetailsSaisie(t) {
  if (['ACHAT', 'VENTE', 'DIVIDENDE'].indexOf(t.type) < 0 || !t.ticker || !q('#trd-pays')) return '';
  var ticker = t.ticker.trim().toUpperCase(), D = lireChampsDetails('trd'), these = q('#trd-these').value.trim(), faits = [];
  var vides = Object.keys(D).every(function (k) { return !D[k]; });
  var initial = detailsSaisie.ticker === ticker ? detailsSaisie.initial : null;
  try {
    if (!(vides && !initial) && JSON.stringify(D) !== initial) {
      var r = await poster('/api/details', { ticker: ticker, details: D });
      detailsSaisie.initial = JSON.stringify(D); faits.push('détails');
      marquerDetails(ticker, r);
    }
    if (these) {
      await poster('/api/notes', { ticker: ticker, texte: these });
      q('#trd-these').value = ''; faits.push('thèse'); marquerNote(ticker, true);
    }
  } catch (e) { notifier('Transaction enregistrée, mais détails refusés : ' + e.message, 'erreur'); return ''; }
  return faits.length ? ' (avec ' + faits.join(' et ') + ')' : '';
}

// Délégué : le bouton survit au tri du tableau des instruments (lignes redessinées)
document.addEventListener('click', function (ev) {
  var b = ev.target.closest && ev.target.closest('[data-cours-importes]');
  if (b) ouvrirCoursImportes(b.dataset.coursImportes, b.dataset.nom);
});

/* Cours d'un titre fournis par l'utilisateur : titre radié (Yahoo efface alors son historique)
   ou jamais coté. Complètent la série de Yahoo avant son début et après sa fin. */
function ouvrirCoursImportes(ticker, nom) {
  var i = (etat.instruments || []).filter(function (x) { return x.ticker === ticker; })[0] || {};
  var c = i.cours_importes;
  ouvrirModale('<h2>Cours hors Yahoo</h2><p class="aide">' + echapper(nom) + ' · ' + echapper(ticker) + '</p>' +
    '<p class="aide">Pour un titre <b>radié</b> (racheté, fusionné, en faillite : Yahoo efface alors tout son historique) ' +
    'ou <b>jamais coté</b>. Les cours déjà vus par Looktrough sont archivés automatiquement ; ce fichier complète ' +
    'avant leur début et après leur fin, jamais à la place de Yahoo. Fichier ou copier-coller « date ; cours » ' +
    '(export d\'un site comme Boursorama ou Investing, relevé du courtier…), cours tels que cotés à chaque date, ' +
    'dans la devise du titre (' + echapper(i.devise || '?') + ').</p>' +
    (c ? '<p><b>Déjà importés :</b> ' + c.nombre + ' cours du ' + echapper(c.debut) + ' au ' + echapper(c.fin) +
      ' (' + echapper(c.sources) + ')</p>' : '') +
    '<div class="formulaire-details">' +
      '<label class="pleine-largeur">Fichier <input type="file" id="ci-fichier" accept=".csv,.txt"></label>' +
      '<label class="pleine-largeur">ou coller ici <textarea id="ci-texte" placeholder="2024-01-15;12,34&#10;2024-01-16;12,51"></textarea></label>' +
      '<label class="pleine-largeur">Source (obligatoire) <input id="ci-source" placeholder="ex. Boursorama, relevé Trade Republic"></label>' +
    '</div><div class="barre-boutons"><button class="bouton principal" id="ci-importer">Importer</button>' +
    (c ? '<button class="bouton" id="ci-supprimer">Supprimer ces cours</button>' : '') + '</div><div id="ci-resultat"></div>');
  q('#ci-fichier').addEventListener('change', function () {
    var f = q('#ci-fichier').files[0];
    if (!f) return;
    var r = new FileReader();
    r.onload = function () { q('#ci-texte').value = r.result; };
    r.readAsText(f);
  });
  q('#ci-importer').addEventListener('click', async function () {
    try {
      var d = await poster('/api/cours-importes', { ticker: ticker, texte: q('#ci-texte').value, source: q('#ci-source').value });
      etat.instruments = d.instruments; invaliderPatrimoine();
      q('#ci-resultat').innerHTML = '<p class="message succes">' + d.importes + ' cours importés, du ' + echapper(d.debut) +
        ' au ' + echapper(d.fin) + (d.ignorees ? ' (' + d.ignorees + ' ligne(s) illisible(s) ignorée(s))' : '') + '.</p>';
    } catch (e) { q('#ci-resultat').innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
  });
  var sup = q('#ci-supprimer');
  if (sup) sup.addEventListener('click', async function () {
    if (!confirm('Supprimer les ' + c.nombre + ' cours importés de ' + nom + ' ?')) return;
    var d = await poster('/api/cours-importes', { action: 'supprimer', ticker: ticker });
    etat.instruments = d.instruments; invaliderPatrimoine(); fermerModale();
    notifier('Cours importés supprimés.', 'succes');
  });
}

/* Vente en % : quantité détenue aujourd'hui dans l'enveloppe (tableau de bord), × % saisi.
   100 % vend exactement toute la ligne (pas d'arrondi qui laisserait un reste). */
function quantiteDetenue(compteId, ticker) {
  var c = (etat.comptes || []).filter(function (x) { return String(x.id) === String(compteId); })[0];
  var P = etat.patrimoine;
  if (!c || !P || !ticker) return null;
  var t = ticker.trim().toUpperCase();
  var l = P.lignes.filter(function (x) { return x.compte === c.code && !x.est_especes && (x.ticker || '').toUpperCase() === t; })[0];
  return l ? l.quantite : 0;
}

function quantiteVente(compteId) {
  var detenu = quantiteDetenue(compteId, q('#tr-ticker').value);
  var pct = parseFloat(String(q('#tr-qte').value).replace(',', '.'));
  if (detenu === null) return { ok: false, message: 'Position inconnue : ouvrez d\'abord le tableau de bord, ou saisissez une quantité.' };
  if (!(detenu > 0)) return { ok: false, message: 'Ce titre n\'est pas détenu dans cette enveloppe.' };
  if (!(pct > 0 && pct <= 100)) return { ok: false, message: 'Pourcentage entre 0 et 100.' };
  var qte = pct >= 100 ? detenu : Math.round(detenu * pct / 100 * 1e8) / 1e8;
  return { ok: true, quantite: qte, detenu: detenu, pct: pct };
}

function afficherQuantiteVente(compteId) {
  etat.trCompte = compteId;
  var zone = q('#tr-detenu');
  if (!zone || q('#tr-type').value !== 'VENTE') return;
  var detenu = quantiteDetenue(compteId, q('#tr-ticker').value);
  if (detenu === null) { zone.textContent = ''; return; }
  var texte = 'Détenu aujourd\'hui : ' + quantite(detenu);
  if (q('#tr-unite').value === 'pct') {
    var V = quantiteVente(compteId);
    if (V.ok) texte += ' → vente de ' + quantite(V.quantite) + ' titre(s)';
  }
  zone.textContent = texte;
}

function ajusterFormulaireTransaction() {
  var type = q('#tr-type').value;
  var titre = ['ACHAT', 'VENTE', 'DIVIDENDE'].indexOf(type) >= 0;
  var echange = type === 'ACHAT' || type === 'VENTE';
  q('.tr-titre').style.display = titre ? '' : 'none';
  q('.tr-qte').style.display = echange ? '' : 'none';
  var vente = type === 'VENTE';
  q('.tr-unite').style.display = vente ? '' : 'none';
  q('.tr-detenu').style.display = vente ? '' : 'none';
  var pct = vente && q('#tr-unite').value === 'pct';
  q('#tr-qte-libelle').textContent = pct ? '% à vendre' : 'Quantité';
  q('#tr-qte').placeholder = pct ? 'ex. 50 (100 = tout)' : '';
  if (vente && etat.trCompte) afficherQuantiteVente(etat.trCompte);
  q('.tr-prix').style.display = echange ? '' : 'none';
  q('.tr-montant').style.display = echange ? 'none' : '';
}

async function chargerTransactions(compteId) {
  var zone = q('#liste-transactions');
  if (!zone) return;
  try {
    var d = await appel('/api/transactions?compte_id=' + compteId);
    var col = [
      { cle: 'date', titre: 'Date', tri: function (t) { return t.date + (t.heure || ''); },
        rendu: function (t) { return echapper(t.date) + (t.heure ? ' <small class="aide">' + echapper(t.heure) + '</small>' : ''); } },
      { cle: 'type', titre: 'Type', rendu: function (t) { return '<span class="etiq ' + ({ ACHAT: 'verte', VENTE: 'rouge', DIVIDENDE: 'bleue' }[t.type] || 'grise') + '">' + t.type + '</span>'; } },
      { cle: 'nom_instrument', titre: 'Titre', rendu: function (t) { return t.ticker ? '<span class="nom-actif" title="' + echapper(t.ticker) + '">' + echapper(t.nom_instrument) + '</span>' : '<span class="aide">espèces</span>'; } },
      { cle: 'quantite', titre: 'Qté', num: true, rendu: function (t) {
          if (vide(t.quantite)) return '';
          // Division d'actions : quantite saisie, puis celle retenue dans les calculs (unite d'aujourd'hui)
          return quantite(t.quantite) + (t.division ? '<br><small class="aide" title="' + echapper(t.division) + '">→ ' +
            (vide(t.quantite_ajustee) ? '' : quantite(t.quantite_ajustee)) + ' ✂</small>' : ''); } },
      { cle: 'prix', titre: 'Prix', num: true, rendu: function (t) { return vide(t.prix) ? '' : nb(t.prix, 4); } },
      { cle: 'montant', titre: 'Montant', num: true, rendu: function (t) { return vide(t.montant) ? '' : nb(t.montant, 2); } },
      { cle: 'note', titre: 'Note', rendu: function (t) {
          var n = [t.note, t.division ? 'Division d\'actions : ' + t.division : null].filter(Boolean);
          return n.length ? '<small class="aide">' + n.map(echapper).join('<br>') + '</small>' : ''; } },
      { cle: 'frais', titre: 'Frais + taxe', num: true, rendu: function (t) { return nb((t.frais || 0) + (t.taxe || 0), 2); } },
      { cle: 'devise', titre: 'Devise', rendu: function (t) { return echapper(t.devise) + (t.taux_change && t.devise !== 'EUR' ? '<br><small>× ' + nb(t.taux_change, 4) + '</small>' : ''); } },
      { cle: 'source', titre: 'Source' },
      { cle: 'id', titre: '', rendu: function (t) { return '<button class="bouton-suppr" data-suppr-tr="' + t.id + '" title="Supprimer">×</button>'; } }
    ];
    zone.innerHTML = d.transactions.length
      ? tableauTriable(col, d.transactions, { cle: 'date', sens: -1 }, 'compact')
      : '<p class="attente">Aucune transaction : l\'enveloppe est suivie en mode positions.</p>';
  } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
}

/* ===============================================================
   6. Imports
   =============================================================== */

async function dessinerImports() {
  var zone = q('#pat-imports');
  var adaptateurs = [];
  try {
    adaptateurs = (await appel('/api/import/adaptateurs')).adaptateurs;
    await chargerComptes();
  } catch (e) { /* affichage dégradé ci-dessous */ }
  var aujourdhui = new Date().toISOString().slice(0, 10);
  zone.innerHTML = '<div class="carte" id="carte-fichiers-importes"><p class="attente">Chargement…</p></div>' +
    '<div class="carte"><h2>Classeur Excel</h2>' +
    '<p class="aide">Lit la feuille « Portefeuille » (enveloppe, code, quantité). Les codes Excel ne sont pas ' +
    'des tickers Yahoo : pour chaque ligne, le logiciel propose une cotation à partir de la place de cotation ' +
    'mémorisée par Excel, et la vérifie en comparant son cours à celui du classeur. ' +
    '<strong>Rien n\'est enregistré avant votre confirmation.</strong> Réimporter met à jour les quantités sans doublon.</p>' +
    '<div class="formulaire"><label>Fichier .xlsx <input type="file" id="excel-fichier" accept=".xlsx"></label>' +
    '<label>Quantités au <input type="date" id="excel-date" value="' + aujourdhui + '"></label>' +
    '<button class="bouton principal" id="excel-analyser">Lire le classeur</button></div>' +
    '<div id="excel-resultat"></div></div>' +

    '<div class="carte" id="carte-import-courtier"><h2>Transactions d\'un courtier</h2>' +
    '<ol class="etapes-import"><li class="actif" data-etape="1">Choisir le fichier</li><li data-etape="2">Ranger chaque enveloppe</li><li data-etape="3">Vérifier et importer</li></ol>' +
    '<p class="aide">Trade Republic (export « transactions » en CSV), BoursoBank (export des opérations en CSV) et ' +
    'Revolut (relevé de compte « Account Statement » en PDF : tout l\'historique, recommandé ; ou relevé de ' +
    'plus-values « Profit and Loss Statement », en PDF ou CSV) ' +
    'sont reconnus automatiquement. Chaque titre du fichier est rattaché à vos instruments (ISIN, place de cotation, ' +
    'quantité déjà déclarée) : <strong>vérifiez la liste des titres avant d\'importer</strong>. Une transaction déjà ' +
    'importée (même identifiant) n\'est jamais dupliquée ; réimporter un export plus récent n\'ajoute que les nouveautés.</p>' +
    '<div class="formulaire"><label>Fichier <input type="file" id="imp-fichier" accept=".csv,.txt,.pdf"></label>' +
    '<label>Source <select id="imp-adaptateur"><option value="auto">Reconnue automatiquement</option>' + adaptateurs.map(function (a) {
      return '<option value="' + a.id + '"' + (a.disponible ? '' : ' disabled') + '>' + echapper(a.nom) +
             (a.disponible ? '' : ' — en attente d\'un vrai fichier') + '</option>'; }).join('') + '</select></label>' +
    '<button class="bouton principal" id="imp-analyser">Lire le fichier</button></div>' +
    '<div id="imp-enveloppes"></div>' +
    '<details><summary>Format CSV Looktrough</summary><p class="aide">En-têtes (ordre libre, séparateur ; ou ,) : ' +
    '<code>date;compte;type;ticker;isin;nom;quantite;prix;frais;taxe;montant;devise;taux_change;id_externe</code>. ' +
    'Types : ACHAT, VENTE, DIVIDENDE, DEPOT, RETRAIT, FRAIS, TAXE, INTERETS. Date AAAA-MM-JJ ou JJ/MM/AAAA. ' +
    'Sans id_externe, une empreinte de la ligne évite les doublons.</p></details>' +
    '<details><summary>Ce que l\'import fait des lignes particulières</summary><p class="aide">' +
    '<b>Trade Republic</b> : un même export peut contenir le compte-titres, le PEA (colonne account_type « PEA ») et ' +
    'la crypto : chacun est rangé dans l\'enveloppe choisie à l\'étape 2 ; la crypto est payée par le compte espèces du ' +
    'compte-titres (transfert interne), les versements vers le PEA sont un retrait du compte-titres et un dépôt sur le PEA. ' +
    'Les « migrations » (paires −q/+q internes) et les prépaiements de fonds non cotés sont écartés, car déjà représentés ' +
    'ailleurs. Une division d\'actions (split) ou un regroupement est pris en compte pour tous les courtiers et toutes les saisies : les quantités antérieures sont exprimées dans l\'unité d\'aujourd\'hui (ratios publiés par Yahoo, ceux qui corrigent ses cours) et la ligne « titres reçus » du courtier n\'est alors pas comptée deux fois ; un échange de titres (changement ' +
    'd\'ISIN) transmet le prix moyen d\'achat au nouveau titre. Dépôts, retraits, intérêts et primes (bonus, Stockperk, ' +
    'activation du PEA) alimentent le solde espèces. Tout type inconnu est ' +
    'montré et non importé. <b>BoursoBank</b> : seuls les achats et ventes au comptant ont été vus dans un vrai ' +
    'export ; les autres opérations (coupons…) sont montrées et non importées tant qu\'un exemple réel ne les a ' +
    'pas validées. Les frais sont déduits de l\'écart entre montant débité et quantité × cours. ' +
    '<b>Revolut</b> : le relevé de compte (PDF) contient tout l\'historique — achats, ventes, dividendes nets, ' +
    'versements — et les titres détenus, qui servent de contrôle : les quantités reconstituées doivent être les ' +
    'mêmes. Les titres vendus n\'y ont que leur symbole Revolut, rattaché à Yahoo par le prix payé. N\'importez pas ' +
    'les deux relevés dans la même enveloppe. Le relevé de plus-values, lui, ne liste que les lots vendus (au coût ' +
    'FIFO de Revolut) et les dividendes, avec leur retenue à la source. Les titres encore détenus n\'y sont pas : ' +
    'saisissez-les dans Positions et transactions. Le PDF donne aussi les frais et les taux de change appliqués, ' +
    'que le CSV n\'a pas.</p></details>' +
    '<div id="imp-resultat"></div></div>';

  chargerFichiersImportes();
  q('#excel-analyser').addEventListener('click', analyserExcel);
  q('#imp-analyser').addEventListener('click', function () {
    q('#imp-resultat').innerHTML = '';   // les choix d'un fichier précédent ne doivent pas s'appliquer
    q('#imp-enveloppes').innerHTML = '';
    analyserCourtier(false);
  });
  q('#imp-fichier').addEventListener('change', function () {
    q('#imp-resultat').innerHTML = ''; q('#imp-enveloppes').innerHTML = ''; etapeImport(1);
    if (this.files[0]) analyserCourtier(false);       // lecture dès le choix du fichier
  });
}

/* Fichiers importés : quel fichier alimente quelle enveloppe, quand, et suppression directe. */
async function chargerFichiersImportes() {
  try { dessinerFichiersImportes(await appel('/api/import/fichiers')); }
  catch (e) { q('#carte-fichiers-importes').innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
}

function dessinerFichiersImportes(d) {
  var zone = q('#carte-fichiers-importes');
  if (!zone) return;
  var h = '<h2>Fichiers importés</h2>';
  if (!d.fichiers.length) h += '<p class="aide">Aucun fichier de transactions importé pour l\'instant.</p>';
  else {
    h += '<p class="aide">Ce que chaque fichier apporte à vos enveloppes. Le fichier d\'origine n\'est pas conservé : seules ses ' +
      'opérations le sont, sur cet ordinateur.</p><div class="defilement"><table class="compact fichiers-importes"><thead><tr>' +
      '<th>Fichier</th><th>Importé le</th><th>Enveloppe</th><th class="num">Opérations</th><th>Période</th><th></th></tr></thead><tbody>' +
      d.fichiers.map(function (f) {
        return '<tr><td>' + (f.fichier ? '<b class="nom-fichier">' + echapper(f.fichier) + '</b>' :
            '<span class="aide" title="Importé avant que Looktrough ne note le nom des fichiers">nom non enregistré</span>') +
          '<br><small>' + echapper(f.source_nom) + '</small></td>' +
          '<td>' + dateFr(f.importe_le) + '<br><small>' + echapper(f.importe_le.slice(11, 16)) + '</small></td>' +
          '<td>' + f.enveloppes.map(function (e) {
            return '<span class="etiq bleue" title="' + echapper(e.nom) + '">' + echapper(e.code) + ' · ' + e.nombre + '</span>'; }).join(' ') + '</td>' +
          '<td class="num">' + f.nombre + '</td><td><small>' + dateFr(f.debut) + ' → ' + dateFr(f.fin) + '</small></td>' +
          '<td><button class="bouton fantome danger" data-supprimer-fichier="' + f.id + '">Supprimer</button></td></tr>';
      }).join('') + '</tbody></table></div>';
  }
  var autres = d.excel.map(function (x) { return '<b>' + echapper(x.code) + '</b> : ' + x.nombre + ' position(s) d\'un classeur Excel, au ' + dateFr(x.date); })
    .concat(d.saisies.map(function (x) { return '<b>' + echapper(x.code) + '</b> : ' + x.nombre + ' transaction(s) saisie(s) à la main'; }));
  if (autres.length) h += '<p class="aide">Hors fichiers de courtier : ' + autres.join(' · ') + '. ' +
    '<button class="bouton fantome" data-aller="positions">Les modifier</button></p>';
  zone.innerHTML = h;
  brancherAller(zone);
  qq('[data-supprimer-fichier]', zone).forEach(function (b) {
    b.addEventListener('click', function () {
      supprimerFichierImporte(d.fichiers.filter(function (f) { return String(f.id) === b.dataset.supprimerFichier; })[0]);
    });
  });
}

async function supprimerFichierImporte(f) {
  var restent = f.nombre - f.propres;
  if (!confirm('Supprimer « ' + (f.fichier || f.source_nom + ' du ' + dateFr(f.importe_le)) + ' » ?\n\n' +
               f.propres + ' opération(s) seront retirées de : ' + f.enveloppes.map(function (e) { return e.code; }).join(', ') + '.' +
               (restent ? '\n' + restent + ' autre(s) restent, car un autre fichier importé les contient aussi.' : '') +
               '\n\nUne sauvegarde est faite juste avant ; vous pourrez aussi réimporter le fichier.')) return;
  try {
    var r = await poster('/api/import/fichiers', { action: 'supprimer', id: f.id });
    notifier(r.retirees + ' opération(s) retirée(s).', 'succes');
    invaliderPatrimoine();
    dessinerFichiersImportes(r);
  } catch (e) { notifier(e.message, 'erreur'); }
}

async function analyserExcel() {
  var f = q('#excel-fichier').files[0];
  if (!f) { notifier('Choisissez le fichier .xlsx.', 'erreur'); return; }
  voile(true, 'Lecture du classeur…');
  q('#voile-detail').textContent = 'Recherche et vérification des cotations Yahoo';
  try {
    var contenu = await lireFichier(f);
    var d = await poster('/api/import/excel', { contenu: contenu });
    etat.importExcel = d.positions;
    dessinerConfirmationExcel();
  } catch (e) { notifier('Lecture impossible : ' + e.message, 'erreur'); }
  voile(false);
}

function dessinerConfirmationExcel() {
  var P = etat.importExcel;
  var parEnv = {};
  P.forEach(function (p) { parEnv[p.enveloppe] = (parEnv[p.enveloppe] || 0) + 1; });
  var h = '<h3>' + P.length + ' positions lues · ' + Object.keys(parEnv).map(function (k) { return parEnv[k] + ' ' + k; }).join(', ') + '</h3>' +
    '<p class="aide">Vérifiez chaque ligne : nom, place, devise. ✓ = le cours Yahoo concorde avec celui du classeur ' +
    '(même devise, écart &lt; 3 %). Vous pouvez saisir un autre ticker dans la case libre.</p><div class="defilement"><table class="compact confirmation"><thead><tr>' +
    '<th>Env.</th><th>Code Excel</th><th>Nom (Excel)</th><th class="num">Qté</th><th class="num">Cours Excel</th>' +
    '<th>Cotation proposée</th><th>Autre ticker</th><th>Ticker fondamentaux</th></tr></thead><tbody>';
  P.forEach(function (p, i) {
    var opts = p.candidats.map(function (c) {
      return '<option value="' + echapper(c.ticker) + '"' + (c.ticker === p.choix ? ' selected' : '') + '>' +
        (c.cours_concorde ? '✓ ' : '⚠ ') + echapper(c.ticker + ' — ' + (c.nom || '') + ' — ' + (c.place || '') + ' — ' +
        (c.devise || '') + ' ' + (vide(c.cours) ? '?' : nb(c.cours, 2)) + (vide(c.ecart_cours) ? '' : ' (écart ' + nb(c.ecart_cours, 1) + ' %)')) + '</option>';
    }).join('');
    h += '<tr class="' + (p.confiance === 'cours identique' ? '' : 'a-verifier') + '"><td>' + echapper(p.enveloppe) + '</td>' +
      '<td><b>' + echapper(p.code) + '</b>' + (p.mic ? '<br><small>' + echapper(p.mic) + '</small>' : '') + '</td>' +
      '<td>' + echapper(p.nom) + '</td><td class="num">' + quantite(p.quantite) + '</td>' +
      '<td class="num">' + (vide(p.cours_excel) ? nd() : nb(p.cours_excel, 2) + ' ' + echapper(p.devise_excel || '')) + '</td>' +
      '<td><select data-choix="' + i + '">' + opts + '<option value=""' + (p.choix ? '' : ' selected') + '>— ne pas importer —</option></select>' +
      (p.alerte ? '<br><small class="texte-orange">' + echapper(p.alerte) + '</small>' : '') + '</td>' +
      '<td><input data-autre="' + i + '" size="10" placeholder="ex. EOAN.DE"></td>' +
      '<td><input data-fond="' + i + '" size="10" value="' + echapper(p.ticker_fondamentaux || '') + '"></td></tr>';
  });
  h += '</tbody></table></div><div class="barre-boutons"><span class="espaceur"></span>' +
       '<button class="bouton principal" id="excel-enregistrer">Confirmer et enregistrer</button></div>';
  q('#excel-resultat').innerHTML = h;
  q('#excel-enregistrer').addEventListener('click', enregistrerExcel);
}

async function enregistrerExcel() {
  var choix = etat.importExcel.map(function (p, i) {
    var autre = (q('[data-autre="' + i + '"]').value || '').trim().toUpperCase();
    var ticker = autre || q('[data-choix="' + i + '"]').value;
    var c = p.candidats.filter(function (x) { return x.ticker === ticker; })[0] || {};
    return { enveloppe: p.enveloppe, code: p.code, mic: p.mic, quantite: p.quantite, ticker: ticker,
             nom: c.nom || p.nom, devise: c.devise || null, type: c.type || null, place: c.place || null,
             ticker_fondamentaux: (q('[data-fond="' + i + '"]').value || '').trim().toUpperCase() };
  });
  var manquants = choix.filter(function (c) { return !c.ticker; }).length;
  if (manquants && !confirm(manquants + ' ligne(s) ne seront pas importées. Continuer ?')) return;
  voile(true, 'Enregistrement…');
  try {
    var r = await poster('/api/import/excel', { etape: 'enregistrer', choix: choix, date: q('#excel-date').value });
    notifier(r.positions + ' positions enregistrées' + (r.comptes_crees.length ? ', enveloppes créées : ' + r.comptes_crees.join(', ') : '') + '.', 'succes');
    q('#excel-resultat').innerHTML = '<p class="message succes">Import terminé : ' + r.positions + ' positions. ' +
      (r.ignorees.length ? 'Ignorées : ' + echapper(r.ignorees.join(', ')) + '. ' : '') +
      '<button class="bouton" data-aller="tableau">Voir le tableau de bord</button></p>';
    brancherAller(q('#excel-resultat'));
    invaliderPatrimoine();
  } catch (e) { notifier(e.message, 'erreur'); }
  voile(false);
}

async function analyserCourtier(valider) {
  var f = q('#imp-fichier').files[0];
  if (!f) { notifier('Choisissez un fichier.', 'erreur'); return; }
  voile(true, valider ? 'Import…' : 'Lecture du fichier…');
  q('#voile-detail').textContent = 'Rattachement des titres (ISIN, places de cotation)';
  try {
    var corps = { contenu: await lireFichier(f), nom: f.name, adaptateur: q('#imp-adaptateur').value,
                  valider: valider, cibles: lireCiblesImport(),
                  rattachements: lireRattachements() };
    var d = await poster('/api/import/courtier', corps);
    if (valider) {
      var r = d.rapport;
      q('#imp-enveloppes').innerHTML = '';
      etapeImport(1);
      if (r.comptes_crees && r.comptes_crees.length) notifier('Enveloppe(s) créée(s) : ' + r.comptes_crees.join(', ') + '.', 'succes');
      q('#imp-resultat').innerHTML = '<p class="message succes">' + (r.comptes_crees && r.comptes_crees.length ?
        'Enveloppe(s) créée(s) : <b>' + echapper(r.comptes_crees.join(', ')) + '</b>. ' : '') + r.ajoutees + ' transaction(s) ajoutée(s) · ' +
        r.doublon + ' déjà présente(s) · ' + r.ignoree + ' écartée(s) · ' + r.a_rattacher + ' sans titre rattaché · ' +
        r.erreur + ' erreur(s).</p><p class="aide">Étape suivante : <button class="bouton" data-aller="reconciliation">' +
        'Réconciliation</button> pour comparer avec vos quantités déclarées et faire reposer l\'enveloppe sur ses transactions.</p>';
      brancherAller(q('#imp-resultat'));
      etat.importCourtier = null;
      invaliderPatrimoine();
      chargerFichiersImportes();
    } else {
      etat.importCourtier = d;
      dessinerCiblesImport(d);
      dessinerPrevisualisation(d);
      etapeImport(3);
    }
  } catch (e) { notifier(e.message, 'erreur'); q('#imp-resultat').innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
  voile(false);
}

/* Étapes de l'import (1 fichier, 2 enveloppes, 3 vérification) : repère visuel seulement. */
function etapeImport(n) {
  qq('.etapes-import li').forEach(function (li) {
    var k = +li.dataset.etape;
    li.classList.toggle('actif', k === n); li.classList.toggle('fait', k < n);
  });
}

/* Choix de la banque ou du courtier : les noms dont l'icône est connue (/api/comptes, table
   logos.COURTIERS), ou « Autre » avec un nom libre. Le champ texte porte toujours la valeur :
   `attributs` est ce qui le désigne (id ou data-…). */
function champCourtier(attributs, valeur) {
  valeur = valeur || '';
  var C = etat.courtiers || [], connu = C.filter(function (c) { return c.nom.toLowerCase() === valeur.toLowerCase(); })[0];
  return '<span class="choix-courtier"><select data-choix-courtier aria-label="Banque ou courtier"><option value="">À préciser plus tard</option>' + C.map(function (c) {
      return '<option value="' + echapper(c.nom) + '"' + (c === connu ? ' selected' : '') + '>' + echapper(c.nom) + '</option>'; }).join('') +
    '<option value="__autre"' + (valeur && !connu ? ' selected' : '') + '>Autre…</option></select>' +
    '<span class="icone-courtier">' + iconeCourtier(connu) + '</span>' +
    '<input ' + attributs + ' value="' + echapper(valeur) + '" placeholder="Nom de la banque ou du courtier" maxlength="60"' + (valeur && !connu ? '' : ' hidden') + '></span>';
}

function iconeCourtier(c) {
  return c ? '<img src="/api/logo?v=3&courtier=' + encodeURIComponent(c.cle) + '" alt="">' : '';
}

document.addEventListener('change', function (ev) {
  var sel = ev.target;
  if (!sel.matches || !sel.matches('[data-choix-courtier]')) return;
  var bloc = sel.closest('.choix-courtier'), champ = bloc.querySelector('input'), autre = sel.value === '__autre';
  champ.hidden = !autre;
  champ.value = autre ? '' : sel.value;
  bloc.querySelector('.icone-courtier').innerHTML = iconeCourtier((etat.courtiers || []).filter(function (c) { return c.nom === sel.value; })[0]);
  champ.dispatchEvent(new Event('input'));
  if (autre) champ.focus();                         // le nom tapé déclenchera lui-même « change »
  else champ.dispatchEvent(new Event('change'));
});

/* Étape 2 : chaque enveloppe trouvée dans le fichier (Trade Republic : compte-titres, PEA,
   crypto) et celle qui la recevra : une enveloppe existante, ou une nouvelle, créée seulement
   quand on confirme l'import. Tout changement relance la prévisualisation. */
function dessinerCiblesImport(d) {
  var zone = q('#imp-enveloppes'), E = d.enveloppes_fichier || [];
  if (!E.length) { zone.innerHTML = ''; return; }
  var creees = {};
  (d.a_creer || []).forEach(function (n) { creees[n.code] = n; });
  var h = '<div class="cibles-import"><h3>Où ranger ce fichier ?</h3><p class="aide">' +
    (E.length > 1 ? 'Ce fichier contient <b>' + E.length + ' enveloppes</b>. ' : '') +
    'Choisissez une enveloppe existante ou créez-en une : rien n\'est créé avant « Importer ».</p>';
  E.forEach(function (e) {
    var code = (d.cibles || {})[e.cle], nouvelle = creees[code];
    var options = etat.comptes.filter(function (c) { return !c.cloture_le; }).map(function (c) {
      return '<option value="' + echapper(c.code) + '"' + (!nouvelle && c.code === code ? ' selected' : '') + '>' + echapper(c.code) +
        (c.nom && c.nom !== c.code ? ' — ' + echapper(c.nom) : '') + (c.type && c.type !== 'AUTRE' ? ' (' + echapper(c.type) + ')' : '') + '</option>';
    }).join('');
    var libelles = { CTO: 'Compte-titres', PEA: 'PEA', CRYPTO: 'Crypto' }, t = e.type || 'CTO';
    var n = nouvelle || e.a_creer || { code: t + (e.courtier ? '-' + e.courtier.split(/\s+/).map(function (m) { return m[0]; }).join('').toUpperCase() : '2'),
                                       nom: ((libelles[t] || 'Enveloppe') + ' ' + (e.courtier || '')).trim(), type: t, courtier: e.courtier || '' };
    h += '<div class="cible-import" data-cible="' + echapper(e.cle) + '"><div class="cible-source"><b>' + echapper(e.libelle) + '</b>' +
      (vide(e.lignes) ? '' : '<small>' + e.lignes + ' ligne(s) du fichier</small>') + '</div><span class="fleche-cible">→</span>' +
      '<select data-cible-choix="' + echapper(e.cle) + '">' + options +
      '<option value="__nouvelle"' + (nouvelle ? ' selected' : '') + '>＋ Nouvelle enveloppe…</option></select>' +
      '<div class="cible-nouvelle"' + (nouvelle ? '' : ' hidden') + '>' +
        '<label>Code <input data-nv="code" value="' + echapper(n.code) + '" size="9" placeholder="ex. PEA-TR"></label>' +
        '<label>Nom <input data-nv="nom" value="' + echapper(n.nom) + '" placeholder="ex. PEA Trade Republic"></label>' +
        '<label>Type <select data-nv="type">' + ['CTO', 'PEA', 'CRYPTO', 'AUTRE'].map(function (t) {
          return '<option' + (t === (n.type || 'CTO') ? ' selected' : '') + '>' + t + '</option>'; }).join('') + '</select></label>' +
        '<label>Banque / courtier ' + champCourtier('data-nv="courtier"', n.courtier) + '</label>' +
      '</div></div>';
  });
  zone.innerHTML = h + '</div>';
  etapeImport(2);
  qq('[data-cible-choix]').forEach(function (sel) {
    sel.addEventListener('change', function () {
      sel.closest('.cible-import').querySelector('.cible-nouvelle').hidden = sel.value !== '__nouvelle';
      analyserCourtier(false);
    });
  });
  qq('.cible-nouvelle [data-nv]').forEach(function (c) { c.addEventListener('change', function () { analyserCourtier(false); }); });
}

function lireCiblesImport() {
  var r = {};
  qq('.cible-import').forEach(function (b) {
    var choix = b.querySelector('[data-cible-choix]').value;
    if (choix === '__nouvelle') {
      var n = {};
      b.querySelectorAll('[data-nv]').forEach(function (c) { n[c.dataset.nv] = c.value.trim(); });
      r[b.dataset.cible] = { creer: n };
    } else {
      r[b.dataset.cible] = { code: choix };
    }
  });
  return r;
}

/* Choix faits dans la liste des titres : {isin ou ticker: ticker, NON_COTE ou ''}. */
function lireRattachements() {
  var r = {};
  qq('[data-rattacher]').forEach(function (sel) {
    var cle = sel.dataset.rattacher;
    var autre = q('[data-autre-titre="' + cle + '"]');
    r[cle] = (autre && autre.value.trim()) ? autre.value.trim().toUpperCase() : sel.value;
  });
  return r;
}

function dessinerPrevisualisation(d) {
  var R = d.rapport;
  var nomsSource = { trade_republic: 'Trade Republic', boursobank: 'BoursoBank', looktrough_csv: 'CSV Looktrough', revolut: 'Revolut' };
  var h = '<h3>Prévisualisation — ' + echapper(nomsSource[d.adaptateur] || d.adaptateur) + '</h3>';
  (d.avertissements || []).forEach(function (a) { h += '<div class="carte alerte"><p>' + echapper(a) + '</p></div>'; });

  if (d.titres.length) {
    h += '<h4>Titres du fichier (' + d.titres.length + ')</h4><p class="aide">Chaque titre est rattaché à un instrument ' +
      'Yahoo. Les propositions s\'appuient sur l\'ISIN, la place de cotation et la quantité déjà déclarée : confirmez ' +
      'ou corrigez. « Non coté » convient aux fonds sans cotation publique (valorisés au dernier prix payé, signalé).</p>' +
      '<div class="defilement"><table class="compact"><thead><tr><th>Titre (fichier)</th><th>ISIN / code</th>' +
      '<th class="num">Opérations</th><th class="num">Qté nette</th><th>Rattacher à</th><th>Autre ticker</th><th>Pourquoi</th></tr></thead><tbody>';
    d.titres.forEach(function (t) {
      var options = [];
      if (t.proposition) options.push(t.proposition);
      (t.candidats || []).forEach(function (c) { if (options.indexOf(c.ticker) < 0) options.push(c.ticker); });
      if (t.choix && t.choix !== 'NON_COTE' && options.indexOf(t.choix) < 0) options.unshift(t.choix);
      var sel = '<select data-rattacher="' + echapper(t.cle) + '">' +
        options.map(function (o) { return '<option value="' + echapper(o) + '"' + (o === t.choix ? ' selected' : '') + '>' + echapper(o) + '</option>'; }).join('') +
        '<option value="NON_COTE"' + (t.choix === 'NON_COTE' ? ' selected' : '') + '>Non coté (aucune cotation)</option>' +
        '<option value=""' + (!t.choix ? ' selected' : '') + '>— à choisir / ne pas importer —</option></select>';
      h += '<tr class="' + (t.choix ? '' : 'a-verifier') + '"><td>' + echapper(t.nom) + '</td><td><small>' + echapper(t.cle) + '</small></td>' +
        '<td class="num">' + t.operations + '</td><td class="num">' + (Math.abs(t.quantite_nette) < 1e-9 ? '<span class="aide">soldé</span>' : quantite(t.quantite_nette)) + '</td>' +
        '<td>' + sel + '</td><td><input data-autre-titre="' + echapper(t.cle) + '" size="9" placeholder="ex. GOOGL"></td>' +
        '<td><small>' + echapper(t.raison || '') + '</small></td></tr>';
    });
    h += '</tbody></table></div><div class="barre-boutons"><button class="bouton" id="imp-recalculer">Appliquer ces choix à la prévisualisation</button></div>';
  }

  var couleurs = { nouvelle: 'verte', doublon: 'grise', a_rattacher: 'orange', ignoree: 'grise', erreur: 'rouge' };
  var libelles = { nouvelle: 'nouvelle', doublon: 'déjà importée', a_rattacher: 'titre à rattacher', ignoree: 'écartée', erreur: 'erreur' };
  var col = [
    { cle: 'ligne', titre: 'Ligne', num: true },
    { cle: 'statut', titre: 'Statut', rendu: function (r) { return '<span class="etiq ' + couleurs[r.statut] + '">' + libelles[r.statut] + '</span>' + (r.raison ? '<br><small>' + echapper(r.raison) + '</small>' : ''); } },
    { cle: 'date', titre: 'Date', tri: function (r) { return r.brut.date; }, rendu: function (r) { return echapper(r.brut.date); } },
    { cle: 'compte', titre: 'Env.', tri: function (r) { return r.brut.compte; }, rendu: function (r) { return echapper(r.brut.compte); } },
    { cle: 'type', titre: 'Type', tri: function (r) { return r.brut.type; }, rendu: function (r) { return echapper(r.brut.type); } },
    { cle: 'titre', titre: 'Titre', tri: function (r) { return r.brut.nom || r.brut.isin; }, rendu: function (r) {
        return echapper(r.brut.nom || '') + (r.brut.isin || r.brut.ticker ? '<br><small>' + echapper(r.brut.isin || r.brut.ticker) + '</small>' : '') +
               (r.brut.note ? '<br><small class="aide">' + echapper(r.brut.note) + '</small>' : ''); } },
    { cle: 'quantite', titre: 'Qté', num: true, tri: function (r) { return r.brut.quantite; }, rendu: function (r) { return vide(r.brut.quantite) ? '' : quantite(r.brut.quantite); } },
    { cle: 'prix', titre: 'Prix', num: true, tri: function (r) { return r.brut.prix; }, rendu: function (r) { return vide(r.brut.prix) ? '' : nb(r.brut.prix, 4); } },
    { cle: 'montant', titre: 'Montant', num: true, tri: function (r) { return r.brut.montant; }, rendu: function (r) { return vide(r.brut.montant) ? '' : nb(r.brut.montant, 2); } },
    { cle: 'frais', titre: 'Frais + taxe', num: true, tri: function (r) { return (r.brut.frais || 0) + (r.brut.taxe || 0); }, rendu: function (r) {
        var x = (r.brut.frais || 0) + (r.brut.taxe || 0); return x ? nb(x, 2) : ''; } }
  ];
  h += '<h4>Lignes du fichier</h4><p class="repartition-compacte"><span><b>' + R.nouvelle + '</b> nouvelles</span><span><b>' +
    R.doublon + '</b> déjà importées</span><span><b>' + R.a_rattacher + '</b> titre à rattacher</span><span><b>' +
    R.ignoree + '</b> écartées</span><span><b>' + R.erreur + '</b> erreurs</span></p>' +
    tableauTriable(col, d.lignes, { cle: 'ligne', sens: 1 }, 'compact') +
    '<div class="barre-boutons"><span class="espaceur"></span>' +
    ((d.a_creer || []).length ? '<span class="aide">Sera créée à l\'import : <b>' + d.a_creer.map(function (n) { return echapper(n.code); }).join(', ') + '</b></span>' : '') +
    '<button class="bouton principal" id="imp-valider"' +
    (R.nouvelle ? '' : ' disabled') + '>Importer les ' + R.nouvelle + ' nouvelles lignes</button></div>';
  q('#imp-resultat').innerHTML = h;
  if (q('#imp-recalculer')) q('#imp-recalculer').addEventListener('click', function () { analyserCourtier(false); });
  qq('[data-rattacher]').forEach(function (s) { s.addEventListener('change', function () { analyserCourtier(false); }); });
  if (R.nouvelle) q('#imp-valider').addEventListener('click', function () { analyserCourtier(true); });
}

/* ===============================================================
   7. Réconciliation
   =============================================================== */

async function chargerReconciliation() {
  var zone = q('#pat-reconciliation');
  zone.innerHTML = '<p class="attente">Comparaison en cours…</p>';
  try {
    var d = await appel('/api/reconciliation');
    dessinerReconciliation(d.lignes);
  } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
}

function dessinerReconciliation(lignes) {
  var zone = q('#pat-reconciliation');
  var aTraiter = lignes.filter(function (l) { return l.statut === 'ecart' || l.statut === 'non_declare'; }).length;
  var col = [
    { cle: 'compte', titre: 'Env.' },
    { cle: 'nom', titre: 'Titre', rendu: function (l) { return '<span class="nom-actif" title="' + echapper(l.ticker) + '">' + echapper(l.nom) + '</span>'; } },
    { cle: 'date', titre: 'Déclaré au', rendu: function (l) { return l.date ? echapper(l.date) : '<span class="aide">—</span>'; } },
    { cle: 'declaree', titre: 'Déclarée', num: true, rendu: function (l) { return vide(l.declaree) ? '<span class="aide">—</span>' : quantite(l.declaree); } },
    { cle: 'reconstituee', titre: 'Reconstituée', num: true, aide: 'Achats moins ventes, d\'après les seules transactions, jusqu\'à la date de déclaration', rendu: function (l) { return quantite(l.reconstituee); } },
    { cle: 'ecart', titre: 'Écart', num: true, rendu: function (l) { return vide(l.ecart) ? '<span class="aide">—</span>' : '<b class="' + (l.statut === 'ecart' ? 'negatif' : 'positif') + '">' + quantite(l.ecart) + '</b>'; } },
    { cle: 'statut', titre: 'Diagnostic', rendu: function (l) {
        if (l.statut === 'ok') return '<span class="etiq verte">Concorde</span>';
        if (l.statut === 'arrondi') return '<span class="etiq verte">Arrondi</span><br><small>Écart inférieur à 0,0001 titre : la quantité déclarée est arrondie (Excel, 4 décimales)</small>';
        if (l.statut === 'solde') return '<span class="etiq grise">Soldé</span><br><small>Entièrement vendu : rien à contrôler</small>';
        if (l.statut === 'exclu') return '<span class="etiq grise">Exclu des calculs</span><br><small>Détenu (' + quantite(l.reconstituee) + '), volontairement hors calculs</small>';
        if (l.statut === 'non_declare') return '<span class="etiq orange">Non déclaré</span><br><small>Détenu d\'après les transactions (' + quantite(l.reconstituee) + ') mais absent de vos quantités déclarées : vérifiez</small>';
        return '<span class="etiq rouge">Écart</span><br><small>Transactions manquantes probables avant le ' + echapper(l.correction.date_reference) + '</small><br>' +
          '<button class="bouton-mini" data-corriger=\'' + echapper(JSON.stringify({ compte_id: l.compte_id, instrument_id: l.instrument_id, quantite: l.correction.quantite, date_reference: l.correction.date_reference })) +
          '\'>Position initiale corrective : ' + quantite(l.correction.quantite) + ' au ' + echapper(l.correction.date_reference) + '</button>'; } }
  ];

  // Enveloppes qui ont des transactions ET des positions initiales issues d'une déclaration
  var parCompte = {};
  lignes.forEach(function (l) {
    if (!l.date) return;
    var c = parCompte[l.compte] || (parCompte[l.compte] = { id: l.compte_id, ok: 0, ecarts: 0, aFaire: false });
    if (l.statut === 'ecart') c.ecarts++; else c.ok++;
    // Encore à faire si une position initiale déclarée n'est pas déjà la corrective proposée
    var p = l.position_initiale;
    if (p && !(l.correction && p.source === 'reconciliation' && Math.abs(p.quantite - l.correction.quantite) < 1e-9)) c.aFaire = true;
  });
  var boutons = Object.keys(parCompte).map(function (code) {
    var c = parCompte[code];
    if (!c.aFaire) return '<div class="reconstruire"><p><b>' + echapper(code) + '</b> repose sur ses transactions' +
      (c.ecarts ? ' (et ' + c.ecarts + ' position(s) corrective(s))' : '') + '.</p><span class="etiq verte">Fait</span></div>';
    return '<div class="reconstruire"><p><b>' + echapper(code) + '</b> : ' + c.ok + ' titre(s) retrouvé(s) par les transactions' +
      (c.ecarts ? ', ' + c.ecarts + ' écart(s) qui deviendront des positions initiales correctives' : '') + '.</p>' +
      '<button class="bouton principal" data-reconstruire="' + c.id + '" data-code="' + echapper(code) + '">Faire reposer ' +
      echapper(code) + ' sur ses transactions</button></div>';
  }).join('');

  zone.innerHTML = '<div class="carte"><h2>Réconciliation</h2>' +
    '<p class="aide">Pour chaque quantité déclarée (import Excel, saisie), le logiciel recompte les titres à partir ' +
    'des seules transactions, à la même date. Un écart signale presque toujours des transactions absentes de ' +
    'l\'export du courtier. Aucun écart n\'est masqué ; les écarts d\'arrondi sont montrés comme tels.</p>' +
    (lignes.length ? '<p class="repartition-compacte"><span><b>' + lignes.length + '</b> lignes comparées</span><span><b>' + aTraiter + '</b> à examiner</span></p>' +
      tableauTriable(col, lignes, { cle: 'compte', sens: 1 }, 'compact')
      : '<p class="attente">Rien à comparer : aucune enveloppe ne combine quantités déclarées et transactions.</p>') + '</div>' +
    (boutons ? '<div class="carte"><h2>Passer en mode transactions</h2><p class="aide">Tant que les positions de l\'Excel ' +
      'restent en place, l\'enveloppe est en mode mixte et les transactions antérieures sont ignorées dans le calcul. ' +
      'Ce bouton supprime les positions initiales que les transactions retrouvent, et remplace les autres par la position ' +
      'corrective proposée : PRU, plus-values, dividendes et performance (TWR, XIRR) deviennent alors calculables. ' +
      'Vos quantités déclarées sont conservées pour les contrôles suivants, et une sauvegarde est faite avant.</p>' + boutons + '</div>' : '');

  qq('[data-corriger]', zone).forEach(function (b) {
    b.addEventListener('click', async function () {
      var c = JSON.parse(b.dataset.corriger);
      if (!confirm('Remplacer la position initiale de cette ligne par ' + c.quantite + ' titres au ' + c.date_reference + ' ?')) return;
      try {
        var d = await poster('/api/reconciliation/appliquer', c);
        invaliderPatrimoine(); dessinerReconciliation(d.lignes);
        notifier('Position corrective créée.', 'succes');
      } catch (e) { notifier(e.message, 'erreur'); }
    });
  });
  qq('[data-reconstruire]', zone).forEach(function (b) {
    b.addEventListener('click', async function () {
      if (!confirm('Faire reposer ' + b.dataset.code + ' sur ses transactions ? (sauvegarde automatique avant)')) return;
      try {
        var d = await poster('/api/reconciliation/reconstruire', { compte_id: b.dataset.reconstruire });
        invaliderPatrimoine(); dessinerReconciliation(d.lignes);
        notifier(b.dataset.code + ' : ' + d.resume.supprimees + ' position(s) remplacée(s) par les transactions, ' +
                 d.resume.corrigees + ' corrective(s).', 'succes');
      } catch (e) { notifier(e.message, 'erreur'); }
    });
  });
}

/* ===============================================================
   8. Données et sauvegardes
   =============================================================== */

async function dessinerBase() {
  var zone = q('#pat-base');
  zone.innerHTML = '<p class="attente">Chargement…</p>';
  try {
    var e = await appel('/api/etat');
    var s = await appel('/api/base/sauvegardes');
  } catch (err) { zone.innerHTML = '<p class="message erreur">' + echapper(err.message) + '</p>'; return; }
  var col = [{ cle: 'nom', titre: 'Sauvegarde' }, { cle: 'date', titre: 'Date' },
             { cle: 'taille', titre: 'Taille', num: true, rendu: function (x) { return nb(x.taille / 1024, 0) + ' Ko'; } }];
  zone.innerHTML = '<div class="carte"><h2>Vos données</h2>' +
    '<p class="aide">Toutes vos saisies vivent dans une base locale, <strong>hors de OneDrive</strong> (une base ' +
    'ouverte peut y être corrompue pendant une synchronisation) :</p><p><code>' + echapper(e.base) + '</code></p>' +
    '<div class="barre-boutons"><a class="bouton" href="/api/base/exporter" download>⤓ Exporter la base (JSON)</a>' +
    '<label class="bouton fantome">⤒ Importer une base<input type="file" id="base-importer" accept=".json" hidden></label>' +
    '<button class="bouton fantome" id="base-sauver">Sauvegarder maintenant</button></div></div>' +
    '<div class="carte"><h2>Sauvegardes automatiques</h2><p class="aide">Une copie JSON est écrite à chaque ouverture, ' +
    'à chaque fermeture et après chaque import ; les ' + 10 + ' dernières sont conservées. Un JSON fermé ne craint pas ' +
    'la synchronisation : vous pouvez placer ce dossier dans OneDrive pour l\'avoir sur un autre appareil.</p>' +
    '<div class="formulaire"><label class="large">Dossier <input id="dossier-sauv" value="' + echapper(s.dossier) + '"></label>' +
    '<button class="bouton" id="dossier-enregistrer">Changer de dossier</button></div>' +
    tableauTriable(col, s.sauvegardes, { cle: 'nom', sens: -1 }, 'compact') + '</div>' +
    '<div class="carte" id="carte-maj"><p class="attente">Chargement…</p></div>' +
    '<div class="carte" id="carte-controles"><p class="attente">Chargement…</p></div>' +
    '<div class="carte" id="carte-controle-cours"><p class="attente">Chargement…</p></div>';
  dessinerCarteMaj();
  dessinerControles();
  dessinerControleCours();

  q('#base-sauver').addEventListener('click', async function () {
    var r = await poster('/api/base/sauvegarder');
    notifier('Sauvegarde écrite : ' + r.fichier, 'succes'); dessinerBase();
  });
  q('#dossier-enregistrer').addEventListener('click', async function () {
    try {
      await poster('/api/reglages', { cle: 'dossier_sauvegardes', valeur: q('#dossier-sauv').value.trim() || null });
      await poster('/api/base/sauvegarder');
      notifier('Dossier de sauvegarde modifié.', 'succes'); dessinerBase();
    } catch (err) { notifier(err.message, 'erreur'); }
  });
  q('#base-importer').addEventListener('change', async function () {
    var f = this.files[0];
    if (!f) return;
    if (!confirm('Remplacer TOUTES les données actuelles par le contenu de ' + f.name + ' ?\n' +
                 'L\'état actuel est sauvegardé juste avant.')) return;
    try {
      var donnees = JSON.parse(await f.text());
      var r = await poster('/api/base/importer', { donnees: donnees });
      notifier('Base restaurée (' + r.importe.positions_initiales + ' positions, ' + r.importe.transactions + ' transactions).', 'succes');
      invaliderPatrimoine(); activerPage('tableau'); chargerPatrimoine();
    } catch (err) { notifier('Import impossible : ' + err.message, 'erreur'); }
  });
}

/* ===============================================================
   9. Transparence par périmètre
   =============================================================== */

function libellePerimetre(p) {
  if (!p || p === 'GLOBAL') return 'Patrimoine complet';
  if (p.indexOf('COMPTE:') === 0) return 'Enveloppe ' + p.slice(7);
  return 'Ligne ' + p.slice(6);
}

async function dessinerBarrePerimetre() {
  var zone = q('#barre-perimetre');
  if (!etat.patrimoine) {
    zone.innerHTML = '<p class="attente">Chargement du patrimoine…</p>';
    await chargerPatrimoine();
  }
  var P = etat.patrimoine;
  if (!P || !P.lignes.length) {
    zone.innerHTML = '<h2>Périmètre d\'analyse</h2><p class="aide">Aucune position : importez ou saisissez votre patrimoine,</p>';
    return;
  }
  var choisi = etat.perimetre || relire('perimetre') || 'GLOBAL';
  // Comme partout : Capital, puis chaque enveloppe ; une ligne seule reste possible
  var choix = [['GLOBAL', 'Capital']].concat(P.enveloppes.filter(function (e) { return e.nombre_lignes; })
    .map(function (e) { return ['COMPTE:' + e.code, e.code]; }));
  var opts = '<option value="">une ligne seule…</option>';
  P.lignes.forEach(function (l) {
    opts += '<option value="LIGNE:' + echapper(l.ticker) + '"' + (choisi === 'LIGNE:' + l.ticker ? ' selected' : '') + '>' +
      echapper(l.nom + ' (' + l.compte + ')') + '</option>';
  });
  zone.innerHTML = '<div class="titre-carte"><div><h2>Périmètre analysé</h2>' +
    '<span class="aide">exposition réelle à l\'instant présent : quantités détenues × cours actuels, ETF ouverts ligne à ligne</span></div>' +
    '<div class="outils-graphe"><div class="segment segment-grand" id="choix-perimetre">' + choix.map(function (c) {
      return '<button data-perimetre="' + echapper(c[0]) + '"' + (c[0] === choisi ? ' class="actif"' : '') + '>' + echapper(c[1]) + '</button>'; }).join('') +
    '</div><select id="perimetre-ligne" aria-label="Analyser une ligne seule">' + opts + '</select>' +
    '<button class="bouton-mini" id="btn-perimetre" title="Recalculer (compositions relues)">↻</button></div></div>' +
    '<p class="aide">L\'or physique (ETC ou ETF adossé à l\'once) apparaît comme une ligne « OR ». Les autres ETC sur ' +
    'matières premières et les crypto-actifs n\'ont pas de transparence actions : ils sont comptés « hors actions ».</p>';
  qq('#choix-perimetre button').forEach(function (b) {
    b.addEventListener('click', function () {
      qq('#choix-perimetre button').forEach(function (x) { x.classList.toggle('actif', x === b); });
      q('#perimetre-ligne').value = '';
      analyserPerimetre(b.dataset.perimetre);
    });
  });
  q('#perimetre-ligne').addEventListener('change', function () {
    if (!this.value) return;
    qq('#choix-perimetre button').forEach(function (x) { x.classList.remove('actif'); });
    analyserPerimetre(this.value);
  });
  q('#btn-perimetre').addEventListener('click', function () { analyserPerimetre(etat.perimetre || choisi, true); });
}

/* À l'ouverture de l'onglet : la dernière analyse du périmètre habituel est
   le plus souvent déjà calculée par le serveur (préchauffage au démarrage). */
async function ouvrirTransparence() {
  await dessinerBarrePerimetre();
  if (!etat.rapport && etat.patrimoine && etat.patrimoine.lignes.length && q('#choix-perimetre')) {
    analyserPerimetre(etat.perimetre || relire('perimetre') || 'GLOBAL');
  }
}

async function analyserPerimetre(perimetre, forcer) {
  etat.perimetre = perimetre;
  memoriser('perimetre', perimetre);
  voile(true, 'Transparence : ' + libellePerimetre(perimetre));
  q('#voile-detail').textContent = 'Ouverture des ETF (compositions)';
  try {
    etat.rapport = await poster('/api/transparence', { perimetre: perimetre, forcer: !!forcer });
    etat.relancer = function () { return analyserPerimetre(perimetre); };
    bandeauAnalyse('perimetre');
    qq('.onglet').forEach(function (o) { o.disabled = false; });
    dessinerTransparence();
    activerOnglet('transparence');
  } catch (e) { notifier('Analyse impossible : ' + e.message, 'erreur'); }
  voile(false);
}

function bandeauAnalyse(origine) {
  var zone = q('#bandeau-analyse');
  if (!zone) return;
  var R = etat.rapport;
  {
    zone.innerHTML = '<div class="bandeau titre-avec-action"><span>Périmètre : <b>' + echapper(libellePerimetre(R.perimetre)) + '</b> · ' +
      euros(R.valeur_perimetre, 2) + ' · ' + R.lignes.length + ' ligne(s) · poids du jour · calculé le ' +
      echapper(R.calcule_le || R.date_analyse) + (R.depuis_cache ? ' <small>(résultat gardé, quantités inchangées)</small>' : '') +
      '</span><button class="bouton-mini" id="btn-recalculer">↻ Recalculer</button></div>';
    q('#btn-recalculer').addEventListener('click', function () { analyserPerimetre(R.perimetre, true); });
  }
}

/* ===============================================================
   10. Démarrage
   =============================================================== */

function demarrerPatrimoine() {
  qq('.nav-page').forEach(function (b) {
    b.addEventListener('click', function () { activerPage(b.dataset.page); });
  });
  qq('#sous-patrimoine .sous-onglet').forEach(function (b) {
    b.addEventListener('click', function () { activerSousVue(b.dataset.sous); });
  });
  qq('#choix-reconciliation [data-reco]').forEach(function (b) {
    b.addEventListener('click', function () { activerSousVue(b.dataset.reco); });
  });
  qq('#sous-imports [data-imports]').forEach(function (b) {
    b.addEventListener('click', function () { activerOngletImports(b.dataset.imports); });
  });
  q('#modale-fermer').addEventListener('click', fermerModale);
  q('#modale').addEventListener('click', function (e) { if (e.target.id === 'modale') fermerModale(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') fermerModale(); });
  document.addEventListener('click', function (e) {
    if (!e.target.closest('.champ-recherche')) qq('.suggestions').forEach(function (s) { s.classList.remove('visible'); });
  });
  q('#btn-quitter').addEventListener('click', async function () {
    if (!confirm('Quitter Looktrough ? Une sauvegarde est faite avant la fermeture.')) return;
    try { await poster('/api/quitter'); } catch (e) { /* le serveur s'arrête */ }
    document.body.innerHTML = '<div class="carte" style="max-width:520px;margin:4rem auto"><h2>Looktrough est fermé</h2>' +
      '<p>Vos données sont sauvegardées. Vous pouvez fermer cette fenêtre ; relancez Looktrough depuis son icône ' +
      '(ou <code>LANCER_LOOKTROUGH.bat</code>) pour revenir.</p></div>';
    setTimeout(function () { window.close(); }, 1500);   // fenêtre du logiciel : elle se ferme seule
  });

  // Au démarrage : toujours le tableau de bord (vue d'ensemble), sauf page imposée par l'adresse
  // (captures de démonstration). La dernière page visitée n'est plus rouverte.
  var page = new URLSearchParams(location.search).get('page') || 'tableau';
  var bouton = q('.nav-page[data-page="' + page + '"]');
  if (!q('#page-' + page) || (bouton && bouton.offsetParent === null)) page = 'tableau';   // page masquée (Papers)
  activerPage(page);
  if (page !== 'tableau') chargerPatrimoine();
}

// Après le chargement de tous les scripts (tableau.js, watchlists.js) :
// la page mémorisée peut en avoir besoin dès l'ouverture.
document.addEventListener('DOMContentLoaded', demarrerPatrimoine);


/* ===============================================================
   Contrôle des cours : secondes sources (Alpha Vantage, EODHD, Kraken, BCE)
   =============================================================== */
async function dessinerControleCours(resultat) {
  var zone = q('#carte-controle-cours');
  if (!zone) return;
  var E;
  try { E = await appel('/api/controle-cours'); } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
  var R = resultat || E.dernier;
  var h = '<h2>Contrôle des cours (secondes sources)</h2>' +
    '<p class="aide">Compare chaque jour les clôtures de Yahoo à une autre source, et la remplace si Yahoo ne répond plus. ' +
    '<b>Crypto</b> (Kraken) et <b>changes</b> (BCE) : rien à configurer. <b>Actions et ETF</b> : une clé gratuite suffit, les deux se complètent ' +
    '(les plus grosses lignes d\'abord). Chaque personne crée <b>ses propres clés</b> (inscription par e-mail) ; ' +
    'elles restent sur ce PC, hors de la base : jamais dans une sauvegarde, un export ou l\'accès mobile.</p>' +
    E.sources.map(function (s) {
      return '<div class="formulaire"><label class="large">Clé ' + echapper(s.nom) + ' <small>(' + echapper(s.site) + ' · ' + s.plafond + ' titres par jour' +
        (s.cle_enregistree ? ', ' + s.appels_aujourdhui + ' utilisés aujourd\'hui' : '') + ')</small> <input class="cle-source" data-source="' + echapper(s.id) +
        '" type="password" autocomplete="off" placeholder="' + (s.cle_enregistree ? 'enregistrée (' + echapper(s.cle_masquee || '') + ') : collez-en une autre pour la remplacer' : 'collez votre clé ici') + '"></label>' +
        '<button class="bouton cle-enregistrer" data-source="' + echapper(s.id) + '">Enregistrer la clé</button>' +
        (s.cle_enregistree ? '<button class="bouton fantome cle-oublier" data-source="' + echapper(s.id) + '" data-nom="' + echapper(s.nom) + '">Oublier la clé</button>' : '') + '</div>';
    }).join('') +
    '<p><button class="bouton principal" id="controle-lancer">Contrôler maintenant</button> <span class="aide">Un titre déjà contrôlé depuis moins de 20 h ne coûte rien.</span></p>';
  if (R && R.lignes) {
    var etiquettes = { ok: ['verte', 'Concordant'], ecart: ['rouge', 'Écart'], inconnu: ['grise', 'Non couvert'], quota: ['orange', 'Demain'],
                       erreur: ['orange', 'Erreur'], cle: ['grise', 'Clé absente'] };
    var cours = function (v) { return vide(v) ? '' : nb(v, v < 10 ? 4 : 2); };
    var col = [
      { cle: 'nom', titre: 'Titre', rendu: function (r) { return '<b>' + echapper(r.nom || r.ticker) + '</b><br><small>' + echapper(r.ticker) + '</small>'; } },
      { cle: 'date', titre: 'Séance', rendu: function (r) { return r.date ? echapper(dateFr(r.date)) : ''; } },
      { cle: 'yahoo', titre: 'Yahoo', num: true, rendu: function (r) { return cours(r.yahoo); } },
      { cle: 'autre', titre: 'Autre source', num: true, rendu: function (r) { return cours(r.autre) + (r.source ? '<br><small>' + echapper(r.source) + '</small>' : ''); } },
      { cle: 'ecart_pct', titre: 'Écart', num: true, rendu: function (r) { return vide(r.ecart_pct) ? '' : '<b class="' + (r.statut === 'ok' ? 'positif' : 'negatif') + '">' + signe(r.ecart_pct, 2) + '</b>'; } },
      { cle: 'statut', titre: 'Statut', rendu: function (r) {
          var t = etiquettes[r.statut] || ['grise', r.statut];
          return '<span class="etiq ' + t[0] + '">' + t[1] + '</span>' + (r.message || r.note ? '<br><small>' + echapper(r.message || r.note) + '</small>' : ''); } }
    ];
    var n = { ok: 0, ecart: 0 };
    R.lignes.forEach(function (r) { if (n[r.statut] !== undefined) n[r.statut]++; });
    h += '<p><b>' + n.ok + '</b> concordant(s), <b class="' + (n.ecart ? 'negatif' : '') + '">' + n.ecart + '</b> écart(s) à vérifier · contrôle du ' + echapper(R.date) +
      ' <span class="aide">(tolérance : ' + nb(R.seuil_pct, 1) + ' % pour un titre, 1 % pour une crypto, 1,5 % pour un change)</span></p>' +
      tableauTriable(col, R.lignes, { cle: 'valeur', sens: -1 }, 'compact petit');
  }
  zone.innerHTML = h;
  zone.querySelectorAll('.cle-enregistrer').forEach(function (b) {
    b.addEventListener('click', async function () {
      var v = zone.querySelector('.cle-source[data-source="' + b.dataset.source + '"]').value.trim();
      if (!v) { notifier('Collez d\'abord votre clé.', 'erreur'); return; }
      try { await poster('/api/controle-cours', { action: 'cle', source: b.dataset.source, cle: v }); notifier('Clé enregistrée sur ce PC.', 'succes'); dessinerControleCours(); }
      catch (e) { notifier(e.message, 'erreur'); }
    });
  });
  zone.querySelectorAll('.cle-oublier').forEach(function (b) {
    b.addEventListener('click', async function () {
      if (!confirm('Effacer la clé ' + b.dataset.nom + ' de ce PC ?')) return;
      await poster('/api/controle-cours', { action: 'cle', source: b.dataset.source, cle: '' }); dessinerControleCours();
    });
  });
  var lancer = q('#controle-lancer');
  if (lancer) lancer.addEventListener('click', async function () {
    voile(true, 'Contrôle des cours auprès des autres sources…');
    try { dessinerControleCours(await poster('/api/controle-cours', { action: 'lancer' })); }
    catch (e) { notifier(e.message, 'erreur'); }
    voile(false);
  });
}


/* ===============================================================
   Contrôles de cohérence des données de marché (controles.py) :
   ce qui a été écarté, confirmé ou était injoignable, et quand.
   =============================================================== */
var GENRES_CONTROLE = { cotation: ['rouge', 'Cotation'], change: ['rouge', 'Change'], pic: ['orange', 'Point isolé'],
                        enveloppe: ['orange', 'Enveloppe'], source: ['grise', 'Source'], info: ['verte', 'Confirmé'] };

async function dessinerControles() {
  var zone = q('#carte-controles');
  if (!zone) return;
  var C;
  try { C = await appel('/api/controles'); } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
  var S = C.seuils || {};
  var h = '<h2>Contrôles de cohérence des données</h2>' +
    '<p class="aide">Chaque cours, taux de change et série est vérifié avant d\'être utilisé. Une valeur invraisemblable ' +
    '(variation du jour au-delà de ±' + nb(S.variation, 0) + ' %, ±' + nb(S.variation_crypto, 0) + ' % en crypto ; taux de change à plus de ' +
    nb(S.change, 0) + ' % des séances précédentes ; point isolé aberrant) n\'est gardée que si une <b>seconde lecture indépendante</b> la confirme. ' +
    'Sinon elle est écartée, la ligne est valorisée au dernier cours confirmé et sa variation devient n.d. Une enveloppe qui varie de plus de ' +
    nb(S.enveloppe, 0) + ' % dans la journée est expliquée ligne par ligne. Tout est consigné ici.</p>';
  if (!C.journal.length) h += '<p class="aide"><span class="etiq verte">Rien à signaler</span> aucune anomalie relevée.</p>';
  else {
    var col = [
      { cle: 't', titre: 'Quand', rendu: function (r) { return echapper(r.quand) + (r.fois > 1 ? '<br><small>vu ' + r.fois + ' fois, jusqu\'au ' + echapper(r.jusqua) + '</small>' : ''); } },
      { cle: 'genre', titre: 'Type', rendu: function (r) { var g = GENRES_CONTROLE[r.genre] || ['grise', r.genre]; return '<span class="etiq ' + g[0] + '">' + g[1] + '</span>'; } },
      { cle: 'sujet', titre: 'Titre', rendu: function (r) { return '<b>' + echapper(r.sujet || '') + '</b>'; } },
      { cle: 'message', titre: 'Constat', rendu: function (r) { return echapper(r.message) + (r.details && r.details.lignes ? '<br><small>' + echapper(r.details.lignes) + '</small>' : ''); } }
    ];
    h += tableauTriable(col, C.journal, { cle: 't', sens: -1 }, 'compact petit') +
      '<div class="formulaire"><button class="bouton fantome" id="controles-vider">Vider le journal</button></div>';
  }
  zone.innerHTML = h;
  var vider = q('#controles-vider');
  if (vider) vider.addEventListener('click', async function () {
    await poster('/api/controles', { action: 'vider' }); dessinerControles();
  });
}


/* Raccourci du tableau de bord : Patrimoine → Positions et transactions, formulaire de saisie en vue. */
async function ouvrirSaisieTransaction() {
  activerPage('patrimoine');
  activerSousVue('positions');
  for (var k = 0; k < 40 && !q('#tr-type'); k++) await new Promise(function (r) { setTimeout(r, 100); });
  var carte = q('#carte-saisie');
  if (carte) { carte.scrollIntoView({ behavior: 'smooth', block: 'start' }); q('#tr-type').focus(); }
}


async function afficherClasseSaisie() {
  var champ = q('#tr-ticker'), zone = q('#tr-classe');
  if (!champ || !zone) return;
  var t = champ.value.trim();
  if (!t) { zone.innerHTML = ''; return; }
  if (zone.dataset.ticker === t.toUpperCase()) return;
  zone.dataset.ticker = t.toUpperCase();
  zone.innerHTML = '<span class="aide">classe…</span>';
  try {
    var c = await appel('/api/classe?ticker=' + encodeURIComponent(t));
    if (zone.dataset.ticker !== t.toUpperCase()) return;
    zone.innerHTML = '<span class="etiq ' + (c.doute ? 'rouge' : 'verte') + '" title="' + echapper(c.raison || (c.nom || '') + ' — type Yahoo : ' + (c.type || '?')) + '">' +
      (c.doute ? '⚠ ' : '') + echapper(c.classe || 'Classe inconnue') + '</span>' +
      (c.doute && c.raison ? '<small class="negatif"> ' + echapper(c.raison) + '</small>' : '');
  } catch (e) { zone.innerHTML = ''; }
}

/* Looktrough — onglet « Tableau de bord » (maquette docs/design/looktrough-reference).
   En haut : indicateurs clés, évolution du patrimoine, variation des enveloppes,
   positions, indicateurs du portefeuille, plus fortes variations du jour, marchés.
   Plus bas : corrélations (les stock picks sont dans Patrimoine → Actions). Onglet « Répartition » : évolution de la
   répartition par classe (aires à 100 %) et anneaux de répartition.
   Toutes les valeurs viennent des calculs existants (aucune donnée
   de démonstration) ; le détail complet reste dans Patrimoine → Actions. */

'use strict';

etat.historiqueCapital = null;
etat.correlationsActifs = null;
etat.periodeCorrelation = relire('periodeCorrelation') || '1 an';
etat.periodeCapital = relire('periodeCapital') || '1A';
etat.vueCapital = relire('vueCapital') || 'valeur';
// Toujours la vue d'ensemble à l'ouverture (onglet imposable par l'adresse pour les captures)
etat.ongletTdb = new URLSearchParams(location.search).get('ongletTdb') === 'repartition' ? 'repartition' : 'ensemble';
etat.perimetreCompo = relire('perimetreCompo') || 'CAPITAL';
etat.filtrePositions = 'TOUS';
etat.textePositions = '';
etat.courbesTdb = {};
etat.transactionsTdb = null;

var PERIODES_CAPITAL = [
  { cle: '1J', jours: 1, libelle: 'Sur la dernière journée de bourse', court: '1J', fine: true },
  { cle: '1S', jours: 7, libelle: 'Depuis 1 semaine', court: '1S', fine: true },
  { cle: '1M', jours: 31, libelle: 'Depuis 1 mois', court: '1M', fine: true }, { cle: '6M', jours: 183, libelle: 'Depuis 6 mois', court: '6M' },
  { cle: 'YTD', jours: null, libelle: 'Depuis le 1er janvier', court: 'Début d\'année' }, { cle: '1A', jours: 365, libelle: 'Depuis 1 an', court: '1 an' },
  { cle: 'MAX', jours: null, libelle: 'Depuis le début', court: 'Max' }
];
var TEINTES_MONOGRAMME = ['#3567c9', '#7a4fc4', '#b8437f', '#c4642f', '#2a8f82', '#4f8a32', '#9a7420', '#56688c'];
var COULEURS_CLASSES = ['#2bc4f0', '#2fd08a', '#a98ce0', '#f0a64a', '#5c6984', '#f25c66'];
var ICONE_CALENDRIER = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/></svg>';

/* ===============================================================
   0. Petits composants partagés
   =============================================================== */

/* Variation montrée dans un tableau de positions : celle de la DERNIÈRE séance, précédée
   de l'état de la place (point vert : ouverte en ce moment). Une séance passée (avant
   l'ouverture, le week-end) est grisée : elle ne compte pas dans la variation du jour. */
function variationSeance(l) {
  return vide(l.variation_derniere_seance_pct) ? l.variation_jour_pct : l.variation_derniere_seance_pct;
}

function celluleVariation(l, rendu) {
  rendu = rendu || pastille;
  var ouvert = l.etat_marche === 'REGULAR', passee = l.seance_du_jour === false;
  var titre = (vide(l.etat_marche) ? '' : (ouvert ? 'Place ouverte' : 'Place fermée') + ' — ') +
    (passee ? 'variation de la dernière séance, non comptée dans la variation du jour'
            : (ouvert ? 'séance en cours' : 'séance du jour, comptée dans la variation du jour'));
  return '<span class="cellule-var' + (passee ? ' seance-passee' : '') + '" title="' + echapper(titre) + '">' +
    (vide(l.etat_marche) ? '' : '<i class="point-marche' + (ouvert ? ' ouvert' : '') + '"></i>') + rendu(variationSeance(l)) + '</span>';
}

/* Pastille d'un titre : son logo (logos.py, servi par /api/logo) posé sur le monogramme
   coloré, qui reste visible si aucun logo n'est connu. `sansLogo` : enveloppes (CTO, PEA…). */
function monogramme(ticker, sansLogo) {
  ticker = String(ticker || '?');
  var base = ticker.replace(/^\^/, '').split(/[.\-=]/)[0] || '?';
  var h = 0;
  for (var i = 0; i < ticker.length; i++) h = (h * 31 + ticker.charCodeAt(i)) >>> 0;
  var logo = sansLogo || /^\^/.test(ticker) || ticker === '?' ? '' :
    '<img class="logo-titre" src="/api/logo?v=3&t=' + encodeURIComponent(ticker) + '" alt="" loading="lazy" decoding="async">';
  return '<span class="monogramme" aria-hidden="true" style="background:' + TEINTES_MONOGRAMME[h % TEINTES_MONOGRAMME.length] + '">' +
    echapper(base.length <= 3 ? base : base.slice(0, 2)) + logo + '</span>';
}
function logoSociete(ticker) { return monogramme(ticker); }

/* Pastille d'une enveloppe : l'icône de sa banque ou de son courtier (Trade Republic,
   BoursoBank…) quand il est connu (champ Courtier, sinon source des imports), sinon le
   monogramme du code (CTO, PEA). */
function pastilleEnveloppe(e) {
  var m = monogramme(e.code, true);
  if (!e.courtier_cle) return m;
  return m.replace(/<\/span>$/, '<img class="logo-titre logo-courtier" src="/api/logo?v=3&courtier=' + encodeURIComponent(e.courtier_cle) +
    '" alt="" decoding="async"></span>');
}

/* Logo clair sur fond transparent (blanc sur blanc = invisible) : fond sombre à la place. */
document.addEventListener('load', function (ev) {
  var img = ev.target;
  if (!img || !img.classList || !img.classList.contains('logo-titre')) return;
  try {
    var c = document.createElement('canvas'); c.width = c.height = 24;
    var x = c.getContext('2d', { willReadFrequently: true });
    x.drawImage(img, 0, 0, 24, 24);
    var d = x.getImageData(0, 0, 24, 24).data, opaques = 0, clairs = 0;
    for (var i = 0; i < d.length; i += 4) {
      if (d[i + 3] < 40) continue;
      opaques++;
      if (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2] > 215) clairs++;
    }
    if (opaques < 24 * 24 * 0.85 && opaques && clairs / opaques > 0.8) img.classList.add('logo-clair');
  } catch (e) { /* image illisible : affichage tel quel */ }
}, true);

/* Logo introuvable : l'image disparaît, le monogramme reste. */
document.addEventListener('error', function (ev) {
  var c = ev.target;
  if (c && c.classList && c.classList.contains('logo-titre')) c.remove();
}, true);

/* Variation dans une pastille verte / rouge ; « n.d. » si inconnue. */
function pastille(v, dec, unite) {
  if (vide(v)) return '<span class="var-pastille neutre">n.d.</span>';
  dec = dec === undefined ? 2 : dec;
  v = Number(Number(v).toFixed(dec)) || 0;
  var sens = v > 0 ? 'hausse' : (v < 0 ? 'baisse' : 'neutre');
  return '<span class="var-pastille ' + sens + '">' + (v > 0 ? '+' : '') + nb(v, dec) + (unite === undefined ? ' %' : unite) + '</span>';
}

/* Courbe sans axes (cartes, tableaux). `aire` : remplissage léger sous la courbe. */
function sparkline(valeurs, classe, aire) {
  var p = (valeurs || []).filter(function (x) { return !vide(x); });
  if (p.length < 2) return '<span class="' + classe + '"></span>';
  var L = 200, H = 40, min = Math.min.apply(null, p), max = Math.max.apply(null, p), et = (max - min) || 1;
  var pts = p.map(function (x, i) { return (i / (p.length - 1) * L).toFixed(1) + ',' + (H - 3 - (x - min) / et * (H - 6)).toFixed(1); });
  var couleur = p[p.length - 1] >= p[0] ? 'var(--vert)' : 'var(--rouge)';
  return '<svg class="' + classe + '" viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none" aria-hidden="true">' +
    (aire ? '<path d="M0,' + H + ' L' + pts.join(' L') + ' L' + L + ',' + H + ' Z" fill="' + couleur + '" fill-opacity=".10"/>' : '') +
    '<polyline points="' + pts.join(' ') + '" fill="none" stroke="' + couleur + '" stroke-width="1.6" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>';
}

function donut(parts) {
  var total = parts.reduce(function (s, x) { return s + x.poids; }, 0) || 1, angle = -Math.PI / 2, h = '';
  parts.forEach(function (x) {
    var a = x.poids / total * Math.PI * 2;
    if (a >= Math.PI * 2 - 1e-6) { h += '<circle cx="50" cy="50" r="38" fill="none" stroke="' + x.couleur + '" stroke-width="14"/>'; return; }
    var x1 = 50 + 38 * Math.cos(angle), y1 = 50 + 38 * Math.sin(angle);
    angle += a;
    var x2 = 50 + 38 * Math.cos(angle), y2 = 50 + 38 * Math.sin(angle);
    h += '<path d="M' + x1.toFixed(2) + ',' + y1.toFixed(2) + ' A38,38 0 ' + (a > Math.PI ? 1 : 0) + ' 1 ' + x2.toFixed(2) + ',' + y2.toFixed(2) +
      '" fill="none" stroke="' + x.couleur + '" stroke-width="14"><title>' + echapper(x.nom) + ' : ' + nb(x.poids, 1) + ' %</title></path>';
  });
  return '<svg class="donut" viewBox="0 0 100 100" role="img" aria-label="Répartition par classe d\'actifs">' + h + '</svg>';
}

/* ===============================================================
   1. Structure de l'onglet
   =============================================================== */

function dessinerTableauBord() {
  var P = etat.patrimoine, zone = q('#tdb-contenu');
  dessinerLateral(P);
  if (!P.lignes.length) {
    var historique = P.enveloppes.some(function (e) { return e.mode && e.mode !== 'vide'; });
    zone.innerHTML = '<div class="carte accueil"><h2>' + (historique ? 'Aucun titre détenu' : 'Bienvenue') + '</h2>' +
      (historique
        ? '<p>Vos transactions sont enregistrées, mais tous les titres ont été vendus : il n\'y a rien à valoriser. ' +
          'Plus-values et dividendes sont dans Patrimoine → Contrôles et sauvegardes. Un relevé de plus-values (Revolut) ne ' +
          'contient pas les titres encore détenus : saisissez-les à la main.</p>'
        : '<p>Aucune position enregistrée : le logiciel démarre vide. Importez les exports de vos courtiers ' +
          '(Trade Republic, BoursoBank, Revolut ou fichier CSV), ou saisissez vos positions à la main.</p>') +
      '<div class="barre-boutons"><button class="bouton principal" data-page-aller="imports">Aller aux imports</button>' +
      '<button class="bouton" data-aller="positions">Saisir une position</button></div></div>';
    brancherAller(zone);
    return;
  }
  var periode = PERIODES_CAPITAL.filter(function (p) { return p.cle === etat.periodeCapital; })[0] ||
    PERIODES_CAPITAL.filter(function (p) { return p.cle === '1A'; })[0];
  var h = '<div class="tdb-entete"><div><h1>Tableau de bord</h1></div>' +
    '<div class="outils"><span class="puce-date" id="tdb-date" title="Cours différés, actualisés automatiquement toutes les 15 s">' +
      '<span class="point-direct" aria-hidden="true"></span>' + ICONE_CALENDRIER + '<span>' + echapper(P.date) + '</span></span>' +
    '<div class="segment" id="periode-tdb" role="group" aria-label="Période">' + PERIODES_CAPITAL.map(function (p) {
      return '<button data-periode="' + p.cle + '" title="' + echapper(p.libelle) + '"' + (p === periode ? ' class="actif"' : '') + '>' +
        p.court + '</button>'; }).join('') + '</div>' +
    '<button class="bouton" id="tdb-transaction" title="Saisir un achat, une vente, un dividende…">＋ Transaction</button>' +
    '<button class="bouton principal" id="tdb-actualiser">↻ Actualiser</button></div></div>';
  h += '<div class="segment onglets-tdb" id="onglets-tdb">' + [['ensemble', 'Vue d\'ensemble'], ['repartition', 'Répartition']].map(function (o) {
    return '<button data-onglet="' + o[0] + '"' + (o[0] === etat.ongletTdb ? ' class="actif"' : '') + '>' + o[1] + '</button>'; }).join('') + '</div>';
  h += '<div id="tdb-ensemble"' + (etat.ongletTdb === 'ensemble' ? '' : ' hidden') + '>';
  if (P.cotations_perimees.length || P.alertes.length) {
    h += '<div class="carte alerte">' + (P.cotations_perimees.length
      ? '<p><strong>Données non rafraîchies</strong> pour ' + echapper(P.cotations_perimees.join(', ')) +
        ' : dernier cours connu affiché (date en infobulle).</p>' : '') +
      P.alertes.map(function (a) { return '<p>' + echapper(a) + '</p>'; }).join('') + '</div>';
  }
  h += carteEnveloppesVides(P);
  h += '<div class="zone-direct" id="tdb-kpis">' + sectionKpis(P) + '</div>';
  if (P.exclus && P.exclus.length) {
    h += '<p class="aide note-exclus">Hors calculs : ' +
      P.exclus.map(function (x) { return echapper(x.nom) + ' (' + echapper(x.compte) + ', ' + quantite(x.quantite) + ' parts)'; }).join(' · ') +
      ' · espèces (dans la trésorerie, à part) — <a href="#" data-aller="positions">modifier</a></p>';
  }
  h += '<div class="grille-tdb"><div class="carte' + (etat.grandGraphe ? ' carte-agrandie' : '') + '" id="carte-capital"><div class="titre-carte"><h2>Évolution du patrimoine</h2>' +
    '<div class="outils-graphe">' + boutonAgrandir() + '<div class="segment" id="vue-capital">' + [['valeur', 'Valeur et apports'], ['base100', 'Base 100'], ['gain', 'Gain (€)'], ['dividendes', 'Dividendes']].map(function (v) {
      return '<button data-vue="' + v[0] + '"' + (v[0] === etat.vueCapital ? ' class="actif"' : '') + '>' + v[1] + '</button>'; }).join('') + '</div></div></div>' +
    '<div id="zone-capital"><p class="attente">Reconstitution de l\'historique…</p></div></div>' +
    '<div class="colonne-tdb" id="colonne-capital"><div class="zone-direct" id="tdb-enveloppes">' + carteEnveloppes(P) + '</div></div></div>';
  // Positions, et à côté : top et flop du jour (la variation des enveloppes y descend quand le graphique est agrandi).
  // Indicateurs du portefeuille et Marchés retirés le 29/11/2026 (fonctions conservées).
  h += '<div class="grille-tdb"><div class="carte" id="carte-positions">' + cartePositions(P) + '</div>' +
    '<div class="colonne-tdb" id="colonne-positions"><div class="zone-direct" id="tdb-topflop">' + carteTopFlop(P) + '</div></div></div>';
  h += '</div><div id="tdb-repartition"' + (etat.ongletTdb === 'repartition' ? '' : ' hidden') + '>' + cartePays() + carteTop10() +
    '<div class="carte"><div class="titre-carte"><div><h2>Évolution de la répartition par classe' +
    infoSource('Valeur de chaque classe ÷ valeur du périmètre, jour par jour, avec l\'historique reconstitué des positions (cours de clôture × change du jour). Le dernier point est la valorisation du tableau de bord. Espèces seulement si elles sont suivies.') + '</h2></div>' +
    '<div class="outils-graphe">' + boutonAgrandir() + '<div class="segment" id="perimetre-compo"></div></div></div>' +
    '<div id="zone-compo"><p class="attente">Reconstitution de l\'historique…</p></div></div>' +
    sectionRepartition(P) + '</div>';
  zone.innerHTML = h;
  brancherAller(zone);
  brancherTableauBord();
  etat.transactionsTdb = null;     // relues à la demande (onglet Dividendes)
  placerEnveloppes();
  chargerCapital();
  chargerCourbesTdb(P);
  if (etat.ongletTdb === 'repartition') { dessinerPays(); dessinerTop10(); }
}

function brancherTableauBord() {
  var zone = q('#tdb-contenu');
  qq('#periode-tdb button').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.periodeCapital = b.dataset.periode;
      memoriser('periodeCapital', etat.periodeCapital);
      qq('#periode-tdb button').forEach(function (x) { x.classList.toggle('actif', x === b); });
      if (periodeFine()) chargerIntrajour();
      dessinerCapital();
      dessinerComposition();
    });
  });
  qq('#onglets-tdb button').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.ongletTdb = b.dataset.onglet;
      memoriser('ongletTdb', etat.ongletTdb);
      qq('#onglets-tdb button').forEach(function (x) { x.classList.toggle('actif', x === b); });
      q('#tdb-ensemble').hidden = etat.ongletTdb !== 'ensemble';
      q('#tdb-repartition').hidden = etat.ongletTdb !== 'repartition';
      if (etat.ongletTdb === 'repartition') { dessinerPays(); dessinerTop10(); }
    });
  });
  q('#tdb-actualiser').addEventListener('click', function () { invaliderPatrimoine(); chargerPatrimoine(); });
  q('#tdb-transaction').addEventListener('click', ouvrirSaisieTransaction);
  qq('#vue-capital button').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.vueCapital = b.dataset.vue;
      memoriser('vueCapital', etat.vueCapital);
      qq('#vue-capital button').forEach(function (x) { x.classList.toggle('actif', x === b); });
      dessinerCapital();
    });
  });
  zone.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-note]');
    if (b) ouvrirNotes(b.dataset.note, b.dataset.nom);
    var f = ev.target.closest('[data-filtre-positions]');
    if (f) { etat.filtrePositions = f.dataset.filtrePositions; redessinerPositions(); }
  });
  zone.addEventListener('input', function (ev) {
    if (ev.target.id === 'recherche-positions') { etat.textePositions = ev.target.value; redessinerPositions(true); }
  });
}

/* ===============================================================
   2. Barre latérale : les enveloppes
   =============================================================== */

function dessinerLateral(P) {
  var zone = q('#lat-portefeuilles');
  if (!zone) return;
  var env = (P.enveloppes || []).filter(function (e) { return e.nombre_lignes || e.valeur; });
  if (!env.length) { zone.innerHTML = ''; return; }
  zone.innerHTML = '<h2>Portefeuilles</h2>' + env.map(function (e) {
    var actif = etat.pageActive === 'patrimoine' && etat.sousPatrimoine === 'enveloppes' && etat.enveloppeChoisie === e.code;
    return '<button class="portefeuille-lateral' + (actif ? ' actif' : '') + '" data-enveloppe="' + echapper(e.code) + '" title="' +
      echapper((e.nom || e.code) + (e.courtier_nom ? ' chez ' + e.courtier_nom : '') + ' · ' + pctNd(e.poids, 1) + ' du patrimoine · ouvrir l\'enveloppe') + '">' + pastilleEnveloppe(e) +
      '<span><span class="nom">' + echapper(e.code) + '</span><span class="val">' + euros(e.valeur, 2) + '</span></span>' +
      pastille(e.variation_jour.pct) + '</button>';
  }).join('') + '<button class="lien-action" data-nouvelle-enveloppe-laterale style="margin:.4rem .35rem 0">+ Nouvelle enveloppe</button>' +
    blocTresorerie(P);
  qq('[data-enveloppe]', zone).forEach(function (b) {
    b.addEventListener('click', function () { ouvrirEnveloppe(b.dataset.enveloppe); });
  });
  var g = q('[data-page-aller-sous]', zone);
  if (g) g.addEventListener('click', function () { activerPage('patrimoine'); activerSousVue('positions'); });
}

/* Trésorerie : les espèces de chaque enveloppe, tenues À PART (jamais comptées dans
   une enveloppe ni dans la valeur totale). Détail : Patrimoine → Trésorerie et gain réel. */
function blocTresorerie(P) {
  var T = P.tresorerie;
  if (!T || !T.par_enveloppe.length) return '';
  return '<h2 style="margin-top:1rem">Trésorerie</h2><button class="portefeuille-lateral tresorerie-laterale" data-voir-tresorerie ' +
    'title="Espèces reconstituées à partir des versements, retraits, achats, ventes et dividendes : à part, hors enveloppes">' +
    '<span class="monogramme" style="background:var(--texte-faible)">€</span><span><span class="nom">Espèces</span><span class="val">' +
    (vide(T.total) ? 'à compléter' : euros(T.total, 2)) + '</span>' +
    T.par_enveloppe.filter(function (e) {
      // Enveloppe clôturée : plus d'espèces, rien à montrer ici (elle reste dans « Enveloppes clôturées »)
      return !(P.enveloppes || []).some(function (x) { return x.code === e.code && x.cloturee; });
    }).map(function (e) {
      return '<span class="sous-tresorerie">' + echapper(e.code) + ' : ' + (e.versement_manquant ? '<span class="texte-orange">versement manquant</span>'
        : (vide(e.especes) ? 'n.d.' : euros(e.especes, 2))) + '</span>';
    }).join('') + '</span></button>';
}

function ligneTresorerie(P) {
  var T = P.tresorerie;
  if (!T || !T.par_enveloppe.length) return '';
  return '<span class="note"><a href="#" data-voir-tresorerie>Trésorerie à part : ' + (vide(T.total) ? 'à compléter' : euros(T.total, 2)) +
    '</a> (non comptée)</span>';
}

/* « + Nouvelle enveloppe » du panneau latéral : même fenêtre que la page Enveloppes. */
document.addEventListener('click', function (ev) {
  var b = ev.target.closest ? ev.target.closest('[data-nouvelle-enveloppe-laterale]') : null;
  if (b && window.ouvrirNouvelleEnveloppe) ouvrirNouvelleEnveloppe();
});

document.addEventListener('click', function (ev) {
  var b = ev.target.closest ? ev.target.closest('[data-voir-tresorerie]') : null;
  if (!b) return;
  ev.preventDefault();
  activerPage('patrimoine');
  activerSousVue('tresorerie');
});

/* ===============================================================
   3. Indicateurs clés
   =============================================================== */

/* Règle de la « variation du jour » (patrimoine.calcul_jour), la même que sur le téléphone. */
function aideVariationJour(V, J) {
  return 'De minuit à 23 h 59 (heure de Paris), toutes enveloppes : valeur actuelle − valeur à minuit − argent net placé aujourd\'hui. ' +
    'À minuit : clôture officielle de la veille ; crypto et devises, cours de minuit. Une place fermée garde sa variation jusqu\'à minuit.' +
    (vide(V.change) || Math.abs(V.change) < 0.005 ? '' : ' Dont effet des devises : ' + (V.change > 0 ? '+' : '') + nb(V.change, 2) + ' €.') +
    (J && J.dividendes > 0.005 ? ' Dividendes détachés aujourd\'hui, comptés pour compenser la baisse du cours : +' + nb(J.dividendes, 2) + ' € (brut tant que le paiement n\'est pas saisi).' : '') + ' Yahoo Finance, cours différés.';
}

/* Mouvement moyen des titres (patrimoine.mouvement_moyen) : moyenne pondérée des variations en
   valeur absolue. Capital immobile + mouvement élevé = de fortes variations qui se compensent. */
var AIDE_MOUVEMENT = 'Moyenne des variations de chaque titre en valeur absolue, pondérée par son poids à la veille : de combien vos titres ont bougé, ' +
  'sans que les hausses effacent les baisses. Proche de la variation du capital : tout va dans le même sens. Bien plus élevé : les mouvements se compensent. ' +
  'Un ETF compte pour un seul titre (ce qui se compense à l\'intérieur du fonds n\'est pas vu).';
function partCompensee(V) {
  return vide(V.mouvement_pct) || vide(V.pct) || V.mouvement_pct < 0.005 ? null : Math.max(0, 1 - Math.abs(V.pct) / V.mouvement_pct) * 100;
}
function ligneMouvement(V) {
  if (!V || vide(V.mouvement_pct)) return '';
  var c = partCompensee(V);
  return '<span class="note" title="' + echapper(AIDE_MOUVEMENT) + '">Mouvement moyen des titres : <b>' + nb(V.mouvement_pct, 2) + ' %</b> ⓘ<br>' +
    'hausses +' + nb(V.hausses, 2) + ' € · baisses ' + (V.baisses >= 0.005 ? '−' : '') + nb(V.baisses, 2) + ' €' +
    (c === null ? '' : ' · compensé à ' + nb(c, 0) + ' %') + '</span>';
}

function sectionKpis(P) {
  var V = P.variation_jour;
  var avecCout = P.lignes.filter(function (l) { return !l.est_especes && !vide(l.pv_latente) && !vide(l.cout_total); });
  var pv = avecCout.reduce(function (s, l) { return s + l.pv_latente; }, 0);
  var cout = avecCout.reduce(function (s, l) { return s + l.cout_total; }, 0);
  var sansCout = P.lignes.filter(function (l) { return !l.est_especes && !vide(l.valeur) && vide(l.cout_total); }).length;
  var classes = (P.repartition_classes || []).filter(function (r) { return r.poids; });
  var parts = classes.map(function (r, i) { return { nom: r.nom, poids: r.poids, couleur: COULEURS_CLASSES[i % COULEURS_CLASSES.length] }; });

  return '<div class="kpis">' +
    '<div class="carte kpi"><span class="libelle">Valeur totale</span><span class="valeur">' + euros(P.valeur_totale, 2) + '</span>' +
      '<span class="sous" title="' + echapper(aideVariationJour(V, P.jour)) + '">' +
      pastille(V.pct) + ' ' + signeNd(V.euros, 2, ' €') + ' <span class="aide">aujourd\'hui</span></span>' +
      ligneMouvement(V) + ligneTresorerie(P) + '</div>' +
    '<div class="carte kpi" id="kpi-performance"><span class="libelle">Performance</span><span class="valeur"><span class="squelette-texte">…</span></span>' +
      '<span class="sous aide">Reconstitution de l\'historique…</span></div>' +
    '<div class="carte kpi"><span class="libelle">Gains / pertes latents</span>' +
      '<span class="valeur ' + (pv >= 0 ? 'positif' : 'negatif') + '">' + (avecCout.length ? signe(pv, 2, ' €').replace(/<[^>]+>/g, '') : 'n.d.') + '</span>' +
      '<span class="sous">' + (cout ? pastille(pv / cout * 100) + ' <span class="aide">sur ' + euros(cout, 0) + ' investis</span>' : '') + '</span>' +
      '<span class="note">Valeur − prix de revient (PRU), ' + avecCout.length + ' ligne(s)' +
      (sansCout ? ' · ' + sansCout + ' sans PRU, non comptée(s)' : '') + '</span></div>' +
    '<div class="carte kpi kpi-repartition">' + (parts.length ? donut(parts) : '') +
      '<div class="bloc" style="flex:1"><span class="libelle">Répartition par classe</span><div class="legende" style="margin-top:.4rem">' +
      parts.map(function (x) { return '<div><i style="background:' + x.couleur + '"></i><span>' + echapper(x.nom) + '</span><b>' + nb(x.poids, 1) + ' %</b></div>'; }).join('') +
      '</div></div></div>' +
  '</div>';
}

/* Performance de la période choisie, tirée de l'historique reconstitué (valeur et apports). */
function dessinerKpisHistorique(F) {
  var zp = q('#kpi-performance');
  if (!zp) return;
  if (!F) {
    zp.innerHTML = '<span class="libelle">Performance</span><span class="valeur">n.d.</span><span class="sous aide">' +
      echapper((etat.historiqueCapital && etat.historiqueCapital.raison) || 'Historique indisponible.') + '</span>';
    return;
  }
  var B = base100(F), twr = B ? B[B.length - 1] - 100 : null;
  F = vueVersements(F);
  var n = F.total.length, dernier = F.total[n - 1];
  var gain = (dernier - F.base.valeur) - (F.apports[n - 1] - F.base.apports);
  // Capital engagé : valeur à la veille de la période + apports nets de la période
  // (depuis le début : les apports nets, car rien n'était investi la veille).
  var engage = F.base.valeur + (F.apports[n - 1] - F.base.apports);
  var ratio = engage > 1e-9 ? gain / engage * 100 : null;
  var depuisDebut = F.base.valeur === 0 && F.base.apports === 0;
  // En grand : le TWR. Le rapport gain / apports trompe quand les espèces ne sont
  // pas suivies : un achat payé par une vente compte comme un nouvel apport.
  var p = PERIODES_CAPITAL.filter(function (x) { return x.cle === etat.periodeCapital; })[0];
  zp.innerHTML = '<span class="libelle" title="Rendement pondéré dans le temps : chaque jour, la variation des placements, ' +
      'chaînée ; les versements, retraits et réinvestissements n\'ont aucun effet. Il juge la qualité des placements.">Performance (TWR) · ' +
      echapper(p ? p.libelle.toLowerCase() : '') + '</span>' +
    '<span class="valeur ' + (vide(twr) || twr >= 0 ? 'positif' : 'negatif') + '">' + (vide(twr) ? 'n.d.' : (twr >= 0 ? '+' : '') + nb(twr, 2) + ' %') + '</span>' +
    '<span class="sous">' + signeNd(gain, 2, ' €') + ' <span class="aide" title="' + echapper(depuisDebut
      ? 'Gain en euros = valeur actuelle − apports nets = plus-values latentes + plus-values réalisées + dividendes − frais (détail : Patrimoine → Réconciliation du gain).'
      : 'Gain de la période en euros : variation de valeur − apports nets de la période.') + '">' +
      (depuisDebut ? 'au total (latent + réalisé + dividendes)' : 'sur la période') + ' ⓘ</span></span>' +
    '<span class="note" title="' + echapper(F.versementsReels
      ? 'Gain rapporté au capital engagé (valeur la veille de la période + versements réels de la période, espèces non investies comprises). ' +
        'C\'est le calcul des banques (« plus-value / montant investi ») : il dépend du moment des versements, contrairement au TWR.'
      : 'Gain rapporté au capital engagé. Sans dépôts saisis, chaque achat compte comme un apport et chaque vente comme un retrait.') + '">' +
      'Gain / capital engagé : ' + (vide(ratio) ? 'n.d.' : signe(ratio, 2)) + ' ⓘ</span>';
}

/* ===============================================================
   4. Évolution du patrimoine (valeur, performance, dividendes)
   =============================================================== */

async function chargerCapital(forcer) {
  try {
    etat.historiqueCapital = await appel('/api/patrimoine/historique' + (forcer ? '?forcer=1' : ''));
  } catch (e) {
    etat.historiqueCapital = { disponible: false, raison: 'Historique indisponible : ' + e.message };
    var z = q('#zone-capital');
    if (z) z.innerHTML = '<p class="message erreur">Historique indisponible : ' + echapper(e.message) + '</p>';
    dessinerKpisHistorique(null);
    var zc = q('#zone-compo');
    if (zc) zc.innerHTML = '<p class="message erreur">Historique indisponible : ' + echapper(e.message) + '</p>';
    return;
  }
  dessinerCapital();
  dessinerComposition();
  if (q('#zone-top10') && etat.ongletTdb === 'repartition') dessinerTop10();
  if (periodeFine()) chargerIntrajour(forcer);
}

/* Périodes à plusieurs points par jour : 1J (toutes les 10 min, dernière séance),
   1S (toutes les 2 h), 1M (3 instants par jour). */
function periodeFine(cle) {
  var p = PERIODES_CAPITAL.filter(function (x) { return x.cle === (cle || etat.periodeCapital); })[0];
  return !!(p && p.fine);
}

/* Courbe à plusieurs points par jour (patrimoine.historique_capital intrajour), si elle
   est chargée ; sinon les clôtures quotidiennes. */
function historiqueCourbe() {
  var I = (etat.historiquesIntrajour || {})[etat.periodeCapital];
  if (periodeFine() && etat.vueCapital !== 'dividendes' && I && I.disponible && I.dates.length > 2) return I;
  return etat.historiqueCapital;
}

/* Chargée quand une période fine est affichée ; relue toutes les 10 minutes. */
async function chargerIntrajour(forcer) {
  var cle = etat.periodeCapital;
  etat.historiquesIntrajour = etat.historiquesIntrajour || {};
  chargerIntrajour.enCours = chargerIntrajour.enCours || {};
  if (!periodeFine(cle) || chargerIntrajour.enCours[cle]) return;
  var I = etat.historiquesIntrajour[cle];
  if (!forcer && I && Date.now() - (I.lu_a || 0) < 10 * 60 * 1000) return;
  chargerIntrajour.enCours[cle] = true;
  try {
    var r = await appel('/api/patrimoine/historique-intrajour?finesse=' + cle + (forcer ? '&forcer=1' : ''));
    r.lu_a = Date.now();
    etat.historiquesIntrajour[cle] = r;
  } catch (e) { /* les clôtures quotidiennes restent affichées */ }
  finally { chargerIntrajour.enCours[cle] = false; }
  if (etat.periodeCapital === cle && q('#zone-capital')) dessinerCapital();
}

/* Libellé d'une date de la courbe : un instant intra-journalier porte son heure (locale). */
function libelleDate(d) {
  d = String(d);
  if (d.indexOf('T') < 0) return d;
  var t = new Date(d);      // jour ET heure locaux (23h50 UTC = 00h50 le lendemain à Paris)
  var jour = t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0');
  return dateCourte(jour) + ' ' + String(t.getHours()).padStart(2, '0') + 'h' + String(t.getMinutes()).padStart(2, '0');
}

/* Le dernier point de l'historique (cours de clôture du jour) est remplacé par la
   valorisation affichée par le tableau de bord : un seul instant de prix partout.
   L'indice base 100 du dernier jour est recalculé avec la même règle (apports retirés). */
function historiqueAligne() {
  var H = historiqueCourbe(), P = etat.patrimoine;
  if (!H || !H.disponible || !P || vide(P.valeur_totale)) return H;
  if (H.intrajour) {
    // Dernier point : la valorisation du moment (mêmes cours que le tableau de bord)
    var maintenant = new Date().toISOString().slice(0, 16) + 'Z', k = H.dates.length;
    // « 1J » un week-end : la séance de vendredi seule, sans le point du moment
    if (H.finesse === '1J' && maintenant >= H.fin_fenetre) return H;
    var B = { dates: H.dates.slice(), total: H.total.slice(), apports: H.apports.slice(), indice: H.indice ? H.indice.slice() : null,
              versements: H.versements ? H.versements.slice() : null, especes: H.especes ? H.especes.slice() : null,
              a_recevoir: (H.a_recevoir || []).slice() };
    if (maintenant > B.dates[k - 1]) {
      B.dates.push(maintenant); B.total.push(P.valeur_totale); B.apports.push(B.apports[k - 1]);
      if (B.versements) { B.versements.push(B.versements[k - 1]); B.especes.push(B.especes[k - 1]); B.a_recevoir.push(B.a_recevoir[k - 1] || 0); }
      if (B.indice) B.indice.push(!vide(B.indice[k - 1]) && B.total[k - 1] > 1e-9 ? B.indice[k - 1] * P.valeur_totale / B.total[k - 1] : null);
    }
    return Object.assign({}, H, B);
  }
  var m = /^(\d{2})\/(\d{2})\/(\d{4})/.exec(P.date || '');
  if (!m) return H;
  var jour = m[3] + '-' + m[2] + '-' + m[1], n = H.dates.length;
  if (H.dates[n - 1] > jour) return H;
  var A = { dates: H.dates.slice(), total: H.total.slice(), apports: H.apports.slice(), indice: H.indice ? H.indice.slice() : null,
            versements: H.versements ? H.versements.slice() : null, especes: H.especes ? H.especes.slice() : null,
            a_recevoir: (H.a_recevoir || []).slice(), apports_indice: (H.apports_indice || H.apports).slice() };
  if (A.dates[n - 1] < jour) {           // pas encore de point aujourd'hui : on l'ajoute
    A.dates.push(jour); A.total.push(A.total[n - 1]); A.apports.push(A.apports[n - 1]);
    A.apports_indice.push(A.apports_indice[n - 1]);
    if (A.versements) { A.versements.push(A.versements[n - 1]); A.especes.push(A.especes[n - 1]); A.a_recevoir.push(A.a_recevoir[n - 1] || 0); }
    if (A.indice) A.indice.push(A.indice[n - 1]);
    n++;
  }
  A.total[n - 1] = P.valeur_totale;
  if (A.indice && n > 1 && !vide(A.indice[n - 2]) && A.total[n - 2] > 1e-9) {
    var flux = A.apports_indice[n - 1] - A.apports_indice[n - 2];
    A.indice[n - 1] = A.indice[n - 2] * (P.valeur_totale - flux) / A.total[n - 2];
  }
  return Object.assign({}, H, A);
}

function fenetreCapital(H, cle) {
  var dates = H.dates, n = dates.length, debut = 0;
  var p = PERIODES_CAPITAL.filter(function (x) { return x.cle === cle; })[0];
  var fin = new Date(dates[n - 1]);
  var seuil = null;
  if (cle === 'YTD') seuil = dates[n - 1].slice(0, 4) + '-01-01';
  else if (H.intrajour && H.finesse === cle && H.debut_fenetre) seuil = H.debut_fenetre;
  else if (p && p.jours) seuil = new Date(fin.getTime() - p.jours * 864e5).toISOString().slice(0, 10);
  // « 1J » : le premier point EST la valeur à minuit, la référence de la journée
  if (seuil) { while (debut < n - 1 && (dates[debut] < seuil || (cle === '1J' && H.fin_fenetre && dates[debut] === seuil))) debut++; }
  // On commence au premier point où le patrimoine a une valeur
  while (debut < n - 1 && (H.total[debut] === null || H.total[debut] === undefined)) debut++;
  // Point de référence : la veille de la fenêtre. Au tout début de l'historique,
  // c'est « avant le premier apport » : valeur 0, apports 0, base 100 — ainsi
  // « depuis le début » donne exactement valeur actuelle − apports nets.
  var avant = debut - 1, base = { valeur: 0, apports: 0, indice: 100 };
  if (avant >= 0 && !vide(H.total[avant])) {
    base = { valeur: H.total[avant], apports: H.apports[avant], indice: H.indice ? H.indice[avant] : null };
  }
  // Vrais versements et espèces reconstituées (vue « Valeur et apports » et gain en euros)
  var T = null;
  if (H.versements && H.especes) {
    // Dividendes détachés pas encore encaissés : acquis, le cours a déjà baissé d'autant
    var dus = H.a_recevoir || [];
    var valeurReelle = H.total.map(function (v, i) { return vide(v) ? null : v + (H.especes[i] || 0) + (dus[i] || 0); });
    var baseT = { valeur: 0, apports: 0 };
    if (avant >= 0 && !vide(H.total[avant])) baseT = { valeur: valeurReelle[avant], apports: H.versements[avant] || 0 };
    T = { total: valeurReelle.slice(debut), apports: H.versements.slice(debut).map(function (v) { return v || 0; }),
          especes: H.especes.slice(debut), base: baseT, dus: dus[dus.length - 1] || 0 };
  }
  return {
    dates: dates.slice(debut), total: H.total.slice(debut), apports: H.apports.slice(debut),
    indice: H.indice ? H.indice.slice(debut) : null, base: base, tresorerie: T
  };
}

/* Fenêtre vue « argent réel » : valeur = titres + espèces non investies, apports = vrais
   versements (dépôts − retraits). Une vente suivie d'un achat n'y est pas un versement.
   Le gain est le même qu'avec la règle des apports (aux intérêts des espèces près). */
function vueVersements(F) {
  if (!F.tresorerie) return F;
  var T = F.tresorerie, e = T.especes;
  return Object.assign({}, F, { total: T.total, apports: T.apports, base: Object.assign({}, F.base, T.base),
    especes: e, especesFin: e[e.length - 1] || 0, dividendesDus: T.dus, versementsReels: true });
}

/* Performance pure de la fenêtre, base 100 au premier jour (TWR : apports sans effet). */
function base100(F) {
  if (!F.indice) return null;
  var ref = F.base && !vide(F.base.indice) ? F.base.indice : null;
  if (ref === null) {
    var i0 = F.indice.findIndex(function (v) { return !vide(v); });
    if (i0 < 0) return null;
    ref = F.indice[i0];
  }
  return F.indice.map(function (v) { return vide(v) ? null : v / ref * 100; });
}

function dessinerCapital() {
  var zone = q('#zone-capital'), H = historiqueAligne();
  if (!zone || !H) return;
  if (!H.disponible) {
    zone.innerHTML = '<p class="attente">' + echapper(H.raison || 'Historique indisponible.') + '</p>';
    dessinerKpisHistorique(null);
    return;
  }
  var F = fenetreCapital(H, etat.periodeCapital);
  if (F.dates.length < 2) { zone.innerHTML = '<p class="attente">Pas assez d\'historique sur cette période.</p>'; dessinerKpisHistorique(null); return; }
  dessinerKpisHistorique(F);
  if (etat.vueCapital === 'dividendes') { dessinerDividendes(F); return; }
  var Fi = F;                 // titres seuls : indice base 100 (TWR)
  F = vueVersements(F);       // valeur + espèces et vrais versements, si les dépôts sont saisis

  var dernier = F.total[F.total.length - 1];
  var apportsPeriode = F.apports[F.apports.length - 1] - F.base.apports;
  var variation = dernier - F.base.valeur, gain = variation - apportsPeriode;
  var vueGain = etat.vueCapital === 'gain', vueBase = etat.vueCapital === 'base100';
  var B = base100(Fi);
  if (vueBase && !B) {
    zone.innerHTML = '<p class="attente">Courbe base 100 indisponible : relancez le calcul de l\'historique (↻ Actualiser).</p>';
    return;
  }
  var R = B ? referenceBase100(Fi) : null, S = R ? etat.seriesReference[etat.referenceCapital] : null;
  var G = vueGain ? { dates: F.dates, total: F.total.map(function (v, i) { return vide(v) ? null : v - F.apports[i] - (F.base.valeur - F.base.apports); }), apports: null }
        : (vueBase ? { dates: F.dates, total: B, apports: R } : F);
  var titre = vueGain ? signe(gain, 2, ' €') : (vueBase ? signe(B[B.length - 1] - 100, 2, ' %') : euros(dernier, 2));
  var depuisDebut = F.base.valeur === 0 && F.base.apports === 0;
  var h = '<div class="entete-graphe"><div><span class="titre-graphe">' + titre + '</span> ' +
    '<span class="aide">' + (vueBase ? 'performance pure (TWR) ' : '') + 'du ' + echapper(libelleDate(F.dates[0])) + ' au ' + echapper(libelleDate(F.dates[F.dates.length - 1])) + '</span>' +
    selecteurReference() + comparaisonReference(B, R, S, !vueBase) + '</div>' +
    '</div>' +
    grapheCapital(Object.assign({}, G, { bandes: (F.versementsReels && !vueBase && !vueGain) ? bandesDecouvert(F.dates) : [] }),
                  vueBase ? '' : ' €', vueBase ? 1 : 0) +
    '<div class="legende-capital">' + (vueGain ? '<span class="cle-total">Gain cumulé hors apports</span>'
      : (vueBase ? '<span class="cle-total">Performance du capital, base 100 au ' + echapper(libelleDate(F.dates[0])) + ' (apports et retraits sans effet)</span>' +
                   (R ? '<span class="cle-apports">' + echapper(S.libelle) + ' (ETF ' + echapper(S.ticker) + ', dividendes réinvestis)</span>' : '')
                 : (F.versementsReels ? '<span class="cle-total">Valeur (titres + espèces non investies' + (F.dividendesDus > 0.005 ? ' + dividendes à recevoir ' + euros(F.dividendesDus, 2) : '') + ')</span><span class="cle-apports">Versements nets cumulés</span>'
                                      : '<span class="cle-total">Valeur</span><span class="cle-apports">Apports nets cumulés</span>'))) +
    '<span class="aide" id="lecture-capital">Survolez la courbe pour lire une date ; cliquez et glissez pour mesurer une période.</span></div>' +
    '<p class="aide">' + echapper(H.note) + (F.versementsReels && !vueBase ? ' ' + echapper(H.note_versements || '') : '') + ' Départ : ' + Object.keys(H.departs).map(function (c) {
      return echapper(c) + ' le ' + echapper(H.departs[c]); }).join(', ') + '. Calculé le ' + echapper(H.calcule_le || '') +
    (H.lacunes && H.lacunes.length ? ' · <span class="texte-orange">Cours manquants : ' + echapper(H.lacunes.join(', ')) + '</span>' : '') + '</p>' +
    (F.versementsReels && !vueBase ? '<div id="preuve-capital">' + panneauPreuve() + '</div>' : '');
  zone.innerHTML = h;
  if (q('#preuve-capital')) brancherAller(q('#preuve-capital'));
  brancherLectureCapital(F, vueGain ? G : null, vueBase ? B : null, R, S);
  // Clic glissé : performance hors versements (TWR) dans toutes les vues, et gain en euros
  selectionGraphe('capital', q('#conteneur-capital'), {
    contexte: etat.periodeCapital, points: F.dates, gauche: 70, droite: 12, haut: 14, bas: 26,
    mesurer: function (a, b) {
      var pct = variationEntre(B, a, b), connu = !vide(F.total[a]) && !vide(F.total[b]);
      var eur = connu ? F.total[b] - F.apports[b] - F.total[a] + F.apports[a] : null;
      function jour(d) { return String(d).indexOf('T') < 0 ? dateCourte(d) : libelleDate(d); }
      return { pct: pct, lignes: [echapper(jour(F.dates[a]) + ' → ' + jour(F.dates[b])),
        connu ? 'gain <i>' + (eur >= 0 ? '+' : '') + nb(eur, 2) + ' €</i>, hors versements' : 'hors versements',
        S ? ligneEcart(S.libelle, pct, variationEntre(R, a, b)) : ''] };
    }
  });
  qq('#ref-capital button').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.referenceCapital = b.dataset.ref;
      memoriser('referenceCapital', etat.referenceCapital || 'aucune');
      dessinerCapital();
    });
  });
}

/* ---------------------------------------------------------------
   Indice de référence (vue base 100) : un ETF capitalisant coté en
   euros (patrimoine.REFERENCES), dividendes réinvestis comme dans votre
   portefeuille. Même base 100, même veille que le capital.
   --------------------------------------------------------------- */
etat.referenceCapital = relire('referenceCapital') === 'aucune' ? '' : (relire('referenceCapital') || 'IWDA.AS');
etat.references = null;
etat.seriesReference = {};
etat.chargementReference = false;

/* Série de l'indice, partagée par le tableau de bord et les variations. Un échec (source
   muette ou saturée un moment) n'est jamais définitif : nouvel essai après une minute.
   Avant, la première erreur restait en mémoire jusqu'au redémarrage du logiciel : la
   comparaison disparaissait « jusqu'au lendemain ». Une série vide compte comme un échec. */
var DELAI_REESSAI_REFERENCE = 60000;

async function chargerSerieReference(ticker) {
  if (!etat.references) {
    try { etat.references = (await appel('/api/patrimoine/reference')).references; etat.echecReferences = 0; }
    catch (e) { etat.echecReferences = Date.now(); return false; }
  }
  var t = ticker === undefined ? etat.referenceCapital : ticker;
  if (t && !etat.seriesReference[t]) {
    try {
      var S = await appel('/api/patrimoine/reference?ticker=' + encodeURIComponent(t));
      etat.seriesReference[t] = (S.dates && S.dates.length) ? S : { erreur: 'la source a renvoyé une série vide', quand: Date.now() };
    } catch (e) { etat.seriesReference[t] = { erreur: e.message, quand: Date.now() }; }
  }
  return !(etat.seriesReference[t] || {}).erreur;
}

/* Faut-il (re)charger l'indice ? Oublie un échec de plus d'une minute. */
function referenceARetenter(ticker) {
  var t = ticker === undefined ? etat.referenceCapital : ticker, S = t ? etat.seriesReference[t] : null;
  if (S && S.erreur && Date.now() - (S.quand || 0) > DELAI_REESSAI_REFERENCE) { delete etat.seriesReference[t]; S = null; }
  if (!etat.references) return Date.now() - (etat.echecReferences || 0) > DELAI_REESSAI_REFERENCE;
  return !!t && !S;
}

async function chargerReference() {
  if (etat.chargementReference) return;
  etat.chargementReference = true;
  var ok = await chargerSerieReference();
  etat.chargementReference = false;
  dessinerCapital();
  if (!ok) setTimeout(function () { if (q('#zone-capital')) dessinerCapital(); }, DELAI_REESSAI_REFERENCE + 1000);
}

/* Dernière clôture connue à une date (recherche dichotomique). */
/* Instant intra-journalier : un indice n'a qu'une clôture par jour, connue le soir seulement. */
function jourConnuReference(d) {
  d = String(d);
  if (d.indexOf('T') < 0 || d.slice(11, 16) >= '21:45') return d.slice(0, 10);
  return new Date(new Date(d.slice(0, 10) + 'T12:00:00Z').getTime() - 864e5).toISOString().slice(0, 10);
}

function clotureAu(S, jour) {
  var a = 0, b = S.dates.length - 1, r = -1;
  while (a <= b) { var m = (a + b) >> 1; if (S.dates[m] <= jour) { r = m; a = m + 1; } else b = m - 1; }
  return r < 0 ? null : S.prix[r];
}

function referenceBase100(F) {
  var t = etat.referenceCapital;
  if (!t) return null;
  if (referenceARetenter()) { chargerReference(); return null; }
  var S = etat.seriesReference[t];
  if (!S || S.erreur || !S.dates || !S.dates.length) return null;
  var veille = new Date(new Date(String(F.dates[0]).slice(0, 10) + 'T12:00:00Z').getTime() - 864e5).toISOString().slice(0, 10);
  var ref = clotureAu(S, veille);
  if (!ref) return null;                       // l'ETF n'existait pas encore au début de la période
  return F.dates.map(function (d) { var c = clotureAu(S, jourConnuReference(d)); return c ? c / ref * 100 : null; });
}

var COURTS_REFERENCE = { 'IWDA.AS': 'MSCI World', 'IUSQ.DE': 'ACWI', 'SXR8.DE': 'S&P 500', 'SXRV.DE': 'Nasdaq-100',
                         'CSX5.AS': 'Stoxx 50', 'CACC.PA': 'CAC 40' };

function selecteurReference() {
  var liste = [{ ticker: '', libelle: 'aucun indice' }].concat(etat.references || []);
  return '<div class="choix-reference"><span class="aide">comparé à</span> <div class="segment petit" id="ref-capital" role="group" aria-label="Indice de référence">' +
    liste.map(function (r) {
      return '<button data-ref="' + echapper(r.ticker) + '" title="' + echapper(r.libelle) + '"' + (r.ticker === etat.referenceCapital ? ' class="actif"' : '') + '>' +
        echapper(r.ticker ? (COURTS_REFERENCE[r.ticker] || r.libelle) : 'Aucun') + '</button>';
    }).join('') + '</div></div>';
}

/* Graphiques agrandis : plus hauts (dessinés à cette hauteur, sans étirer le texte) et sur toute la largeur. */
etat.grandGraphe = relire('grandGraphe') === '1';

function hauteurGraphe(normale) { return etat.grandGraphe ? normale * 2 : normale; }

/* Hauteur affichée : imposée seulement en mode agrandi (sinon le CSS, adapté aux petits écrans). */
function styleHauteur(h) { return etat.grandGraphe ? ' style="height:' + h + 'px"' : ''; }

function boutonAgrandir() {
  return '<button class="bouton-icone bouton-agrandir" data-agrandir title="' + (etat.grandGraphe ? 'Réduire les graphiques' : 'Agrandir les graphiques') +
    '" aria-pressed="' + etat.grandGraphe + '">' + (etat.grandGraphe ? '⤡' : '⤢') + '</button>';
}

document.addEventListener('click', function (ev) {
  var b = ev.target.closest ? ev.target.closest('[data-agrandir]') : null;
  if (!b) return;
  etat.grandGraphe = !etat.grandGraphe;
  memoriser('grandGraphe', etat.grandGraphe ? '1' : '0');
  qq('[data-agrandir]').forEach(function (x) { x.outerHTML = boutonAgrandir(); });
  var c = q('#carte-capital');
  if (c) c.classList.toggle('carte-agrandie', etat.grandGraphe);
  placerEnveloppes();
  // Tous les graphiques de courbe affichés sont redessinés à la nouvelle hauteur
  if (q('#zone-capital')) dessinerCapital();
  if (q('#zone-compo')) dessinerComposition();
  if (q('#zone-vol-capital') && window.dessinerCourbesCapital) dessinerCourbesCapital();
  if (q('#zone-correlation-temps') && window.dessinerCorrelationTemps) dessinerCorrelationTemps();
  if (q('#ent-graphe-cours') && window.ENT && ENT.cours) dessinerCours();
  if (q('#zone-graphes') && etat.rapport) dessinerGraphes();
});

function comparaisonReference(B, R, S, avecVous) {
  var t = etat.referenceCapital, S2 = etat.seriesReference[t];
  if (!t) return '';
  if (S2 && S2.erreur) return ' <span class="aide texte-orange">indice momentanément indisponible (' + echapper(S2.erreur) + ') : nouvel essai automatique dans une minute</span>';
  if (!R) return S2 ? ' <span class="aide">l\'ETF de référence ne cotait pas encore au début de la période</span>' : ' <span class="aide">chargement de l\'indice…</span>';
  var n = B.length, p = B[n - 1] - 100, r = R[n - 1] - 100;
  if (vide(p) || vide(r)) return '';
  return ' <span class="comparaison-ref">' + (avecVous ? 'vous <b>' + signe(p, 2, ' %') + '</b> (TWR) · ' : '') +
    echapper(S.libelle) + ' <b>' + signe(r, 2, ' %') + '</b> · écart <b class="' +
    (p - r >= 0 ? 'positif' : 'negatif') + '">' + (p - r >= 0 ? '+' : '') + nb(p - r, 2) + ' pts</b></span>';
}

function grapheCapital(F, unite, decimales) {
  unite = unite === undefined ? ' €' : unite;
  var L = 1000, Ht = hauteurGraphe(250), haut = 14, bas = 26, gauche = 70, droite = 12;
  var valeurs = F.total.concat(F.apports || []).filter(function (x) { return x !== null && x !== undefined; });
  var min = Math.min.apply(null, valeurs), max = Math.max.apply(null, valeurs);
  var marge = (max - min) * 0.08 || 1; min -= marge; max += marge;
  var hauteur = Ht - haut - bas, largeur = L - gauche - droite, n = F.dates.length;
  function x(i) { return gauche + (i / (n - 1)) * largeur; }
  function y(v) { return haut + hauteur - ((v - min) / (max - min)) * hauteur; }
  function trace(serie) {
    return serie.map(function (v, i) { return v === null || v === undefined ? null : x(i).toFixed(1) + ',' + y(v).toFixed(1); })
                .filter(Boolean).join(' ');
  }
  var grille = '';
  [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
    var yy = haut + hauteur * f, val = max - (max - min) * f;
    grille += '<line x1="' + gauche + '" y1="' + yy.toFixed(1) + '" x2="' + (L - droite) + '" y2="' + yy.toFixed(1) +
      '" stroke="currentColor" stroke-opacity=".08"/><text x="' + (gauche - 6) + '" y="' + (yy + 3.5).toFixed(1) +
      '" text-anchor="end" font-size="12.5" fill="currentColor" opacity=".6">' + nb(val, decimales || 0) + unite + '</text>';
  });
  var axe = '', pas = Math.max(1, Math.floor(n / 6));
  var fin = String(F.dates[n - 1]), intra = fin.indexOf('T') >= 0;
  // Une seule journée (courbe « 1J ») : l'axe porte les heures (locales)
  var heures = intra && n > 2 && String(F.dates[1]).slice(0, 10) === fin.slice(0, 10);
  function etiquette(d) {
    d = String(d);
    if (heures && d.indexOf('T') >= 0) { var t = new Date(d); return String(t.getHours()).padStart(2, '0') + 'h' + String(t.getMinutes()).padStart(2, '0'); }
    return intra ? dateCourte(d.slice(0, 10)) : moisCourt(d);
  }
  for (var i = 0; i < n; i += pas) {
    axe += '<text x="' + x(i).toFixed(0) + '" y="' + (Ht - 8) + '" text-anchor="' + (i === 0 ? 'start' : 'middle') +
      '" font-size="12.5" fill="currentColor" opacity=".6">' + echapper(etiquette(F.dates[i])) + '</text>';
  }
  var pts = trace(F.total);
  // Périodes à découvert (dépôt manquant ou daté trop tard) : bande orange, valeur et versements décalés
  var bandes = (F.bandes || []).map(function (b) {
    return '<rect x="' + x(b.i0).toFixed(1) + '" y="' + haut + '" width="' + Math.max(x(b.i1) - x(b.i0), 2).toFixed(1) + '" height="' + hauteur +
      '" fill="var(--orange)" fill-opacity=".13"><title>' + echapper(b.titre) + '</title></rect>';
  }).join('');
  var aire = 'M' + x(0).toFixed(1) + ',' + (haut + hauteur) + ' L' + pts.split(' ').join(' L') + ' L' +
             x(n - 1).toFixed(1) + ',' + (haut + hauteur) + ' Z';
  var dernier = F.total[n - 1];
  return '<div class="conteneur-graphe" id="conteneur-capital"><svg class="graphique graphique-capital" viewBox="0 0 ' + L + ' ' + Ht +
    '" preserveAspectRatio="none" role="img" aria-label="Évolution du patrimoine"' + styleHauteur(Ht + 10) + '>' + bandes + grille +
    '<path d="' + aire + '" fill="var(--accent)" fill-opacity=".10"/>' +
    (F.apports ? '<polyline points="' + trace(F.apports) + '" fill="none" stroke="var(--texte-doux)" stroke-width="1.5" stroke-dasharray="5 4" vector-effect="non-scaling-stroke"/>' : '') +
    '<polyline points="' + pts + '" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>' +
    (vide(dernier) ? '' : '<circle cx="' + x(n - 1).toFixed(1) + '" cy="' + y(dernier).toFixed(1) + '" r="4" fill="var(--accent)" vector-effect="non-scaling-stroke"/>') +
    '<line id="curseur-capital" x1="0" y1="' + haut + '" x2="0" y2="' + (haut + hauteur) + '" stroke="currentColor" stroke-opacity="0" vector-effect="non-scaling-stroke"/>' +
    axe + '</svg></div>';
}

var MOIS_COURTS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
function moisCourt(d) { return MOIS_COURTS[+d.slice(5, 7) - 1] + ' ' + d.slice(0, 4); }
function dateCourte(d) { d = String(d); return +d.slice(8, 10) + ' ' + MOIS_COURTS[+d.slice(5, 7) - 1] + ' ' + d.slice(0, 4); }

function brancherLectureCapital(F, G, B, R, S) {
  var boite = q('#conteneur-capital'), lecture = q('#lecture-capital'), curseur = q('#curseur-capital');
  if (!boite) return;
  function lire(ev) {
    var r = boite.getBoundingClientRect();
    var px = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) / r.width * 1000;
    var i = Math.round((px - 70) / (1000 - 82) * (F.dates.length - 1));
    i = Math.max(0, Math.min(F.dates.length - 1, i));
    var xx = 70 + (i / (F.dates.length - 1)) * (1000 - 82);
    curseur.setAttribute('x1', xx); curseur.setAttribute('x2', xx); curseur.setAttribute('stroke-opacity', '.4');
    var gainLu = G ? G.total[i] : F.total[i] - F.apports[i];
    bulleGraphe(boite, ev, '<b>' + echapper(libelleDate(F.dates[i])) + '</b>' +
      (B ? ' · Performance <b>' + signeNd(B[i] - 100, 2) + '</b>' : '') +
      (R && !vide(R[i]) ? ' · ' + echapper(S.libelle) + ' <b>' + signeNd(R[i] - 100, 2) + '</b>' : '') +
      ' · Valeur <b>' + euros(F.total[i], 2) + '</b>' +
      (F.versementsReels && F.especes[i] ? ' · dont espèces ' + euros(F.especes[i], 2) : '') +
      (F.versementsReels ? ' · Versements ' : ' · Apports ') + euros(F.apports[i], 2) +
      ' · ' + (G ? 'Gain sur la période ' : 'Gain ') + '<b class="' + (gainLu >= 0 ? 'positif' : 'negatif') + '">' + signeNd(gainLu, 2, ' €') + '</b>');
  }
  boite.addEventListener('mousemove', lire);
  boite.addEventListener('touchmove', lire, { passive: true });
}

/* Dividendes encaissés, par mois, d'après les transactions importées (montant × change). */
async function dessinerDividendes(F) {
  var zone = q('#zone-capital');
  var T = await transactionsTdb();
  if (etat.vueCapital !== 'dividendes' || !q('#zone-capital')) return;
  if (!T) { zone.innerHTML = '<p class="message erreur">Transactions indisponibles.</p>'; return; }
  var debut = F.dates[0], mois = {}, sansChange = 0;
  T.filter(function (t) { return t.type === 'DIVIDENDE' && t.date >= debut && !vide(t.montant); }).forEach(function (t) {
    var taux = t.devise === 'EUR' ? 1 : t.taux_change;
    if (vide(taux)) { sansChange++; return; }
    var m = t.date.slice(0, 7);
    mois[m] = (mois[m] || 0) + t.montant * taux;
  });
  // Tous les mois de la période, même sans dividende
  // (compté en entiers : passer par Date/toISOString décale d'un mois selon le fuseau)
  var liste = [], a = +debut.slice(0, 4), m = +debut.slice(5, 7), fin = F.dates[F.dates.length - 1].slice(0, 7);
  while (liste.length < 400) {
    var cle = a + '-' + (m < 10 ? '0' : '') + m;
    liste.push({ mois: cle, montant: mois[cle] || 0 });
    if (cle >= fin) break;
    if (++m > 12) { m = 1; a++; }
  }
  var total = liste.reduce(function (s, x) { return s + x.montant; }, 0);
  if (!total) {
    zone.innerHTML = '<p class="attente">Aucun dividende enregistré sur la période (seuls les comptes suivis en transactions en contiennent).</p>';
    return;
  }
  var L = 1000, Ht = hauteurGraphe(250), haut = 14, bas = 26, gauche = 58, droite = 12, hauteur = Ht - haut - bas;
  var max = Math.max.apply(null, liste.map(function (x) { return x.montant; })) || 1;
  var larg = (L - gauche - droite) / liste.length, h = '';
  [0, 0.5, 1].forEach(function (f) {
    var yy = haut + hauteur * f;
    h += '<line x1="' + gauche + '" y1="' + yy + '" x2="' + (L - droite) + '" y2="' + yy + '" stroke="currentColor" stroke-opacity=".08"/>' +
      '<text x="' + (gauche - 6) + '" y="' + (yy + 3.5) + '" text-anchor="end" font-size="12.5" fill="currentColor" opacity=".6">' + nb(max * (1 - f), 0) + ' €</text>';
  });
  var pas = Math.max(1, Math.ceil(liste.length / 8));
  liste.forEach(function (x, i) {
    var hh = x.montant / max * hauteur, x0 = gauche + i * larg;
    if (hh > 0) h += '<rect x="' + (x0 + larg * 0.18).toFixed(1) + '" y="' + (haut + hauteur - hh).toFixed(1) + '" width="' + (larg * 0.64).toFixed(1) +
      '" height="' + hh.toFixed(1) + '" rx="2" fill="var(--vert)" fill-opacity=".75"><title>' + echapper(moisCourt(x.mois + '-01')) + ' : ' + nb(x.montant, 2) + ' €</title></rect>';
    if (i % pas === 0) h += '<text x="' + (x0 + larg / 2).toFixed(0) + '" y="' + (Ht - 8) + '" text-anchor="middle" font-size="12.5" fill="currentColor" opacity=".6">' + echapper(moisCourt(x.mois + '-01')) + '</text>';
  });
  zone.innerHTML = '<div class="entete-graphe"><div><span class="titre-graphe">' + euros(total, 2) + '</span> <span class="aide">de dividendes encaissés du ' +
    echapper(debut) + ' au ' + echapper(F.dates[F.dates.length - 1]) + '</span></div></div>' +
    '<svg class="graphique graphique-capital" viewBox="0 0 ' + L + ' ' + Ht + '" preserveAspectRatio="none" role="img" aria-label="Dividendes par mois"' + styleHauteur(Ht + 10) + '>' + h + '</svg>' +
    '<p class="aide">Montants nets des transactions de type dividende importées, convertis au change de chaque opération.' +
    (sansChange ? ' ' + sansChange + ' dividende(s) en devise sans taux de change, non compté(s).' : '') +
    ' Les comptes suivis en « positions » n\'ont pas d\'historique de dividendes.</p>';
}

/* ===============================================================
   5. Enveloppes (variation du jour) ; transactions pour les dividendes
   =============================================================== */

async function transactionsTdb() {
  if (!etat.transactionsTdb) {
    try { etat.transactionsTdb = (await appel('/api/transactions')).transactions; }
    catch (e) { return null; }
  }
  return etat.transactionsTdb;
}

/* Variation du jour de chaque enveloppe (et du total), avec sa performance (TWR / XIRR). */
/* Enveloppe vidée (plus aucun titre ni espèce) : on propose de la clôturer (son passé reste
   dans l'historique et la performance) ou de la supprimer. « Plus tard » ne la repropose
   plus sur cet ordinateur ; le choix reste possible dans la gestion des enveloppes. */
function carteEnveloppesVides(P) {
  var vides = (P.enveloppes || []).filter(function (e) { return e.vide && !e.cloturee && relire('enveloppeVidePlusTard.' + e.code) !== '1'; });
  if (!vides.length) return '';
  return '<div class="carte alerte" id="carte-enveloppes-vides">' + vides.map(function (e) {
    return '<div class="titre-carte"><div><h2>L\'enveloppe ' + echapper(e.code) + ' est vide</h2>' +
      '<p class="aide">Plus aucun titre ni trésorerie. Elle a pourtant participé à votre performance : ' +
      '<b>la clôturer</b> garde ses transactions, donc son passé dans l\'historique du capital, le TWR et les variations, ' +
      'et la range dans « Enveloppes clôturées ». <b>La supprimer</b> efface aussi ce passé.</p></div></div>' +
      '<div class="barre-boutons"><button class="bouton principal" data-env-cloturer="' + e.id + '" data-code="' + echapper(e.code) + '">Clôturer et garder l\'historique</button>' +
      '<button class="bouton fantome danger" data-env-supprimer="' + e.id + '" data-code="' + echapper(e.code) + '">Supprimer</button>' +
      '<button class="bouton fantome" data-env-plus-tard="' + echapper(e.code) + '">Plus tard</button></div>';
  }).join('') + '</div>';
}

document.addEventListener('click', function (ev) {
  var b = ev.target.closest ? ev.target.closest('[data-env-cloturer],[data-env-supprimer],[data-env-plus-tard]') : null;
  if (!b) return;
  if (b.dataset.envCloturer) cloturerEnveloppe(b.dataset.envCloturer, b.dataset.code);
  else if (b.dataset.envSupprimer) supprimerEnveloppe(b.dataset.envSupprimer, b.dataset.code);
  else {
    memoriser('enveloppeVidePlusTard.' + b.dataset.envPlusTard, '1');
    var c = q('#carte-enveloppes-vides');
    if (c) c.remove();
    notifier('Vous pourrez la clôturer ou la supprimer plus tard dans Patrimoine → Positions et transactions.', 'succes');
  }
});

function carteEnveloppes(P) {
  var env = P.enveloppes.filter(function (e) { return e.nombre_lignes || e.valeur; });
  var V = P.variation_jour;
  return '<div class="carte"><div class="titre-carte"><h2>Variation des enveloppes</h2><span class="aide">aujourd\'hui</span></div>' +
    (env.length ? '<ul class="liste-tdb liste-enveloppes">' + env.map(function (e) {
      var v = e.variation_jour || {};
      return '<li class="enveloppe-cliquable" data-ouvrir-enveloppe="' + echapper(e.code) + '" title="Ouvrir l\'enveloppe ' + echapper(e.code) + ' (Patrimoine)"><span>' + pastilleEnveloppe(e) + '</span><span><span class="nom">' + echapper(e.code) + ' ' + badgeMode(e.mode) + '</span>' +
        '<span class="sous">' + (e.courtier_nom ? echapper(e.courtier_nom) + ' · ' : '') + euros(e.valeur, 2) + ' · ' + pctNd(e.poids, 1) + ' du patrimoine</span></span>' +
        '<span class="droite">' + pastille(v.pct) + '<small class="' + (vide(v.euros) ? '' : (v.euros >= 0 ? 'positif' : 'negatif')) + '">' +
        (vide(v.euros) ? 'n.d.' : (v.euros > 0 ? '+' : '') + nb(v.euros, 2) + ' €') + '</small></span>' +
        '<span class="perf-enveloppe">' + blocPerformance(e) + '</span></li>';
    }).join('') + '</ul>' : '<p class="attente">Aucune enveloppe.</p>') +
    '<div class="pied-positions"><span>Total patrimoine</span><span>' + pastille(V.pct) + ' ' + signeNd(V.euros, 2, ' €') + '</span></div>' +
    '<p class="aide" style="margin:.5rem 0 0">De minuit à 23 h 59 (Paris), change compris, achats et ventes du jour neutralisés. Transactions : ' +
    '<a href="#" data-aller="positions">Patrimoine → Positions et transactions</a>.</p></div>';
}

/* ===============================================================
   6. Positions (filtrables par enveloppe, avec courbe d'un an)
   =============================================================== */

function cartePositions(P) {
  var env = P.enveloppes.filter(function (e) { return P.lignes.some(function (l) { return l.compte === e.code; }); });
  if (etat.filtrePositions !== 'TOUS' && !env.some(function (e) { return e.code === etat.filtrePositions; })) etat.filtrePositions = 'TOUS';
  return '<div class="titre-carte"><h2>Positions</h2><button class="lien-action" data-aller="enveloppes">Par enveloppe →</button></div>' +
    '<div class="positions-outils"><div class="segment">' + [{ code: 'TOUS', libelle: 'Tous' }].concat(env.map(function (e) { return { code: e.code, libelle: e.code }; })).map(function (x) {
      return '<button data-filtre-positions="' + echapper(x.code) + '"' + (x.code === etat.filtrePositions ? ' class="actif"' : '') + '>' + echapper(x.libelle) + '</button>';
    }).join('') + '</div>' +
    '<input type="search" id="recherche-positions" placeholder="Rechercher un titre…" value="' + echapper(etat.textePositions) + '" aria-label="Rechercher un titre"></div>' +
    '<div id="tableau-positions">' + tableauPositions(P) + '</div>';
}

function lignesPositions(P) {
  var texte = (etat.textePositions || '').trim().toLowerCase();
  return P.lignes.filter(function (l) {
    if (etat.filtrePositions !== 'TOUS' && l.compte !== etat.filtrePositions) return false;
    return !texte || (l.nom || '').toLowerCase().indexOf(texte) >= 0 || (l.ticker || '').toLowerCase().indexOf(texte) >= 0;
  });
}

function tableauPositions(P) {
  var lignes = lignesPositions(P), tous = etat.filtrePositions === 'TOUS';
  var precedent = etat.idTableauPositions && TABLEAUX[etat.idTableauPositions] ? TABLEAUX[etat.idTableauPositions].tri : null;
  var col = [
    { cle: 'nom', titre: 'Titre', rendu: function (l) {
        return '<span class="cellule-titre"' + (l.est_especes ? '' : ' data-societe-ligne="' + echapper(l.ticker) + '"') + '>' +
          (l.est_especes ? '<span class="monogramme" style="background:var(--texte-faible)">€</span>' : monogramme(l.ticker)) +
          '<span><span class="nom" title="' + echapper(l.nom + (l.ticker ? ' — ' + l.ticker : '') + ' · ' + l.compte) + '">' + echapper(l.nom) + '</span></span>' +
          (l.est_especes ? '' : ' <button class="bouton-note petit' + (l.a_une_note ? ' rempli' : '') + '" data-note="' +
            echapper(l.ticker) + '" data-nom="' + echapper(l.nom) + '" title="Thèse et détails (pays, objectifs de cours…)">📝</button>' +
            marqueObjectifs(l)) + '</span>'; } },
    { cle: 'quantite', titre: 'Qté', num: true, rendu: function (l) { return l.est_especes ? '—' : quantite(l.quantite); } },
    { cle: 'prix', titre: 'Prix', num: true, rendu: function (l) {
        if (l.est_especes) return '—';
        if (vide(l.prix)) return nd(infoCours(l));
        return '<span title="' + echapper(infoCours(l)) + '"' + (l.cours_perime || l.prix_estime ? ' class="perime"' : '') + attributCours(l.ticker, l.prix) + '>' +
          nb(l.prix, l.prix < 1 ? 4 : 2) + ' ' + echapper(l.devise || '') + (l.prix_estime ? ' *' : '') + '</span>'; } },
    { cle: 'variation_jour_pct', titre: 'Var. séance', num: true, tri: variationSeance,
      aide: 'Variation de la dernière séance. Point vert : place ouverte. Grisée : séance passée, non comptée dans la variation du jour',
      rendu: function (l) { return l.est_especes ? '—' : celluleVariation(l); } },
    { cle: 'pv_latente_pct', titre: 'Var. totale', num: true, aide: 'Plus-value latente depuis le prix de revient (PRU)',
      rendu: function (l) { return l.est_especes ? '—' : (vide(l.pv_latente_pct) ? nd('Prix de revient inconnu') :
        '<span class="var-totale ' + (l.pv_latente_pct >= 0 ? 'hausse' : 'baisse') + '"><b>' + (l.pv_latente_pct >= 0 ? '+' : '') + nb(l.pv_latente_pct, 1) + ' %</b>' +
        (vide(l.pv_latente) ? '' : '<small>' + (l.pv_latente >= 0 ? '+' : '') + nb(l.pv_latente, 0) + ' €</small>') + '</span>'); } },
    { cle: tous ? 'poids_global' : 'poids_compte', titre: tous ? 'Poids' : 'Poids env.', num: true,
      aide: tous ? 'Poids dans le capital' : 'Poids dans l\'enveloppe', rendu: function (l) { return pctNd(tous ? l.poids_global : l.poids_compte, 1); } },
    { cle: 'courbe', titre: '1 an', num: true, aide: 'Clôtures ajustées des dividendes, 365 derniers jours (Yahoo)',
      tri: function (l) { var c = etat.courbesTdb[l.ticker]; return c ? c.variation_pct : null; },
      rendu: function (l) {
        var c = etat.courbesTdb[l.ticker];
        if (l.est_especes) return '';
        if (!c) return etat.courbesChargees ? '<span class="aide">n.d.</span>' : '<span class="aide">…</span>';
        return '<span title="' + echapper(c.dates[0] + ' → ' + c.dates[c.dates.length - 1] + ' : ' + (c.variation_pct >= 0 ? '+' : '') + nb(c.variation_pct, 1) + ' %') + '">' +
          sparkline(c.prix, 'spark-ligne', false) + '</span>'; } }
  ];
  var total = lignes.reduce(function (s, l) { return s + (l.valeur || 0); }, 0);
  var html = lignes.length ? tableauTriable(col, lignes, precedent || { cle: tous ? 'poids_global' : 'poids_compte', sens: -1 }, 'compact petit table-positions')
    : '<p class="attente">Aucune position ne correspond.</p>';
  etat.idTableauPositions = 'tbl' + compteurTableau;
  return html + '<div class="pied-positions"><span>Total ' + (tous ? 'positions' : echapper(etat.filtrePositions)) + ' · ' + lignes.length + ' ligne(s)</span>' +
    '<span>' + euros(total, 2) + ' <span class="aide">' + (P.valeur_totale ? pctNd(total / P.valeur_totale * 100, 1) + ' du patrimoine' : '') + '</span></span></div>';
}

function redessinerPositions(garderFocus) {
  var P = etat.patrimoine, carte = q('#carte-positions');
  if (!P || !carte) return;
  if (garderFocus) { q('#tableau-positions').innerHTML = tableauPositions(P); return; }
  carte.innerHTML = cartePositions(P);
  brancherAller(carte);
  dessinerLateral(P);
}

async function chargerCourbesTdb(P) {
  var tickers = P.lignes.filter(function (l) { return !l.est_especes && l.ticker && !l.prix_estime; }).map(function (l) { return l.ticker; });
  etat.courbesChargees = false;
  try {
    var r = await appel('/api/patrimoine/courbes?tickers=' + encodeURIComponent(Array.from(new Set(tickers)).join(',')));
    etat.courbesTdb = r.courbes;
  } catch (e) { etat.courbesTdb = {}; }
  etat.courbesChargees = true;
  if (q('#tableau-positions')) q('#tableau-positions').innerHTML = tableauPositions(etat.patrimoine);
}

/* ===============================================================
   7. Indicateurs du portefeuille, top / flop, marchés
   =============================================================== */

function carteIndicateurs(P) {
  var S = P.stock_picking || {}, pe = S.per || {}, C = P.concentration || {};
  function ligne(nom, valeur, detail) {
    return '<li><span class="nom">' + nom + '</span><span class="valeur">' + valeur + '</span><span class="detail">' + detail + '</span></li>';
  }
  return '<div class="carte"><div class="titre-carte"><h2>Indicateurs du portefeuille</h2></div><ul class="indicateurs-tdb">' +
    ligne('P/E de la poche actions', vide(pe.valeur) ? nd() : nb(pe.valeur, 1),
      'Moyenne harmonique pondérée, 12 derniers mois · ' + (vide(pe.couverture) ? '' : pctNd(pe.couverture, 0) + ' de la poche couverte') +
      (S.nombre ? ' · ' + S.nombre + ' actions, ' + pctNd(S.poids, 1) + ' du capital' : '')) +
    ligne('P/E médian des actions', vide(pe.mediane) ? nd() : nb(pe.mediane, 1), 'Actions au P/E significatif (bénéfices positifs)') +
    ligne('Bêta du portefeuille', P.beta && !vide(P.beta.valeur) ? nb(P.beta.valeur, 2) : nd(),
      'Moyenne pondérée des bêtas Yahoo' + (P.beta && !vide(P.beta.couverture) ? ' · ' + pctNd(P.beta.couverture, 0) + ' du capital couvert' : '')) +
    ligne('Concentration', vide(C.equivalent_lignes) ? nd() : nb(C.equivalent_lignes, 1) + ' lignes',
      'Nombre équivalent de lignes de même poids (inverse de l\'indice de Herfindahl)') +
    ligne('Rendement du dividende estimé', vide(P.rendement_estime) ? nd() : nb(P.rendement_estime, 2) + ' %',
      vide(P.dividendes_annuels_estimes) ? 'Dividendes des 12 derniers mois (Yahoo)' : euros(P.dividendes_annuels_estimes, 0) + ' par an au rythme des 12 derniers mois (Yahoo)') +
    '</ul><p class="aide" style="margin:.5rem 0 0">Ratios par société (dette nette / EBITDA, dette / FCF…) : page <a href="#" data-page-aller="entreprises">Entreprises</a>.</p></div>';
}

function carteTopFlop(P) {
  var parTicker = {};
  P.lignes.forEach(function (l) {
    if (l.est_especes || vide(l.variation_jour_pct)) return;
    var o = parTicker[l.ticker] || (parTicker[l.ticker] = { nom: l.nom, ticker: l.ticker, pct: l.variation_jour_pct, eur: 0 });
    o.eur += l.variation_jour_eur || 0;
  });
  var liste = Object.keys(parTicker).map(function (k) { return parTicker[k]; });
  var hausses = liste.filter(function (x) { return x.pct > 0; }).sort(function (a, b) { return b.pct - a.pct; }).slice(0, 5);
  var baisses = liste.filter(function (x) { return x.pct < 0; }).sort(function (a, b) { return a.pct - b.pct; }).slice(0, 5);
  function bloc(titre, items, classe) {
    return '<div><h3>' + titre + '</h3>' + (items.length ? '<ol>' + items.map(function (x) {
      return '<li><span title="' + echapper(x.ticker + ' · ' + (x.eur >= 0 ? '+' : '') + nb(x.eur, 2) + ' € sur votre patrimoine') + '">' + echapper(x.nom) + '</span>' +
        '<b class="' + classe + '">' + (x.pct > 0 ? '+' : '') + nb(x.pct, 2) + ' %</b></li>';
    }).join('') + '</ol>' : '<p class="aide">Aucune.</p>') + '</div>';
  }
  var nbH = liste.filter(function (x) { return x.pct > 0; }).length, nbB = liste.filter(function (x) { return x.pct < 0; }).length;
  return '<div class="carte"><div class="titre-carte"><h2>Top / Flop du jour</h2><span class="aide">' + nbH + ' en hausse · ' + nbB + ' en baisse</span></div>' +
    '<div class="top-flop">' + bloc('Plus fortes hausses', hausses, 'positif') + bloc('Plus fortes baisses', baisses, 'negatif') + '</div></div>';
}

async function chargerMarchesTdb(silencieux) {
  var zone;
  try {
    var d = await appel('/api/marches');
    zone = q('#tdb-marches');
    if (!zone) return;
    var avant = relevesCours(zone);
    zone.innerHTML = d.indices.length ? '<ul class="liste-tdb">' + d.indices.map(function (i) {
      return '<li>' + monogramme(i.ticker) + '<span><span class="nom" title="' + echapper(i.ticker +
        (i.heure_cotation ? ' · ' + dateHeure(i.heure_cotation) : '')) + '">' + echapper(i.nom) + '</span></span>' +
        '<span class="droite"><span' + attributCours(i.ticker, i.prix) + '>' + (vide(i.prix) ? nd() : nb(i.prix, decimalesCours(i.ticker, i.prix)) + ' ' + echapper(i.devise || '')) + '</span>' +
        '<small>' + pastille(i.variation_jour_pct) + '</small></span></li>';
    }).join('') + '</ul><p class="aide" style="margin:.5rem 0 0">' + echapper(d.source) + ' · liste modifiable dans Imports → Accès mobile.</p>'
      : '<p class="attente">Aucun indice suivi.</p>';
    flasherCours(zone, avant);
  } catch (e) {
    zone = q('#tdb-marches');
    if (zone && !silencieux) zone.innerHTML = '<p class="message erreur">Marchés indisponibles : ' + echapper(e.message) + '</p>';
  }
}

/* ===============================================================
   7 bis. Actualisation automatique (cours différés, toutes les 15 s)
   ---------------------------------------------------------------
   Tant que la fenêtre est visible et le tableau de bord affiché, le
   patrimoine est revalorisé avec des cotations de moins de 12 s (un
   seul appel groupé à Yahoo), puis chaque zone chiffrée est remplacée
   sur place : tri, recherche, filtre et défilement sont conservés. Un
   prix qui change clignote. Les changes gardent leur cache de 30 min.
   =============================================================== */

etat.actualisationTdb = { enCours: false, pause: 0 };

async function actualiserTableauBord() {
  var A = etat.actualisationTdb, zone = q('#tdb-contenu');
  if (A.enCours || !etat.patrimoine || !etat.patrimoine.lignes.length || !q('#tdb-kpis')) return;
  if (A.pause > 0) { A.pause--; return; }          // après une erreur : on espace les appels
  A.enCours = true;
  try {
    var P = await appel('/api/patrimoine?frais=1');
    var memesLignes = P.lignes.map(function (l) { return l.compte + l.ticker; }).join() ===
                      etat.patrimoine.lignes.map(function (l) { return l.compte + l.ticker; }).join();
    if (!memesLignes || !q('#tdb-kpis')) {          // import, saisie… : on redessine tout
      etat.patrimoine = P;
      dessinerTableauBord();
      return;
    }
    var avant = relevesCours(zone);
    etat.patrimoine = P;
    q('#tdb-kpis').innerHTML = sectionKpis(P);
    q('#tdb-enveloppes').innerHTML = carteEnveloppes(P);
    q('#tdb-topflop').innerHTML = carteTopFlop(P);
    brancherAller(q('#tdb-enveloppes'));
    var date = q('#tdb-date span:last-child');
    if (date) date.textContent = P.date;
    redessinerPositions(true);
    dessinerLateral(P);
    if (etat.historiqueCapital) { dessinerCapital(); dessinerComposition(); }   // sinon : encore en calcul
    if (periodeFine()) chargerIntrajour();                                     // relue toutes les 10 min
    flasherCours(zone, avant);
    var entete = q('#etat-entete');
    if (entete && !vide(P.valeur_totale)) entete.textContent = 'Patrimoine ' + nb(P.valeur_totale, 2) + ' € · ' + P.date;
  } catch (e) {
    A.pause = 3;                                     // Yahoo injoignable ou limite atteinte : 1 min de répit
  } finally {
    A.enCours = false;
  }
}

setInterval(function () {
  if (document.hidden || etat.pageActive !== 'tableau') return;
  actualiserTableauBord();
}, ACTUALISATION_COURS);

/* ===============================================================
   8. Corrélations entre tous les actifs
   =============================================================== */

async function chargerCorrelations(forcer) {
  try {
    etat.correlationsActifs = await appel('/api/patrimoine/correlations' + (forcer ? '?forcer=1' : ''));
  } catch (e) {
    var z = q('#zone-correlation');
    if (z) z.innerHTML = '<p class="message erreur">Corrélations indisponibles : ' + echapper(e.message) + '</p>';
    return;
  }
  dessinerCorrelations();
}

/* Une période où aucune paire n'a assez de séances communes n'a rien à montrer. */
function periodeCalculable(m) { return m.matrice.length > 1 && m.correlation_moyenne !== null; }

function dessinerCorrelations() {
  var C = etat.correlationsActifs, zone = q('#zone-correlation'), barre = q('#periodes-correlation');
  if (!C || !zone) return;
  var utiles = C.matrices.filter(periodeCalculable);
  var ecartees = C.matrices.filter(function (m) { return !periodeCalculable(m); });
  if (!utiles.length) {
    barre.innerHTML = '';
    zone.innerHTML = '<p class="attente">Pas assez d\'historique de cours commun pour calculer une corrélation.</p>';
    return;
  }
  var choisie = utiles.filter(function (m) { return m.periode === etat.periodeCorrelation; })[0] || utiles[Math.min(2, utiles.length - 1)];
  barre.innerHTML = utiles.map(function (m) {
    return '<button class="bouton-periode' + (m === choisie ? ' actif' : '') + '" data-periode="' + echapper(m.periode) + '">' +
      echapper(m.periode) + '</button>';
  }).join('');
  qq('#periodes-correlation button').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.periodeCorrelation = b.dataset.periode;
      memoriser('periodeCorrelation', b.dataset.periode);
      dessinerCorrelations();
    });
  });

  // Ordre : du plus gros poids au plus petit
  var c = choisie, n = c.tickers.length;
  var ordre = c.tickers.map(function (t, i) { return i; }).sort(function (a, b) {
    return (C.poids[c.tickers[b]] || 0) - (C.poids[c.tickers[a]] || 0);
  });
  function nom(t) { return c.noms[t] || t; }
  function court(t) { var s = nom(t); return s.length > 16 ? s.slice(0, 15) + '…' : s; }

  var h = '<div class="defilement"><table class="matrice matrice-compacte"><thead><tr><th></th>';
  ordre.forEach(function (b) { var t = c.tickers[b]; h += '<th class="entete-verticale" title="' + echapper(nom(t)) + '"><span>' + echapper(court(t)) + '</span></th>'; });
  h += '</tr></thead><tbody>';
  ordre.forEach(function (a) {
    var ta = c.tickers[a];
    h += '<tr><th class="coin" title="' + echapper(ta + ' · ' + (C.comptes[ta] || []).join(', ') + ' · ' + pctNd(C.poids[ta], 1) + ' du capital') + '">' +
      echapper(court(ta)) + '</th>';
    ordre.forEach(function (b) {
      var tb = c.tickers[b], v = c.matrice[a][b], k = c.chevauchement[a][b];
      if (a === b) { h += '<td class="cellule diagonale"></td>'; return; }
      if (v === null) {
        h += '<td class="cellule cellule-vide" title="' + echapper(nom(ta) + ' / ' + nom(tb)) + ' : seulement ' + nb(k, 0) +
          ' séances communes (seuil ' + c.seuil_seances + ')">—</td>';
      } else {
        h += '<td class="cellule" style="background:' + couleurCorrelation(v) + '" title="' + echapper(nom(ta) + ' / ' + nom(tb)) +
          ' : ' + nb(v, 2) + ' sur ' + nb(k, 0) + ' séances communes">' + nb(v, 2) + '</td>';
      }
    });
    h += '</tr>';
  });
  h += '</tbody></table></div>';

  // Paires remarquables
  var paires = [];
  for (var i = 0; i < n; i++) for (var j = i + 1; j < n; j++) {
    if (c.matrice[i][j] !== null) paires.push({ a: c.tickers[i], b: c.tickers[j], r: c.matrice[i][j] });
  }
  paires.sort(function (x, y) { return y.r - x.r; });
  function lib(p) { return echapper(nom(p.a)) + ' / ' + echapper(nom(p.b)) + ' <strong>' + nb(p.r, 2) + '</strong>'; }
  var fortes = paires.filter(function (p) { return p.r >= 0.85; });
  h += '<div class="resume-correlation">' +
    '<div><span class="aide">Corrélation moyenne</span><span class="chiffre">' + nb(c.correlation_moyenne, 2) + '</span></div>' +
    '<div><span class="aide">Paires les plus liées</span>' + paires.slice(0, 3).map(lib).join('<br>') + '</div>' +
    '<div><span class="aide">Paires les moins liées</span>' + paires.slice(-3).reverse().map(lib).join('<br>') + '</div></div>';
  if (fortes.length) {
    h += '<p class="aide texte-orange">' + fortes.length + ' paire' + (fortes.length > 1 ? 's' : '') +
      ' au-dessus de 0,85 : ces lignes évoluent presque ensemble et diversifient peu l\'une par rapport à l\'autre.</p>';
  }
  h += '<p class="aide">Période ' + echapper(c.periode) + ' : du ' + echapper(c.debut) + ' au ' + echapper(c.fin) +
    '. Chaque case n\'utilise que les séances où les deux actifs ont coté (survolez pour le nombre) ; sous ' +
    c.seuil_seances + ' séances communes, la case reste vide. ' +
    (c.paires_incalculables ? c.paires_incalculables + ' paire(s) vide(s) sur cette période. ' : '') +
    (ecartees.length ? 'Période(s) non proposée(s) : ' + ecartees.map(function (m) { return echapper(m.periode); }).join(', ') +
      ' — trop peu de séances communes (le Bitcoin cote aussi le week-end, les Bourses ont des jours fériés différents). ' : '') +
    (C.sans_historique.length ? 'Sans historique de cours : ' + echapper(C.sans_historique.join(', ')) + '. ' : '') +
    'Espèces et titres exclus des calculs non inclus. Source : ' + echapper(C.source) + '. Calculé le ' + echapper(C.calcule_le || '') + '.</p>';
  zone.innerHTML = h;
}

/* ===============================================================
   8 bis. Répartition
   =============================================================== */

/* Classes dans l'ordre d'empilement (bas → haut), couleur fixe par classe. */
var CLASSES_COMPO = [
  { cle: 'ETF et fonds', libelle: 'ETF et fonds', couleur: '#2bc4f0' },
  { cle: 'Actions en direct', libelle: 'Actions', couleur: '#2fd08a' },
  { cle: 'Matières premières', libelle: 'Matières premières', couleur: '#d4a72c' },
  { cle: 'Crypto', libelle: 'Crypto', couleur: '#a98ce0' },
  { cle: 'Non coté', libelle: 'Non coté', couleur: '#f0a64a' },
  { cle: 'Autres', libelle: 'Autres', couleur: '#f25c66' },
  { cle: 'Liquidités', libelle: 'Liquidités', couleur: '#5c6984' }
];

/* Valeur par classe et par jour (historique reconstitué), pour une enveloppe ou
   pour le capital. Le dernier point prend la valorisation du tableau de bord
   (même instant de prix que partout ailleurs). */
/* Vue « Cryptos » : part de chaque crypto-actif dans la crypto détenue (toutes enveloppes).
   Couleurs dans la famille violette de la classe Crypto. */
var COULEURS_CRYPTO = ['#a98ce0', '#2bc4f0', '#f0a64a', '#2fd08a', '#f25c66', '#d4a72c', '#7c8cf8', '#e07cc4', '#5c6984'];

function serieCryptos(H, P) {
  var dates = H.dates.slice(), n = dates.length, S = {}, defs = [];
  (H.composition_crypto || []).forEach(function (c, k) {
    var cle = 'crypto:' + c.ticker;
    S[cle] = c.valeurs.slice();
    defs.push({ cle: cle, libelle: c.nom, couleur: COULEURS_CRYPTO[k % COULEURS_CRYPTO.length], ticker: c.ticker });
  });
  // Dernier point : valorisation affichée par le tableau de bord
  var m = /^(\d{2})\/(\d{2})\/(\d{4})/.exec(P.date || '');
  if (m && defs.length) {
    var jour = m[3] + '-' + m[2] + '-' + m[1];
    if (dates[n - 1] <= jour) {
      var actuel = {};
      P.lignes.forEach(function (l) {
        if (vide(l.valeur) || l.est_especes || l.categorie !== 'Crypto') return;
        actuel['crypto:' + l.ticker] = (actuel['crypto:' + l.ticker] || 0) + l.valeur;
      });
      if (dates[n - 1] < jour) { dates.push(jour); Object.keys(S).forEach(function (k) { S[k].push(null); }); n++; }
      Object.keys(S).forEach(function (k) { S[k][n - 1] = actuel[k] || 0; });
    }
  }
  return { dates: dates, series: S, classes: defs };
}

function serieComposition(H, P, perimetre) {
  if (perimetre === 'CRYPTOS') return serieCryptos(H, P);
  var comptes = perimetre === 'CAPITAL' ? Object.keys(H.composition) : [perimetre];
  var dates = H.dates.slice(), n = dates.length, S = {};
  CLASSES_COMPO.forEach(function (c) {
    var serie = [], present = false;
    for (var j = 0; j < n; j++) {
      var v = null;
      comptes.forEach(function (code) {
        var s = (H.composition[code] || {})[c.cle];
        var tot = (H.par_compte[code] || [])[j];
        if (vide(tot)) return;                 // enveloppe pas encore ouverte ce jour-là
        v = (v || 0) + (s && !vide(s[j]) ? s[j] : 0);
      });
      if (v) present = true;
      serie.push(v);
    }
    if (present) S[c.cle] = serie;
  });
  // Dernier point : valorisation affichée par le tableau de bord
  var m = /^(\d{2})\/(\d{2})\/(\d{4})/.exec(P.date || '');
  if (m) {
    var jour = m[3] + '-' + m[2] + '-' + m[1];
    if (dates[n - 1] <= jour) {
      var actuel = {};
      P.lignes.forEach(function (l) {
        if (vide(l.valeur) || (perimetre !== 'CAPITAL' && l.compte !== perimetre)) return;
        var cle = l.est_especes ? 'Liquidités' : l.categorie;
        actuel[cle] = (actuel[cle] || 0) + l.valeur;
      });
      if (dates[n - 1] < jour) { dates.push(jour); Object.keys(S).forEach(function (k) { S[k].push(null); }); n++; }
      Object.keys(actuel).forEach(function (k) {
        if (!S[k]) { S[k] = dates.map(function () { return 0; }); }
      });
      Object.keys(S).forEach(function (k) { S[k][n - 1] = actuel[k] || 0; });
    }
  }
  return { dates: dates, series: S };
}

function dessinerComposition() {
  var zone = q('#zone-compo'), barre = q('#perimetre-compo'), H = etat.historiqueCapital, P = etat.patrimoine;
  if (!zone || !barre) return;
  if (!H || !H.disponible) {
    zone.innerHTML = '<p class="attente">' + echapper((H && H.raison) || 'Historique indisponible.') + '</p>';
    return;
  }
  if (!H.composition) {
    zone.innerHTML = '<p class="attente">Historique calculé avant cette version : cliquez sur ↻ Actualiser.</p>';
    return;
  }
  // Enveloppes proposées : toutes, sauf celles qui ne contiennent que de la crypto
  var enveloppes = Object.keys(H.composition).filter(function (code) {
    var classes = Object.keys(H.composition[code]).filter(function (k) {
      return H.composition[code][k].some(function (v) { return v; });
    });
    return classes.length && !(classes.length === 1 && classes[0] === 'Crypto');
  }).sort();
  // « Cryptos » : répartition entre crypto-actifs (utile dès qu'il y en a plusieurs ; affichée dès un)
  var choix = ['CAPITAL'].concat(enveloppes).concat((H.composition_crypto || []).length ? ['CRYPTOS'] : []);
  if (choix.indexOf(etat.perimetreCompo) < 0) etat.perimetreCompo = 'CAPITAL';
  barre.innerHTML = choix.map(function (c) {
    return '<button data-perimetre="' + echapper(c) + '"' + (c === etat.perimetreCompo ? ' class="actif"' : '') + '>' +
      (c === 'CAPITAL' ? 'Capital' : c === 'CRYPTOS' ? 'Cryptos' : echapper(c)) + '</button>';
  }).join('');
  qq('button', barre).forEach(function (b) {
    b.addEventListener('click', function () {
      etat.perimetreCompo = b.dataset.perimetre;
      memoriser('perimetreCompo', etat.perimetreCompo);
      dessinerComposition();
    });
  });

  var C = serieComposition(H, P, etat.perimetreCompo);
  // Fenêtre : même période que le reste du tableau de bord
  var p = PERIODES_CAPITAL.filter(function (x) { return x.cle === etat.periodeCapital; })[0];
  var n0 = C.dates.length, debut = 0, seuil = null;
  if (etat.periodeCapital === 'YTD') seuil = C.dates[n0 - 1].slice(0, 4) + '-01-01';
  else if (p && p.jours) seuil = new Date(new Date(C.dates[n0 - 1]).getTime() - p.jours * 864e5).toISOString().slice(0, 10);
  if (seuil) { while (debut < n0 - 1 && C.dates[debut] < seuil) debut++; }
  var classes = (C.classes || CLASSES_COMPO).filter(function (c) { return C.series[c.cle]; });
  function totalJour(j) {
    var t = 0, connu = false;
    classes.forEach(function (c) { var v = C.series[c.cle][j]; if (!vide(v)) { connu = true; t += Math.max(0, v); } });
    return connu && t > 1e-9 ? t : null;
  }
  while (debut < n0 - 1 && totalJour(debut) === null) debut++;
  var idx = [];
  for (var j = debut; j < n0; j++) if (totalJour(j) !== null) idx.push(j);
  if (idx.length < 2 || !classes.length) {
    zone.innerHTML = '<p class="attente">Pas assez d\'historique sur cette période.</p>';
    return;
  }
  // Parts en % (valeurs négatives — découvert d'espèces — ramenées à 0)
  var parts = {};
  classes.forEach(function (c) {
    parts[c.cle] = idx.map(function (j) { var v = C.series[c.cle][j]; return vide(v) ? 0 : Math.max(0, v) / totalJour(j) * 100; });
  });
  var dates = idx.map(function (j) { return C.dates[j]; }), n = dates.length;

  var L = 1000, Ht = hauteurGraphe(260), haut = 10, bas = 26, gauche = 44, droite = 12;
  var hauteur = Ht - haut - bas, largeur = L - gauche - droite;
  function x(i) { return gauche + (i / (n - 1)) * largeur; }
  function y(v) { return haut + hauteur - v / 100 * hauteur; }
  var cumul = dates.map(function () { return 0; }), couches = '';
  classes.forEach(function (c) {
    var bas_ = cumul.slice();
    cumul = cumul.map(function (v, i) { return v + parts[c.cle][i]; });
    var dessus = cumul.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); });
    var dessous = bas_.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); }).reverse();
    couches += '<path d="M' + dessus.join(' L') + ' L' + dessous.join(' L') + ' Z" fill="' + c.couleur + '" fill-opacity=".85">' +
      '<title>' + echapper(c.libelle) + '</title></path>';
  });
  var grille = '';
  [0, 25, 50, 75, 100].forEach(function (v) {
    grille += '<line x1="' + gauche + '" y1="' + y(v).toFixed(1) + '" x2="' + (L - droite) + '" y2="' + y(v).toFixed(1) +
      '" stroke="currentColor" stroke-opacity=".12"/><text x="' + (gauche - 6) + '" y="' + (y(v) + 4).toFixed(1) +
      '" text-anchor="end" font-size="12.5" fill="currentColor" opacity=".6">' + v + ' %</text>';
  });
  var axe = '', pas = Math.max(1, Math.floor(n / 6));
  for (var i = 0; i < n; i += pas) {
    axe += '<text x="' + x(i).toFixed(0) + '" y="' + (Ht - 8) + '" text-anchor="' + (i === 0 ? 'start' : 'middle') +
      '" font-size="12.5" fill="currentColor" opacity=".6">' + echapper(moisCourt(dates[i])) + '</text>';
  }
  function legende(i) {
    return classes.map(function (c) {
      return '<div><i style="background:' + c.couleur + '"></i><span>' + echapper(c.libelle) + '</span><b>' + nb(parts[c.cle][i], 1) + ' %</b></div>';
    }).join('');
  }
  var premier = classes.map(function (c) { return echapper(c.libelle) + ' ' + nb(parts[c.cle][0], 1) + ' %'; }).join(' · ');
  zone.innerHTML = '<div class="compo-graphe"><div class="conteneur-graphe" id="conteneur-compo">' +
    '<svg class="graphique" viewBox="0 0 ' + L + ' ' + Ht + '" preserveAspectRatio="none" role="img"' + styleHauteur(Ht) + ' aria-label="Évolution de la répartition par classe">' +
    couches + grille + '<line id="curseur-compo" x1="0" y1="' + haut + '" x2="0" y2="' + (haut + hauteur) +
    '" stroke="currentColor" stroke-opacity="0" stroke-width="1.5" vector-effect="non-scaling-stroke"/>' + axe + '</svg></div>' +
    '<div class="compo-cote"><p class="libelle" id="date-compo">Aujourd\'hui</p><div class="legende" id="legende-compo">' + legende(n - 1) + '</div>' +
    '<p class="aide">Au ' + echapper(dateCourte(dates[0])) + ' : ' + premier + '</p></div></div>' +
    (H.lacunes && H.lacunes.length ? '<p class="aide">Cours manquants certains jours (trou dans la courbe, jamais compté à 0) : ' + echapper(H.lacunes.join(', ')) + '.</p>' : '');

  var boite = q('#conteneur-compo'), curseur = q('#curseur-compo');
  function lire(ev) {
    var r = boite.getBoundingClientRect();
    var px = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) / r.width * L;
    var k = Math.max(0, Math.min(n - 1, Math.round((px - gauche) / largeur * (n - 1))));
    curseur.setAttribute('x1', x(k)); curseur.setAttribute('x2', x(k)); curseur.setAttribute('stroke-opacity', '.6');
    q('#date-compo').textContent = dateCourte(dates[k]);
    q('#legende-compo').innerHTML = legende(k);
    bulleGraphe(boite, ev, '<b>' + echapper(dateCourte(dates[k])) + '</b>' + classes.map(function (c) {
      return ' · <i class="pastille-bulle" style="background:' + c.couleur + '"></i>' + echapper(c.libelle) + ' <b>' + nb(parts[c.cle][k], 1) + ' %</b>';
    }).join(''));
  }
  function quitter() {
    curseur.setAttribute('stroke-opacity', '0');
    q('#date-compo').textContent = 'Aujourd\'hui';
    q('#legende-compo').innerHTML = legende(n - 1);
  }
  boite.addEventListener('mousemove', lire);
  boite.addEventListener('touchmove', lire, { passive: true });
  boite.addEventListener('mouseleave', quitter);
}

function sectionRepartition(P) {
  function objet(liste) {
    var o = {};
    liste.forEach(function (r) { if (r.poids !== null && r.poids !== undefined) o[r.nom] = r.poids; });
    return o;
  }
  var positions = {};
  P.lignes.forEach(function (l) {
    if (l.poids_global) positions[l.nom.slice(0, 26)] = (positions[l.nom.slice(0, 26)] || 0) + l.poids_global;
  });
  var h = '<div class="carte"><h2>Répartition</h2><div class="grille-anneaux">' +
    '<div><h3>Par enveloppe</h3>' + anneau(objet(P.repartition_enveloppes), 'Par enveloppe', 6) + '</div>' +
    '<div><h3>Par classe d\'actifs</h3>' + anneau(objet(P.repartition_classes), 'Par classe', 6) + '</div>' +
    '<div><h3>Par devise de cotation</h3>' + anneau(objet(P.repartition_devises), 'Par devise', 6) + '</div>' +
    '<div><h3>Positions (poids dans le capital)</h3>' + anneau(positions, 'Positions', 8) + '</div>';
  P.enveloppes.forEach(function (e) {
    var siennes = {};
    P.lignes.forEach(function (l) {
      if (l.compte === e.code && l.poids_compte) siennes[l.nom.slice(0, 26)] = l.poids_compte;
    });
    if (Object.keys(siennes).length > 1) {
      h += '<div><h3>Dans le ' + echapper(e.code) + '</h3>' + anneau(siennes, 'Enveloppe ' + e.code, 7) + '</div>';
    }
  });
  return h + '</div><p class="aide">Devise de cotation, pas exposition économique : celle-ci est dans l\'onglet ' +
    'Transparence. Les ' + 'espèces apparaissent en « Liquidités ».</p></div>';
}

/* ===============================================================
   9. Coque : recherche globale et thème
   =============================================================== */

/* Recherche d'un actif depuis la barre du haut : ouvre sa page Entreprises. */
function brancherRechercheGlobale() {
  var champ = q('#recherche-globale'), boite = q('#suggestions-globales'), minuteur = null, courant = '';
  if (!champ) return;
  function fermer() { boite.classList.remove('visible'); }
  function ouvrir(ticker) { fermer(); champ.value = ''; ouvrirSociete(ticker); }
  champ.addEventListener('input', function () {
    clearTimeout(minuteur);
    var texte = champ.value.trim();
    courant = texte;
    if (texte.length < 2) { fermer(); return; }
    minuteur = setTimeout(async function () {
      try {
        var r = await appel('/api/recherche?q=' + encodeURIComponent(texte));
        if (courant !== texte) return;
        boite.innerHTML = r.resultats.length ? r.resultats.map(function (x) {
          return '<div class="suggestion" data-ticker="' + echapper(x.ticker) + '"><b>' + echapper(x.ticker) + '</b> ' + echapper(x.nom) +
            ' <span class="aide">' + echapper([x.place, x.classe].filter(Boolean).join(' · ')) + '</span></div>';
        }).join('') : '<div class="suggestion aide">Aucun résultat chez Yahoo Finance.</div>';
        boite.classList.add('visible');
        qq('[data-ticker]', boite).forEach(function (s) { s.addEventListener('click', function () { ouvrir(s.dataset.ticker); }); });
      } catch (e) {
        boite.innerHTML = '<div class="suggestion aide">Recherche indisponible : ' + echapper(e.message) + '</div>';
        boite.classList.add('visible');
      }
    }, 300);
  });
  champ.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') { fermer(); champ.blur(); }
    if (ev.key === 'Enter') {
      var premier = q('[data-ticker]', boite);
      if (premier) ouvrir(premier.dataset.ticker);
      else if (/^[A-Za-z0-9^][A-Za-z0-9.\-=^]{0,23}$/.test(champ.value.trim())) ouvrir(champ.value.trim().toUpperCase());
    }
  });
  // Raccourci « / » : aller à la recherche
  document.addEventListener('keydown', function (ev) {
    if (ev.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { ev.preventDefault(); champ.focus(); }
  });
}

function brancherTheme() {
  var b = q('#btn-theme');
  if (!b) return;
  function maj() {
    var sombre = document.documentElement.getAttribute('data-theme') !== 'clair';
    b.setAttribute('aria-label', sombre ? 'Passer au thème clair' : 'Passer au thème sombre');
    b.title = sombre ? 'Thème clair' : 'Thème sombre';
  }
  b.addEventListener('click', function () {
    var html = document.documentElement, clair = html.getAttribute('data-theme') !== 'clair';
    // Transition douce : les fonds glissent vers la nouvelle couleur (0,6 s), le reste change d'un coup
    clearTimeout(brancherTheme.minuterie);
    html.classList.add('theme-en-transition');
    void html.offsetWidth;                       // la transition part de l'état actuel
    html.setAttribute('data-theme', clair ? 'clair' : 'sombre');
    brancherTheme.minuterie = setTimeout(function () { html.classList.remove('theme-en-transition'); }, 1100);
    memoriser('theme', clair ? 'clair' : 'sombre');
    maj();
  });
  maj();
}

document.addEventListener('DOMContentLoaded', function () { brancherRechercheGlobale(); brancherTheme(); });


/* ---------------------------------------------------------------
   Contrôle de « Valeur et versements » : le gain se calcule de deux façons
   indépendantes (trésorerie, et ligne par ligne sans espèces ni versements),
   qui doivent tomber au centime ; une enveloppe à découvert révèle un dépôt
   manquant ou mal daté ; les espèces reconstituées se comparent au courtier.
   --------------------------------------------------------------- */
function bandesDecouvert(dates) {
  var D = (etat.historiqueCapital && etat.historiqueCapital.decouverts) || [];
  return D.map(function (p) {
    var i0 = -1, i1 = -1;
    dates.forEach(function (d, i) { d = String(d).slice(0, 10); if (d >= p.debut && d <= p.fin) { if (i0 < 0) i0 = i; i1 = i; } });
    return i0 < 0 ? null : { i0: i0, i1: i1, titre: p.compte + ' à découvert du ' + dateCourte(p.debut) + ' au ' + dateCourte(p.fin) +
      ' (jusqu\'à ' + nb(p.minimum, 2) + ' €) : un dépôt manque ou est daté trop tard' };
  }).filter(Boolean);
}

function panneauPreuve() {
  var P = etat.preuveGain;
  if (!P || Date.now() - P.lu_a > 5 * 60 * 1000) {
    if (!chargerPreuve.enCours) chargerPreuve();
    if (!P) return '<p class="aide">Contrôle du calcul…</p>';
  }
  var D = (etat.historiqueCapital && etat.historiqueCapital.decouverts) || [];
  var juste = P.ecart !== null && Math.abs(P.ecart) < 0.01;
  var releves = P.enveloppes.filter(function (e) { return !vide(e.releve); });
  var titre = (juste && !D.length) ? '<span class="positif">✓ Calcul vérifié</span>'
    : (juste ? '<span class="texte-orange">⚠ Gain vérifié, mais ' + D.length + ' période(s) à corriger</span>' : '<span class="negatif">✗ Écart entre les deux calculs</span>');
  var h = '<details class="preuve-capital"' + (D.length ? ' open' : '') + '><summary><b>Contrôle du calcul</b> ' + titre + '</summary><ol>' +
    '<li>' + (juste ? '<span class="positif">✓</span>' : '<span class="negatif">✗</span>') + ' <b>Deux calculs indépendants du gain</b> (hors intérêts) : ' +
      'titres + espèces − versements = <b>' + euros(P.methode_tresorerie, 2) + '</b> ; ligne par ligne, sans espèces ni versements ' +
      '(plus-values latentes + réalisées + dividendes − frais) = <b>' + euros(P.methode_lignes, 2) + '</b>' +
      (juste ? ' : identiques au centime. Aucun euro ne se perd entre les espèces et les titres.' : ' : écart de ' + euros(P.ecart, 2) + '.') +
      ' <span class="aide">(' + P.enveloppes.map(function (e) { return echapper(e.code) + ' ' + euros(e.methode_tresorerie, 2); }).join(' · ') + ')</span></li>' +
    '<li>' + (D.length ? '<span class="texte-orange">⚠</span> <b>Chronologie des versements</b> : ' + D.map(function (p) {
        return 'le <b>' + echapper(p.compte) + '</b> a acheté plus que l\'argent versé du ' + echapper(dateCourte(p.debut)) + ' au ' + echapper(dateCourte(p.fin)) +
          ' (jusqu\'à ' + euros(-p.minimum, 2) + ' le ' + echapper(dateCourte(p.date_minimum)) + ')'; }).join(' ; ') +
        '. Un dépôt manque ou est daté trop tard : sur cette période (bande orange), la valeur et les versements sont décalés d\'autant ; ' +
        'le gain, lui, reste juste. À corriger dans Patrimoine → Positions et transactions : saisir les dépôts à leurs vraies dates.'
      : '<span class="positif">✓</span> <b>Chronologie des versements</b> : aucune enveloppe n\'a acheté avec de l\'argent non encore versé.') + '</li>' +
    '<li>' + (releves.length ? (releves.every(function (e) { return Math.abs(e.ecart_releve) < 0.01; }) ? '<span class="positif">✓</span>' : '<span class="negatif">✗</span>') : '○') +
      ' <b>Contrôle externe</b> : espèces reconstituées aujourd\'hui ' + P.enveloppes.map(function (e) {
        return echapper(e.code) + ' <b>' + euros(Math.abs(e.especes || 0) < 0.005 ? 0 : e.especes, 2) + '</b>' + (vide(e.releve) ? '' : ' (courtier ' + euros(e.releve, 2) + ')'); }).join(' · ') +
      (releves.length ? '' : '. Si votre courtier affiche les mêmes soldes, aucune transaction ne manque : saisissez-les dans ' +
        '<a href="#" data-aller="tresorerie">Patrimoine → Trésorerie et gain réel</a>.') + '</li></ol></details>';
  return h;
}

async function chargerPreuve() {
  chargerPreuve.enCours = true;
  try { etat.preuveGain = Object.assign(await appel('/api/patrimoine/preuve-gain'), { lu_a: Date.now() }); }
  catch (e) { etat.preuveGain = null; }
  chargerPreuve.enCours = false;
  var z = q('#preuve-capital');
  if (z && etat.preuveGain) { z.innerHTML = panneauPreuve(); brancherAller(z); }
}

/* ===============================================================
   Les 10 premières positions dans le temps (Tableau de bord → Répartition)
   * Positions détenues : part de chaque ligne dans le capital, chaque jour, avec les
     quantités réellement détenues (patrimoine.top_positions).
   * Transparence : part de chaque titre sous-jacent (ETF ouverts), relevé après relevé.
     Les compositions passées des ETF ne sont publiées nulle part : le logiciel garde
     lui-même un relevé par jour (au démarrage, puis le soir) ; la courbe commence au
     premier relevé, rien n'est reconstitué.
   =============================================================== */
/* Masqué le 29/11/2026 (lecture jugée compliquée) ; le code et les relevés quotidiens restent.
   Pour le réafficher : AFFICHER_TOP10 = true. Les relevés de transparence continuent d'être pris. */
var AFFICHER_TOP10 = false;
var PERIODES_TOP10 = [['3M', '3 M', 92], ['6M', '6 M', 183], ['1A', '1 A', 366], ['MAX', 'Max', null]];
etat.modeTop10 = relire('modeTop10') === 'transparence' ? 'transparence' : 'positions';
etat.periodeTop10 = relire('periodeTop10') || '1A';
etat.histoTransparence = null;

function carteTop10() {
  if (!AFFICHER_TOP10) return '';
  return '<div class="carte" id="carte-top10"><div class="titre-carte"><div><h2>Les 10 premières positions dans le temps</h2>' +
    '<span class="aide" id="aide-top10"></span></div><div class="outils-graphe">' +
    '<div class="segment" id="mode-top10">' + [['positions', 'Positions détenues'], ['transparence', 'Transparence (titres)']].map(function (m) {
      return '<button data-mode-top10="' + m[0] + '"' + (m[0] === etat.modeTop10 ? ' class="actif"' : '') + '>' + m[1] + '</button>'; }).join('') + '</div>' +
    '<div class="segment" id="periode-top10">' + PERIODES_TOP10.map(function (p) {
      return '<button data-periode-top10="' + p[0] + '"' + (p[0] === etat.periodeTop10 ? ' class="actif"' : '') + '>' + p[1] + '</button>'; }).join('') + '</div>' +
    '</div></div><div id="zone-top10"><p class="attente">Chargement…</p></div></div>';
}

async function dessinerTop10() {
  var zone = q('#zone-top10');
  if (!zone) return;
  qq('[data-mode-top10]').forEach(function (b) {
    b.onclick = function () { etat.modeTop10 = b.dataset.modeTop10; memoriser('modeTop10', etat.modeTop10);
      qq('[data-mode-top10]').forEach(function (x) { x.classList.toggle('actif', x === b); }); dessinerTop10(); };
  });
  qq('[data-periode-top10]').forEach(function (b) {
    b.onclick = function () { etat.periodeTop10 = b.dataset.periodeTop10; memoriser('periodeTop10', etat.periodeTop10);
      qq('[data-periode-top10]').forEach(function (x) { x.classList.toggle('actif', x === b); }); dessinerTop10(); };
  });
  var dates, series, aide;
  if (etat.modeTop10 === 'positions') {
    var H = etat.historiqueCapital;
    if (!H) { zone.innerHTML = '<p class="attente">Reconstitution de l\'historique…</p>'; return; }
    if (!H.top_positions) { zone.innerHTML = '<p class="attente">Historique calculé avant cette version : actualisez le tableau de bord.</p>'; return; }
    dates = H.dates; series = H.top_positions.series;
    aide = 'part de chaque ligne dans le capital (titres), avec les quantités réellement détenues chaque jour';
  } else {
    var T = etat.histoTransparence;
    if (!T || Date.now() - T.lu_a > 10 * 60 * 1000) {
      try { T = etat.histoTransparence = Object.assign(await appel('/api/patrimoine/transparence-historique?perimetre=GLOBAL'), { lu_a: Date.now() }); }
      catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
      if (etat.modeTop10 !== 'transparence') return;
    }
    if (!T.disponible) {
      zone.innerHTML = '<p class="attente">Aucun relevé encore. Le logiciel en prend un par jour (au démarrage, puis le soir après ' +
        'la clôture américaine) : la courbe se construira jour après jour.</p>';
      q('#aide-top10').textContent = '';
      return;
    }
    dates = T.dates; series = T.series;
    aide = 'part de chaque titre sous-jacent (ETF ouverts) dans le capital · ' + T.nombre_releves + ' relevé(s) depuis le ' + dateFr(T.premier);
    if (dates.length < 2) {
      q('#aide-top10').textContent = aide;
      zone.innerHTML = '<p class="aide">Premier relevé : le ' + echapper(dateFr(dates[0])) + '. La courbe apparaîtra dès le deuxième jour ; ' +
        'en attendant, voici ce relevé.</p>' + barresTop10(series);
      return;
    }
  }
  q('#aide-top10').textContent = aide;
  var p = PERIODES_TOP10.filter(function (x) { return x[0] === etat.periodeTop10; })[0];
  var debut = 0;
  if (p && p[2]) {
    var seuil = new Date(new Date(String(dates[dates.length - 1]).slice(0, 10) + 'T12:00:00Z').getTime() - p[2] * 864e5).toISOString().slice(0, 10);
    while (debut < dates.length - 2 && String(dates[debut]).slice(0, 10) < seuil) debut++;
  }
  dates = dates.slice(debut);
  series = series.map(function (s, k) { return { nom: s.nom, ticker: s.ticker, couleur: couleurRang(k), valeurs: s.poids.slice(debut) }; });
  zone.innerHTML = grapheLignesTop10(dates, series) +
    '<div class="legende-comparaison aide">' + series.map(function (s) {
      var der = s.valeurs[s.valeurs.length - 1];
      return '<span><i style="background:' + s.couleur + '"></i>' + echapper((s.nom || s.ticker || '').slice(0, 24)) + (vide(der) ? '' : ' ' + nb(der, 1) + ' %') + '</span>'; }).join('') + '</div>' +
    (etat.modeTop10 === 'transparence' ? '<p class="aide">Relevés pris par le logiciel lui-même ; un titre sorti des 40 premiers un jour donné y apparaît vide. ' +
      'Une variation peut venir d\'un changement de cours, d\'un achat ou d\'une vente, ou d\'un changement de composition de l\'ETF.</p>' : '');
  brancherTop10(dates, series);
}

function barresTop10(series) {
  var maxi = series.reduce(function (m, s) { return Math.max(m, s.poids[s.poids.length - 1] || 0); }, 0) || 1;
  return '<div class="liste-barres">' + series.map(function (s, k) {
    var v = s.poids[s.poids.length - 1];
    return '<div class="barre-ligne"><span class="nom">' + echapper(s.nom || s.ticker) + '</span><span class="piste"><span class="rempli" style="width:' +
      (v / maxi * 100).toFixed(1) + '%;background:' + couleurRang(k) + '"></span></span><span class="pct">' + nb(v, 2) + ' %</span></div>';
  }).join('') + '</div>';
}

function grapheLignesTop10(dates, series) {
  var L = 1000, H = hauteurGraphe(260), haut = 12, bas = 24, gauche = 46, droite = 10, n = dates.length;
  var maxi = 0;
  series.forEach(function (s) { s.valeurs.forEach(function (v) { if (!vide(v)) maxi = Math.max(maxi, v); }); });
  maxi = Math.ceil(maxi * 1.08) || 1;
  function x(i) { return gauche + (n > 1 ? i / (n - 1) : 0) * (L - gauche - droite); }
  function y(v) { return haut + (1 - v / maxi) * (H - haut - bas); }
  var g = '';
  [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
    var v = maxi * f, yy = y(v);
    g += '<line x1="' + gauche + '" x2="' + (L - droite) + '" y1="' + yy.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="currentColor" stroke-opacity=".08"/>' +
      '<text x="' + (gauche - 6) + '" y="' + (yy + 4).toFixed(1) + '" text-anchor="end" font-size="12" fill="currentColor" opacity=".6">' + nb(v, 0) + ' %</text>';
  });
  var pas = Math.max(1, Math.floor(n / 6));
  for (var i = 0; i < n; i += pas) {
    g += '<text x="' + x(i).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="' + (i === 0 ? 'start' : 'middle') + '" font-size="12" fill="currentColor" opacity=".6">' +
      echapper(dateCourte(String(dates[i]).slice(0, 10))) + '</text>';
  }
  var traces = series.map(function (s) {
    var segments = [], cur = [];
    s.valeurs.forEach(function (v, i) {
      if (vide(v)) { if (cur.length) segments.push(cur); cur = []; }
      else cur.push(x(i).toFixed(1) + ',' + y(v).toFixed(1));
    });
    if (cur.length) segments.push(cur);
    return segments.map(function (pts) {
      return pts.length > 1 ? '<polyline points="' + pts.join(' ') + '" fill="none" stroke="' + s.couleur + '" stroke-width="2" vector-effect="non-scaling-stroke"/>'
        : '<circle cx="' + pts[0].split(',')[0] + '" cy="' + pts[0].split(',')[1] + '" r="3" fill="' + s.couleur + '"/>';
    }).join('');
  }).join('');
  return '<div class="conteneur-graphe" id="conteneur-top10"><svg class="graphique" viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none"' +
    styleHauteur(H) + ' role="img" aria-label="Les 10 premières positions dans le temps">' + g + traces + '</svg></div>';
}

function brancherTop10(dates, series) {
  var boite = q('#conteneur-top10');
  if (!boite) return;
  function lire(ev) {
    var r = boite.querySelector('svg').getBoundingClientRect(), n = dates.length;
    var px = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) / r.width * 1000;
    var i = Math.max(0, Math.min(n - 1, Math.round((px - 46) / (1000 - 56) * (n - 1))));
    var lignes = series.map(function (s) { return { s: s, v: s.valeurs[i] }; }).filter(function (o) { return !vide(o.v); });
    lignes.sort(function (a, b) { return b.v - a.v; });
    bulleGraphe(boite, ev, '<b>' + echapper(dateCourte(String(dates[i]).slice(0, 10))) + '</b>' + lignes.map(function (o) {
      return ' · <i class="pastille-bulle" style="background:' + o.s.couleur + '"></i>' + echapper((o.s.nom || o.s.ticker || '').slice(0, 22)) + ' <b>' + nb(o.v, 2) + ' %</b>';
    }).join(''));
  }
  boite.addEventListener('mousemove', lire);
  boite.addEventListener('touchmove', lire, { passive: true });
}


/* Graphique agrandi (pleine largeur) : la variation des enveloppes descend à côté des
   positions, au-dessus du top et flop du jour ; sinon elle reste à côté du graphique. */
function placerEnveloppes() {
  var env = q('#tdb-enveloppes'), haut = q('#colonne-capital'), bas = q('#colonne-positions');
  if (!env || !haut || !bas) return;
  if (etat.grandGraphe) { if (env.parentElement !== bas) bas.insertBefore(env, bas.firstChild); haut.hidden = true; }
  else { if (env.parentElement !== haut) haut.appendChild(env); haut.hidden = false; }
}

/* Clic sur une enveloppe (carte « Variation des enveloppes ») : sa page dans Patrimoine. */
document.addEventListener('click', function (ev) {
  var e = ev.target.closest ? ev.target.closest('[data-ouvrir-enveloppe]') : null;
  if (!e || ev.target.closest('a, button')) return;
  ouvrirEnveloppe(e.dataset.ouvrirEnveloppe);
});


/* Looktrough — logique de l'interface.
   Pas de bibliotheque externe : tout est ecrit a la main pour que le
   logiciel fonctionne sans connexion et sans installation. */

'use strict';

var etat = {
  rapport: null,
  registreIndices: [],
  correspondances: {},
  periodeGraphe: '1A'
};

/* ===============================================================
   1. Utilitaires d'affichage
   =============================================================== */

function q(sel, racine) { return (racine || document).querySelector(sel); }
function qq(sel, racine) {
  return Array.prototype.slice.call((racine || document).querySelectorAll(sel));
}

/* « ! » d'une ligne dont le cours approche ou a franchi un objectif saisi dans ses détails
   optionnels, ou dont la date de revue est passée. Le survol donne le détail. */
function marqueObjectifs(l) {
  var A = (l && l.alertes_details) || [];
  if (!A.length) return '';
  var atteint = A.some(function (a) { return a.niveau === 'atteint'; });
  return ' <span class="marque-objectif' + (atteint ? ' atteint' : '') + '" title="' +
    echapper(A.map(function (a) { return a.texte; }).join(' · ')) + '">!</span>';
}

function echapper(t) {
  if (t === null || t === undefined) return '';
  return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function nb(v, dec) {
  if (v === null || v === undefined || isNaN(v)) return '—';
  return Number(v).toLocaleString('fr-FR', {
    minimumFractionDigits: dec === undefined ? 2 : dec,
    maximumFractionDigits: dec === undefined ? 2 : dec
  });
}

/* Décimales d'un cours. Une paire de devises proche de 1 (EUR/USD, EUR/CHF,
   GBP/EUR…) bouge au 4e chiffre après la virgule : 4 décimales. Sinon 2,
   ou 4 sous 1 (USD/JPY reste à 2, comme sur les terminaux). */
function decimalesCours(ticker, prix) {
  if (prix === null || prix === undefined || isNaN(prix)) return 2;
  var a = Math.abs(prix);
  if (/=X$/i.test(ticker || '') && a >= 0.1 && a < 10) return 4;
  return a < 1 ? 4 : 2;
}

/* Source ou méthode d'un bloc, en pastille ⓘ (au survol) plutôt qu'en phrase sous le bloc. */
function infoSource(texte) {
  if (!texte) return '';
  return ' <span class="info-source" tabindex="0" title="' + echapper(texte) + '" aria-label="' + echapper(texte) + '">ⓘ</span>';
}

function pct(v, dec) {
  if (v === null || v === undefined || isNaN(v)) return '—';
  return nb(v, dec === undefined ? 2 : dec) + ' %';
}

function signe(v, dec, unite) {
  if (v === null || v === undefined || isNaN(v)) return '—';
  var c = v >= 0 ? 'positif' : 'negatif';
  var s = v >= 0 ? '+' : '';
  return '<span class="' + c + '">' + s + nb(v, dec === undefined ? 2 : dec) +
         (unite === undefined ? ' %' : unite) + '</span>';
}

function grosNombre(v) {
  if (!v) return '—';
  var signe = v < 0 ? '-' : '';
  v = Math.abs(v);
  if (v >= 1e12) return signe + nb(v / 1e9, 0) + ' Md';
  if (v >= 1e9) return signe + nb(v / 1e9, 1) + ' Md';
  if (v >= 1e6) return signe + nb(v / 1e6, 0) + ' M';
  return signe + nb(v, 0);
}

/* Palette des barres de repartition. Volontairement peu saturee :
   elle doit rester lisible en theme clair comme en theme sombre. */
var PALETTE = ['#2f6f9f', '#2e8b73', '#b5730f', '#7d5aa6', '#b3524a',
               '#4a86b8', '#5f8b3a', '#a05f7a', '#6f6fa8', '#8b6f3a',
               '#3f8b8b', '#9a6b52', '#5a7f9a', '#7f9a5a'];

function couleurRang(i) { return PALETTE[i % PALETTE.length]; }

function voile(visible, texte) {
  var v = q('#voile');
  if (texte) q('#voile-texte').textContent = texte;
  v.classList.toggle('visible', !!visible);
}

function message(texte, type) {
  var m = q('#message');
  m.textContent = texte || '';
  m.className = 'message' + (type ? ' ' + type : '');
}

async function appel(url, options) {
  var r = await fetch(url, options);
  var d = await r.json();
  if (!r.ok || d.erreur) throw new Error(d.erreur || ('Erreur ' + r.status));
  return d;
}

/* ===============================================================
   2. Tableaux triables — mecanisme generique
   ===============================================================
   Chaque tableau est enregistre avec ses colonnes et ses donnees.
   Un clic sur un en-tete retrie et redessine uniquement ce tableau.
   Les cellules vides descendent toujours en bas, quel que soit le sens :
   trier par PER croissant ne doit pas faire remonter les lignes sans PER. */

var TABLEAUX = {};
var compteurTableau = 0;

function tableauTriable(colonnes, lignes, triDefaut, classe) {
  var id = 'tbl' + (++compteurTableau);
  TABLEAUX[id] = {
    colonnes: colonnes,
    lignes: lignes,
    tri: triDefaut ? { cle: triDefaut.cle, sens: triDefaut.sens || -1 } : null,
    classe: classe || ''
  };
  return '<div class="defilement" id="' + id + '">' + dessinerTableau(id) + '</div>';
}

/* Remplace les lignes d'un tableau triable déjà affiché, sans perdre son tri. */
function majTableau(id, lignes) {
  var t = TABLEAUX[id], boite = document.getElementById(id);
  if (!t || !boite) return false;
  t.lignes = lignes;
  boite.innerHTML = dessinerTableau(id);
  return true;
}

/* ---------------------------------------------------------------
   Actualisation automatique des cours (différés) toutes les 15 s,
   tant que la fenêtre est visible. Un prix qui change clignote :
   chaque prix affiché porte data-cours (identifiant) et data-prix.
   --------------------------------------------------------------- */
var ACTUALISATION_COURS = 15000;

function attributCours(cle, prix) {
  return vide(prix) ? '' : ' data-cours="' + echapper(cle) + '" data-prix="' + prix + '"';
}

function relevesCours(zone) {
  var m = {};
  if (zone) qq('[data-cours]', zone).forEach(function (e) { m[e.dataset.cours] = +e.dataset.prix; });
  return m;
}

/* Mode logiciel : la fenêtre donne signe de vie ; sans nouvelles pendant
   3 minutes, le serveur s'arrête (filet de sécurité, voir fenetre.py). */
function signeDeVie() { fetch('/api/presence').catch(function () {}); }
signeDeVie();
setInterval(signeDeVie, ACTUALISATION_COURS);

function flasherCours(zone, avant) {
  if (!zone) return;
  qq('[data-cours]', zone).forEach(function (e) {
    var a = avant[e.dataset.cours], n = +e.dataset.prix;
    if (a && n && a !== n) e.classList.add(n > a ? 'flash-hausse' : 'flash-baisse');
  });
}

function _valeurTri(ligne, col) {
  var v = col.tri ? col.tri(ligne) : ligne[col.cle];
  if (v === undefined) return null;
  return v;
}

function dessinerTableau(id) {
  var t = TABLEAUX[id];
  var lignes = t.lignes.slice();

  if (t.tri) {
    var col = t.colonnes.filter(function (c) { return c.cle === t.tri.cle; })[0];
    if (col) {
      var sens = t.tri.sens;
      lignes.sort(function (a, b) {
        var va = _valeurTri(a, col), vb = _valeurTri(b, col);
        var va_vide = (va === null || va === undefined || (typeof va === 'number' && isNaN(va)));
        var vb_vide = (vb === null || vb === undefined || (typeof vb === 'number' && isNaN(vb)));
        if (va_vide && vb_vide) return 0;
        if (va_vide) return 1;      // toujours en bas
        if (vb_vide) return -1;
        if (typeof va === 'string' || typeof vb === 'string') {
          return sens * String(va).localeCompare(String(vb), 'fr', { sensitivity: 'base' });
        }
        return sens * (va - vb);
      });
    }
  }

  var h = '<table class="' + t.classe + ' triable"><thead><tr>';
  t.colonnes.forEach(function (c) {
    var actif = t.tri && t.tri.cle === c.cle;
    var fleche = actif ? (t.tri.sens === 1 ? '▲' : '▼') : '<span class="tri-inactif">↕</span>';
    h += '<th class="' + (c.num ? 'num ' : '') + 'triable-th" data-table="' + id +
         '" data-cle="' + echapper(c.cle) + '"' +
         (c.aide ? ' title="' + echapper(c.aide) + '"' : '') + '>' +
         echapper(c.titre) + ' <span class="fleche">' + fleche + '</span></th>';
  });
  h += '</tr></thead><tbody>';

  if (!lignes.length) {
    h += '<tr><td colspan="' + t.colonnes.length + '" class="attente">Aucune donnée.</td></tr>';
  }
  lignes.forEach(function (ligne) {
    h += '<tr>';
    t.colonnes.forEach(function (c) {
      h += '<td class="' + (c.num ? 'num' : '') + '">' +
           (c.rendu ? c.rendu(ligne) : echapper(ligne[c.cle])) + '</td>';
    });
    h += '</tr>';
  });
  return h + '</tbody></table>';
}

document.addEventListener('click', function (e) {
  var th = e.target.closest ? e.target.closest('.triable-th') : null;
  if (!th) return;
  var id = th.dataset.table, cle = th.dataset.cle;
  var t = TABLEAUX[id];
  if (!t) return;
  if (t.tri && t.tri.cle === cle) {
    t.tri.sens = -t.tri.sens;            // meme colonne : on inverse le sens
  } else {
    var col = t.colonnes.filter(function (c) { return c.cle === cle; })[0];
    // Texte : ordre alphabetique croissant. Nombre : plus grand d'abord.
    t.tri = { cle: cle, sens: col && col.num === true ? -1 : 1 };
  }
  var boite = document.getElementById(id);
  if (boite) boite.innerHTML = dessinerTableau(id);
});

/* ===============================================================
   5. Onglets
   =============================================================== */

function activerOnglet(nom) {
  // La vue d'analyse (exposition réelle) de la page Transparence. Synthèse, risque et fondamentaux
  // retirés le 25/11/2026, simulateur le 28/11/2026.
  if (window.activerPage) activerPage('transparence', true);
  qq('.onglet').forEach(function (o) { o.classList.toggle('actif', o.dataset.vue === nom); });
  qq('.vue').forEach(function (v) { v.classList.toggle('active', v.id === 'vue-' + nom); });
  window.scrollTo(0, 0);
}

/* Relance la dernière analyse du périmètre (rattachement corrigé). */
async function relancerAnalyse() {
  if (etat.relancer) return etat.relancer();
}

/* Étiquette d'une ligne porteuse, avec l'enveloppe qui la détient quand
   l'analyse porte sur le patrimoine réel. */
function etiquetteVia(v) {
  var comptes = (etat.rapport && etat.rapport.comptes_par_ticker || {})[v];
  return '<span class="etiq bleue" title="' + echapper(comptes ? 'Détenu dans : ' + comptes.join(', ') : v) + '">' +
         echapper(v) + (comptes ? ' <small>' + echapper(comptes.join('+')) + '</small>' : '') + '</span>';
}

/* ===============================================================
   6. Graphiques
   =============================================================== */

var PERIODES_GRAPHE = [
  { cle: '1M', libelle: '1 mois', jours: 21 },
  { cle: '3M', libelle: '3 mois', jours: 63 },
  { cle: '6M', libelle: '6 mois', jours: 126 },
  { cle: 'YTD', libelle: 'Depuis janvier', jours: null },
  { cle: '1A', libelle: '1 an', jours: 252 },
  { cle: '3A', libelle: '3 ans', jours: 756 },
  { cle: '5A', libelle: '5 ans', jours: 1260 },
  { cle: 'MAX', libelle: 'Tout', jours: null }
];

/* La courbe complete est envoyee une seule fois par le serveur ; le
   decoupage par periode se fait ici, sans nouvel appel reseau. */
function decouper(courbe, cleP) {
  var d = courbe.dates, v = courbe.valeurs;
  if (!d || d.length < 2) return null;

  var debut = 0;
  var p = PERIODES_GRAPHE.filter(function (x) { return x.cle === cleP; })[0];

  if (cleP === 'YTD') {
    var annee = new Date().getFullYear();
    debut = d.findIndex(function (x) { return x.slice(0, 4) === String(annee); });
    if (debut <= 0) debut = 0;
    else debut = debut - 1;
  } else if (cleP !== 'MAX' && p && p.jours) {
    // Les points sont echantillonnes : on convertit les seances en points
    var pointsParSeance = d.length / Math.max(1, courbe.seances || d.length);
    var nbPoints = Math.round(p.jours * pointsParSeance);
    debut = Math.max(0, d.length - nbPoints - 1);
  }
  if (d.length - debut < 3) debut = Math.max(0, d.length - 3);

  var dates = d.slice(debut), brut = v.slice(debut);
  var base = brut[0] || 1;
  var valeurs = brut.map(function (x) { return x / base * 100; });

  // Le drawdown est recalcule sur la fenetre affichee : l'ecart au plus haut
  // DE LA PERIODE est plus parlant qu'un ecart a un sommet hors ecran.
  var sommet = -Infinity;
  var drawdown = valeurs.map(function (x) {
    sommet = Math.max(sommet, x);
    return (x / sommet - 1) * 100;
  });

  return { dates: dates, valeurs: valeurs, drawdown: drawdown };
}

function _axeX(dates, L, y) {
  var n = dates.length;
  var pas = Math.max(1, Math.floor(n / 5));
  var out = '';
  for (var i = 0; i < n; i += pas) {
    var x = 46 + (i / (n - 1)) * (L - 60);
    var ancre = i === 0 ? 'start' : 'middle';
    out += '<text x="' + x.toFixed(0) + '" y="' + y + '" text-anchor="' + ancre +
           '" font-size="10" fill="currentColor" opacity=".55">' +
           echapper(dates[i].slice(0, 7)) + '</text>';
  }
  return out;
}

function graphePerformance(serie) {
  var v = serie.valeurs, d = serie.dates;
  var L = 1000, H = hauteurGraphe(230), haut = 18, bas = 30;
  var min = Math.min.apply(null, v), max = Math.max.apply(null, v);
  var marge = (max - min) * 0.08 || 1;
  min -= marge; max += marge;
  var etendue = (max - min) || 1;
  var hauteur = H - haut - bas;

  var pts = v.map(function (y, i) {
    var x = 46 + (i / (v.length - 1)) * (L - 60);
    var yy = haut + hauteur - ((y - min) / etendue) * hauteur;
    return x.toFixed(1) + ',' + yy.toFixed(1);
  });

  var grille = '';
  [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
    var y = haut + hauteur * f;
    var val = max - (max - min) * f;
    grille += '<line x1="46" y1="' + y.toFixed(1) + '" x2="' + (L - 14) + '" y2="' + y.toFixed(1) +
              '" stroke="currentColor" stroke-opacity=".10"/>' +
              '<text x="40" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" font-size="10" ' +
              'fill="currentColor" opacity=".55">' + nb(val, 0) + '</text>';
  });

  // Ligne de base 100 : le point de depart de la periode
  var y100 = haut + hauteur - ((100 - min) / etendue) * hauteur;
  var reference = (y100 > haut && y100 < haut + hauteur)
    ? '<line x1="46" y1="' + y100.toFixed(1) + '" x2="' + (L - 14) + '" y2="' + y100.toFixed(1) +
      '" stroke="currentColor" stroke-opacity=".35" stroke-dasharray="4 4"/>' : '';

  var aire = 'M46,' + (haut + hauteur) + ' L' + pts.join(' L') + ' L' + (L - 14) + ',' + (haut + hauteur) + ' Z';
  var final = v[v.length - 1];
  var couleur = final >= 100 ? 'var(--vert)' : 'var(--rouge)';

  return '<svg class="graphique" viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none" role="img"' + styleHauteur(H) +
    ' aria-label="Évolution du portefeuille en base 100">' +
    '<defs><linearGradient id="degradePerf" x1="0" y1="0" x2="0" y2="1">' +
    '<stop offset="0%" stop-color="' + couleur + '" stop-opacity=".22"/>' +
    '<stop offset="100%" stop-color="' + couleur + '" stop-opacity="0"/>' +
    '</linearGradient></defs>' +
    grille + reference +
    '<path d="' + aire + '" fill="url(#degradePerf)"/>' +
    '<polyline points="' + pts.join(' ') + '" fill="none" stroke="' + couleur +
    '" stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>' +
    _axeX(d, L, H - 8) +
    '</svg>';
}

function grapheDrawdown(serie) {
  var dd = serie.drawdown, d = serie.dates;
  var L = 1000, H = hauteurGraphe(170), haut = 16, bas = 30;
  var pire = Math.min.apply(null, dd);
  var etendue = Math.min(pire, -1) * 1.12;   // negatif
  var hauteur = H - haut - bas;

  var pts = dd.map(function (y, i) {
    var x = 46 + (i / (dd.length - 1)) * (L - 60);
    var yy = haut + (y / etendue) * hauteur;
    return x.toFixed(1) + ',' + yy.toFixed(1);
  });

  var grille = '';
  [0, 0.33, 0.66, 1].forEach(function (f) {
    var y = haut + hauteur * f;
    var val = etendue * f;
    grille += '<line x1="46" y1="' + y.toFixed(1) + '" x2="' + (L - 14) + '" y2="' + y.toFixed(1) +
              '" stroke="currentColor" stroke-opacity=".10"/>' +
              '<text x="40" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" font-size="10" ' +
              'fill="currentColor" opacity=".55">' + nb(val, 0) + ' %</text>';
  });

  var aire = 'M46,' + haut + ' L' + pts.join(' L') + ' L' + (L - 14) + ',' + haut + ' Z';

  return '<svg class="graphique graphique-dd" viewBox="0 0 ' + L + ' ' + H + '"' + styleHauteur(H) + ' ' +
    'preserveAspectRatio="none" role="img" aria-label="Écart au plus haut">' +
    '<defs><linearGradient id="degradeDD" x1="0" y1="0" x2="0" y2="1">' +
    '<stop offset="0%" stop-color="var(--rouge)" stop-opacity=".05"/>' +
    '<stop offset="100%" stop-color="var(--rouge)" stop-opacity=".35"/>' +
    '</linearGradient></defs>' +
    grille +
    '<path d="' + aire + '" fill="url(#degradeDD)"/>' +
    '<polyline points="' + pts.join(' ') + '" fill="none" stroke="var(--rouge)" ' +
    'stroke-width="1.6" vector-effect="non-scaling-stroke"/>' +
    _axeX(d, L, H - 8) +
    '</svg>';
}

/* Évolution des poids : aire empilée à 100 %.
   C'est le graphique qui rend le biais du survivant visible — une bande qui
   gonfle toute seule montre que la performance vient d'une ligne choisie
   en connaissant déjà son parcours. */
function graphePoids(simu) {
  var pts = simu.graphe.poids, dates = simu.graphe.dates, tickers = simu.tickers;
  if (!pts || pts.length < 2) return '';

  var L = 1000, H = hauteurGraphe(250), haut = 12, bas = 30;
  var hauteur = H - haut - bas;
  var n = pts.length;
  var x = function (i) { return 46 + (i / (n - 1)) * (L - 60); };
  var y = function (cumul) { return haut + hauteur - (cumul / 100) * hauteur; };

  // Cumuls successifs : chaque bande est délimitée par le cumul avant et après.
  var cumuls = pts.map(function (ligne) {
    var c = [0], s = 0;
    for (var k = 0; k < tickers.length; k++) { s += ligne[k] || 0; c.push(s); }
    return c;
  });

  var bandes = '';
  for (var k = 0; k < tickers.length; k++) {
    var haut_ = [], bas_ = [];
    for (var i = 0; i < n; i++) {
      haut_.push(x(i).toFixed(1) + ',' + y(cumuls[i][k + 1]).toFixed(1));
      bas_.unshift(x(i).toFixed(1) + ',' + y(cumuls[i][k]).toFixed(1));
    }
    bandes += '<path d="M' + haut_.join(' L') + ' L' + bas_.join(' L') + ' Z" ' +
              'fill="' + couleurRang(k) + '" fill-opacity=".82" ' +
              'stroke="var(--carte)" stroke-width=".5"><title>' +
              echapper(tickers[k]) + '</title></path>';
  }

  var grille = '';
  [0, 25, 50, 75, 100].forEach(function (v) {
    grille += '<line x1="46" y1="' + y(v).toFixed(1) + '" x2="' + (L - 14) +
              '" y2="' + y(v).toFixed(1) + '" stroke="var(--carte)" stroke-opacity=".35"/>' +
              '<text x="40" y="' + (y(v) + 3.5).toFixed(1) + '" text-anchor="end" ' +
              'font-size="10" fill="currentColor" opacity=".55">' + v + ' %</text>';
  });

  return '<svg class="graphique graphique-poids" viewBox="0 0 ' + L + ' ' + H + '"' + styleHauteur(H) + ' ' +
    'preserveAspectRatio="none" role="img" aria-label="Évolution des poids">' +
    bandes + grille + _axeX(dates, L, H - 8) + '</svg>';
}

function legendePoids(simu) {
  return '<div class="legende-poids">' + simu.tickers.map(function (t, k) {
    var d = (simu.derive || []).filter(function (x) { return x.ticker === t; })[0] || {};
    return '<span class="entree-legende">' +
      '<span class="pastille" style="background:' + couleurRang(k) + '"></span>' +
      '<b>' + echapper(t) + '</b> ' +
      nb(d.poids_depart, 1) + ' % → ' + nb(d.poids_arrivee, 1) + ' % ' +
      '<span class="' + ((d.ecart || 0) >= 0 ? 'positif' : 'negatif') + '">(' +
      ((d.ecart || 0) >= 0 ? '+' : '') + nb(d.ecart, 1) + ' pt)</span>' +
      (d.entree_tardive
        ? ' <span class="etiq violette" title="Cette ligne n\'était pas encore cotée ' +
          'au début de la période : elle entre au poids voulu à sa première cotation, ' +
          'financée au prorata des autres lignes">entrée ' +
          echapper(d.premiere_cotation) + '</span>' : '') +
      '</span>';
  }).join('') + '</div>';
}

/* Diagramme en secteurs (anneau). Construit avec stroke-dasharray plutôt
   qu'avec des arcs calculés : moins de trigonométrie, aucun risque d'erreur
   d'arrondi sur les grands angles. */
/* Nom d'un actif dans une liste : le nom seul, en grand ; le ticker au survol. */
function nomActif(l) {
  return '<span class="nom-actif" title="' + echapper(l.ticker || '') + '">' + echapper(l.nom || l.ticker || '') + '</span>';
}

function anneau(objet, titre, limite) {
  var entrees = Object.keys(objet).map(function (k) { return [k, objet[k]]; });
  entrees.sort(function (a, b) { return b[1] - a[1]; });
  if (!entrees.length) return '<p class="attente">Non disponible.</p>';

  limite = limite || 8;
  var visibles = entrees.slice(0, limite);
  var reste = entrees.slice(limite).reduce(function (s, e) { return s + e[1]; }, 0);
  if (reste > 0.01) visibles.push(['Autres', reste]);

  var total = visibles.reduce(function (s, e) { return s + e[1]; }, 0) || 1;
  var R = 60, W = 26, C = 2 * Math.PI * R;
  var cumul = 0, segments = '';

  visibles.forEach(function (e, i) {
    var part = e[1] / total;
    var couleur = e[0] === 'Autres' ? 'var(--texte-doux)' : couleurRang(i);
    segments += '<circle cx="80" cy="80" r="' + R + '" fill="none" stroke="' + couleur +
      '" stroke-width="' + W + '" stroke-dasharray="' + (part * C).toFixed(2) + ' ' +
      C.toFixed(2) + '" stroke-dashoffset="' + (-cumul * C).toFixed(2) + '">' +
      '<title>' + echapper(e[0]) + ' : ' + nb(e[1], 1) + ' %</title></circle>';
    cumul += part;
  });

  var premier = visibles[0];
  var legende = visibles.map(function (e, i) {
    var couleur = e[0] === 'Autres' ? 'var(--texte-doux)' : couleurRang(i);
    return '<div class="entree-anneau"><span class="pastille" style="background:' +
      couleur + '"></span><span class="nom-anneau" title="' + echapper(e[0]) + '">' +
      echapper(e[0]) + '</span><span class="val-anneau">' + nb(e[1], 1) + ' %</span></div>';
  }).join('');

  return '<div class="bloc-anneau">' +
    '<svg viewBox="0 0 160 160" class="anneau" role="img" aria-label="' + echapper(titre) + '">' +
    '<g transform="rotate(-90 80 80)">' + segments + '</g>' +
    '<text x="80" y="76" text-anchor="middle" font-size="15" font-weight="650" ' +
    'fill="currentColor">' + nb(premier[1], 0) + ' %</text>' +
    '<text x="80" y="92" text-anchor="middle" font-size="9" fill="currentColor" ' +
    'opacity=".6">' + echapper(premier[0].slice(0, 18)) + '</text></svg>' +
    '<div class="legende-anneau">' + legende + '</div></div>';
}

function dessinerGraphes() {
  var serie = decouper(etat.rapport.courbe, etat.periodeGraphe);
  var zone = q('#zone-graphes');
  if (!zone) return;
  if (!serie) { zone.innerHTML = '<p class="attente">Historique insuffisant.</p>'; return; }

  var perf = serie.valeurs[serie.valeurs.length - 1] - 100;
  var pire = Math.min.apply(null, serie.drawdown);
  var actuel = serie.drawdown[serie.drawdown.length - 1];

  zone.innerHTML =
    '<div class="entete-graphe">' + boutonAgrandir() +
      '<div><span class="titre-graphe">Performance</span> ' +
      '<strong class="' + (perf >= 0 ? 'positif' : 'negatif') + '">' +
      (perf >= 0 ? '+' : '') + nb(perf, 2) + ' %</strong> ' +
      '<span class="aide">du ' + echapper(serie.dates[0]) + ' au ' +
      echapper(serie.dates[serie.dates.length - 1]) + '</span></div>' +
    '</div>' +
    graphePerformance(serie) +
    '<div class="entete-graphe" style="margin-top:1.1rem">' +
      '<div><span class="titre-graphe">Écart au plus haut de la période</span> ' +
      '<strong class="negatif">' + nb(pire, 2) + ' %</strong> ' +
      '<span class="aide">au pire moment · actuellement ' + nb(actuel, 2) + ' %</span></div>' +
    '</div>' +
    grapheDrawdown(serie) +
    '<p class="aide">Reconstitution à pondération constante sur la période commune à toutes vos lignes. ' +
    'Le second graphique montre, à chaque instant, la perte subie depuis le plus haut atteint auparavant : ' +
    'c\'est ce que vous auriez vu sur votre relevé.</p>';
}

/* Aides d'affichage partagees (gardees des anciennes vues Synthese et Risque) */
function cellulePct(v, bon, mauvais, dec) {
  if (v === null || v === undefined || isNaN(v)) return '—';
  return '<span class="pastille-val' + teinte(v, bon, mauvais) + '">' +
         nb(v, dec === undefined ? 1 : dec) + ' %</span>';
}

function couleurConfiance(c) {
  return { 'Certaine': 'verte', 'Bonne': 'verte', 'Approchante': 'orange',
           'Moyenne': 'orange', 'Faible': 'rouge' }[c] || 'grise';
}

/* Aides d'affichage partagees (gardees des anciennes vues Synthese et Risque) */
function couleurCorrelation(v) {
  if (v === null || v === undefined) return 'transparent';
  var t = Math.max(0, Math.min(1, (v + 1) / 2));
  var r, g, b;
  if (t < 0.5) { var k = t / 0.5; r = Math.round(70 + k * 170); g = Math.round(150 + k * 80); b = Math.round(210 - k * 50); }
  else { var k2 = (t - 0.5) / 0.5; r = 240; g = Math.round(230 - k2 * 130); b = Math.round(160 - k2 * 120); }
  return 'rgb(' + r + ',' + g + ',' + b + ')';
}

function etiquetteSource(c) {
  if (!c || !c.type_source) return '<span class="etiq grise">—</span>';
  var m = {
    ssga: ['verte', 'Composition intégrale'],
    wikipedia: ['verte', 'Composition intégrale'],
    derive: ['verte', 'Composition intégrale'],
    composite: ['bleue', 'Reconstituée'],
    direct: ['verte', 'Titre en direct'],
    yahoo_top10: ['orange', 'Top 10 seulement'],
    hors_actions: ['grise', 'Hors actions'],
    or: ['verte', 'Or physique'],
    aucune: ['rouge', 'Inconnue']
  }[c.type_source] || ['grise', c.type_source];
  var extra = c.nombre_lignes > 1 ? ' (' + c.nombre_lignes + ')' : '';
  return '<span class="etiq ' + m[0] + '" title="' + echapper(c.origine || '') + '">' +
         m[1] + extra + '</span>';
}

/* Aides d'affichage partagees (gardees des anciennes vues Synthese et Risque) */
function indicateur(titre, valeur, note, classe) {
  return '<div class="indicateur"><span class="titre">' + titre + '</span>' +
         '<span class="valeur ' + (classe || '') + '">' + valeur + '</span>' +
         (note ? '<span class="note">' + note + '</span>' : '') + '</div>';
}

/* Coloration des cellules : vert quand la valeur est favorable, rouge quand
   elle ne l'est pas. Les seuils sont volontairement larges — ils signalent,
   ils ne jugent pas : une marge brute de 30 % est faible pour un logiciel
   et excellente pour un distributeur. */
function teinte(valeur, bon, mauvais) {
  if (valeur === null || valeur === undefined || isNaN(valeur)) return '';
  if (bon > mauvais) return valeur >= bon ? ' cell-bon' : (valeur <= mauvais ? ' cell-mauvais' : '');
  return valeur <= bon ? ' cell-bon' : (valeur >= mauvais ? ' cell-mauvais' : '');
}

/* ===============================================================
   8. Vue : transparence
   =============================================================== */

function barresColorees(objet, limite) {
  var entrees = Object.keys(objet).map(function (k) { return [k, objet[k]]; });
  entrees.sort(function (a, b) { return b[1] - a[1]; });
  if (!entrees.length) return '<p class="attente">Non disponible.</p>';
  var maxi = entrees[0][1] || 1;
  return entrees.slice(0, limite || 12).map(function (e, i) {
    return '<div class="barre-ligne">' +
      '<span class="nom" title="' + echapper(e[0]) + '">' +
      '<span class="pastille" style="background:' + couleurRang(i) + '"></span>' +
      echapper(e[0]) + '</span>' +
      '<span class="barre-piste"><span class="barre-valeur" style="width:' +
      (e[1] / maxi * 100).toFixed(1) + '%;background:' + couleurRang(i) + '"></span></span>' +
      '<span class="pct">' + nb(e[1], 1) + ' %</span></div>';
  }).join('');
}

/* Exposition réelle (Transparence) : poids du jour, à l'instant présent. */
var TAILLES_EXPOSITION = [15, 20, 30, 50];

function dessinerTransparence() {
  var R = etat.rapport, T = R.transparence;
  var h = '';

  // --- Indicateurs -----------------------------------------------------------
  h += '<div class="carte"><h2>Votre exposition réelle</h2>' +
       '<p class="aide">Chaque ETF est ouvert pour remonter aux titres qu\'il détient. Un titre présent dans plusieurs ' +
       'lignes n\'apparaît qu\'une fois, avec son poids cumulé' + ', aux poids du jour (quantités × cours actuels)' + '.</p>' +
       '<div class="indicateurs">' +
       indicateur('Poids des 10 premiers', pct(T.poids_top10, 1), 'après transparence') +
       indicateur('Concentration', nb(T.concentration, 1), 'indice de Herfindahl (0–100)') +
       indicateur('Équivalent lignes', T.equivalent_lignes ? nb(T.equivalent_lignes, 0) : '—', 'portefeuille équipondéré comparable') +
       indicateur('Part non détaillée', pct(T.poids_non_detaille, 1), 'fonds dont seul le haut de la composition est publié') +
       '</div><p class="repartition-compacte">' +
         '<span><b>' + pct(T.poids_direct, 1) + '</b> détenu en direct</span>' +
         '<span><b>' + pct(T.poids_via_fonds, 1) + '</b> via des fonds</span>' +
         (T.poids_hors_actions > 0.05 ? '<span><b>' + pct(T.poids_hors_actions, 1) + '</b> hors actions (crypto, obligations…)</span>' : '') +
         '<span>' + nb(T.nombre_titres, 0) + ' titres distincts</span></p></div>';

  // --- Répartitions (remontées) ------------------------------------------------
  var zones = T.zones, titreZones = 'Par zone (devise des titres)', noteZones = '';
  if (R.pays && R.pays.disponible) {
    zones = {};
    R.pays.pays.slice(0, 9).forEach(function (p) { zones[p.nom] = p.poids; });
    var restePays = R.pays.pays.slice(9).reduce(function (s, p) { return s + p.poids; }, 0);
    if (restePays > 0.01) zones['Autres pays'] = restePays;
    var autre = Object.keys(R.pays.autre).reduce(function (s, k) { return s + R.pays.autre[k].poids; }, 0);
    if (autre > 0.01) zones['Autre (or, crypto…)'] = autre;
    var nonId = Object.keys(R.pays.non_identifie).reduce(function (s, k) { return s + R.pays.non_identifie[k].poids; }, 0);
    if (nonId > 0.01) zones['Non identifié'] = nonId;
    titreZones = 'Par pays des sociétés';
    noteZones = '<p class="aide">Pays du siège ; carte détaillée : Tableau de bord → Répartition.</p>';
  }
  h += '<div class="carte"><h2>Répartitions</h2>' +
       '<p class="aide">Calculées sur vos titres réels, après ouverture des ETF. Survolez un secteur pour lire sa valeur.</p>' +
       '<div class="grille trois">' +
       '<div><h3>Par secteur</h3>' + anneau(T.secteurs, 'Répartition sectorielle', 8) +
       '<p class="aide">Calculé sur ' + pct(T.part_secteurs_connue, 0) + ' du portefeuille.</p></div>' +
       '<div><h3>' + titreZones + '</h3>' + anneau(zones, 'Répartition géographique', Object.keys(zones).length) + noteZones + '</div>' +
       '<div><h3>Par devise</h3>' + anneau(T.devises, 'Répartition par devise', 8) + '</div>' +
       '</div></div>';

  // --- Principales expositions, avec la part venant de chaque ligne ------------
  h += '<div class="carte" id="carte-expositions"></div>';

  // --- Origine des compositions --------------------------------------------------
  h += '<div class="carte"><h2>Origine des compositions</h2>' +
       '<p class="aide">Si un ETF est mal reconnu, rattachez-le manuellement au bon indice : ' +
       'la correction est enregistrée et réutilisée pour vos prochaines analyses.</p>';
  R.lignes.forEach(function (l) {
    var reco = l.reconnaissance || {}, c = l.composition || {};
    h += '<details><summary>' + echapper(l.ticker) + ' — ' + echapper((l.nom || '').slice(0, 58)) + ' ' + etiquetteSource(c) + '</summary>';
    h += '<table class="fiche"><tbody>' +
      '<tr><th>Indice retenu</th><td>' + echapper(reco.nom || reco.classe_hors_actions || 'aucun') +
        (reco.confiance ? ' <span class="etiq ' + couleurConfiance(reco.confiance) + '">confiance ' + echapper(reco.confiance.toLowerCase()) + '</span>' : '') + '</td></tr>' +
      '<tr><th>Reconnu par</th><td>' + echapper(traduireOrigine(reco.origine)) + '</td></tr>' +
      '<tr><th>Nom analysé</th><td><code>' + echapper(reco.nom_nettoye || '—') + '</code> ' +
        '<span class="aide">(nom du fonds débarrassé de l\'émetteur et de la part)</span></td></tr>' +
      '<tr><th>Source</th><td>' + echapper(c.origine || '—') + (c.date ? ' · arrêtée au ' + echapper(c.date) : '') + '</td></tr>' +
      '<tr><th>Lignes récupérées</th><td>' + nb(c.nombre_lignes, 0) + ' · couverture ' + pct(c.couverture, 1) + '</td></tr>' +
      (reco.attributs ? '<tr><th>Caractéristiques</th><td>' + attributsHtml(reco.attributs) + '</td></tr>' : '') +
      (c.note ? '<tr><th>Note</th><td class="aide">' + echapper(c.note) + '</td></tr>' : '') +
      '<tr><th>Rattacher à</th><td>' + selecteurIndice(l.ticker, reco.id) + '</td></tr>' +
      '</tbody></table></details>';
  });
  h += '</div>';

  q('#transparence-contenu').innerHTML = h;
  dessinerExpositions();
  brancherSelecteurs();
}

/* Les N premiers titres après transparence ; pour chacun, la part qui vient de chaque ligne
   détenue (ex. Apple 5 % = 3 % via un ETF MSCI World + 2 % via un ETF Nasdaq). */
function dessinerExpositions() {
  var zone = q('#carte-expositions'), T = etat.rapport.transparence;
  if (!zone) return;
  if (etat.tailleExposition === undefined) {          // préférences mémorisées (15 par défaut)
    etat.tailleExposition = TAILLES_EXPOSITION.indexOf(+relire('tailleExposition')) >= 0 ? +relire('tailleExposition') : 15;
    etat.seulementPlusieurs = relire('seulementPlusieurs') === '1';
  }
  var tous = (T.sous_jacents || []).map(function (s, i) { return Object.assign({}, s, { rang: i + 1 }); });
  var liste = etat.seulementPlusieurs ? tous.filter(function (s) { return (s.via || []).length > 1; }) : tous;
  liste = liste.slice(0, etat.tailleExposition);
  var maxi = liste.reduce(function (m, s) { return Math.max(m, s.poids); }, 0) || 1;
  var col = [
    { cle: 'rang', titre: '#', num: true },
    { cle: 'nom', titre: 'Titre', rendu: function (s) {
        return '<b>' + echapper((s.nom || '').slice(0, 42)) + '</b>' + (s.ticker ? ' <small class="aide">' + echapper(s.ticker) + '</small>' : ''); } },
    { cle: 'poids', titre: 'Poids', num: true, rendu: function (s) {
        return '<span class="barre-expo"><i style="width:' + (s.poids / maxi * 100).toFixed(1) + '%"></i></span><strong>' + pct(s.poids, 2) + '</strong>'; } },
    { cle: 'via', titre: 'Provenance', tri: function (s) { return (s.via || []).length; }, rendu: function (s) {
        var sources = s.sources || {};
        var cles = Object.keys(sources).length ? Object.keys(sources) : (s.via || []);
        cles.sort(function (a, b) { return (sources[b] || 0) - (sources[a] || 0); });
        return '<span class="provenance">' + cles.map(function (v) {
          var comptes = (etat.rapport.comptes_par_ticker || {})[v];
          return '<span class="etiq bleue" title="' + echapper(v + (comptes ? ' · détenu dans ' + comptes.join(', ') : '')) + '">' +
            echapper(v) + (sources[v] !== undefined ? ' <b>' + pct(sources[v], 2) + '</b>' : '') +
            (comptes ? ' <small>' + echapper(comptes.join('+')) + '</small>' : '') + '</span>';
        }).join(' ') + '</span>'; } }
  ];
  var nbPlusieurs = tous.filter(function (s) { return (s.via || []).length > 1; }).length;
  zone.innerHTML = '<div class="titre-carte"><div><h2>Principales expositions</h2>' +
      '<span class="aide">poids dans le périmètre, et combien vient de chaque ligne détenue</span></div>' +
      '<div class="outils-graphe"><label class="case aide"><input type="checkbox" id="seulement-plusieurs"' + (etat.seulementPlusieurs ? ' checked' : '') +
      '> seulement les titres détenus via plusieurs lignes (' + nbPlusieurs + ')</label>' +
      '<div class="segment" id="taille-exposition">' + TAILLES_EXPOSITION.map(function (n) {
        return '<button data-taille="' + n + '"' + (n === etat.tailleExposition ? ' class="actif"' : '') + '>' + n + '</button>'; }).join('') +
      '</div></div></div>' +
    (liste.length ? tableauTriable(col, liste, { cle: 'poids', sens: -1 }, 'compact table-expositions')
                  : '<p class="attente">Aucun titre détenu via plusieurs lignes.</p>');
  qq('#taille-exposition button').forEach(function (b) {
    b.addEventListener('click', function () { etat.tailleExposition = +b.dataset.taille; memoriser('tailleExposition', etat.tailleExposition); dessinerExpositions(); });
  });
  q('#seulement-plusieurs').addEventListener('change', function () {
    etat.seulementPlusieurs = this.checked; memoriser('seulementPlusieurs', this.checked ? '1' : '0'); dessinerExpositions();
  });
}

function traduireOrigine(o) {
  return {
    'ticker-indice': 'Le code saisi désigne directement un indice',
    'manuelle': 'Rattachement manuel que vous avez enregistré',
    'nom': 'Analyse du nom du fonds',
    'hors-actions': 'Nom identifiant une classe d\'actifs hors actions'
  }[o] || o || '—';
}

function attributsHtml(a) {
  var out = [];
  if (a.replication) out.push('<span class="etiq bleue">' + echapper(a.replication) + '</span>');
  if (a.distribution) out.push('<span class="etiq grise">' + echapper(a.distribution) + '</span>');
  if (a.pea) out.push('<span class="etiq verte">PEA</span>');
  if (a.couvert) out.push('<span class="etiq bleue">Change couvert</span>');
  if (a.levier) out.push('<span class="etiq rouge">Effet de levier</span>');
  if (a.inverse) out.push('<span class="etiq rouge">Inverse</span>');
  return out.length ? out.join(' ') : '<span class="aide">aucune particularité détectée</span>';
}

function selecteurIndice(ticker, actuel) {
  var opts = '<option value="">— détection automatique —</option>';
  etat.registreIndices.forEach(function (i) {
    opts += '<option value="' + echapper(i.id) + '"' + (i.id === actuel ? ' selected' : '') + '>' +
            echapper(i.nom) + ' (' + echapper(i.famille) + ')</option>';
  });
  return '<select data-rattache="' + echapper(ticker) + '">' + opts + '</select>';
}

function brancherSelecteurs() {
  qq('[data-rattache]').forEach(function (sel) {
    sel.addEventListener('change', async function () {
      voile(true, 'Enregistrement du rattachement…');
      try {
        await appel('/api/correspondance', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ticker: sel.dataset.rattache, indice: sel.value || null })
        });
        voile(false);
        await relancerAnalyse();
        activerOnglet('transparence');
      } catch (e) { voile(false); alert('Erreur : ' + e.message); }
    });
  });
}

/* ===============================================================
   12. Demarrage
   =============================================================== */

async function demarrer() {
  qq('.onglet').forEach(function (o) {
    o.addEventListener('click', function () {
      if (!o.disabled) activerOnglet(o.dataset.vue);
    });
  });

  try {
    var d = await appel('/api/indices');
    etat.registreIndices = d.indices;
    etat.correspondances = d.manuelles;
  } catch (e) { /* le registre n'est utile que pour le rattachement manuel */ }
}

demarrer();

/* ===============================================================
   Animations (fluidité) : anneaux en balayage circulaire, courbes de gauche à droite,
   cartes en fondu, à l'apparition seulement (voir nouvelleVue). Désactivé si le système
   demande moins d'animations (prefers-reduced-motion).
   =============================================================== */
/* Une animation ne se joue qu'à l'APPARITION d'un graphique : à l'ouverture d'une page ou
   d'un onglet, ou quand un graphique apparaît pour la première fois dans sa zone. Un
   graphique redessiné à la même place (actualisation des cours, changement de période)
   ne se rejoue pas. Les cartes ne s'animent qu'à l'ouverture de la vue. */
var ZONES_ANIMEES = {}, DEBUT_VUE = Date.now();
function nouvelleVue() { ZONES_ANIMEES = {}; DEBUT_VUE = Date.now(); }
document.addEventListener('click', function (ev) {
  var c = ev.target.closest ? ev.target.closest('[data-page],[data-sous],[data-onglet],[data-onglet-risque],[data-mode-variations],[data-reco]') : null;
  if (c) nouvelleVue();
}, true);

var ANIMATIONS = [
  ['svg.anneau, svg.donut', 'anime-anneau'],
  ['svg.graphique, .barres-variations svg, .conteneur-comparaison svg, svg.courbe', 'anime-trace'],
  ['.conteneur-monde svg', 'anime-fondu']
];

function zoneGraphe(el) {
  var parent = el.parentElement;
  while (parent && !parent.id) parent = parent.parentElement;
  return (parent ? parent.id : 'page') + '|' + (el.getAttribute('class') || '').split(' ')[0];
}

(function () {
  if (!window.MutationObserver || !document.body) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  new MutationObserver(function (mutations) {
    var ouverture = Date.now() - DEBUT_VUE < 1500;
    mutations.forEach(function (m) {
      m.addedNodes.forEach(function (n) {
        if (n.nodeType !== 1) return;
        ANIMATIONS.forEach(function (a) {
          var cibles = [];
          if (n.matches && n.matches(a[0])) cibles.push(n);
          if (n.querySelectorAll) n.querySelectorAll(a[0]).forEach(function (x) { cibles.push(x); });
          cibles.forEach(function (x) {
            var cle = zoneGraphe(x);
            if (ZONES_ANIMEES[cle]) return;          // déjà apparu dans cette zone : pas de nouvelle animation
            ZONES_ANIMEES[cle] = true;
            x.classList.add(a[1]);
          });
        });
        if (ouverture) {
          if (n.matches && n.matches('.carte')) n.classList.add('anime-entree');
          if (n.querySelectorAll) n.querySelectorAll('.carte').forEach(function (x) { x.classList.add('anime-entree'); });
        }
      });
    });
  }).observe(document.body, { childList: true, subtree: true });
})();

/* ===============================================================
   Bulle de lecture des courbes (comme les logiciels de bourse) :
   au survol (ou au doigt), une étiquette suit le curseur et un point
   se pose sur chaque courbe à la date lue. Commune à tous les graphiques :
   chaque graphique fournit son texte de lecture, « date · libellé : valeur · … ».
   Les points sont posés sur les polylignes tracées (data-sans-point les exclut),
   au sommet le plus proche de l'abscisse du curseur.
   =============================================================== */
function bulleGraphe(boite, ev, html) {
  var svg = boite && boite.querySelector('svg');
  if (!svg || !html) return;
  if (getComputedStyle(boite).position === 'static') boite.style.position = 'relative';
  var vb = (svg.getAttribute('viewBox') || '0 0 1000 250').split(/\s+/).map(Number);
  var rs = svg.getBoundingClientRect(), rb = boite.getBoundingClientRect();
  var cx = ev.touches ? ev.touches[0].clientX : ev.clientX;
  var xv = (cx - rs.left) / rs.width * vb[2];

  // Points : un par courbe, au sommet le plus proche
  var anciens = boite.querySelectorAll('.point-graphe');
  anciens.forEach(function (p) { p.remove(); });
  var premierY = null;
  svg.querySelectorAll('polyline').forEach(function (pl) {
    if (pl.hasAttribute('data-sans-point')) return;
    var pts = (pl.getAttribute('points') || '').trim().split(/\s+/);
    if (pts.length < 2) return;
    var meilleur = null, ecart = Infinity;
    for (var k = 0; k < pts.length; k++) {
      var c = pts[k].split(','), d = Math.abs(+c[0] - xv);
      if (d < ecart) { ecart = d; meilleur = c; }
    }
    if (!meilleur || ecart > vb[2] / Math.max(pts.length, 2) * 3) return;
    var px = rs.left - rb.left + (+meilleur[0]) / vb[2] * rs.width;
    var py = rs.top - rb.top + (+meilleur[1]) / vb[3] * rs.height;
    var point = document.createElement('span');
    point.className = 'point-graphe';
    point.style.left = px + 'px';
    point.style.top = py + 'px';
    point.style.background = pl.getAttribute('stroke') || 'var(--accent)';
    boite.appendChild(point);
    if (premierY === null) premierY = py;
  });

  // Étiquette : la date en titre, puis une ligne par valeur
  var morceaux = String(html).split(' · ');
  var bulle = boite.querySelector('.bulle-graphe');
  if (!bulle) {
    bulle = document.createElement('div');
    bulle.className = 'bulle-graphe';
    boite.appendChild(bulle);
    boite.addEventListener('mouseleave', function () { masquerBulle(boite); });
    boite.addEventListener('touchend', function () { setTimeout(function () { masquerBulle(boite); }, 1500); });
  }
  bulle.innerHTML = '<div class="bulle-titre">' + morceaux[0] + '</div>' +
    morceaux.slice(1).map(function (m) { return '<div class="bulle-ligne">' + m + '</div>'; }).join('');
  bulle.hidden = false;
  var x = cx - rb.left, largeur = bulle.offsetWidth, hauteur = bulle.offsetHeight;
  var gauche = x + 14 + largeur > rb.width ? x - 14 - largeur : x + 14;
  var haut = (premierY === null ? 10 : premierY - hauteur - 12);
  if (haut < 0) haut = (premierY || 0) + 14;
  bulle.style.left = Math.max(0, gauche) + 'px';
  bulle.style.top = Math.min(haut, rb.height - hauteur) + 'px';
}

function masquerBulle(boite) {
  var b = boite.querySelector('.bulle-graphe');
  if (b) b.hidden = true;
  boite.querySelectorAll('.point-graphe').forEach(function (p) { p.remove(); });
}

/* ===============================================================
   Mesure d'une période au clic glissé : la zone choisie s'ombre et une
   étiquette donne la performance entre ses deux dates. Commune au capital,
   aux comparaisons et aux cours des sociétés. Chaque graphique fournit
   ses dates triées (o.points), ses marges et o.mesurer(a, b), qui renvoie
   { pct, lignes } entre deux rangs. Les bornes sont gardées en DATES : un
   graphique redessiné (cours actualisés) retrouve sa sélection ; changer
   de période (o.contexte) l'efface. Un simple clic ou Échap aussi.
   =============================================================== */
var SELECTIONS = {};      // clé du graphique -> { boite, o, contexte, de, a }
var GLISSE = null;        // { cle, origine } pendant que le bouton est enfoncé

function selectionGraphe(cle, boite, o) {
  var S = SELECTIONS[cle];
  if (!S || S.contexte !== o.contexte) S = SELECTIONS[cle] = { contexte: o.contexte, de: null, a: null };
  S.boite = boite; S.o = o;
  boite.classList.add('mesurable');
  boite.addEventListener('mousedown', function (ev) {
    if (ev.button !== 0 || o.points.length < 2) return;
    ev.preventDefault();                       // sinon le glissé sélectionne le texte de la page
    S.de = S.a = null;
    GLISSE = { cle: cle, origine: o.points[rangSous(S, ev)] };
    dessinerSelection(S);
  });
  dessinerSelection(S);
}

function rangSous(S, ev) {
  var r = S.boite.querySelector('svg').getBoundingClientRect(), n = S.o.points.length;
  var px = (ev.clientX - r.left) / r.width * 1000;
  return Math.max(0, Math.min(n - 1, Math.round((px - S.o.gauche) / (1000 - S.o.gauche - S.o.droite) * (n - 1))));
}

/* Dernier point à cette date ou avant ; -1 si la date précède le graphique. */
function rangDate(points, d) {
  for (var i = points.length - 1; i >= 0; i--) if (points[i] <= d) return i;
  return -1;
}

function dessinerSelection(S) {
  var svg = S.boite.querySelector('svg');
  S.boite.querySelectorAll('.zone-selection, .etiquette-selection').forEach(function (e) { e.remove(); });
  if (S.de === null || !svg) return;
  var a = rangDate(S.o.points, S.de), b = rangDate(S.o.points, S.a);
  if (a < 0 || b <= a) return;
  var m = S.o.mesurer(a, b), n = S.o.points.length, H = +svg.getAttribute('viewBox').split(/\s+/)[3];
  function x(i) { return S.o.gauche + i / (n - 1) * (1000 - S.o.gauche - S.o.droite); }
  var sens = vide(m.pct) ? 'neutre' : (m.pct >= 0 ? 'hausse' : 'baisse');
  var zone = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  zone.setAttribute('class', 'zone-selection ' + sens);
  zone.setAttribute('x', x(a)); zone.setAttribute('width', x(b) - x(a));
  zone.setAttribute('y', S.o.haut); zone.setAttribute('height', H - S.o.haut - S.o.bas);
  svg.insertBefore(zone, svg.firstChild);
  var e = document.createElement('div');
  e.className = 'etiquette-selection ' + sens;
  e.innerHTML = '<b>' + (vide(m.pct) ? 'n.d.' : (m.pct >= 0 ? '+' : '') + nb(m.pct, 2) + ' %') + '</b>' +
    m.lignes.filter(Boolean).map(function (l) { return '<span>' + l + '</span>'; }).join('');
  S.boite.appendChild(e);
  var rs = svg.getBoundingClientRect(), rb = S.boite.getBoundingClientRect();
  var centre = rs.left - rb.left + (x(a) + x(b)) / 2000 * rs.width;
  var gauche = Math.max(0, Math.min(rb.width - e.offsetWidth, centre - e.offsetWidth / 2)), larg = e.offsetWidth, ht = e.offsetHeight;
  // En haut ou en bas du graphique : du côté où elle cache le moins les courbes
  var hautPx = S.o.haut / H * rs.height + 4, basPx = (H - S.o.bas) / H * rs.height - ht - 4, caches = [0, 0];
  svg.querySelectorAll('polyline').forEach(function (pl) {
    (pl.getAttribute('points') || '').trim().split(/\s+/).forEach(function (p) {
      var c = p.split(','), px = rs.left - rb.left + c[0] / 1000 * rs.width, py = c[1] / H * rs.height;
      if (px < gauche || px > gauche + larg) return;
      if (py < hautPx + ht) caches[0]++;
      if (py > basPx) caches[1]++;
    });
  });
  e.style.left = gauche + 'px';
  e.style.top = (rs.top - rb.top + (caches[1] < caches[0] ? basPx : hautPx)) + 'px';
}

window.addEventListener('mousemove', function (ev) {
  if (!GLISSE) return;
  var S = SELECTIONS[GLISSE.cle];
  if (!S.boite.isConnected || !(ev.buttons & 1)) { GLISSE = null; return; }   // bouton relâché hors de la fenêtre
  var ici = S.o.points[rangSous(S, ev)], d = GLISSE.origine;
  S.de = ici === d ? null : (ici < d ? ici : d);
  S.a = ici === d ? null : (ici < d ? d : ici);
  masquerBulle(S.boite);
  dessinerSelection(S);
});
window.addEventListener('mouseup', function () { GLISSE = null; });
document.addEventListener('keydown', function (ev) {
  if (ev.key !== 'Escape') return;
  GLISSE = null;
  Object.keys(SELECTIONS).forEach(function (k) {
    var S = SELECTIONS[k];
    S.de = S.a = null;
    if (S.boite.isConnected) dessinerSelection(S);
  });
});

/* Variation entre deux rangs d'une série, en % ; null si une borne manque. */
function variationEntre(serie, a, b) {
  return !serie || vide(serie[a]) || vide(serie[b]) || !(serie[a] > 0) ? null : (serie[b] / serie[a] - 1) * 100;
}

/* Ligne « indice : +3,1 % · écart −2,0 pts » de l'étiquette. */
function ligneEcart(nom, pct, pctRef) {
  if (vide(pctRef)) return '';
  return echapper(nom) + ' <i>' + (pctRef >= 0 ? '+' : '') + nb(pctRef, 2) + ' %</i>' +
    (vide(pct) ? '' : ' · écart <i>' + (pct - pctRef >= 0 ? '+' : '') + nb(pct - pctRef, 2) + ' pts</i>');
}

/* Copie d'essai (Looktrough.exe avec ESSAI.txt à côté) : bandeau permanent, pour ne jamais la
   confondre avec le vrai logiciel. */
(function () {
  fetch('/api/identite').then(function (r) { return r.json(); }).then(function (d) {
    if (!/essai/i.test(d.logiciel || '')) return;
    document.title = d.logiciel;
    var b = document.createElement('div');
    b.className = 'bandeau-essai';
    b.textContent = 'COPIE D\u2019ESSAI : données isolées (dossier « Donnees » à côté du programme), sans lien avec votre vrai portefeuille';
    document.body.insertBefore(b, document.body.firstChild);
  }).catch(function () { /* identité indisponible : rien à signaler */ });
})();

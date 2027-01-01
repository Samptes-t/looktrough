/* Looktrough — onglet « Entreprises » (phase 3).
   Page d'une société : en-tête, graphique du cours, chiffres clés,
   constructeur de graphiques (épinglables), états financiers exportables.
   Sources : SEC EDGAR (XBRL) quand la société y dépose, Yahoo sinon.
   Chaque chiffre porte sa source ; une donnée absente est « n.d. ». */

'use strict';

var ENT = {
  ticker: null, fiche: null, etats: null, cours: null, comparaison: null,
  periode: relire('entPeriode') || '1A', base100: false,
  constructeur: { metriques: ['chiffre_affaires', 'resultat_net'], frequence: 'annuel', type: 'barres', societes: [] },
  onglet: 'resultat', frequenceTable: 'annuel', graphiques: []
};

var PERIODES_ENT = ['1J', '5J', '1M', '6M', 'YTD', '1A', '5A', 'MAX'];
var GROUPES_METRIQUES = [
  ['Compte de résultat', ['chiffre_affaires', 'resultat_brut', 'resultat_operationnel', 'ebitda', 'resultat_net', 'bpa', 'actions']],
  ['Flux de trésorerie', ['flux_exploitation', 'capex', 'fcf', 'dividendes_verses', 'dpa']],
  ['Bilan', ['tresorerie', 'dette', 'dette_nette', 'capitaux_propres', 'actif_total']],
  ['Marges et ratios', ['marge_brute', 'marge_operationnelle', 'marge_nette', 'marge_fcf', 'croissance_ca', 'roe', 'dette_nette_ebitda', 'dette_fcf']]
];
var TABLES = {
  resultat: ['chiffre_affaires', 'cout_ventes', 'resultat_brut', 'resultat_operationnel', 'amortissements', 'ebitda', 'resultat_net', 'bpa', 'actions',
             'marge_brute', 'marge_operationnelle', 'marge_nette', 'croissance_ca'],
  bilan: ['tresorerie', 'dette', 'dette_nette', 'capitaux_propres', 'actif_total', 'passif_total', 'roe'],
  flux: ['flux_exploitation', 'capex', 'fcf', 'marge_fcf', 'dividendes_verses', 'dpa', 'dette_nette_ebitda', 'dette_fcf']
};
var NOMS_METRIQUES = {};   // rempli à la première lecture des états

/* ===============================================================
   1. Entrée : recherche et ouverture d'une société
   =============================================================== */

function ouvrirEntreprises() {
  if (!q('#ent-recherche')) dessinerRechercheEntreprise();
  if (!ENT.ticker) {
    var dernier = (relire('entRecents') || '').split(',').filter(Boolean)[0];
    if (dernier) ouvrirSociete(dernier, true);
  }
}

function dessinerRechercheEntreprise() {
  q('#page-entreprises').innerHTML =
    '<div class="carte barre-entreprise"><div class="champ-recherche ajout-titre"><input type="text" id="ent-recherche" ' +
    'placeholder="Rechercher une société : nom ou ticker…" autocomplete="off"><div class="suggestions" id="ent-recherche-sugg"></div></div>' +
    '<div id="ent-recents" class="recents"></div></div><div id="ent-contenu"></div>';
  var champ = q('#ent-recherche'), boite = q('#ent-recherche-sugg'), minuteur = null;
  champ.addEventListener('input', function () {
    clearTimeout(minuteur);
    var texte = champ.value.trim();
    minuteur = setTimeout(async function () {
      if (texte.length < 2) { boite.classList.remove('visible'); return; }
      try {
        var d = await appel('/api/recherche?q=' + encodeURIComponent(texte));
        boite.innerHTML = d.resultats.map(function (r) {
          return '<div class="suggestion" data-code="' + echapper(r.ticker) + '"><span class="code">' + echapper(r.ticker) +
            '</span> ' + echapper(r.nom) + '<div class="detail">' + echapper((r.classe || r.type || '') + ' · ' + (r.place || '')) + '</div></div>';
        }).join('');
        boite.classList.toggle('visible', d.resultats.length > 0);
      } catch (e) { boite.classList.remove('visible'); }
    }, 280);
  });
  champ.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter' && champ.value.trim()) { boite.classList.remove('visible'); ouvrirSociete(champ.value.trim().toUpperCase()); }
  });
  boite.addEventListener('click', function (ev) {
    var s = ev.target.closest('.suggestion');
    if (s) { boite.classList.remove('visible'); champ.value = ''; ouvrirSociete(s.dataset.code); }
  });
  dessinerRecents();
}

function dessinerRecents() {
  var r = (relire('entRecents') || '').split(',').filter(Boolean);
  var zone = q('#ent-recents');
  if (!zone) return;
  zone.innerHTML = r.length ? '<span class="aide">Récents :</span> ' + r.map(function (t) {
    return '<button class="bouton-mini" data-societe="' + echapper(t) + '">' + echapper(t) + '</button>'; }).join(' ') : '';
}

async function ouvrirSociete(ticker, sansNavigation) {
  ticker = (ticker || '').toUpperCase();
  if (!sansNavigation) activerPage('entreprises');
  if (!q('#ent-recherche')) dessinerRechercheEntreprise();
  ENT.ticker = ticker; ENT.fiche = null; ENT.etats = null; ENT.cours = null; ENT.comparaison = null; ENT.ratios = null;
  ENT.constructeur.societes = [ticker];
  var recents = [ticker].concat((relire('entRecents') || '').split(',').filter(function (t) { return t && t !== ticker; })).slice(0, 8);
  memoriser('entRecents', recents.join(','));
  dessinerRecents();
  q('#ent-contenu').innerHTML = '<p class="attente">Chargement de ' + echapper(ticker) + '…</p>';
  try {
    ENT.fiche = await appel('/api/entreprises/fiche?ticker=' + encodeURIComponent(ticker));
  } catch (e) {
    q('#ent-contenu').innerHTML = '<div class="carte"><p class="message erreur">' + echapper(e.message) + '</p></div>';
    return;
  }
  if (ENT.ticker !== ticker) return;
  dessinerSociete();
  chargerCours();
  chargerEtats();
  chargerGraphiquesEpingles();
  chargerRatios();
  chargerSegments();
}

/* ===============================================================
   2 bis. Ratios et segments
   =============================================================== */

async function chargerRatios() {
  var t = ENT.ticker;
  try {
    var r = await appel('/api/entreprises/ratios?ticker=' + encodeURIComponent(t));
    if (ENT.ticker === t) dessinerRatios(r);
  } catch (e) { q('#ent-ratios').innerHTML = '<h2>Ratios</h2><p class="message erreur">' + echapper(e.message) + '</p>'; }
}

function valeurRatio(r) {
  if (r.statut === 'n.s.') return ns(r.cle === 'dette_nette_ebitda' ? 'EBITDA négatif ou nul' : (r.cle === 'dette_fcf' ? 'FCF négatif ou nul' : 'Bénéfices négatifs'));
  if (vide(r.valeur)) return nd('Composante non publiée ou indisponible');
  if (r.cle === 'dette_nette_ebitda' && r.valeur < 0) return '<span class="positif" title="Dette nette négative">trésorerie nette</span>';
  if (r.cle === 'ca_capitalisation') return nb(r.valeur, 3) + ' <small class="aide">(P/S ' + nb(1 / r.valeur, 1) + ')</small>';
  if (r.cle === 'dette_nette_ebitda' || r.cle === 'dette_fcf') return nb(r.valeur, 2) + ' x';
  return nb(r.valeur, 1);
}

function dessinerRatios(R) {
  var zone = q('#ent-ratios');
  var col = [
    { cle: 'libelle', titre: 'Ratio', rendu: function (r) { return '<b>' + echapper(r.libelle) + '</b>'; } },
    { cle: 'valeur', titre: 'Valeur', num: true, rendu: valeurRatio },
    { cle: 'periode', titre: 'Période', rendu: function (r) { return echapper(r.periode || '—'); } },
    { cle: 'formule', titre: 'Définition et source', rendu: function (r) {
        return '<small>' + echapper(r.formule) + '<br><span class="aide">Source : ' + echapper(r.source) + '</span>' +
          (r.change ? '<br><span class="texte-orange">' + echapper(r.change) + '</span>' : '') + '</small>'; } },
    { cle: 'historique', titre: 'Historique annuel', rendu: function (r) {
        if (!r.historique) return '';
        return '<small>' + r.historique.slice(-5).map(function (x) {
          return echapper(x.periode.slice(4, 8)) + ' : ' + (vide(x.valeur) ? 'n.d.' : (x.valeur < 0 && r.cle === 'dette_nette_ebitda' ? 'tréso. nette' : nb(x.valeur, 1) + ' x'));
        }).join(' · ') + '</small>'; } }
  ];
  ENT.ratios = R;
  dessinerChiffresCles();
  zone.hidden = false;
  zone.innerHTML = '<details><summary><b>Détail des ratios</b> <span class="aide">formules, sources et historique annuel</span></summary>' +
    tableauTriable(col, R.ratios, null, 'compact') +
    (R.raison ? '<p class="aide note-indispo">' + echapper(R.raison) + '</p>' : '') +
    '<p class="aide">Chaque ratio est calculé à partir de chiffres publiés, sur un même exercice, avec la formule affichée. ' +
    'Une composante non publiée donne n.d. ; un dénominateur négatif ou nul donne n.s. Rien n\'est estimé.</p></details>';
}

async function chargerSegments() {
  var t = ENT.ticker;
  try {
    var s = await appel('/api/entreprises/segments?ticker=' + encodeURIComponent(t));
    if (ENT.ticker === t) dessinerSegments(s);
  } catch (e) { q('#ent-segments').innerHTML = '<h2>Chiffre d\'affaires par segment</h2><p class="message erreur">' + echapper(e.message) + '</p>'; }
}

function dessinerSegments(S) {
  var zone = q('#ent-segments');
  if (!S.disponible) {
    zone.innerHTML = '<h2>Chiffre d\'affaires par segment</h2><p class="aide note-indispo">' + echapper(S.raison) + '</p>';
    return;
  }
  var cles = Object.keys(S.axes);
  var actif = cles.indexOf(ENT.axeSegments) >= 0 ? ENT.axeSegments : cles[0];
  var A = S.axes[actif];
  var h = '<div class="titre-avec-action"><h2>Chiffre d\'affaires par segment</h2><div class="bascule" id="ent-axes">' +
    cles.map(function (k) { return '<button class="bouton-periode' + (k === actif ? ' actif' : '') + '" data-axe="' + k + '">' + echapper(S.axes[k].libelle) + '</button>'; }).join('') +
    '</div></div>' + grapheEmpile(A) +
    '<div class="defilement"><table class="compact petit etats"><thead><tr><th>' + echapper(A.libelle) + ' (' + echapper(S.devise || '') + ')</th>' +
    A.periodes.map(function (p) { return '<th class="num">' + echapper(p.libelle) + '</th>'; }).join('') + '<th class="num">Part (dernier ex.)</th><th class="num">Variation 1 an</th></tr></thead><tbody>' +
    A.membres.map(function (m, i) {
      var n = m.valeurs.length, der = m.valeurs[n - 1], prec = m.valeurs[n - 2], total = A.total[n - 1];
      return '<tr><th><span class="pastille" style="background:' + COULEURS_SERIES[i % COULEURS_SERIES.length] + '"></span>' + echapper(m.libelle) + '</th>' +
        m.valeurs.map(function (v) { return '<td class="num">' + (vide(v) ? nd('Non publié pour cet exercice') : grosNombre(v)) + '</td>'; }).join('') +
        '<td class="num">' + (vide(der) || !total ? nd() : nb(der / total * 100, 1) + ' %') + '</td>' +
        '<td class="num">' + (vide(der) || vide(prec) || !prec ? nd() : signe((der / prec - 1) * 100, 1)) + '</td></tr>';
    }).join('') +
    '<tr class="ligne-total"><th>Total publié</th>' + A.total.map(function (v) { return '<td class="num">' + (vide(v) ? nd() : grosNombre(v)) + '</td>'; }).join('') + '<td></td><td></td></tr>' +
    '<tr><th>Les postes s\'additionnent au total ?</th>' + A.partition.map(function (ok) {
      return '<td class="num">' + (ok ? '<span class="etiq verte">oui</span>' : '<span class="etiq orange" title="Poste non publié cette année-là, ou ventilation qui se recoupe">non</span>') + '</td>'; }).join('') +
    '<td></td><td></td></tr></tbody></table></div>' +
    (A.sous_totaux_retires.length ? '<p class="aide">Sous-totaux retirés pour éviter un double comptage : ' + echapper(A.sous_totaux_retires.join(', ')) + '.</p>' : '') +
    '<p class="aide">Source : ' + echapper(S.source) + '. Chiffres tels que déclarés par la société, exercice par exercice ; ' +
    'quand les postes ne retombent pas sur le total publié, ils sont montrés sans être présentés comme une répartition.</p>';
  zone.innerHTML = h;
  qq('#ent-axes button').forEach(function (b) {
    b.addEventListener('click', function () { ENT.axeSegments = b.dataset.axe; dessinerSegments(S); });
  });
}

/* Barres empilées : seulement pour les exercices où les postes forment une partition du total */
function grapheEmpile(A) {
  var L = 1000, H = 220, haut = 10, bas = 26, gauche = 56, droite = 12;
  var n = A.periodes.length, hauteur = H - haut - bas, largeur = L - gauche - droite;
  var max = Math.max.apply(null, A.total.filter(function (v) { return v; }).concat([1]));
  var groupe = largeur / n, barre = groupe * 0.6;
  var h = '';
  [0, 0.5, 1].forEach(function (f) {
    var yy = haut + hauteur * f;
    h += '<line x1="' + gauche + '" y1="' + yy + '" x2="' + (L - droite) + '" y2="' + yy + '" stroke="currentColor" stroke-opacity=".1"/>' +
         '<text x="' + (gauche - 6) + '" y="' + (yy + 3.5) + '" text-anchor="end" font-size="10" fill="currentColor" opacity=".55">' + echapper(grosNombre(max * (1 - f)) === '—' ? '0' : grosNombre(max * (1 - f))) + '</text>';
  });
  A.periodes.forEach(function (p, i) {
    var x0 = gauche + i * groupe + (groupe - barre) / 2, y = haut + hauteur;
    if (A.partition[i]) {
      A.membres.forEach(function (m, k) {
        var v = m.valeurs[i];
        if (!v || v < 0) return;
        var hh = v / max * hauteur;
        y -= hh;
        h += '<rect x="' + x0.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + barre.toFixed(1) + '" height="' + hh.toFixed(1) +
             '" fill="' + COULEURS_SERIES[k % COULEURS_SERIES.length] + '"><title>' + echapper(m.libelle + ' · ' + p.libelle + ' : ' + grosNombre(v)) + '</title></rect>';
      });
    } else if (A.total[i]) {
      var hh = A.total[i] / max * hauteur;
      h += '<rect x="' + x0.toFixed(1) + '" y="' + (y - hh).toFixed(1) + '" width="' + barre.toFixed(1) + '" height="' + hh.toFixed(1) +
           '" fill="none" stroke="currentColor" stroke-opacity=".4" stroke-dasharray="4 3"><title>Total publié ' + echapper(grosNombre(A.total[i])) +
           ' — postes non additionnables cette année-là</title></rect>';
    }
    h += '<text x="' + (x0 + barre / 2).toFixed(0) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" fill="currentColor" opacity=".55">' + echapper(p.fin.slice(0, 4)) + '</text>';
  });
  return '<svg class="graphique graphique-ent" viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none">' + h + '</svg>';
}

/* Liens « société » posés n'importe où (tableau de bord, watchlists, récents) */
document.addEventListener('click', function (ev) {
  var lien = ev.target.closest ? ev.target.closest('[data-societe]') : null;
  if (!lien) return;
  ev.preventDefault();
  if (document.documentElement.dataset.edition === 'papers') return;   // pas de page Entreprises dans Papers
  ouvrirSociete(lien.dataset.societe);
});

/* Ligne entière cliquable (positions du tableau de bord, enveloppes, Discover) : ouvre la fiche
   de la société, sauf clic sur un bouton, un champ ou un lien qui a sa propre action. */
document.addEventListener('click', function (ev) {
  if (!ev.target.closest) return;
  var ligne = ev.target.closest('[data-societe-ligne]'), tr = ev.target.closest('tr');
  if (!ligne && tr && !tr.closest('thead')) ligne = tr.querySelector('[data-societe-ligne]');   // marque posée dans la cellule du nom
  if (!ligne || ev.target.closest('button, input, select, label, a, [data-note]')) return;
  if (document.documentElement.dataset.edition === 'papers') return;
  ouvrirSociete(ligne.dataset.societeLigne);
});

/* ===============================================================
   2. En-tête et chiffres clés
   =============================================================== */

function montant(v, devise) {
  if (vide(v)) return nd();
  return grosNombre(v) + (devise ? ' ' + echapper(devise) : '');
}

function dessinerSociete() {
  var F = ENT.fiche, p = window.presence ? presence(F.ticker) : null;
  var h = '<div class="carte entete-societe"><div class="titre-avec-action"><div>' +
    '<h2 class="titre-societe">' + monogramme(F.ticker) + echapper(F.nom) + '</h2><p class="aide">' + echapper(F.ticker) + ' · ' + echapper(F.place || '') +
    ' · cotée en ' + echapper(F.devise || 'n.d.') +
    (F.devise_comptes && F.devise_comptes !== F.devise ? ' · <b>comptes publiés en ' + echapper(F.devise_comptes) + '</b>' : '') +
    (F.secteur ? ' · ' + echapper(F.secteur) : '') + (F.industrie ? ' / ' + echapper(F.industrie) : '') + '</p></div>' +
    '<div class="cours-societe"><span class="montant">' + (vide(F.prix) ? nd() : nb(F.prix, decimalesCours(F.ticker, F.prix)) + ' ' + echapper(F.devise || '')) + '</span>' +
    '<span>' + signeNd(F.variation_pct, 2) + ' · ' + signeNd(F.variation, decimalesCours(F.ticker, F.prix), '') + '</span>' +
    '<span class="aide" title="' + echapper(heureCotationSociete(F)) + '">cours différé ⓘ</span></div></div>' +
    '<p class="repartition-compacte"><span>Capitalisation <b>' + montant(F.capitalisation, F.devise_capitalisation) + '</b></span>' +
    (p ? '<span class="etiq verte">Dans mon portefeuille : ' + echapper(p.comptes.join(', ')) + ' · ' + pct(p.poids, 2) + ' du capital</span>' : '') +
    (F.ticker_fondamentaux ? '<span class="etiq orange" title="La cotation détenue n\'est pas la cotation principale">Fondamentaux lus sur ' +
      echapper(F.ticker_fondamentaux) + '</span>' : '') + '</p>' +
    '<div class="barre-boutons"><select id="ent-liste" class="bouton-mini"><option value="">+ Ajouter à une watchlist…</option></select>' +
    '<button class="bouton-mini" id="ent-note">📝 Thèse d\'investissement</button>' +
    '<a class="bouton-mini" href="/api/entreprises/excel?ticker=' + encodeURIComponent(F.ticker) + '" download>⤓ Fondamentaux (Excel)</a>' +
    (F.sec ? '<button class="bouton-mini" id="ent-risques">Risques déclarés (SEC)</button>' : '') + '</div></div>';

  h += '<div class="carte"><div class="titre-avec-action"><h2>Cours</h2><div class="barre-periodes" id="ent-periodes">' +
    PERIODES_ENT.map(function (x) { return '<button class="bouton-periode' + (x === ENT.periode ? ' actif' : '') + '" data-periode="' + x + '">' + x + '</button>'; }).join('') +
    '</div></div><div class="formulaire"><label class="case"><input type="checkbox" id="ent-base100"' + (ENT.base100 ? ' checked' : '') + '> Base 100</label>' +
    '<div class="champ-recherche"><input type="text" id="ent-comparer" placeholder="Comparer avec : nom ou ticker (ex. S&P 500, Visa)" autocomplete="off">' +
    '<div class="suggestions" id="ent-comparer-sugg"></div></div>' +
    '<button class="bouton-mini" id="ent-comparer-ok">Comparer</button><button class="bouton-mini" id="ent-comparer-retirer">Retirer</button></div>' +
    '<div id="ent-graphe-cours"><p class="attente">Chargement du cours…</p></div></div>';

  h += '<div class="carte" id="ent-constructeur"><h2>Graphiques en un clic</h2><p class="attente">Chargement des états financiers…</p></div>';
  h += '<div id="ent-epingles"></div>';
  h += '<div class="carte" id="ent-segments"><h2>Chiffre d\'affaires par segment</h2><p class="attente">Lecture des rapports annuels…</p></div>';
  h += '<div class="carte" id="ent-cles"></div>';
  h += '<div class="carte" id="ent-ratios" hidden></div>';
  h += '<div class="carte" id="ent-etats"><h2>États financiers</h2><p class="attente">Chargement…</p></div>';
  q('#ent-contenu').innerHTML = h;
  dessinerChiffresCles();

  remplirListesWatchlist();
  qq('#ent-periodes button').forEach(function (b) {
    b.addEventListener('click', function () {
      ENT.periode = b.dataset.periode; memoriser('entPeriode', ENT.periode);
      qq('#ent-periodes button').forEach(function (x) { x.classList.toggle('actif', x === b); });
      chargerCours();
    });
  });
  q('#ent-base100').addEventListener('change', function () { ENT.base100 = this.checked; dessinerCours(); });
  brancherComparaison();
  q('#ent-comparer-retirer').addEventListener('click', function () {
    ENT.comparaison = null; q('#ent-comparer').value = ''; chargerCours();
  });
  q('#ent-note').addEventListener('click', function () { ouvrirNotes(F.ticker, F.nom); });
  if (q('#ent-risques')) q('#ent-risques').addEventListener('click', ouvrirRisquesSec);
}

function heureCotationSociete(F) {
  return 'Yahoo Finance' + (F.heure_cotation ? ', cotation du ' + dateHeure(F.heure_cotation) : '') +
         (F.differe_minutes ? ' (différé ' + F.differe_minutes + ' min)' : '');
}

/* Chiffres clés AU CHOIX, les mêmes pour toutes les sociétés analysées (choix mémorisé) :
   chiffres de la fiche et ratios calculés. Rien n'est estimé : n.d. / n.s. comme ailleurs. */
var CLES_PAR_DEFAUT = ['per', 'per_prevu', 'marge_operationnelle', 'marge_nette', 'marge_fcf', 'croissance_ca',
  'croissance_benefices', 'roe', 'dette_nette_fcf', 'rendement'];

function elementsChiffresCles(F) {
  var C = F.chiffres_cles, d = F.devise_comptes || F.devise, liste = [];
  function ajout(id, titre, contenu) { liste.push({ id: id, titre: titre, html: contenu, source: C[id] ? C[id].source : '' }); }
  function p(cle, dec) { return pctNd(C[cle].valeur, dec === undefined ? 1 : dec); }
  ajout('per', 'P/E (12 mois)', C.per.statut === 'n.s.' ? ns('Bénéfices négatifs') : (vide(C.per.valeur) ? nd() : nb(C.per.valeur, 1)));
  ajout('per_prevu', 'P/E prévisionnel', C.per_prevu.statut === 'n.s.' ? ns('Bénéfices attendus négatifs') : (vide(C.per_prevu.valeur) ? nd() : nb(C.per_prevu.valeur, 1)));
  ajout('marge_brute', 'Marge brute', p('marge_brute'));
  ajout('marge_operationnelle', 'Marge opérationnelle', p('marge_operationnelle'));
  ajout('marge_nette', 'Marge nette', p('marge_nette'));
  ajout('fcf', 'Free cash flow', montant(C.fcf.valeur, C.fcf.devise || d));
  ajout('marge_fcf', 'Marge de FCF', p('marge_fcf'));
  ajout('croissance_ca', 'Croissance du CA', signeNd(C.croissance_ca.valeur, 1));
  ajout('croissance_benefices', 'Croissance des bénéfices', signeNd(C.croissance_benefices.valeur, 1));
  ajout('roe', 'ROE', p('roe'));
  ajout('dette_nette_fcf', 'Dette nette / FCF', C.dette_nette_fcf.tresorerie_nette ? '<span class="positif">trésorerie nette</span>' :
    (vide(C.dette_nette_fcf.valeur) ? nd('FCF négatif ou donnée absente') : nb(C.dette_nette_fcf.valeur, 1) + ' ans'));
  ajout('rendement', 'Rendement du dividende', p('rendement', 2));
  ajout('taux_distribution', 'Taux de distribution', p('taux_distribution'));
  ajout('beta', 'Bêta', vide(C.beta.valeur) ? nd() : nb(C.beta.valeur, 2));
  ajout('plus_haut_52s', 'Plus haut / bas 52 sem.', (vide(C.plus_haut_52s.valeur) ? nd() : nb(C.plus_haut_52s.valeur, 2)) + ' / ' +
    (vide(C.plus_bas_52s.valeur) ? nd() : nb(C.plus_bas_52s.valeur, 2)));
  ((ENT.ratios && ENT.ratios.ratios) || []).forEach(function (r) {
    liste.push({ id: 'ratio:' + r.cle, titre: r.libelle, html: valeurRatio(r), source: (r.formule || '') + (r.periode ? ' · ' + r.periode : '') });
  });
  return liste;
}

function clesChoisies() {
  try { var v = JSON.parse(relire('chiffresCles') || 'null'); if (Array.isArray(v)) return v; } catch (e) { /* défaut */ }
  return CLES_PAR_DEFAUT.slice();
}

function dessinerChiffresCles() {
  var zone = q('#ent-cles'), F = ENT.fiche;
  if (!zone || !F) return;
  var tous = elementsChiffresCles(F), choisis = clesChoisies();
  var affiches = choisis.map(function (id) { return tous.filter(function (e) { return e.id === id; })[0]; }).filter(Boolean);
  zone.innerHTML = '<div class="titre-avec-action"><h2>Chiffres clés</h2><button class="bouton-mini" id="ent-cles-choisir">⚙ Choisir</button></div>' +
    '<div class="choix-cles" id="ent-cles-panneau" hidden><p class="aide">Les chiffres cochés s\'affichent pour toutes les sociétés que vous analysez.' +
    (ENT.ratios ? '' : ' Les ratios s\'ajouteront à la liste dès qu\'ils seront calculés.') + '</p><div class="grille-choix-cles">' +
    tous.map(function (e) {
      return '<label class="case"><input type="checkbox" data-cle="' + echapper(e.id) + '"' + (choisis.indexOf(e.id) >= 0 ? ' checked' : '') + '> ' + echapper(e.titre) + '</label>';
    }).join('') + '</div></div>' +
    (affiches.length ? '<div class="grille-cles">' + affiches.map(function (e) {
      return '<div class="cle" title="' + echapper(e.source || '') + '"><span class="titre">' + echapper(e.titre) + '</span><span class="valeur">' + e.html + '</span></div>';
    }).join('') + '</div>' : '<p class="attente">Aucun chiffre choisi : cliquez sur « Choisir ».</p>') +
    avisSource(F) +
    '<p class="aide">P/E négatif : « n.s. » (bénéfices négatifs). Survolez un chiffre pour sa source et sa période.</p>';
  q('#ent-cles-choisir').addEventListener('click', function () { var pnl = q('#ent-cles-panneau'); pnl.hidden = !pnl.hidden; });
  qq('#ent-cles-panneau [data-cle]').forEach(function (c) {
    c.addEventListener('change', function () {
      var liste = clesChoisies().filter(function (id) { return id !== c.dataset.cle; });
      if (c.checked) liste.push(c.dataset.cle);
      memoriser('chiffresCles', JSON.stringify(liste));
      dessinerChiffresCles();
      q('#ent-cles-panneau').hidden = false;
    });
  });
}

async function remplirListesWatchlist() {
  var sel = q('#ent-liste');
  try {
    var d = await appel('/api/watchlists');
    sel.innerHTML = '<option value="">+ Ajouter à une watchlist…</option>' + d.listes.map(function (l) {
      return '<option value="' + l.id + '">' + echapper(l.nom) + '</option>'; }).join('');
  } catch (e) { return; }
  sel.addEventListener('change', async function () {
    if (!sel.value) return;
    try {
      await poster('/api/watchlists', { action: 'ajouter', id: sel.value, ticker: ENT.ticker });
      notifier(ENT.ticker + ' ajouté à la liste.', 'succes');
      if (window.WL) WL.listes = [];
    } catch (e) { notifier(e.message, 'erreur'); }
    sel.value = '';
  });
}

async function ouvrirRisquesSec() {
  ouvrirModale('<p class="attente">Lecture du rapport annuel déposé à la SEC…</p>');
  try {
    var r = await appel('/api/entreprises/risques?ticker=' + encodeURIComponent(ENT.ticker));
    if (!r.disponible) { ouvrirModale('<h2>Risques déclarés</h2><p class="aide note-indispo">' + echapper(r.motif || 'Indisponible.') + '</p>'); return; }
    ouvrirModale('<h2>Risques déclarés par ' + echapper(r.societe || ENT.fiche.nom) + '</h2>' +
      '<p class="source-officielle">Source : ' + echapper(r.formulaire) + ' déposé le ' + echapper(r.date) +
      ' · <a href="' + echapper(r.lien) + '" target="_blank" rel="noopener noreferrer">document original</a> · texte reproduit en anglais</p>' +
      (r.categories && r.categories.length ? '<p class="aide">' + r.categories.map(function (c) { return '<span class="etiq grise">' + echapper(c) + '</span>'; }).join(' ') + '</p>' : '') +
      '<ol class="liste-risques">' + r.risques.map(function (x) { return '<li>' + echapper(x) + '</li>'; }).join('') + '</ol>');
  } catch (e) { ouvrirModale('<p class="message erreur">' + echapper(e.message) + '</p>'); }
}

/* ===============================================================
   3. Graphique du cours
   =============================================================== */

async function chargerCours() {
  var t = ENT.ticker;
  try {
    ENT.cours = await appel('/api/entreprises/cours?ticker=' + encodeURIComponent(t) + '&periode=' + ENT.periode);
  } catch (e) {
    var z = q('#ent-graphe-cours');
    if (z) z.innerHTML = '<p class="message erreur">Cours indisponible : ' + echapper(e.message) + '</p>';
    return;
  }
  ENT.coursComparaison = null;
  if (ENT.comparaison) {
    try {
      ENT.coursComparaison = await appel('/api/entreprises/cours?ticker=' + encodeURIComponent(ENT.comparaison) + '&periode=' + ENT.periode);
    } catch (e) {
      notifier('Comparaison impossible avec ' + ENT.comparaison + ' : ticker introuvable. Choisissez un titre dans la liste.', 'erreur');
      ENT.comparaison = null;
    }
  }
  if (ENT.ticker !== t) return;
  dessinerCours();
}

/* Champ « Comparer avec » : autocomplétion par nom ; Entrée ou bouton valident.
   Un nom tapé sans choisir dans la liste est résolu par la recherche (1er résultat, annoncé). */
function brancherComparaison() {
  var champ = q('#ent-comparer'), boite = q('#ent-comparer-sugg'), minuteur = null;
  function comparer(ticker, libelle) {
    boite.classList.remove('visible');
    ENT.comparaison = ticker;
    champ.value = libelle || ticker;
    ENT.base100 = true;
    q('#ent-base100').checked = true;
    chargerCours();
  }
  async function valider() {
    var texte = champ.value.trim().split(' — ')[0];   // « V — Visa Inc. » : le ticker est avant le tiret
    if (!texte) return;
    // Ticker exact connu de Yahoo ? Sinon, on prend le premier résultat de la recherche et on le dit.
    try {
      var d = await appel('/api/recherche?q=' + encodeURIComponent(texte));
      var exact = d.resultats.filter(function (r) { return r.ticker.toUpperCase() === texte.toUpperCase(); })[0];
      // Actions, ETF et indices d'abord : « Visa » renvoie aussi des contrats à terme
      var types = ['EQUITY', 'ETF', 'INDEX', 'MUTUALFUND', 'CRYPTOCURRENCY'];
      var classes = d.resultats.slice().sort(function (a, b) {
        var ia = types.indexOf(a.type), ib = types.indexOf(b.type);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      });
      var r = exact || classes[0];
      if (!r) { notifier('Aucun titre trouvé pour « ' + texte + ' ».', 'erreur'); return; }
      if (!exact) notifier('Comparaison avec ' + r.ticker + ' (' + r.nom + ').');
      comparer(r.ticker, r.ticker + ' — ' + r.nom);
    } catch (e) { notifier(e.message, 'erreur'); }
  }
  champ.addEventListener('input', function () {
    clearTimeout(minuteur);
    var texte = champ.value.trim();
    minuteur = setTimeout(async function () {
      if (texte.length < 2) { boite.classList.remove('visible'); return; }
      try {
        var d = await appel('/api/recherche?q=' + encodeURIComponent(texte));
        boite.innerHTML = d.resultats.map(function (r) {
          return '<div class="suggestion" data-code="' + echapper(r.ticker) + '" data-nom="' + echapper(r.nom) + '"><span class="code">' +
            echapper(r.ticker) + '</span> ' + echapper(r.nom) + '<div class="detail">' + echapper((r.classe || r.type || '') + ' · ' + (r.place || '')) + '</div></div>';
        }).join('');
        boite.classList.toggle('visible', d.resultats.length > 0);
      } catch (e) { boite.classList.remove('visible'); }
    }, 250);
  });
  champ.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); valider(); } });
  boite.addEventListener('click', function (ev) {
    var s = ev.target.closest('.suggestion');
    if (s) comparer(s.dataset.code, s.dataset.code + ' — ' + s.dataset.nom);
  });
  q('#ent-comparer-ok').addEventListener('click', valider);
}

function dessinerCours() {
  var zone = q('#ent-graphe-cours'), C = ENT.cours;
  if (!zone || !C) return;
  if (C.prix.length < 2) { zone.innerHTML = '<p class="attente">Pas de cotation sur cette période.</p>'; return; }
  var base100 = ENT.base100 || !!ENT.coursComparaison;
  var principale = base100 ? C.prix.map(function (v) { return v / C.prix[0] * 100; }) : C.prix;
  var seconde = null;
  if (ENT.coursComparaison && ENT.coursComparaison.prix.length > 1) {
    // Alignement sur les dates de la société : dernier cours connu de l'autre titre
    var K = ENT.coursComparaison, j = 0, b = null;
    seconde = C.temps.map(function (t) {
      while (j < K.temps.length && K.temps[j] <= t) { j++; }
      var v = j > 0 ? K.prix[j - 1] : null;
      if (v !== null && b === null) b = v;
      return v === null ? null : v / b * 100;
    });
  }
  var debut = C.prix[0], fin = C.prix[C.prix.length - 1], perf = (fin / debut - 1) * 100;
  var etiquettes = C.temps.map(function (t) {
    var d = new Date(t * 1000);
    return C.intraday ? d.toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
                      : d.toISOString().slice(0, 10);
  });
  zone.innerHTML = '<div class="entete-graphe">' + boutonAgrandir() + '<div><span class="titre-graphe">' + echapper(C.ticker) + '</span> ' +
    '<strong class="' + (perf >= 0 ? 'positif' : 'negatif') + '">' + (perf >= 0 ? '+' : '') + nb(perf, 2) + ' %</strong>' +
    (seconde ? ' <span class="aide">contre ' + echapper(ENT.coursComparaison.ticker) + ' ' +
      signeNd(seconde[seconde.length - 1] - 100, 2) + '</span>' : '') + '</div>' +
    '<span class="aide">' + echapper(etiquettes[0]) + ' → ' + echapper(etiquettes[etiquettes.length - 1]) + '</span></div>' +
    grapheLignes([{ valeurs: principale, couleur: 'var(--accent)', nom: C.ticker }].concat(
      seconde ? [{ valeurs: seconde, couleur: 'var(--orange)', nom: ENT.coursComparaison.ticker, pointille: true }] : []),
      etiquettes, base100 ? 100 : null, 'ent-lecture-cours') +
    '<p class="aide" id="ent-lecture-cours">' + (base100 ? 'Base 100 au début de la période. ' : 'Cours en ' + echapper(C.devise || '') + '. ') +
    'Cours de clôture cotés (hors dividendes), Yahoo Finance, différés. Cliquez et glissez pour mesurer une période.</p>';
  brancherLecture(zone, etiquettes, [{ valeurs: principale, nom: C.ticker }].concat(seconde ? [{ valeurs: seconde, nom: ENT.coursComparaison.ticker }] : []),
                  'ent-lecture-cours', base100 ? '' : ' ' + (C.devise || ''));
  selectionGraphe('cours', q('.conteneur-graphe', zone), {
    contexte: C.ticker + '|' + ENT.periode, points: C.temps, gauche: 56, droite: 12, haut: 12, bas: 26,
    mesurer: function (a, b) {
      var pct = variationEntre(C.prix, a, b);
      function jour(i) { return C.intraday ? etiquettes[i] : dateCourte(etiquettes[i]); }
      function cours(v) { return nb(v, v < 1 ? 4 : 2); }
      return { pct: pct, lignes: [echapper(jour(a) + ' → ' + jour(b)),
        cours(C.prix[a]) + ' → ' + cours(C.prix[b]) + ' ' + echapper(C.devise || ''),
        seconde ? ligneEcart(ENT.coursComparaison.ticker, pct, variationEntre(seconde, a, b)) : ''] };
    }
  });
}

/* Courbe(s) SVG générique(s) : series = [{valeurs, couleur, nom, pointille}] */
function grapheLignes(series, etiquettes, reference) {
  var L = 1000, H = hauteurGraphe(240), haut = 12, bas = 26, gauche = 56, droite = 12;
  var tout = [];
  series.forEach(function (s) { s.valeurs.forEach(function (v) { if (v !== null && v !== undefined) tout.push(v); }); });
  var min = Math.min.apply(null, tout), max = Math.max.apply(null, tout);
  var marge = (max - min) * 0.08 || Math.abs(max) * 0.05 || 1; min -= marge; max += marge;
  var n = etiquettes.length, hauteur = H - haut - bas, largeur = L - gauche - droite;
  function x(i) { return gauche + (n > 1 ? i / (n - 1) : 0.5) * largeur; }
  function y(v) { return haut + hauteur - ((v - min) / (max - min)) * hauteur; }
  var grille = '';
  [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
    var yy = haut + hauteur * f, val = max - (max - min) * f;
    grille += '<line x1="' + gauche + '" y1="' + yy.toFixed(1) + '" x2="' + (L - droite) + '" y2="' + yy.toFixed(1) +
      '" stroke="currentColor" stroke-opacity=".10"/><text x="' + (gauche - 6) + '" y="' + (yy + 3.5).toFixed(1) +
      '" text-anchor="end" font-size="10" fill="currentColor" opacity=".55">' + echapper(grosNombre(val) === '—' ? '0' : (Math.abs(val) < 1000 ? nb(val, Math.abs(val) < 10 ? 2 : 0) : grosNombre(val))) + '</text>';
  });
  var ref = (reference !== null && reference > min && reference < max) ? '<line x1="' + gauche + '" y1="' + y(reference).toFixed(1) +
    '" x2="' + (L - droite) + '" y2="' + y(reference).toFixed(1) + '" stroke="currentColor" stroke-opacity=".3" stroke-dasharray="4 4"/>' : '';
  var axe = '', pas = Math.max(1, Math.floor(n / 5));
  for (var i = 0; i < n; i += pas) {
    axe += '<text x="' + x(i).toFixed(0) + '" y="' + (H - 8) + '" text-anchor="' + (i === 0 ? 'start' : 'middle') +
      '" font-size="10" fill="currentColor" opacity=".55">' + echapper(String(etiquettes[i]).slice(0, 16)) + '</text>';
  }
  var traces = series.map(function (s) {
    var pts = s.valeurs.map(function (v, i) { return v === null || v === undefined ? null : x(i).toFixed(1) + ',' + y(v).toFixed(1); }).filter(Boolean).join(' ');
    return '<polyline points="' + pts + '" fill="none" stroke="' + s.couleur + '" stroke-width="2" stroke-linejoin="round"' +
      (s.pointille ? ' stroke-dasharray="6 4"' : '') + ' vector-effect="non-scaling-stroke"/>';
  }).join('');
  return '<div class="conteneur-graphe"><svg class="graphique graphique-ent" viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none"' + styleHauteur(H) + '>' +
    grille + ref + traces + '<line class="curseur" x1="0" y1="' + haut + '" x2="0" y2="' + (haut + hauteur) +
    '" stroke="currentColor" stroke-opacity="0" vector-effect="non-scaling-stroke"/>' + axe + '</svg></div>';
}

function brancherLecture(zone, etiquettes, series, idLecture, unite) {
  var boite = q('.conteneur-graphe', zone), curseur = q('.curseur', zone), lecture = q('#' + idLecture);
  if (!boite) return;
  function lire(ev) {
    var r = boite.getBoundingClientRect();
    var px = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) / r.width * 1000;
    var n = etiquettes.length, i = Math.max(0, Math.min(n - 1, Math.round((px - 56) / (1000 - 68) * (n - 1))));
    var xx = 56 + (n > 1 ? i / (n - 1) : 0.5) * (1000 - 68);
    curseur.setAttribute('x1', xx); curseur.setAttribute('x2', xx); curseur.setAttribute('stroke-opacity', '.4');
    bulleGraphe(boite, ev, '<b>' + echapper(etiquettes[i]) + '</b> · ' + series.map(function (s) {
      return echapper(s.nom) + ' <b>' + (vide(s.valeurs[i]) ? 'n.d.' : nb(s.valeurs[i], 2) + echapper(unite || '')) + '</b>';
    }).join(' · '));
  }
  boite.addEventListener('mousemove', lire);
  boite.addEventListener('touchmove', lire, { passive: true });
}

/* ===============================================================
   4. États financiers et constructeur de graphiques
   =============================================================== */

async function chargerEtats() {
  var t = ENT.ticker;
  try {
    var e = await appel('/api/entreprises/etats?ticker=' + encodeURIComponent(t));
    if (ENT.ticker !== t) return;
    ENT.etats = e;
    if (e.metriques) Object.keys(e.metriques).forEach(function (k) { NOMS_METRIQUES[k] = e.metriques[k]; });
    dessinerConstructeur();
    dessinerEtats();
  } catch (err) {
    q('#ent-etats').innerHTML = '<h2>États financiers</h2><p class="message erreur">' + echapper(err.message) + '</p>';
    q('#ent-constructeur').innerHTML = '';
  }
}

/* Source muette : on le dit au lieu d'afficher des trous sans explication. */
function avisSource(F) {
  if (F.profil_perime) return '<p class="aide texte-orange">Yahoo ne répond pas pour le moment : chiffres de la dernière fiche connue (' +
    echapper(new Date(F.profil_perime * 1000).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })) + ').</p>';
  if (F.profil_indisponible) return '<p class="aide texte-orange">Yahoo ne répond pas pour le moment (aucune fiche connue) : les chiffres manquants seront relus automatiquement dans quelques minutes.</p>';
  return '';
}

function sourceEtats(E) {
  return (E.perime ? '<span class="texte-orange">Sources muettes pour le moment : derniers états connus (' +
    echapper(new Date(E.horodatage_cache * 1000).toLocaleDateString('fr-FR')) + ')</span> · ' : '') + echapper(E.source) + ' · comptes en <b>' + echapper(E.devise_comptes || 'n.d.') + '</b> · ' +
    E.profondeur.annuel + ' exercice(s), ' + E.profondeur.trimestriel + ' trimestre(s)' +
    (E.derniere_periode ? ' · dernière clôture annuelle ' + echapper(E.derniere_periode) : '') +
    (E.ticker_fondamentaux ? ' · lus sur ' + echapper(E.ticker_fondamentaux) : '') + controleEsef(E.controle_esef);
}

/* Contrôle par les rapports annuels officiels (ESEF) : chiffre d'affaires de Yahoo comparé,
   exercice par exercice, à celui déposé par la société. */
function controleEsef(C) {
  if (!C) return '';
  if (C.en_attente) return '<br><span class="aide">Rapports annuels officiels (ESEF) en cours de lecture : le contrôle s\'affichera à la prochaine ouverture.</span>';
  var r = (C.rapports || []).map(function (x) { return x.exercice; }).join(', ');
  var lien = C.rapports && C.rapports.length ? ' <a href="' + echapper(C.rapports[C.rapports.length - 1].lien) + '" target="_blank" rel="noopener">voir le rapport</a>' : '';
  if (!C.ecarts.length) return C.combles.length ? '<br><span class="aide">Complété par les rapports officiels ESEF (exercices ' + echapper(r) + ').' + lien + '</span>' : '';
  var pire = C.ecarts.reduce(function (a, e) { return Math.abs(e.ecart_pct) > Math.abs(a.ecart_pct) ? e : a; }, C.ecarts[0]);
  return '<br><span class="' + (C.concorde ? 'positif' : 'texte-orange') + '">' + (C.concorde ? '✓ ' : '⚠ ') +
    'Chiffre d\'affaires contrôlé sur les rapports annuels officiels (ESEF, ' + C.ecarts.length + ' exercice(s)) : ' +
    (C.concorde ? 'concorde (écart maximal ' : 'écart de ') + nb(Math.abs(pire.ecart_pct), 2) + ' % ' +
    (C.concorde ? ')' : 'sur l\'exercice ' + echapper(pire.fin) + ', à vérifier') + '.</span>' + lien;
}

function dessinerConstructeur() {
  var E = ENT.etats, zone = q('#ent-constructeur'), K = ENT.constructeur;
  if (!E.disponible) { zone.innerHTML = '<h2>Graphiques en un clic</h2><p class="aide note-indispo">' + echapper(E.raison) + '</p>'; return; }
  zone.innerHTML = '<div class="titre-avec-action"><h2>Graphiques en un clic</h2>' +
    '<button class="bouton-mini" id="ent-epingler">📌 Épingler ce graphique</button></div>' +
    '<p class="aide">' + sourceEtats(E) + '</p><div class="choix-metriques">' +
    GROUPES_METRIQUES.map(function (g) {
      return '<div><h4>' + g[0] + '</h4>' + g[1].map(function (m) {
        return '<label class="case"><input type="checkbox" data-metrique="' + m + '"' + (K.metriques.indexOf(m) >= 0 ? ' checked' : '') + '> ' +
          echapper((NOMS_METRIQUES[m] || {}).libelle || m) + '</label>'; }).join('') + '</div>';
    }).join('') + '</div>' +
    '<div class="formulaire"><div class="bascule" id="ent-frequence">' + ['annuel', 'trimestriel'].map(function (f) {
      return '<button class="bouton-periode' + (K.frequence === f ? ' actif' : '') + '" data-valeur="' + f + '">' + (f === 'annuel' ? 'Annuel' : 'Trimestriel') + '</button>'; }).join('') +
    '</div><div class="bascule" id="ent-type">' + ['barres', 'lignes'].map(function (f) {
      return '<button class="bouton-periode' + (K.type === f ? ' actif' : '') + '" data-valeur="' + f + '">' + (f === 'barres' ? 'Barres' : 'Lignes') + '</button>'; }).join('') +
    '</div><input type="text" id="ent-superposer" placeholder="Superposer une société (ticker)" size="22">' +
    '<button class="bouton-mini" id="ent-superposer-ok">Ajouter</button><span id="ent-societes">' + chipsSocietes() + '</span></div>' +
    '<div id="ent-graphe-construit"><p class="attente">Calcul…</p></div>';
  qq('[data-metrique]', zone).forEach(function (c) {
    c.addEventListener('change', function () {
      K.metriques = qq('[data-metrique]:checked', zone).map(function (x) { return x.dataset.metrique; });
      construireGraphe();
    });
  });
  [['#ent-frequence', 'frequence'], ['#ent-type', 'type']].forEach(function (b) {
    qq(b[0] + ' button').forEach(function (bt) {
      bt.addEventListener('click', function () {
        K[b[1]] = bt.dataset.valeur;
        qq(b[0] + ' button').forEach(function (x) { x.classList.toggle('actif', x === bt); });
        construireGraphe();
      });
    });
  });
  q('#ent-superposer-ok').addEventListener('click', function () {
    var t = q('#ent-superposer').value.trim().toUpperCase();
    if (t && K.societes.indexOf(t) < 0 && K.societes.length < 6) { K.societes.push(t); q('#ent-superposer').value = ''; q('#ent-societes').innerHTML = chipsSocietes(); construireGraphe(); }
  });
  q('#ent-societes').addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-retirer-societe]');
    if (!b) return;
    K.societes = K.societes.filter(function (t) { return t !== b.dataset.retirerSociete; });
    q('#ent-societes').innerHTML = chipsSocietes(); construireGraphe();
  });
  q('#ent-epingler').addEventListener('click', async function () {
    if (!K.metriques.length) { notifier('Choisissez au moins une métrique.', 'erreur'); return; }
    var titre = prompt('Titre du graphique épinglé', K.metriques.map(function (m) { return (NOMS_METRIQUES[m] || {}).libelle || m; }).join(', '));
    if (!titre) return;
    try {
      var d = await poster('/api/entreprises/graphiques', { ticker: ENT.ticker, titre: titre, config: JSON.parse(JSON.stringify(K)) });
      ENT.graphiques = d.graphiques; dessinerEpingles();
      notifier('Graphique épinglé sur la page de ' + ENT.ticker + '.', 'succes');
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  construireGraphe();
}

function chipsSocietes() {
  return ENT.constructeur.societes.map(function (t, i) {
    return '<span class="etiq ' + (i ? 'orange' : 'bleue') + '">' + echapper(t) +
      (i ? ' <button class="bouton-suppr" data-retirer-societe="' + echapper(t) + '">×</button>' : '') + '</span>';
  }).join(' ');
}

async function seriesEntreprise(config) {
  var url = '/api/entreprises/series?tickers=' + encodeURIComponent(config.societes.join(',')) +
            '&metriques=' + encodeURIComponent(config.metriques.join(',')) + '&frequence=' + config.frequence;
  return appel(url);
}

async function construireGraphe() {
  var zone = q('#ent-graphe-construit'), K = ENT.constructeur;
  if (!zone) return;
  if (!K.metriques.length) { zone.innerHTML = '<p class="attente">Cochez au moins une métrique.</p>'; return; }
  zone.innerHTML = '<p class="attente">Calcul…</p>';
  try {
    var d = await seriesEntreprise(K);
    zone.innerHTML = rendreGraphiqueConstruit(d, K);
  } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
}

var COULEURS_SERIES = ['#2f6f9f', '#b5730f', '#2e8b73', '#7d5aa6', '#b3524a', '#4a86b8', '#5f8b3a', '#a05f7a'];

/* Un panneau par unité : on ne trace jamais des € et des % sur le même axe. */
function rendreGraphiqueConstruit(d, config) {
  var indispo = d.series.filter(function (s) { return !s.disponible; });
  var ok = d.series.filter(function (s) { return s.disponible; });
  if (!ok.length) return '<p class="aide note-indispo">' + echapper((indispo[0] || {}).raison || 'Aucune donnée.') + '</p>';
  var groupes = {};
  ok.forEach(function (s) { (groupes[s.unite] = groupes[s.unite] || []).push(s); });
  var h = '';
  Object.keys(groupes).forEach(function (unite) {
    var liste = groupes[unite];
    // Axe commun : année (annuel) ou trimestre calendaire (trimestriel)
    var cles = {};
    liste.forEach(function (s) { s.periodes.forEach(function (p) { cles[cleAxe(p, config.frequence)] = true; }); });
    var axe = Object.keys(cles).sort().slice(-12);
    var traces = liste.map(function (s, i) {
      var parCle = {};
      s.periodes.forEach(function (p, k) { parCle[cleAxe(p, config.frequence)] = { v: s.valeurs[k], derive: s.derives && s.derives[k] }; });
      return { nom: (liste.length > 1 || config.societes.length > 1 ? s.ticker + ' · ' : '') + s.libelle,
               valeurs: axe.map(function (c) { return parCle[c] ? parCle[c].v : null; }),
               derives: axe.map(function (c) { return parCle[c] ? parCle[c].derive : false; }),
               couleur: COULEURS_SERIES[i % COULEURS_SERIES.length] };
    });
    h += '<div class="panneau"><p class="aide">Unité : <b>' + echapper(unite) + '</b></p>' +
      (config.type === 'lignes' ? grapheLignes(traces.map(function (t) { return { valeurs: t.valeurs, couleur: t.couleur, nom: t.nom }; }), axe, null)
                                : grapheBarres(traces, axe)) +
      '<div class="legende-poids">' + traces.map(function (t) {
        return '<span class="entree-legende"><span class="pastille" style="background:' + t.couleur + '"></span>' + echapper(t.nom) + '</span>'; }).join('') +
      '</div></div>';
  });
  if (d.conversion) h += '<p class="aide texte-orange">' + echapper(d.conversion) + '.</p>';
  if (indispo.length) h += '<p class="aide">' + indispo.map(function (s) { return echapper(s.ticker) + ' : ' + echapper(s.raison); }).join(' · ') + '</p>';
  h += '<p class="aide">Sources : ' + echapper(Array.from(new Set(ok.map(function (s) { return s.ticker + ' — ' + s.source; }))).join(' ; ')) +
       '. Barres hachurées : valeur calculée (4e trimestre = exercice − 3 trimestres publiés).</p>';
  return h;
}

function cleAxe(p, frequence) {
  return frequence === 'annuel' ? p.fin.slice(0, 4) : p.libelle.split(' ').reverse().join(' ');
}

function grapheBarres(traces, axe) {
  var L = 1000, H = 240, haut = 12, bas = 26, gauche = 56, droite = 12;
  var tout = [0];
  traces.forEach(function (t) { t.valeurs.forEach(function (v) { if (v !== null && v !== undefined) tout.push(v); }); });
  var min = Math.min.apply(null, tout), max = Math.max.apply(null, tout);
  var marge = (max - min) * 0.08 || 1; max += marge; if (min < 0) min -= marge;
  var hauteur = H - haut - bas, largeur = L - gauche - droite, n = axe.length;
  var groupe = largeur / n, barre = Math.max(2, groupe * 0.8 / traces.length);
  function y(v) { return haut + hauteur - ((v - min) / (max - min)) * hauteur; }
  var h = '<defs><pattern id="hachure" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
          '<rect width="3" height="6" fill="currentColor" opacity=".35"/></pattern></defs>';
  [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
    var yy = haut + hauteur * f, val = max - (max - min) * f;
    h += '<line x1="' + gauche + '" y1="' + yy.toFixed(1) + '" x2="' + (L - droite) + '" y2="' + yy.toFixed(1) + '" stroke="currentColor" stroke-opacity=".10"/>' +
         '<text x="' + (gauche - 6) + '" y="' + (yy + 3.5).toFixed(1) + '" text-anchor="end" font-size="10" fill="currentColor" opacity=".55">' +
         echapper(Math.abs(val) < 1000 ? nb(val, Math.abs(val) < 10 ? 1 : 0) : grosNombre(val)) + '</text>';
  });
  var zero = y(0);
  traces.forEach(function (t, k) {
    t.valeurs.forEach(function (v, i) {
      if (v === null || v === undefined) return;
      var x0 = gauche + i * groupe + groupe * 0.1 + k * barre;
      var y0 = Math.min(y(v), zero), hh = Math.abs(y(v) - zero);
      h += '<rect x="' + x0.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + (barre * 0.92).toFixed(1) + '" height="' + Math.max(0.5, hh).toFixed(1) +
           '" fill="' + t.couleur + '"' + '><title>' + echapper(t.nom + ' · ' + axe[i] + ' : ' + (Math.abs(v) < 1000 ? nb(v, 2) : grosNombre(v)) + (t.derives[i] ? ' (calculé)' : '')) + '</title></rect>';
      if (t.derives[i]) h += '<rect x="' + x0.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + (barre * 0.92).toFixed(1) + '" height="' + Math.max(0.5, hh).toFixed(1) + '" fill="url(#hachure)"/>';
    });
  });
  h += '<line x1="' + gauche + '" y1="' + zero.toFixed(1) + '" x2="' + (L - droite) + '" y2="' + zero.toFixed(1) + '" stroke="currentColor" stroke-opacity=".4"/>';
  var pas = Math.max(1, Math.ceil(n / 12));
  axe.forEach(function (a, i) {
    if (i % pas) return;
    h += '<text x="' + (gauche + (i + 0.5) * groupe).toFixed(0) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" fill="currentColor" opacity=".55">' + echapper(a) + '</text>';
  });
  return '<svg class="graphique graphique-ent" viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none">' + h + '</svg>';
}

/* Graphiques épinglés : rejoués à chaque ouverture, avec les données du jour */
async function chargerGraphiquesEpingles() {
  var t = ENT.ticker;
  try {
    var d = await appel('/api/entreprises/graphiques?ticker=' + encodeURIComponent(t));
    if (ENT.ticker !== t) return;
    ENT.graphiques = d.graphiques;
    dessinerEpingles();
  } catch (e) { /* section facultative */ }
}

function dessinerEpingles() {
  var zone = q('#ent-epingles');
  if (!zone) return;
  zone.innerHTML = ENT.graphiques.map(function (g) {
    return '<div class="carte epingle"><div class="titre-avec-action"><h3>📌 ' + echapper(g.titre) + '</h3>' +
      '<button class="bouton-suppr" data-desepingler="' + g.id + '" title="Retirer">×</button></div>' +
      '<div id="epingle-' + g.id + '"><p class="attente">Calcul…</p></div></div>';
  }).join('');
  ENT.graphiques.forEach(async function (g) {
    try {
      var d = await seriesEntreprise(g.config);
      var z = q('#epingle-' + g.id);
      if (z) z.innerHTML = rendreGraphiqueConstruit(d, g.config);
    } catch (e) { /* laissé en attente */ }
  });
  qq('[data-desepingler]', zone).forEach(function (b) {
    b.addEventListener('click', async function () {
      var d = await poster('/api/entreprises/graphiques', { action: 'supprimer', id: b.dataset.desepingler, ticker: ENT.ticker });
      ENT.graphiques = d.graphiques; dessinerEpingles();
    });
  });
}

/* ===============================================================
   5. Tableaux des états financiers (+ export CSV)
   =============================================================== */

function formatMetrique(v, nature, devise) {
  if (vide(v)) return nd();
  if (nature === 'pct') return nb(v, 1) + ' %';
  if (nature === 'multiple') return nb(v, 2) + ' x';
  if (nature === 'par_action') return nb(v, 2);
  if (nature === 'actions') return grosNombre(v);
  return grosNombre(v);
}

function dessinerEtats() {
  var E = ENT.etats, zone = q('#ent-etats');
  if (!E.disponible) { zone.innerHTML = '<h2>États financiers</h2><p class="aide note-indispo">' + echapper(E.raison) + '</p>'; return; }
  var bloc = E[ENT.frequenceTable] || E.annuel;
  var frequence = E[ENT.frequenceTable] ? ENT.frequenceTable : 'annuel';
  var debut = Math.max(0, bloc.periodes.length - 8);
  var periodes = bloc.periodes.slice(debut);
  var lignes = TABLES[ENT.onglet];
  var h = '<div class="titre-avec-action"><h2>États financiers</h2><div class="barre-boutons">' +
    '<div class="bascule" id="ent-onglets">' + [['resultat', 'Compte de résultat'], ['bilan', 'Bilan'], ['flux', 'Flux de trésorerie']].map(function (o) {
      return '<button class="bouton-periode' + (ENT.onglet === o[0] ? ' actif' : '') + '" data-onglet="' + o[0] + '">' + o[1] + '</button>'; }).join('') + '</div>' +
    '<div class="bascule" id="ent-freq-table">' + ['annuel', 'trimestriel'].map(function (f) {
      return '<button class="bouton-periode' + (frequence === f ? ' actif' : '') + '" data-frequence="' + f + '"' + (E[f] ? '' : ' disabled') + '>' +
        (f === 'annuel' ? 'Annuel' : 'Trimestriel') + '</button>'; }).join('') + '</div>' +
    '<button class="bouton-mini" id="ent-csv">⤓ CSV</button>' +
    '<a class="bouton-mini" href="/api/entreprises/excel?ticker=' + encodeURIComponent(ENT.ticker) + '" download>⤓ Excel (tout)</a></div></div>' +
    '<p class="aide">' + sourceEtats(E) + '. Montants en ' + echapper(E.devise_comptes || '') + ' (M = millions, Md = milliards) ; BPA et dividende par action en ' +
    echapper(E.devise_comptes || '') + '.</p>' +
    '<div class="defilement"><table class="compact petit etats"><thead><tr><th></th>' + periodes.map(function (p) {
      return '<th class="num" title="' + echapper((p.debut ? p.debut + ' → ' : '') + p.fin) + '">' + echapper(p.libelle) + (p.calcule ? ' *' : '') + '</th>'; }).join('') +
    '</tr></thead><tbody>' + lignes.map(function (m) {
      var info = E.metriques[m] || { libelle: m, nature: 'montant' };
      var valeurs = (bloc.series[m] || []).slice(debut), derives = (bloc.derives[m] || []).slice(debut), etiq = (bloc.etiquettes[m] || []).slice(debut);
      return '<tr><th title="' + echapper(E.definitions[m] || '') + '">' + echapper(info.libelle) + (E.definitions[m] ? ' ⓘ' : '') + '</th>' +
        periodes.map(function (p, i) {
          var titre = etiq[i] ? 'Étiquette : ' + etiq[i] : (derives[i] ? 'Valeur calculée' : '');
          return '<td class="num' + (derives[i] && info.nature !== 'pct' ? ' calcule' : '') + '" title="' + echapper(titre) + '">' + formatMetrique(valeurs[i], info.nature) + '</td>';
        }).join('') + '</tr>';
    }).join('') + '</tbody></table></div>';
  var ruptures = E.ruptures.filter(function (r) { return r.frequence === frequence; });
  if (ruptures.length) {
    h += '<details><summary>' + ruptures.length + ' changement(s) d\'étiquette XBRL à vérifier</summary><p class="aide">Quand une société change ' +
      'l\'étiquette sous laquelle elle publie une donnée, le périmètre peut changer aussi (nouvelle norme, regroupement). La série reste ' +
      'affichée, mais comparez avec prudence autour de ces dates.</p><ul class="aide">' + ruptures.map(function (r) {
        return '<li><b>' + echapper(r.libelle) + '</b>, ' + echapper(r.periode) + ' : ' + echapper(r.de) + ' → ' + echapper(r.vers) + '</li>'; }).join('') + '</ul></details>';
  }
  if (frequence === 'trimestriel' && bloc.periodes.some(function (p) { return p.calcule; })) {
    h += '<p class="aide">* 4e trimestre fiscal calculé : exercice − trois trimestres publiés (aucun 10-Q ne le publie). BPA et nombre d\'actions ' +
         'ne s\'additionnent pas : n.d. pour ce trimestre.</p>';
  }
  zone.innerHTML = h;
  qq('#ent-onglets button').forEach(function (b) { b.addEventListener('click', function () { ENT.onglet = b.dataset.onglet; dessinerEtats(); }); });
  qq('#ent-freq-table button').forEach(function (b) { b.addEventListener('click', function () { ENT.frequenceTable = b.dataset.frequence; dessinerEtats(); }); });
  q('#ent-csv').addEventListener('click', function () { exporterCsvEtats(bloc, frequence); });
}

/* Export CSV de l'état affiché (toutes les périodes, valeurs brutes) */
function exporterCsvEtats(bloc, frequence) {
  var E = ENT.etats, lignes = TABLES[ENT.onglet];
  var csv = ['Métrique;' + bloc.periodes.map(function (p) { return p.fin + (p.calcule ? ' (calculé)' : ''); }).join(';')];
  lignes.forEach(function (m) {
    csv.push((E.metriques[m] || { libelle: m }).libelle + ';' + (bloc.series[m] || []).map(function (v) {
      return vide(v) ? '' : String(v).replace('.', ','); }).join(';'));
  });
  csv.push('');
  csv.push('Source;' + E.source + ' — devise ' + E.devise_comptes);
  var blob = new Blob(['﻿' + csv.join('\n')], { type: 'text/csv;charset=utf-8' });
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = ENT.ticker + '-' + ENT.onglet + '-' + frequence + '.csv';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
}

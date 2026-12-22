/* Looktrough — Patrimoine → Risque.
   Volatilité de chaque enveloppe et du capital, périodes de stress (pires baisses
   du portefeuille d'aujourd'hui sur le passé), risque ligne par ligne (volatilité,
   bêta, part du risque dans l'enveloppe et dans le capital, écart poids − part).
   Calculs : patrimoine.risque_patrimoine (serveur). */

'use strict';

etat.risquePat = null;
etat.periodeRisque = relire('periodeRisque') || '1A';
etat.filtreRisque = 'TOUS';

var PERIODES_RISQUE = [['1A', '1 an'], ['3A', '3 ans'], ['5A', '5 ans']];

async function dessinerRisquePatrimoine(forcer) {
  var zone = q('#pat-risque');
  zone.innerHTML = enteteRisque() + '<p class="attente">Calcul du risque (historiques de cours, ' +
    echapper(etat.periodeRisque) + ')…</p>';
  brancherEnteteRisque();
  try {
    etat.risquePat = await appel('/api/patrimoine/risque?periode=' + etat.periodeRisque + (forcer ? '&forcer=1' : ''));
  } catch (e) {
    zone.innerHTML = enteteRisque() + '<div class="carte"><p class="message erreur">Risque indisponible : ' + echapper(e.message) + '</p></div>';
    brancherEnteteRisque();
    return;
  }
  // Ouverture directe sur cette page : le patrimoine (liste des actifs de la corrélation) doit être chargé
  if (!etat.patrimoine && window.chargerPatrimoine) { try { await chargerPatrimoine(); } catch (e) { /* carte vide */ } }
  rendreRisque();
}

function enteteRisque() {
  return '<div class="titre-carte"><div><h2 style="margin:0">Risque du patrimoine</h2>' +
    '<p class="aide" style="margin:.2rem 0 0">La période s\'applique aux mesures « portefeuille actuel appliqué au passé » ; ' +
    'votre historique réel couvre toute la durée connue. Espèces et titres non cotés exclus. Titres en devise : ' +
    'cours convertis en euros au change de chaque jour (le risque du dollar compte, comme pour un investisseur en euros).</p></div>' +
    '<div class="segment" id="periodes-risque">' + PERIODES_RISQUE.map(function (p) {
      return '<button data-periode-risque="' + p[0] + '"' + (p[0] === etat.periodeRisque ? ' class="actif"' : '') + '>' + p[1] + '</button>'; }).join('') +
    '</div></div>';
}

function brancherEnteteRisque() {
  qq('[data-periode-risque]').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.periodeRisque = b.dataset.periodeRisque;
      memoriser('periodeRisque', etat.periodeRisque);
      dessinerRisquePatrimoine();
    });
  });
}

/* ---------------------------------------------------------------
   Rendu
   --------------------------------------------------------------- */

function carteVolatilite(a, principal) {
  if (!a.disponible) {
    return '<div class="carte kpi"><span class="libelle">' + echapper(a.perimetre) + '</span><span class="valeur">n.d.</span>' +
      '<span class="note">' + echapper(a.raison || '') + '</span></div>';
  }
  var exclus = (a.historique_court || []).concat(a.sans_historique || []);
  return '<div class="carte kpi' + (principal ? ' kpi-capital' : '') + '"><span class="libelle">' + (principal ? 'Capital' : echapper(a.perimetre)) +
    ' · volatilité</span><span class="valeur">' + nb(a.volatilite, 1) + ' %</span>' +
    '<span class="sous">Perte max. <b class="negatif">' + nb(a.perte_max, 1) + ' %</b> · actuelle ' + nb(a.perte_actuelle, 1) + ' %</span>' +
    '<span class="note">Sans diversification ' + nb(a.volatilite_sans_diversification, 1) + ' % · gain ' + nb(a.gain_diversification, 1) + ' pt</span>' +
    '<span class="note">' + nb(a.seances, 0) + ' séances du ' + echapper(a.debut) + ' au ' + echapper(a.fin) +
    (a.couverture < 99.95 ? ' · <span class="texte-orange" title="' + echapper('Écartées (historique plus court que la période) : ' + exclus.join(', ')) + '">' +
      nb(a.couverture, 0) + ' % couvert</span>' : '') + '</span></div>';
}

/* Trois sous-sections : Volatilité, Baisses (drawdowns et périodes de stress), Corrélations. */
var ONGLETS_RISQUE = [['volatilite', 'Volatilité'], ['baisses', 'Baisses et stress'], ['correlations', 'Corrélations']];
etat.ongletRisque = relire('ongletRisque') || 'volatilite';

function rendreRisque() {
  var R = etat.risquePat, zone = q('#pat-risque');
  if (!ONGLETS_RISQUE.some(function (o) { return o[0] === etat.ongletRisque; })) etat.ongletRisque = 'volatilite';
  var h = enteteRisque() +
    '<div class="segment segment-grand" id="onglets-risque" style="margin:.2rem 0 1rem">' + ONGLETS_RISQUE.map(function (o) {
      return '<button data-onglet-risque="' + o[0] + '"' + (o[0] === etat.ongletRisque ? ' class="actif"' : '') + '>' + o[1] + '</button>'; }).join('') + '</div>';

  // --- 1. Volatilité -----------------------------------------------------------
  var comptes = R.enveloppes.map(function (a) { return a.perimetre; });
  if (etat.filtreRisque !== 'TOUS' && comptes.indexOf(etat.filtreRisque) < 0) etat.filtreRisque = 'TOUS';
  h += '<div class="sous-risque" data-sous-risque="volatilite">' +
    '<div class="grille-risque">' + carteVolatilite(R.capital, true) + R.enveloppes.map(function (a) { return carteVolatilite(a, false); }).join('') + '</div>' +
    '<div class="carte"><div class="titre-carte"><div><h2>Volatilité de votre capital dans le temps</h2>' +
    '<span class="aide">annualisée, avec les positions réellement détenues chaque jour</span></div>' +
    '<div class="outils-graphe">' + boutonAgrandir() + '<div class="segment" id="mesure-vol">' + MESURES_VOL.map(function (m) {
      return '<button data-mesure-vol="' + m[0] + '"' + (m[0] === etat.mesureVol ? ' class="actif"' : '') + '>' + m[1] + '</button>'; }).join('') +
    '</div></div></div><div id="zone-vol-capital"><p class="attente">Reconstitution de l\'historique…</p></div></div>' +
    '<div class="carte" id="carte-risque-lignes"><div class="titre-carte"><h2>Risque ligne par ligne' + infoSource('Source : ' + R.source + '. Calculé le ' + (R.calcule_le || '') + '.') + '</h2>' +
    '<div class="segment">' + ['TOUS'].concat(comptes).map(function (c) {
      return '<button data-filtre-risque="' + echapper(c) + '"' + (c === etat.filtreRisque ? ' class="actif"' : '') + '>' + (c === 'TOUS' ? 'Toutes' : echapper(c)) + '</button>';
    }).join('') + '</div></div><div id="tableau-risque">' + tableauRisque() + '</div>' +
    '<p class="aide"><b>Part du risque</b> : part de la volatilité de l\'enveloppe (ou du capital) portée par la ligne (décomposition d\'Euler : ' +
    'poids × contribution marginale ; la somme fait 100 %). <b>Poids − part</b> : négatif (rouge) = la ligne porte plus de risque que son poids ; ' +
    'positif (vert) = elle en porte moins et amortit l\'ensemble. <b>Bêta</b> : celui publié par Yahoo, contre l\'indice de la place.</p></div></div>';

  // --- 2. Baisses et périodes de stress -----------------------------------------
  h += '<div class="sous-risque" data-sous-risque="baisses">' +
    '<div class="carte"><div class="titre-carte"><div><h2>Baisse depuis le plus haut</h2>' +
    '<span class="aide">drawdown : baisse actuelle et pertes en euros, réelles ou simulées, du capital et de chaque enveloppe</span></div>' + boutonAgrandir() + '</div>' +
    '<div id="zone-baisse-capital"><p class="attente">Reconstitution de l\'historique…</p></div></div>' +
    '<div class="carte" id="carte-stress"><p class="attente">Reconstitution de l\'historique…</p></div></div>';

  // --- 3. Corrélations -------------------------------------------------------------
  h += '<div class="sous-risque" data-sous-risque="correlations">' +
    '<div class="carte"><div class="titre-avec-action"><h2>Corrélations entre vos actifs</h2>' +
    '<div class="barre-periodes" id="periodes-correlation"></div></div>' +
    '<div id="zone-correlation"><p class="attente">Calcul des corrélations (historiques de cours)…</p></div></div>' +
    carteCorrelationTemps() + '</div>';

  zone.innerHTML = h;
  afficherOngletRisque();
  brancherEnteteRisque();
  qq('[data-onglet-risque]').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.ongletRisque = b.dataset.ongletRisque; memoriser('ongletRisque', etat.ongletRisque);
      qq('[data-onglet-risque]').forEach(function (x) { x.classList.toggle('actif', x === b); });
      afficherOngletRisque();
    });
  });
  qq('[data-filtre-risque]').forEach(function (b) {
    b.addEventListener('click', function () {
      etat.filtreRisque = b.dataset.filtreRisque;
      qq('[data-filtre-risque]').forEach(function (x) { x.classList.toggle('actif', x === b); });
      q('#tableau-risque').innerHTML = tableauRisque();
    });
  });
  dessinerCourbesCapital();
  brancherCorrelationTemps();
  if (etat.correlationsActifs) dessinerCorrelations(); else chargerCorrelations();
}

function afficherOngletRisque() {
  qq('.sous-risque').forEach(function (z) {
    var actif = z.dataset.sousRisque === etat.ongletRisque;
    z.hidden = !actif;
    if (actif) { z.classList.remove('entree-sous'); void z.offsetWidth; z.classList.add('entree-sous'); }
  });
}

/* Périodes de stress, selon la lecture choisie dans « Baisse depuis le plus haut » :
   * historique réel : vos pires baisses réelles, avec les titres que vous déteniez alors ;
   * portefeuille actuel appliqué au passé : les poids d'aujourd'hui rejoués (simulation). */
function dessinerStress(H) {
  var zone = q('#carte-stress');
  if (!zone) return;
  if (etat.modeBaisse === 'reel') { zone.innerHTML = stressReel(H); return; }
  var R = etat.risquePat;
  var h = '<div class="titre-carte"><div><h2>Périodes de stress</h2><span class="aide">simulation : le portefeuille d\'aujourd\'hui, à ses poids ' +
    'du jour, rejoué sur ' + echapper(R.periode || '') + ' — ce n\'est pas votre historique</span></div></div>';
  if (!R.stress.length) {
    return (zone.innerHTML = h + '<p class="attente">' + (R.capital.disponible ? 'Aucune baisse de plus de 3 % sur la période.' : echapper(R.capital.raison || 'Historique insuffisant.')) + '</p>');
  }
  zone.innerHTML = h + '<div class="defilement"><table class="compact petit table-stress"><thead><tr><th>Période</th><th class="num">Capital</th>' +
    R.enveloppes.map(function (a) { return '<th class="num">' + echapper(a.perimetre) + '</th>'; }).join('') +
    '<th class="num">Durée</th><th>Retour au sommet</th><th>Principales baisses</th></tr></thead><tbody>' +
    R.stress.map(function (s) {
      return '<tr><td><b>' + echapper(dateCourte(s.debut)) + '</b> → ' + echapper(dateCourte(s.creux)) + '</td>' +
        '<td class="num">' + pastille(s.amplitude, 1) + '</td>' +
        s.enveloppes.map(function (x) { return '<td class="num">' + (vide(x.baisse) ? nd() : signeNd(x.baisse, 1)) + '</td>'; }).join('') +
        '<td class="num">' + nb(s.jours_baisse, 0) + ' séances</td>' +
        '<td>' + (s.recupere ? echapper(dateCourte(s.fin)) + ' <span class="aide">(' + nb(s.jours_recuperation, 0) + ' séances)</span>'
                             : '<span class="etiq orange">non récupéré</span>') + '</td>' +
        '<td class="causes">' + s.principales_baisses.map(function (c) {
          return '<span title="' + echapper(c.ticker + ' : ' + nb(c.variation, 1) + ' % sur la fenêtre, contribution ' + nb(c.contribution, 2) + ' pt') + '">' +
            echapper(c.nom.length > 22 ? c.nom.slice(0, 21) + '…' : c.nom) + ' <span class="negatif">' + nb(c.variation, 0) + ' %</span></span>';
        }).join(' · ') + '</td></tr>';
    }).join('') + '</tbody></table></div>' +
    '<p class="aide">Baisse du sommet au creux. Colonnes enveloppes : variation de chaque enveloppe (à ses poids du jour) sur la même fenêtre. ' +
    '« Principales baisses » : lignes d\'aujourd\'hui qui auraient le plus pesé (poids × variation).</p>';
}

function stressReel(H) {
  var h = '<div class="titre-carte"><div><h2>Périodes de stress</h2><span class="aide">vos pires baisses réelles, avec les titres que vous déteniez à ce moment-là</span></div></div>';
  var S = H.stress_reel;
  if (!S) return h + '<p class="attente">Historique calculé avant cette version : actualisez le tableau de bord.</p>';
  if (!S.length) return h + '<p class="attente">Aucune baisse réelle de plus de 3 % depuis le début de votre historique.</p>';
  var comptes = Object.keys(S[0].comptes).sort();
  return h + '<div class="defilement"><table class="compact petit table-stress"><thead><tr><th>Période</th><th class="num">Capital</th>' +
    comptes.map(function (c) { return '<th class="num">' + echapper(c) + '</th>'; }).join('') +
    '<th class="num">Durée</th><th>Retour au sommet</th><th>Plus fortes pertes (titres détenus)</th></tr></thead><tbody>' +
    S.map(function (s) {
      return '<tr><td><b>' + echapper(dateCourte(s.sommet)) + '</b> → ' + echapper(dateCourte(s.creux)) + '</td>' +
        '<td class="num">' + pastille(s.pct, 1) + '<br><small class="negatif">' + signe(s.eur, 0, ' €') + '</small></td>' +
        comptes.map(function (c) {
          var x = s.comptes[c];
          return '<td class="num">' + (vide(x.pct) ? '<span class="aide" title="Enveloppe vide ou pas encore ouverte">—</span>'
            : signeNd(x.pct, 1) + '<br><small>' + signe(x.eur, 0, ' €') + '</small>') + '</td>';
        }).join('') +
        '<td class="num">' + nb(s.jours_baisse, 0) + ' j</td>' +
        '<td>' + (s.retour ? echapper(dateCourte(s.retour)) + ' <span class="aide">(' + nb(s.jours_retour, 0) + ' j)</span>'
                           : '<span class="etiq orange">pas encore</span>') + '</td>' +
        '<td class="causes">' + s.principales_pertes.map(function (c) {
          return '<span title="' + echapper(c.nom + ' : ' + nb(c.eur, 2) + ' € sur la fenêtre' + (c.achete_pendant ? ' (acheté pendant la baisse)' : '')) + '">' +
            echapper(c.nom.length > 22 ? c.nom.slice(0, 21) + '…' : c.nom) + ' <span class="negatif">' + signe(c.eur, 0, ' €') +
            (vide(c.pct) ? '' : ' (' + nb(c.pct, 0) + ' %)') + '</span></span>';
        }).join(' · ') + '</td></tr>';
    }).join('') + '</tbody></table></div>' +
    '<p class="aide">Du plus haut au creux de la performance de votre capital (versements sans effet). Euros : argent réellement perdu ' +
    '(somme des gains et pertes de chaque jour). Enveloppes : leur variation réelle sur la même fenêtre. Plus fortes pertes : titres que vous ' +
    'déteniez, perte en euros = variation de valeur − achats nets pendant la fenêtre ; le % rapporte cette perte à l\'argent exposé ' +
    '(valeur au plus haut + achats pendant la baisse).</p>';
}

/* Le capital réellement détenu, jour après jour (patrimoine.historique_capital) :
   volatilité annuelle glissante et baisse depuis le plus haut. */
async function dessinerCourbesCapital() {
  var zv = q('#zone-vol-capital'), zb = q('#zone-baisse-capital');
  if (!zv || !zb) return;
  if (!etat.historiqueCapital) {
    try { etat.historiqueCapital = await appel('/api/patrimoine/historique'); }
    catch (e) { zv.innerHTML = zb.innerHTML = '<p class="message erreur">Historique indisponible : ' + echapper(e.message) + '</p>'; return; }
  }
  var H = etat.historiqueCapital;
  if (!H.disponible) { zv.innerHTML = zb.innerHTML = '<p class="attente">' + echapper(H.raison || 'Historique indisponible.') + '</p>'; return; }
  if (!H.volatilite || !H.volatilite.ewma || !H.baisse_sommet) {
    zv.innerHTML = zb.innerHTML = '<p class="attente">Historique calculé avant cette version : actualisez le tableau de bord.</p>';
    return;
  }
  qq('[data-mesure-vol]').forEach(function (b) {
    b.onclick = function () {
      etat.mesureVol = b.dataset.mesureVol;
      memoriser('mesureVol', etat.mesureVol);
      qq('[data-mesure-vol]').forEach(function (x) { x.classList.toggle('actif', x === b); });
      dessinerCourbesCapital();
    };
  });
  zv.innerHTML = rendreVolatilite(H);
  brancherVolatilite(H);

  dessinerBaisses(H);
}

/* ---------------------------------------------------------------
   Baisse depuis le plus haut (drawdown), deux lectures au choix :
   * « Votre historique réel » : ce que le capital et chaque enveloppe
     ont réellement vécu (patrimoine.baisse_reelle) : % sur l'indice de
     performance (versements sans effet) et euros réellement perdus depuis
     le plus haut (somme exacte des gains et pertes du jour).
   * « Portefeuille actuel appliqué au passé » : les poids d'aujourd'hui
     rejoués sur la période choisie en haut de page (simulation).
   --------------------------------------------------------------- */
etat.modeBaisse = relire('modeBaisse') === 'simule' ? 'simule' : 'reel';
etat.perimetreBaisse = relire('perimetreBaisse') || 'capital';

function dessinerBaisses(H) {
  var zb = q('#zone-baisse-capital');
  if (!zb) return;
  var reel = etat.modeBaisse === 'reel', R = etat.risquePat;
  var perimetres = ['capital'].concat(Object.keys((H && H.baisses_reelles) || {}).filter(function (c) { return c !== 'capital'; }));
  if (perimetres.indexOf(etat.perimetreBaisse) < 0) etat.perimetreBaisse = 'capital';
  var cle = etat.perimetreBaisse, libelle = cle === 'capital' ? 'Capital' : cle;
  var h = '<div class="barre-boutons" style="margin-bottom:.6rem"><div class="segment" id="mode-baisse">' +
    [['reel', 'Votre historique réel'], ['simule', 'Portefeuille actuel appliqué au passé']].map(function (m) {
      return '<button data-mode-baisse="' + m[0] + '"' + (m[0] === etat.modeBaisse ? ' class="actif"' : '') + '>' + m[1] + '</button>'; }).join('') +
    '</div><div class="segment" id="perimetre-baisse">' + perimetres.map(function (c) {
      return '<button data-perimetre-baisse="' + echapper(c) + '"' + (c === cle ? ' class="actif"' : '') + '>' + (c === 'capital' ? 'Capital' : echapper(c)) + '</button>'; }).join('') +
    '</div></div>';

  var dates, vals, kpis, note;
  if (reel) {
    if (!H.baisses_reelles) { zb.innerHTML = h + '<p class="attente">Historique calculé avant cette version : actualisez le tableau de bord.</p>'; brancherBaisses(H); return; }
    var b = H.baisses_reelles[cle];
    if (!b) { zb.innerHTML = h + '<p class="attente">Pas d\'historique pour ' + echapper(libelle) + '.</p>'; brancherBaisses(H); return; }
    var S = serieSansVides(H.variations.dates, b.serie);
    dates = S.dates; vals = S.vals;
    kpis = '<span>Aujourd\'hui <b class="' + (b.actuelle_pct < -0.005 ? 'negatif' : 'positif') + '">' +
        (b.actuelle_pct < -0.005 ? nb(b.actuelle_pct, 2) + ' %' : 'au plus haut') + '</b>' +
        (b.actuelle_pct < -0.005 ? ' <b class="negatif">' + signe(b.actuelle_eur, 2, ' €') + '</b> <span class="aide">depuis le plus haut du ' + echapper(dateFr(b.sommet)) + '</span>' : '') + '</span>' +
      (b.pire ? '<span>Pire baisse <b class="negatif">' + nb(b.pire.pct, 2) + ' %</b> <b class="negatif">' + signe(b.pire.perte_eur, 2, ' €') + '</b> <span class="aide">du ' +
        echapper(dateFr(b.pire.sommet)) + ' au ' + echapper(dateFr(b.pire.creux)) + '</span></span>' +
        '<span>Retour au plus haut <b>' + (b.pire.retour ? echapper(dateFr(b.pire.retour)) : 'pas encore') + '</b></span>' : '');
    note = 'Ce que ' + (cle === 'capital' ? 'votre capital' : 'l\'enveloppe ' + echapper(cle)) + ' a réellement vécu, avec les positions détenues chaque jour. ' +
      '% : performance des placements rapportée à son plus haut (un versement ou un retrait n\'est pas une hausse ni une baisse). ' +
      '€ : argent réellement perdu depuis ce plus haut, somme exacte des gains et pertes de chaque jour, versements exclus. ' +
      'Chaque périmètre a son propre plus haut : les euros des enveloppes ne s\'additionnent pas pour donner celui du capital. ' +
      'Cours de clôture réels ; calculé le ' + echapper(H.calcule_le || '') + '.';
  } else {
    if (!R) { zb.innerHTML = h + '<p class="attente">Analyse de risque en cours…</p>'; brancherBaisses(H); return; }
    var a = cle === 'capital' ? R.capital : R.enveloppes.filter(function (x) { return x.perimetre === cle; })[0];
    if (!a || !a.disponible || !a.baisse_serie) {
      zb.innerHTML = h + '<p class="attente">' + echapper((a && a.raison) || 'Simulation indisponible pour ce périmètre.') + '</p>'; brancherBaisses(H); return;
    }
    dates = a.baisse_dates; vals = a.baisse_serie;
    // En euros : sur la valeur ACTUELLE de la partie cotée (ordre de grandeur, sous l'hypothèse de la simulation)
    function euros_(pct) { return vide(a.valeur) || pct <= -99.9 ? null : a.valeur - a.valeur / (1 + pct / 100); }
    var ea = euros_(a.perte_actuelle), ep = vide(a.valeur) ? null : -a.valeur * Math.abs(a.perte_max) / 100;
    kpis = '<span>Aujourd\'hui <b class="' + (a.perte_actuelle < -0.005 ? 'negatif' : 'positif') + '">' +
        (a.perte_actuelle < -0.005 ? nb(a.perte_actuelle, 2) + ' %' : 'au plus haut') + '</b>' +
        (a.perte_actuelle < -0.005 && !vide(ea) ? ' <span class="aide">≈ ' + signe(ea, 0, ' €') + ' depuis le plus haut simulé</span>' : '') + '</span>' +
      '<span>Pire baisse <b class="negatif">' + nb(a.perte_max, 2) + ' %</b>' + (vide(ep) ? '' : ' <span class="aide">≈ ' + signe(ep, 0, ' €') +
        ' si elle recommençait à partir d\'aujourd\'hui</span>') + '</span>';
    note = 'Simulation : les lignes détenues aujourd\'hui, à leurs poids d\'aujourd\'hui, rejouées sur la période choisie en haut de page (' +
      echapper(R.periode || '') + ', du ' + echapper(dateFr(a.debut)) + ' au ' + echapper(dateFr(a.fin)) + '). Ce n\'est pas votre historique : ' +
      'elle répond à « que vaut le risque de mon portefeuille actuel ? ». Les euros sont un ordre de grandeur sur la valeur actuelle de la partie cotée (' +
      euros(a.valeur, 0) + ')' + (a.couverture < 99.95 ? ', lignes à historique trop court écartées (' + nb(a.couverture, 0) + ' % couvert)' : '') + '.';
  }
  if (!vals || vals.length < 2) { zb.innerHTML = h + '<p class="attente">Pas assez d\'historique.</p>'; brancherBaisses(H); return; }
  var bmin = Math.min.apply(null, vals);
  h += '<div class="repartition-compacte">' + kpis + '</div>' +
    courbeRisque('baisse', dates, vals, { min: Math.floor(bmin / 5) * 5 || -5, max: 0, couleur: 'var(--rouge)' }) +
    '<p class="aide">' + note + '</p>';
  if (reel) h += tableauBaissesReelles(H);
  zb.innerHTML = h;
  dessinerStress(H);
  brancherLectureRisque('baisse', dates, vals, 'sous le plus haut');
  brancherBaisses(H);
}

/* Tous les périmètres côte à côte : « quel est mon drawdown actuel, et combien ai-je perdu ? » */
function tableauBaissesReelles(H) {
  var lignes = Object.keys(H.baisses_reelles).filter(function (c) { return H.baisses_reelles[c]; });
  lignes.sort(function (x, y) { return x === 'capital' ? -1 : (y === 'capital' ? 1 : (x < y ? -1 : 1)); });
  return '<div class="defilement"><table class="compact petit" style="margin-top:.6rem"><thead><tr><th>Périmètre</th>' +
    '<th class="num">Baisse actuelle</th><th class="num">Perdu depuis le plus haut</th><th>Plus haut le</th>' +
    '<th class="num">Pire baisse</th><th class="num">Perdu (pire)</th><th>Période</th><th>Retour</th></tr></thead><tbody>' +
    lignes.map(function (c) {
      var b = H.baisses_reelles[c], p = b.pire, bas = b.actuelle_pct < -0.005;
      return '<tr><td><b>' + (c === 'capital' ? 'Capital' : echapper(c)) + '</b></td>' +
        '<td class="num">' + (bas ? '<b class="negatif">' + nb(b.actuelle_pct, 2) + ' %</b>' : '<span class="positif">au plus haut</span>') + '</td>' +
        '<td class="num">' + (bas ? '<span class="negatif">' + signe(b.actuelle_eur, 2, ' €') + '</span>' : '—') + '</td>' +
        '<td>' + (bas ? echapper(dateFr(b.sommet)) : '') + '</td>' +
        '<td class="num">' + (p ? '<span class="negatif">' + nb(p.pct, 2) + ' %</span>' : '—') + '</td>' +
        '<td class="num">' + (p ? '<span class="negatif">' + signe(p.perte_eur, 2, ' €') + '</span>' : '—') + '</td>' +
        '<td>' + (p ? echapper(dateFr(p.sommet)) + ' → ' + echapper(dateFr(p.creux)) : '') + '</td>' +
        '<td>' + (p ? (p.retour ? echapper(dateFr(p.retour)) : '<span class="etiq orange">pas encore</span>') : '') + '</td></tr>';
    }).join('') + '</tbody></table></div>';
}

function brancherBaisses(H) {
  qq('[data-mode-baisse]').forEach(function (b) {
    b.onclick = function () { etat.modeBaisse = b.dataset.modeBaisse; memoriser('modeBaisse', etat.modeBaisse); dessinerBaisses(H); dessinerStress(H); };
  });
  qq('[data-perimetre-baisse]').forEach(function (b) {
    b.onclick = function () { etat.perimetreBaisse = b.dataset.perimetreBaisse; memoriser('perimetreBaisse', etat.perimetreBaisse); dessinerBaisses(H); };
  });
}

/* ---------------------------------------------------------------
   Volatilité dans le temps : trois mesures, chacune avec sa marge
   d'erreur (intervalle de confiance à 95 %, rendements supposés normaux :
   une borne basse de l'incertitude réelle).
   --------------------------------------------------------------- */
var MESURES_VOL = [['ewma', 'Réactive'], ['mensuelle', 'Mois par mois'], ['1A', '12 mois glissants']];
etat.mesureVol = ['ewma', 'mensuelle', '1A'].indexOf(relire('mesureVol')) >= 0 ? relire('mesureVol') : 'ewma';

var EXPLICATIONS_VOL = {
  ewma: 'Moyenne exponentielle des rendements quotidiens au carré (méthode RiskMetrics, λ = 0,94) : le rendement du jour pèse 6 %, ' +
    'celui d\'il y a un mois environ 1,7 %, puis de moins en moins. Elle réagit en quelques jours à un choc puis l\'oublie : c\'est la mesure ' +
    'qui montre le mieux les variations dans le temps. Elle équivaut à environ 32 rendements, d\'où une marge d\'erreur d\'environ ±24 %.',
  mensuelle: 'Volatilité réalisée de chaque mois civil, calculée sur les rendements de ce mois seulement : les mois se comparent ' +
    'directement entre eux. Chaque barre repose sur 20 à 31 rendements : la marge (trait vertical) est d\'environ ±25 à 30 %. ' +
    'Un mois de moins de 10 rendements n\'est pas estimé ; le mois en cours est plus clair.',
  '1A': 'Écart-type des rendements des 12 mois précédant chaque date : très précis (marge d\'environ ±7 %), mais chaque jour ne change ' +
    'qu\'un rendement sur 365 : la courbe varie lentement. Elle commence un an après le début de l\'historique.'
};

function rendreVolatilite(H) {
  var V = H.volatilite, m = etat.mesureVol, intro = '', graphe = '';
  var commun = '<p class="aide">Rendements quotidiens de l\'indice de performance du capital (les apports et retraits n\'y jouent pas), ' +
    'annualisés au rythme de cotation observé (la crypto cote aussi le week-end). Chaque point reflète ce que vous déteniez ce jour-là, ' +
    'contrairement aux cartes ci-dessus (portefeuille d\'aujourd\'hui appliqué au passé). Bande ou trait : intervalle de confiance à 95 %. ' +
    'Cours de clôture (Yahoo Finance).</p>';
  if (m === 'mensuelle') {
    var M = V.mensuelle || [];
    if (M.length < 2) return '<p class="attente">Pas assez de mois complets.</p>';
    var dernier = M[M.length - 1], complets = M.filter(function (x) { return !x.en_cours; });
    var maxM = complets.reduce(function (a, x) { return x.volatilite > a.volatilite ? x : a; }, complets[0]);
    var minM = complets.reduce(function (a, x) { return x.volatilite < a.volatilite ? x : a; }, complets[0]);
    intro = '<div class="repartition-compacte"><span>' + (dernier.en_cours ? 'Mois en cours' : 'Dernier mois') + ' <b>' + nb(dernier.volatilite, 1) + ' %</b> ' +
      '<span class="aide">(' + nb(dernier.bas, 1) + ' à ' + nb(dernier.haut, 1) + ' %, ' + dernier.rendements + ' rendements)</span></span>' +
      '<span>Mois le plus calme <b>' + nb(minM.volatilite, 1) + ' %</b> <span class="aide">' + echapper(moisCourt(minM.mois + '-01')) + '</span></span>' +
      '<span>Mois le plus agité <b>' + nb(maxM.volatilite, 1) + ' %</b> <span class="aide">' + echapper(moisCourt(maxM.mois + '-01')) + '</span></span></div>';
    graphe = barresVolatilite(M);
  } else {
    var serie = m === 'ewma' ? V.ewma : V['1A'];
    var S = serieSansVides(H.dates, serie);
    if (S.vals.length < 2) {
      return '<p class="attente">' + (m === '1A' ? 'Il faut plus d\'un an d\'historique du capital' : 'Pas assez d\'historique') +
        ' (début : ' + echapper(dateCourte(H.debut)) + ').</p>' + '<p class="aide">' + EXPLICATIONS_VOL[m] + '</p>';
    }
    var bas, haut;
    if (m === 'ewma') {
      bas = S.vals.map(function (v) { return v * (1 - V.ewma_marge); });
      haut = S.vals.map(function (v) { return v * (1 + V.ewma_marge); });
    } else {
      bas = serieSansVides(H.dates, V['1A_bas']).vals;
      haut = serieSansVides(H.dates, V['1A_haut']).vals;
    }
    var n = S.vals.length, min = Math.min.apply(null, S.vals), max = Math.max.apply(null, S.vals);
    var moyenne = S.vals.reduce(function (s, v) { return s + v; }, 0) / n;
    intro = '<div class="repartition-compacte"><span>Aujourd\'hui <b>' + nb(S.vals[n - 1], 1) + ' %</b> <span class="aide">(' +
        nb(bas[n - 1], 1) + ' à ' + nb(haut[n - 1], 1) + ' %)</span></span>' +
      '<span>Moyenne <b>' + nb(moyenne, 1) + ' %</b></span>' +
      '<span>Plus basse <b>' + nb(min, 1) + ' %</b> <span class="aide">' + echapper(dateCourte(S.dates[S.vals.indexOf(min)])) + '</span></span>' +
      '<span>Plus haute <b>' + nb(max, 1) + ' %</b> <span class="aide">' + echapper(dateCourte(S.dates[S.vals.indexOf(max)])) + '</span></span></div>';
    graphe = courbeRisque('vol', S.dates, S.vals, { min: 0, max: Math.ceil(Math.max.apply(null, haut) / 5) * 5 || 5,
      couleur: 'var(--accent)', bas: bas, haut: haut });
    etat._lectureVol = { dates: S.dates, vals: S.vals, bas: bas, haut: haut };
  }
  return intro + graphe + '<p class="aide"><b>' + MESURES_VOL.filter(function (x) { return x[0] === m; })[0][1] + '</b> : ' +
    EXPLICATIONS_VOL[m] + '</p>' + commun;
}

function brancherVolatilite(H) {
  if (etat.mesureVol === 'mensuelle') return;
  var L = etat._lectureVol;
  if (!L) return;
  brancherLectureRisque('vol', L.dates, L.vals, 'volatilité', function (k) {
    return ' <span class="aide">(' + nb(L.bas[k], 1) + ' à ' + nb(L.haut[k], 1) + ' %)</span>';
  });
}

function barresVolatilite(M) {
  var G = Object.assign({}, GEOMETRIE_RISQUE, { Ht: hauteurGraphe(GEOMETRIE_RISQUE.Ht) });
  var n = M.length, hauteur = G.Ht - G.haut - G.bas, largeur = G.L - G.gauche - G.droite;
  var max = Math.ceil(Math.max.apply(null, M.map(function (x) { return x.haut; })) / 5) * 5 || 5;
  var pas = largeur / n, l = Math.max(2, pas * 0.62);
  function y(v) { return G.haut + hauteur - v / max * hauteur; }
  var h = '';
  for (var k = 0; k <= 4; k++) {
    var v = max * k / 4;
    h += '<line x1="' + G.gauche + '" y1="' + y(v).toFixed(1) + '" x2="' + (G.L - G.droite) + '" y2="' + y(v).toFixed(1) +
      '" stroke="currentColor" stroke-opacity=".08"/><text x="' + (G.gauche - 6) + '" y="' + (y(v) + 4).toFixed(1) +
      '" text-anchor="end" font-size="12.5" fill="currentColor" opacity=".6">' + nb(v, 0) + ' %</text>';
  }
  var etiquettes = Math.max(1, Math.ceil(n / 8));
  M.forEach(function (x, i) {
    var cx = G.gauche + pas * (i + 0.5);
    h += '<g><title>' + echapper(moisCourt(x.mois + '-01') + ' : ' + nb(x.volatilite, 1) + ' % (' + nb(x.bas, 1) + ' à ' + nb(x.haut, 1) +
        ' %), ' + x.rendements + ' rendements' + (x.en_cours ? ', mois en cours' : '')) + '</title>' +
      '<rect x="' + (cx - l / 2).toFixed(1) + '" y="' + y(x.volatilite).toFixed(1) + '" width="' + l.toFixed(1) + '" height="' +
        (y(0) - y(x.volatilite)).toFixed(1) + '" rx="2" fill="var(--accent)" fill-opacity="' + (x.en_cours ? '.35' : '.75') + '"/>' +
      '<line x1="' + cx.toFixed(1) + '" x2="' + cx.toFixed(1) + '" y1="' + y(x.bas).toFixed(1) + '" y2="' + y(x.haut).toFixed(1) +
        '" stroke="currentColor" stroke-opacity=".55" stroke-width="1.5" vector-effect="non-scaling-stroke"/></g>';
    if (i % etiquettes === 0) {
      h += '<text x="' + cx.toFixed(1) + '" y="' + (G.Ht - 8) + '" text-anchor="middle" font-size="12.5" fill="currentColor" opacity=".6">' +
        echapper(moisCourt(x.mois + '-01')) + '</text>';
    }
  });
  return '<svg class="graphique" viewBox="0 0 ' + G.L + ' ' + G.Ht + '" preserveAspectRatio="none" role="img" ' +
    'aria-label="Volatilité de chaque mois" style="width:100%;height:' + G.Ht + 'px;display:block">' + h + '</svg>' +
    '<p class="aide">Survolez une barre pour son détail.</p>';
}

function serieSansVides(dates, serie) {
  var d = [], v = [];
  (serie || []).forEach(function (x, i) { if (!vide(x)) { d.push(dates[i]); v.push(x); } });
  return { dates: d, vals: v };
}

var GEOMETRIE_RISQUE = { L: 1000, Ht: 220, haut: 12, bas: 26, gauche: 52, droite: 12 };

function courbeRisque(id, dates, vals, o) {
  var G = Object.assign({}, GEOMETRIE_RISQUE, { Ht: hauteurGraphe(GEOMETRIE_RISQUE.Ht) });
  var n = vals.length, hauteur = G.Ht - G.haut - G.bas, largeur = G.L - G.gauche - G.droite;
  function x(i) { return G.gauche + i / (n - 1) * largeur; }
  function y(v) { return G.haut + hauteur - (v - o.min) / (o.max - o.min) * hauteur; }
  var grille = '';
  for (var k = 0; k <= 4; k++) {
    var v = o.min + (o.max - o.min) * k / 4;
    grille += '<line x1="' + G.gauche + '" y1="' + y(v).toFixed(1) + '" x2="' + (G.L - G.droite) + '" y2="' + y(v).toFixed(1) +
      '" stroke="currentColor" stroke-opacity=".08"/><text x="' + (G.gauche - 6) + '" y="' + (y(v) + 4).toFixed(1) +
      '" text-anchor="end" font-size="12.5" fill="currentColor" opacity=".6">' +
      (o.unite === '' ? nb(v, 1) : nb(v, Math.abs(v) < 10 && v % 1 ? 1 : 0) + ' %') + '</text>';
  }
  var axe = '', pas = Math.max(1, Math.floor(n / 6));
  for (var i = 0; i < n; i += pas) {
    axe += '<text x="' + x(i).toFixed(0) + '" y="' + (G.Ht - 8) + '" text-anchor="' + (i === 0 ? 'start' : (i > n - 1 - pas / 2 ? 'end' : 'middle')) +
      '" font-size="12.5" fill="currentColor" opacity=".6">' + echapper(moisCourt(dates[i])) + '</text>';
  }
  var zero = y(o.min >= 0 ? o.min : 0).toFixed(1);
  var points = vals.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); });
  var aire = 'M' + x(0).toFixed(1) + ',' + zero + ' L' + points.join(' L') + ' L' + x(n - 1).toFixed(1) + ',' + zero + ' Z';
  var bande = '';
  if (o.bas && o.haut) {           // intervalle de confiance : bande entre les deux bornes
    var dessus = o.haut.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); });
    var dessous = o.bas.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); }).reverse();
    bande = '<path d="M' + dessus.join(' L') + ' L' + dessous.join(' L') + ' Z" fill="' + o.couleur + '" fill-opacity=".14"/>';
    aire = null;
  }
  return '<div class="conteneur-graphe" id="conteneur-' + id + '"><svg class="graphique" viewBox="0 0 ' + G.L + ' ' + G.Ht +
    '" preserveAspectRatio="none" role="img" style="width:100%;height:' + G.Ht + 'px;display:block">' + grille + bande +
    (aire ? '<path d="' + aire + '" fill="' + o.couleur + '" fill-opacity=".12"/>' : '') +
    '<polyline points="' + points.join(' ') + '" fill="none" stroke="' + o.couleur + '" stroke-width="2" vector-effect="non-scaling-stroke"/>' +
    '<line id="curseur-' + id + '" x1="0" y1="' + G.haut + '" x2="0" y2="' + (G.haut + hauteur) + '" stroke="currentColor" stroke-opacity="0" vector-effect="non-scaling-stroke"/>' +
    axe + '</svg></div><p class="aide" id="lecture-' + id + '">Survolez la courbe pour lire une date.</p>';
}

function brancherLectureRisque(id, dates, vals, libelle, complement) {
  var G = GEOMETRIE_RISQUE, n = vals.length, largeur = G.L - G.gauche - G.droite;
  var boite = q('#conteneur-' + id), curseur = q('#curseur-' + id);
  if (!boite) return;
  boite.addEventListener('mousemove', function (ev) {
    var r = boite.getBoundingClientRect();
    var k = Math.max(0, Math.min(n - 1, Math.round(((ev.clientX - r.left) / r.width * G.L - G.gauche) / largeur * (n - 1))));
    var xx = G.gauche + k / (n - 1) * largeur;
    curseur.setAttribute('x1', xx); curseur.setAttribute('x2', xx); curseur.setAttribute('stroke-opacity', '.4');
    bulleGraphe(boite, ev, '<b>' + echapper(dateCourte(dates[k])) + '</b> · ' + libelle + ' : <b>' + nb(vals[k], 1) + ' %</b>' +
      (complement ? complement(k) : ''));
  });
}

function ecartPoids(v) {
  if (vide(v)) return nd();
  return '<span class="' + (v < -0.05 ? 'negatif' : (v > 0.05 ? 'positif' : '')) + '">' + (v > 0 ? '+' : '') + nb(v, 1) + ' pt</span>';
}

function tableauRisque() {
  var R = etat.risquePat, tous = etat.filtreRisque === 'TOUS';
  var lignes = R.lignes.filter(function (l) { return tous || l.compte === etat.filtreRisque; });
  function court(l) { return l.historique_court ? 'Historique plus court que la période : écartée du calcul' : (l.sans_historique ? 'Pas d\'historique de cours' : ''); }
  var col = [
    { cle: 'nom', titre: 'Titre', rendu: function (l) {
        return '<span class="cellule-titre">' + monogramme(l.ticker) + '<span><span class="nom" title="' + echapper(l.nom + ' — ' + l.ticker + ' · ' + l.compte) + '">' + echapper(l.nom) + '</span>' +
          '<span class="tick">' + (court(l) ? '<span class="texte-orange" title="' + echapper(court(l)) + '">hors calcul</span>' : '') +
          '</span></span></span>'; } },
    { cle: 'volatilite', titre: 'Volatilité', num: true, aide: 'Annualisée, sur la période', rendu: function (l) { return pctNd(l.volatilite, 1); } },
    { cle: 'beta_marche', titre: 'Bêta', num: true, aide: 'Bêta de marché publié par Yahoo Finance (sensibilité au marché de référence de la place)', rendu: function (l) { return vide(l.beta_marche) ? nd() : nb(l.beta_marche, 2); } },
    { cle: 'poids_enveloppe', titre: 'Poids env.', num: true, groupe: 'env', rendu: function (l) { return pctNd(l.poids_enveloppe, 1); } },
    { cle: 'part_risque_enveloppe', titre: 'Part risque env.', num: true, rendu: function (l) { return vide(l.part_risque_enveloppe) ? nd(court(l)) : '<b>' + pctNd(l.part_risque_enveloppe, 1) + '</b>'; } },
    { cle: 'ecart_enveloppe', titre: 'Poids − part env.', num: true, rendu: function (l) { return ecartPoids(l.ecart_enveloppe); } },
    { cle: 'poids_capital', titre: 'Poids capital', num: true, rendu: function (l) { return pctNd(l.poids_capital, 1); } },
    { cle: 'part_risque_capital', titre: 'Part risque capital', num: true, rendu: function (l) { return vide(l.part_risque_capital) ? nd(court(l)) : '<b>' + pctNd(l.part_risque_capital, 1) + '</b>'; } },
    { cle: 'ecart_capital', titre: 'Poids − part capital', num: true, rendu: function (l) { return ecartPoids(l.ecart_capital); } }
  ];
  return tableauTriable(col, lignes, { cle: tous ? 'part_risque_capital' : 'part_risque_enveloppe', sens: -1 }, 'compact petit table-positions table-risque');
}

/* ---------------------------------------------------------------
   Corrélation de deux actifs dans le temps
   (patrimoine.correlation_glissante). Chaque point : corrélation des
   rendements sur la fenêtre qui précède la date ; bande à 95 % (Fisher).
   --------------------------------------------------------------- */
var FENETRES_CORR = [['3M', '3 mois'], ['6M', '6 mois'], ['1A', '1 an']];
var FREQUENCES_CORR = [['jour', 'Quotidiens'], ['semaine', 'Hebdomadaires']];
var PERIODES_CORR = [['1A', '1 an'], ['3A', '3 ans'], ['5A', '5 ans']];

function actifsCorrelation() {
  var P = etat.patrimoine, vus = {}, liste = [];
  if (!P) return liste;
  P.lignes.forEach(function (l) {
    if (l.est_especes || l.prix_estime || vide(l.valeur)) return;
    if (!vus[l.ticker]) { vus[l.ticker] = { ticker: l.ticker, nom: l.nom, poids: 0 }; liste.push(vus[l.ticker]); }
    vus[l.ticker].poids += l.poids_global || 0;
  });
  return liste.sort(function (a, b) { return b.poids - a.poids; });
}

function choixCorrelation() {
  var C = etat.corrTemps;
  if (!C) {
    var lu = {};
    try { lu = JSON.parse(relire('corrTemps') || '{}') || {}; } catch (e) { lu = {}; }
    C = etat.corrTemps = { a: lu.a, b: lu.b, fenetre: lu.fenetre || '3M', frequence: lu.frequence || 'jour', periode: lu.periode || '1A' };
  }
  var actifs = actifsCorrelation().map(function (x) { return x.ticker; });
  if (actifs.indexOf(C.a) < 0) C.a = actifs[0];
  if (actifs.indexOf(C.b) < 0 || C.b === C.a) C.b = actifs.filter(function (t) { return t !== C.a; })[0];
  return C;
}

function segmentCorr(nom, options, actif) {
  return '<div class="segment">' + options.map(function (o) {
    return '<button data-corr-' + nom + '="' + o[0] + '"' + (o[0] === actif ? ' class="actif"' : '') + '>' + o[1] + '</button>'; }).join('') + '</div>';
}

function carteCorrelationTemps() {
  var actifs = actifsCorrelation();
  var h = '<div class="carte" id="carte-correlation-temps"><div class="titre-carte"><div><h2>Corrélation dans le temps</h2>' +
    '<span class="aide">entre deux de vos actifs, recalculée chaque jour sur la fenêtre qui précède</span></div>' + boutonAgrandir() + '</div>';
  if (actifs.length < 2) return h + '<p class="attente">Il faut au moins deux actifs cotés.</p></div>';
  var C = choixCorrelation();
  function liste(id, choisi) {
    return '<select id="' + id + '">' + actifs.map(function (x) {
      return '<option value="' + echapper(x.ticker) + '"' + (x.ticker === choisi ? ' selected' : '') + '>' + echapper(x.nom) + ' (' + echapper(x.ticker) + ')</option>'; }).join('') + '</select>';
  }
  return h + '<div class="formulaire choix-correlation"><label>Actif 1 ' + liste('corr-a', C.a) + '</label>' +
    '<button class="bouton fantome" id="corr-inverser" title="Inverser les deux actifs">⇄</button>' +
    '<label>Actif 2 ' + liste('corr-b', C.b) + '</label></div>' +
    '<div class="barre-boutons choix-correlation"><span class="aide">Fenêtre</span>' + segmentCorr('fenetre', FENETRES_CORR, C.fenetre) +
    '<span class="aide">Rendements</span>' + segmentCorr('frequence', FREQUENCES_CORR, C.frequence) +
    '<span class="aide">Période affichée</span>' + segmentCorr('periode', PERIODES_CORR, C.periode) + '</div>' +
    '<div id="zone-correlation-temps"><p class="attente">Calcul…</p></div>' +
    '<p class="aide"><b>+1</b> : les deux actifs montent et baissent ensemble ; <b>0</b> : aucun lien ; <b>−1</b> : quand l\'un monte, ' +
    'l\'autre baisse. Une corrélation qui grimpe dans les krachs signifie que la diversification disparaît quand on en a besoin. ' +
    'La <b>bande</b> est l\'intervalle de confiance à 95 % : plus la fenêtre est courte, moins le chiffre est précis. ' +
    '<b>Hebdomadaires</b> : à préférer entre une place européenne et une place américaine (Paris ferme avant New York : en ' +
    'quotidien, la corrélation est sous-estimée).</p></div>';
}

async function dessinerCorrelationTemps() {
  var zone = q('#zone-correlation-temps');
  if (!zone) return;
  var C = choixCorrelation();
  memoriser('corrTemps', JSON.stringify(C));
  if (!C.a || !C.b) { zone.innerHTML = '<p class="attente">Choisissez deux actifs.</p>'; return; }
  if (C.a === C.b) { zone.innerHTML = '<p class="attente">Choisissez deux actifs différents.</p>'; return; }
  var cle = [C.a, C.b, C.fenetre, C.frequence, C.periode].join('|');
  etat.corrCache = etat.corrCache || {};
  var R = etat.corrCache[cle];
  if (!R) {
    zone.innerHTML = '<p class="attente">Calcul de la corrélation (historiques de cours)…</p>';
    try {
      R = await appel('/api/patrimoine/correlation-glissante?a=' + encodeURIComponent(C.a) + '&b=' + encodeURIComponent(C.b) +
                      '&fenetre=' + C.fenetre + '&frequence=' + C.frequence + '&periode=' + C.periode);
      etat.corrCache[cle] = R;
    } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
    if ([C.a, C.b, C.fenetre, C.frequence, C.periode].join('|') !== cle) return;   // choix modifié entre-temps
  }
  if (!R.disponible) { zone.innerHTML = '<p class="attente">' + echapper(R.raison || 'Indisponible.') + '</p>'; return; }
  var d = [], v = [], bas = [], haut = [], n = [];
  R.dates.forEach(function (x, i) {
    if (vide(R.correlation[i])) return;
    d.push(x); v.push(R.correlation[i]); bas.push(R.bas[i]); haut.push(R.haut[i]); n.push(R.effectifs[i]);
  });
  if (d.length < 2) { zone.innerHTML = '<p class="attente">Pas assez de points.</p>'; return; }
  var der = v.length - 1;
  var libFenetre = FENETRES_CORR.filter(function (f) { return f[0] === R.fenetre; })[0][1];
  zone.innerHTML = '<div class="indicateurs">' +
    indicateur('Aujourd\'hui', nb(v[der], 2), 'sur ' + libFenetre + ' · intervalle ' + nb(bas[der], 2) + ' à ' + nb(haut[der], 2)) +
    indicateur('Sur toute la période', vide(R.sur_la_periode) ? nd() : nb(R.sur_la_periode, 2), R.observations_periode + ' rendements communs') +
    indicateur('Plus bas / plus haut', nb(R.minimum, 2) + ' / ' + nb(R.maximum, 2), 'de la courbe') + '</div>' +
    courbeRisque('corr-temps', d, v, { min: -1, max: 1, couleur: 'var(--accent)', bas: bas, haut: haut, unite: '' }) +
    '<p class="aide">' + echapper(R.source) + '.</p>';
  brancherLectureCorrelation(d, v, bas, haut, n);
}

function brancherLectureCorrelation(dates, vals, bas, haut, n) {
  var G = GEOMETRIE_RISQUE, k0 = vals.length, largeur = G.L - G.gauche - G.droite;
  var boite = q('#conteneur-corr-temps'), curseur = q('#curseur-corr-temps');
  if (!boite) return;
  boite.addEventListener('mousemove', function (ev) {
    var r = boite.getBoundingClientRect();
    var k = Math.max(0, Math.min(k0 - 1, Math.round(((ev.clientX - r.left) / r.width * G.L - G.gauche) / largeur * (k0 - 1))));
    var xx = G.gauche + k / (k0 - 1) * largeur;
    curseur.setAttribute('x1', xx); curseur.setAttribute('x2', xx); curseur.setAttribute('stroke-opacity', '.4');
    bulleGraphe(boite, ev, '<b>' + echapper(dateCourte(dates[k])) + '</b> · corrélation <b>' + nb(vals[k], 2) +
      '</b> · 95 % : ' + nb(bas[k], 2) + ' à ' + nb(haut[k], 2) + ' · ' + n[k] + ' rendements');
  });
}

function brancherCorrelationTemps() {
  var carte = q('#carte-correlation-temps');
  if (!carte || !q('#corr-a')) return;
  var C = choixCorrelation();
  q('#corr-a').addEventListener('change', function () { C.a = this.value; dessinerCorrelationTemps(); });
  q('#corr-b').addEventListener('change', function () { C.b = this.value; dessinerCorrelationTemps(); });
  q('#corr-inverser').addEventListener('click', function () {
    var x = C.a; C.a = C.b; C.b = x; q('#corr-a').value = C.a; q('#corr-b').value = C.b; dessinerCorrelationTemps();
  });
  ['fenetre', 'frequence', 'periode'].forEach(function (nom) {
    qq('[data-corr-' + nom + ']', carte).forEach(function (b) {
      b.addEventListener('click', function () {
        C[nom] = b.getAttribute('data-corr-' + nom);
        qq('[data-corr-' + nom + ']', carte).forEach(function (x) { x.classList.toggle('actif', x === b); });
        dessinerCorrelationTemps();
      });
    });
  });
  dessinerCorrelationTemps();
}

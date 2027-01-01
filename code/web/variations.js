/* Looktrough — Patrimoine → Variations (refondu le 12/12/2026) : un seul choix de
   périmètre (capital ou une enveloppe) et de période pour toute la page, puis :
   chiffres clés et barres quotidiennes, les 5 pires et 5 meilleurs jours, la
   performance par mois et par année, et le détail jour par jour (replié).
   La comparaison aux indices est dans Patrimoine → Enveloppes (et le tableau de bord).
   Pour chaque jour : variation du capital et de chaque enveloppe, en % et en
   euros, versements exclus (« il y a eu un crash jeudi : combien ai-je perdu ? »).
   Calcul : patrimoine.variations_quotidiennes (serveur), sur la série
   quotidienne complète de l'historique du capital. */

'use strict';

var PERIODES_VARIATIONS = [
  { cle: '1M', court: '1 M', jours: 31 }, { cle: '3M', court: '3 M', jours: 92 },
  { cle: '6M', court: '6 M', jours: 183 }, { cle: '1A', court: '1 A', jours: 366 }, { cle: 'TOUT', court: 'Tout', jours: null }
];
var JOURS_SEMAINE = ['dim.', 'lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.'];

function jourSemaine(iso) { return JOURS_SEMAINE[new Date(iso + 'T12:00:00').getDay()]; }
function estWeekEnd(iso) { var j = new Date(iso + 'T12:00:00').getDay(); return j === 0 || j === 6; }

async function dessinerVariationsJour() {
  var zone = q('#pat-variations');
  if (!etat.historiqueCapital) {
    zone.innerHTML = '<div class="carte"><p class="attente">Reconstitution de l\'historique jour par jour…</p></div>';
    try { etat.historiqueCapital = await appel('/api/patrimoine/historique'); }
    catch (e) { zone.innerHTML = '<div class="carte"><p class="message erreur">Historique indisponible : ' + echapper(e.message) + '</p></div>'; return; }
  }
  // Liste des enveloppes (ordre, clôturées) : page ouverte directement, elle n'est pas encore là
  if (!etat.patrimoine) { try { await chargerPatrimoine(); } catch (e) { /* ordre par défaut */ } }
  var H = etat.historiqueCapital;
  if (!H.disponible || !H.variations) {
    zone.innerHTML = '<div class="carte"><p class="attente">' + echapper(H.raison || 'Pas encore d\'historique.') + '</p></div>';
    return;
  }
  etat.periodeVariations = etat.periodeVariations || relire('periodeVariations') || '3M';
  etat.weekendsVariations = etat.weekendsVariations || relire('weekendsVariations') || 'masques';
  var V = H.variations, periode = PERIODES_VARIATIONS.filter(function (p) { return p.cle === etat.periodeVariations; })[0] || PERIODES_VARIATIONS[1];
  var limite = periode.jours ? new Date(Date.now() - periode.jours * 864e5).toISOString().slice(0, 10) : '';
  var ordre = etat.patrimoine ? etat.patrimoine.enveloppes.map(function (e) { return e.code; }) : [];
  var comptes = Object.keys(V.comptes).sort(function (a, b) {
    var ia = ordre.indexOf(a), ib = ordre.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || (a < b ? -1 : 1);
  });
  // Enveloppe clôturée : son passé reste dans le capital ; consultable seule, pas en colonne du détail
  var closes = etat.patrimoine ? etat.patrimoine.enveloppes.filter(function (e) { return e.cloturee; }).map(function (e) { return e.code; }) : [];
  var comptesActifs = comptes.filter(function (c) { return closes.indexOf(c) < 0; });

  // Un seul choix de périmètre pour toute la page : le capital ou une enveloppe
  etat.perimetreVariations = etat.perimetreVariations || relire('perimetreVariations') || 'capital';
  if (etat.perimetreVariations !== 'capital' && comptes.indexOf(etat.perimetreVariations) < 0) etat.perimetreVariations = 'capital';
  var per = etat.perimetreVariations, capital = per === 'capital';
  var S = capital ? V.capital : V.comptes[per];

  var jours = [];
  V.dates.forEach(function (d, i) {
    if (d < limite || vide(S.pct[i])) return;
    if (etat.weekendsVariations === 'masques' && estWeekEnd(d)) return;
    var j = { date: d, pct: S.pct[i], eur: S.eur[i], comptes: {}, mouvement: (S.mouvement || [])[i],
              hausses: (S.hausses || [])[i], baisses: (S.baisses || [])[i] };
    comptes.forEach(function (c) { j.comptes[c] = { pct: V.comptes[c].pct[i], eur: V.comptes[c].eur[i] }; });
    jours.push(j);
  });

  var h = '<div class="carte barre-variations"><div class="segment" id="perimetre-variations" role="group" aria-label="Périmètre">' +
    [['capital', 'Capital']].concat(comptes.map(function (c) { return [c, c + (closes.indexOf(c) >= 0 ? ' (clôturée)' : '')]; })).map(function (o) {
      return '<button data-perimetre-var="' + echapper(o[0]) + '"' + (per === o[0] ? ' class="actif"' : '') + '>' + echapper(o[1]) + '</button>'; }).join('') + '</div>' +
    '<span class="espaceur"></span><div class="segment" id="periode-variations" role="group" aria-label="Période">' + PERIODES_VARIATIONS.map(function (p) {
      return '<button data-periode-var="' + p.cle + '"' + (p === periode ? ' class="actif"' : '') + '>' + p.court + '</button>'; }).join('') + '</div>' +
    '<div class="segment" id="weekends-variations" title="Le week-end, seules les cryptomonnaies cotent. Masqués, leurs mouvements ne sont reportés sur aucun autre jour.">' +
      [['masques', 'Jours de semaine'], ['montres', 'Avec week-ends']].map(function (o) {
        return '<button data-weekends="' + o[0] + '"' + (etat.weekendsVariations === o[0] ? ' class="actif"' : '') + '>' + o[1] + '</button>'; }).join('') +
    '</div></div>';

  if (!jours.length) {
    zone.innerHTML = h + '<div class="carte"><p class="attente">Aucun jour sur cette période.</p></div>';
    brancherVariations(zone);
    return;
  }
  var nomPer = capital ? 'du capital' : 'de l\'enveloppe ' + echapper(per);
  // 1. En bref : chiffres clés et barres, jour par jour
  h += '<div class="carte"><div class="titre-carte"><div><h2>Variations quotidiennes ' + nomPer +
    infoSource('Gain du jour = valeur du soir − valeur de la veille − versements nets du jour ; variation = gain du jour ÷ valeur de la veille. ' +
      'Cours de clôture réels (Yahoo) ; le dernier jour suit les cours tant que les marchés sont ouverts. Historique calculé le ' + (H.calcule_le || '') + '.') + '</h2>' +
    '<span class="aide">' + jours.length + ' jours · versements exclus</span></div></div>' +
    resumeVariations(jours, semainesEnHausse(V.dates, S.pct, limite)) + barresVariations(jours) + '</div>';
  // 2. Les jours qui comptent : 5 pires et 5 meilleurs
  var tries = jours.slice().sort(function (a, b) { return a.pct - b.pct; });
  h += '<div class="grille-variations">' + carteJoursExtremes('Les 5 pires jours', tries.slice(0, 5).filter(function (j) { return j.pct < 0; }), capital ? comptesActifs : null) +
    carteJoursExtremes('Les 5 meilleurs jours', tries.slice(-5).reverse().filter(function (j) { return j.pct > 0; }), capital ? comptesActifs : null) + '</div>';
  // 3. Mois et années
  h += carteMensuelle(V, comptesActifs, per);
  // 4. Détail complet, replié
  var col = [
    { cle: 'date', titre: 'Jour', tri: function (j) { return j.date; }, rendu: function (j) {
        return '<span class="' + (estWeekEnd(j.date) ? 'aide' : '') + '">' + jourSemaine(j.date) + ' ' + echapper(dateFr(j.date)) + '</span>'; } },
    { cle: 'pct', titre: capital ? 'Capital' : per, num: true, aide: 'Gain ou perte du jour, en % de la valeur de la veille, versements exclus',
      rendu: function (j) { return celluleJour(j.pct, j.eur, true); } },
    { cle: 'mouvement', titre: 'Mouv. moyen', num: true, aide: AIDE_MOUVEMENT,
      rendu: function (j) {
        return vide(j.mouvement) ? '<span class="aide">—</span>' : '<span class="cellule-jour" title="' + echapper('Hausses +' + nb(j.hausses, 2) + ' € · baisses −' + nb(j.baisses, 2) + ' €') + '">' +
          nb(j.mouvement, 2) + ' %<small>' + compensationJour(j) + '</small></span>'; } }
  ].concat(capital ? comptesActifs.map(function (c) {
    return { cle: 'c_' + c, titre: c, num: true, aide: 'Variation du jour de l\'enveloppe ' + c + ', versements exclus',
             tri: function (j) { return j.comptes[c].pct; },
             rendu: function (j) { return celluleJour(j.comptes[c].pct, j.comptes[c].eur); } };
  }) : []);
  h += '<details class="carte detail-variations"><summary><h2>Détail jour par jour</h2><span class="aide">' + jours.length +
    ' jours · cliquez pour déplier · triez une colonne pour classer les jours</span></summary>' +
    tableauTriable(col, jours, { cle: 'date', sens: -1 }, 'compact petit table-variations') +
    '<p class="aide">' + echapper(V.note) + '</p></details>';
  zone.innerHTML = h;
  brancherVariations(zone);
}

/* Liste courte des jours extrêmes ; pour le capital, ce qu'a fait chaque enveloppe ce jour-là. */
function carteJoursExtremes(titre, jours, comptes) {
  var h = '<div class="carte"><h2>' + titre + '</h2>';
  if (!jours.length) return h + '<p class="aide">Aucun sur la période.</p></div>';
  return h + '<ol class="jours-extremes">' + jours.map(function (j) {
    return '<li><span class="date">' + jourSemaine(j.date) + ' ' + echapper(dateFr(j.date)) + '</span>' +
      '<b class="' + (j.pct >= 0 ? 'positif' : 'negatif') + '">' + signe(j.pct, 2) + '</b>' +
      '<span class="eur">' + (vide(j.eur) ? '' : (j.eur >= 0 ? '+' : '') + nb(j.eur, 2) + ' €') + '</span>' +
      (comptes && comptes.length ? '<span class="aide par-env">' + comptes.map(function (c) {
        var x = j.comptes[c]; return vide(x.pct) ? '' : echapper(c) + ' ' + (x.pct >= 0 ? '+' : '') + nb(x.pct, 1) + ' %'; }).filter(Boolean).join(' · ') + '</span>' : '') +
      '</li>';
  }).join('') + '</ol></div>';
}

function celluleJour(pct, eur, fort) {
  if (vide(pct)) return '<span class="aide" title="Pas de valeur la veille">—</span>';
  var t = Math.abs(pct) >= 2 ? ' fort' : (Math.abs(pct) >= 1 ? ' moyen' : '');
  return '<span class="cellule-jour' + t + '">' + (fort ? '<b>' + signe(pct, 2) + '</b>' : signe(pct, 2)) +
    '<small>' + (vide(eur) ? '' : (eur >= 0 ? '+' : '') + nb(eur, 2) + ' €') + '</small></span>';
}

/* Semaines en hausse : chaque semaine (lundi → dimanche) comparée à la clôture de la semaine
   précédente, versements exclus (variations du jour enchaînées : ∏(1 + r) − 1, comme le TWR).
   Tous les jours comptent, week-ends compris (crypto), quel que soit l'affichage choisi.
   Seules les semaines complètes de la période comptent : la semaine en cours est donnée à part,
   et la toute première semaine de l'historique, si elle commence en cours de semaine, est écartée. */
function lundiIso(iso) {
  var d = new Date(iso + 'T12:00:00Z'), j = (d.getUTCDay() + 6) % 7;
  return new Date(d.getTime() - j * 864e5).toISOString().slice(0, 10);
}
function semainesEnHausse(dates, pct, limite) {
  var semaines = {}, ordre = [];
  dates.forEach(function (d, i) {
    if (vide(pct[i])) return;
    var l = lundiIso(d), S = semaines[l];
    if (!S) { S = semaines[l] = { lundi: l, facteur: 1, premier: d }; ordre.push(l); }
    S.facteur *= 1 + pct[i] / 100;
  });
  var enCours = lundiIso(new Date().toISOString().slice(0, 10));
  var completes = ordre.filter(function (l, k) {
    if (l === enCours || (limite && l < limite)) return false;
    return !(k === 0 && dates[0] > l);   // historique commencé en cours de semaine : semaine partielle
  });
  var hausse = completes.filter(function (l) { return semaines[l].facteur > 1; }).length;
  var courante = semaines[enCours] ? (semaines[enCours].facteur - 1) * 100 : null;
  return { hausse: hausse, total: completes.length, courante: courante };
}

function compensationJour(j) {
  var c = partCompensee({ pct: j.pct, mouvement_pct: j.mouvement });
  return c === null ? '' : 'compensé à ' + nb(c, 0) + ' %';
}

function resumeVariations(jours, sem) {
  var connus = jours.filter(function (j) { return !vide(j.mouvement); });
  var mouvement = connus.reduce(function (s, j) { return s + j.mouvement; }, 0) / (connus.length || 1);
  var net = connus.reduce(function (s, j) { return s + Math.abs(j.pct); }, 0) / (connus.length || 1);
  var pire = jours.reduce(function (a, j) { return j.pct < a.pct ? j : a; }, jours[0]);
  var meilleur = jours.reduce(function (a, j) { return j.pct > a.pct ? j : a; }, jours[0]);
  var baisses = jours.filter(function (j) { return j.pct < 0; }).length;
  var total = jours.reduce(function (s, j) { return s + (j.eur || 0); }, 0);
  function carte(titre, j) {
    return '<div class="indicateur"><span class="titre">' + titre + '</span><span class="valeur">' + signe(j.pct, 2) + '</span>' +
      '<span class="note">' + jourSemaine(j.date) + ' ' + echapper(dateFr(j.date)) + ' · ' + (j.eur >= 0 ? '+' : '') + nb(j.eur, 2) + ' €</span></div>';
  }
  return '<div class="indicateurs serres">' + carte('Pire jour', pire) + carte('Meilleur jour', meilleur) +
    '<div class="indicateur"><span class="titre">Jours en baisse</span><span class="valeur">' + baisses + ' / ' + jours.length + '</span>' +
    '<span class="note">' + nb(baisses / jours.length * 100, 0) + ' % des jours affichés</span></div>' +
    (sem && sem.total ? '<div class="indicateur" title="Semaine en hausse : clôture de la semaine au-dessus de celle de la semaine précédente, versements exclus (variations enchaînées, week-ends compris). Semaines complètes de la période seulement.">' +
      '<span class="titre">Semaines en hausse</span><span class="valeur">' + sem.hausse + ' / ' + sem.total + '</span>' +
      '<span class="note">' + nb(sem.hausse / sem.total * 100, 0) + ' % des semaines' +
      (vide(sem.courante) ? '' : ' · en cours : ' + signe(sem.courante, 2)) + '</span></div>' : '') +
    (connus.length ? '<div class="indicateur" title="' + echapper(AIDE_MOUVEMENT) + '"><span class="titre">Mouvement moyen des titres ⓘ</span><span class="valeur">' + nb(mouvement, 2) + ' %</span>' +
      '<span class="note">par jour, contre ' + nb(net, 2) + ' % pour le total</span></div>' : '') +
    '<div class="indicateur"><span class="titre">Somme des gains du jour</span><span class="valeur">' + signe(total, 2, ' €') + '</span>' +
    '<span class="note">sur la période, versements exclus</span></div></div>';
}

/* Barres du capital, jour par jour (les plus anciennes à gauche) : un crash se voit d'un coup d'œil. */
function barresVariations(jours) {
  var serie = jours.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; });
  var n = serie.length, L = 1000, H = 120, milieu = H / 2;
  var maxi = Math.max.apply(null, serie.map(function (j) { return Math.abs(j.pct); })) || 1;
  var larg = L / n;
  var barres = serie.map(function (j, i) {
    var hb = Math.abs(j.pct) / maxi * (milieu - 4);
    return '<rect x="' + (i * larg + larg * 0.1).toFixed(2) + '" y="' + (j.pct >= 0 ? milieu - hb : milieu).toFixed(2) + '" width="' + Math.max(larg * 0.8, 0.6).toFixed(2) +
      '" height="' + Math.max(hb, 0.5).toFixed(2) + '" fill="' + (j.pct >= 0 ? 'var(--vert)' : 'var(--rouge)') + '"><title>' +
      echapper(jourSemaine(j.date) + ' ' + dateFr(j.date) + ' : ' + (j.pct >= 0 ? '+' : '') + nb(j.pct, 2) + ' % (' + (j.eur >= 0 ? '+' : '') + nb(j.eur, 2) + ' €)') + '</title></rect>';
  }).join('');
  return '<div class="barres-variations"><svg viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none" role="img" aria-label="Variation quotidienne du capital">' +
    '<line x1="0" y1="' + milieu + '" x2="' + L + '" y2="' + milieu + '" stroke="currentColor" stroke-opacity=".25" vector-effect="non-scaling-stroke"/>' + barres + '</svg>' +
    '<div class="legende-barres aide"><span>' + echapper(dateFr(serie[0].date)) + '</span><span>échelle : ±' + nb(maxi, 2) + ' %</span><span>' +
    echapper(dateFr(serie[n - 1].date)) + '</span></div></div>';
}

function brancherVariations(zone) {
  qq('[data-periode-var]', zone).forEach(function (b) {
    b.addEventListener('click', function () { etat.periodeVariations = b.dataset.periodeVar; memoriser('periodeVariations', etat.periodeVariations); dessinerVariationsJour(); });
  });
  qq('[data-perimetre-var]', zone).forEach(function (b) {
    b.addEventListener('click', function () { etat.perimetreVariations = b.dataset.perimetreVar; memoriser('perimetreVariations', etat.perimetreVariations); dessinerVariationsJour(); });
  });
  qq('[data-weekends]', zone).forEach(function (b) {
    b.addEventListener('click', function () { etat.weekendsVariations = b.dataset.weekends; memoriser('weekendsVariations', etat.weekendsVariations); dessinerVariationsJour(); });
  });
}

/* ---------------------------------------------------------------
   Performance par mois et par année (comme sur les plateformes de
   courtage) : la variation de chaque jour, enchaînée sur le mois
   (∏(1 + r) − 1), versements exclus. C'est le TWR du mois : un
   versement en cours de mois ne fausse rien. L'année enchaîne ses
   mois. Le premier et le dernier mois peuvent être partiels.
   --------------------------------------------------------------- */
var MOIS_TABLEAU_MENSUEL = ['Janv.', 'Févr.', 'Mars', 'Avr.', 'Mai', 'Juin', 'Juil.', 'Août', 'Sept.', 'Oct.', 'Nov.', 'Déc.'];

function performancesMensuelles(dates, pct, eur) {
  var mois = {}, annees = {};
  dates.forEach(function (d, i) {
    if (vide(pct[i])) return;
    var m = d.slice(0, 7), a = d.slice(0, 4);
    var M = mois[m] || (mois[m] = { facteur: 1, eur: 0, debut: d, fin: d, jours: 0 });
    var A = annees[a] || (annees[a] = { facteur: 1, eur: 0, debut: d, fin: d });
    M.facteur *= 1 + pct[i] / 100; M.eur += eur[i] || 0; M.fin = d; M.jours++;
    A.facteur *= 1 + pct[i] / 100; A.eur += eur[i] || 0; A.fin = d;
  });
  return { mois: mois, annees: annees };
}

function carteMensuelle(V, comptes, imposee) {
  etat.perimetreMensuel = etat.perimetreMensuel || relire('perimetreMensuel') || 'capital';
  if (etat.perimetreMensuel !== 'capital' && comptes.indexOf(etat.perimetreMensuel) < 0) etat.perimetreMensuel = 'capital';
  var perimetre = imposee || etat.perimetreMensuel;
  var S = perimetre === 'capital' ? V.capital : V.comptes[perimetre];
  var R = performancesMensuelles(V.dates, S.pct, S.eur);
  var annees = Object.keys(R.annees).sort().reverse();
  var i0 = S.pct.findIndex(function (v) { return !vide(v); });        // début de CE périmètre
  var premier = V.dates[Math.max(i0, 0)], dernier = V.dates[V.dates.length - 1];
  var h = '<div class="carte"><div class="titre-carte"><div><h2>Performance par mois et par année</h2>' +
    '<span class="aide">variations du jour enchaînées, versements exclus (TWR) · survolez une case pour le gain en euros</span></div>' +
    (imposee ? '<span class="aide">' + echapper(imposee === 'capital' ? 'Capital' : imposee) + '</span>' : '<div class="segment" id="perimetre-mensuel">' + [['capital', 'Capital']].concat(comptes.map(function (c) { return [c, c]; })).map(function (o) {
      return '<button data-perimetre-mensuel="' + o[0] + '"' + (etat.perimetreMensuel === o[0] ? ' class="actif"' : '') + '>' + echapper(o[1]) + '</button>'; }).join('') +
    '</div>') + '</div><div class="defilement"><table class="table-mensuelle"><thead><tr><th>Année</th>' +
    MOIS_TABLEAU_MENSUEL.map(function (m) { return '<th>' + m + '</th>'; }).join('') + '<th class="total-annee">Année</th></tr></thead><tbody>';
  annees.forEach(function (a) {
    h += '<tr><th>' + a + '</th>';
    for (var k = 1; k <= 12; k++) {
      var cle = a + '-' + (k < 10 ? '0' : '') + k, M = R.mois[cle];
      if (!M) { h += '<td class="vide-mois"></td>'; continue; }
      var partiel = cle === premier.slice(0, 7) && premier.slice(8) !== '01' ? 'mois partiel : depuis le ' + dateFr(M.debut)
        : (cle === dernier.slice(0, 7) ? 'mois en cours : jusqu\'au ' + dateFr(M.fin) : '');
      h += caseMensuelle((M.facteur - 1) * 100, M.eur, MOIS_TABLEAU_MENSUEL[k - 1] + ' ' + a, partiel);
    }
    var A = R.annees[a];
    var partielA = a === premier.slice(0, 4) && premier.slice(5) !== '01-01' ? 'année partielle : depuis le ' + dateFr(A.debut)
      : (a === dernier.slice(0, 4) ? 'année en cours : jusqu\'au ' + dateFr(A.fin) : '');
    h += caseMensuelle((A.facteur - 1) * 100, A.eur, 'Année ' + a, partielA, true) + '</tr>';
  });
  var total = annees.reduce(function (f, a) { return f * R.annees[a].facteur; }, 1);
  h += '</tbody></table></div><p class="aide">Depuis le début (' + echapper(dateFr(premier)) + ') : <b>' + signe((total - 1) * 100, 2) +
    '</b>, le même chiffre que le TWR du tableau de bord sur « Max ». Un astérisque marque un mois ou une année incomplets.</p></div>';
  return h;
}

function caseMensuelle(v, eur, libelle, partiel, total) {
  var intensite = Math.min(Math.abs(v) / 8, 1);          // pleine couleur à ±8 %
  var fond = v >= 0 ? 'rgba(26,127,82,' + (0.12 + intensite * 0.55).toFixed(2) + ')' : 'rgba(179,38,30,' + (0.12 + intensite * 0.55).toFixed(2) + ')';
  return '<td class="case-mois' + (total ? ' total-annee' : '') + '" style="background:' + fond + '" title="' +
    echapper(libelle + ' : ' + (v >= 0 ? '+' : '') + nb(v, 2) + ' % · ' + (eur >= 0 ? '+' : '') + nb(eur, 2) + ' €' + (partiel ? ' (' + partiel + ')' : '')) + '">' +
    (v >= 0 ? '+' : '') + nb(v, 1) + ' %' + (partiel ? '*' : '') + '</td>';
}

/* ---------------------------------------------------------------
   Comparaison aux indices (base 100) : le capital et chaque enveloppe
   (ou l'enveloppe choisie) contre un ETF de référence, dividendes
   réinvestis (mêmes références que le tableau de bord). La courbe
   enchaîne les variations du jour, versements exclus (TWR). Chaque série
   part de 100 au début de la période, ou à son propre premier jour si
   elle a commencé après ; l'indice est recalé sur la même date pour l'écart.
   --------------------------------------------------------------- */
var PERIODES_COMPARAISON = [
  { cle: '1S', court: '1S', jours: 7 }, { cle: '1M', court: '1M', jours: 31 }, { cle: 'YTD', court: 'YTD', jours: null },
  { cle: '1A', court: '1A', jours: 365 }, { cle: '2A', court: '2A', jours: 730 }, { cle: 'MAX', court: 'Max', jours: null }
];
var COULEURS_COMPARAISON = ['var(--accent)', '#2a8f82', '#b8437f', '#c4642f', '#7a4fc4', '#4f8a32'];

async function chargerReferenceVariations() {
  if (chargerReferenceVariations.enCours) return;
  chargerReferenceVariations.enCours = true;
  var C = etat.comparaisonVar, t = C && C.capitalReference ? (refEnveloppe() === REF_CAPITAL ? '' : refEnveloppe()) : undefined;
  var ok = await chargerSerieReference(t);    // tableau.js : nouvel essai après un échec
  chargerReferenceVariations.enCours = false;
  dessinerComparaisonVariations();
  if (!ok) setTimeout(dessinerComparaisonVariations, DELAI_REESSAI_REFERENCE + 1000);
}

function veilleIso(d) { return new Date(new Date(d + 'T12:00:00Z').getTime() - 864e5).toISOString().slice(0, 10); }

function dessinerComparaisonVariations() {
  var zone = q('#carte-comparaison-var'), C = etat.comparaisonVar;
  if (!zone || !C) return;
  etat.periodeComparaison = etat.periodeComparaison || relire('periodeComparaison') || '1A';
  var per = PERIODES_COMPARAISON.filter(function (p) { return p.cle === etat.periodeComparaison; })[0] || PERIODES_COMPARAISON[3];
  var V = C.V, n = V.dates.length, fin = V.dates[n - 1];
  var seuil = per.cle === 'YTD' ? fin.slice(0, 4) + '-01-01'
    : (per.jours ? new Date(new Date(fin + 'T12:00:00Z').getTime() - per.jours * 864e5).toISOString().slice(0, 10) : '');
  var debut = 0;
  while (debut < n - 1 && V.dates[debut] <= seuil) debut++;
  // Une enveloppe plus jeune que la période : tout part de son premier ordre, indice compris.
  // Sinon l'indice valait 100 des mois avant elle et les deux courbes ne se comparaient pas.
  function sansValeur(i) { return C.comptes.every(function (c) { return vide((c === 'capital' ? V.capital : V.comptes[c]).pct[i]); }); }
  var demande = debut, premier = 0;
  while (premier < n - 1 && sansValeur(premier)) premier++;
  debut = Math.max(debut, premier);
  var raccourci = debut > demande ? V.dates[debut] : null;
  var axe = [veilleIso(V.dates[debut])].concat(V.dates.slice(debut));

  // Page d'une enveloppe : son propre choix de référence, « Mon capital » compris (pas un indice,
  // mais un repère utile : l'enveloppe fait-elle mieux que l'ensemble ?).
  var refChoisie = C.capitalReference ? refEnveloppe() : etat.referenceCapital;
  var refCapital = refChoisie === REF_CAPITAL;
  var S = refChoisie && !refCapital ? etat.seriesReference[refChoisie] : null;
  if (referenceARetenter(refCapital ? '' : refChoisie)) chargerReferenceVariations();   // aussi la liste des indices
  var indiceOk = S && !S.erreur && S.dates && S.dates.length;

  // Base 100 : variations du jour enchaînées ; 100 la veille de son premier jour
  var series = C.comptes.map(function (c, k) {
    var src = c === 'capital' ? V.capital : V.comptes[c];
    var niveaux = [null], niveau = null;
    src.pct.slice(debut).forEach(function (p, i) {
      if (vide(p)) { niveaux.push(niveau); return; }
      if (niveau === null) { niveau = 100; niveaux[i] = 100; }
      niveau *= 1 + p / 100;
      niveaux.push(niveau);
    });
    return { cle: c, libelle: c === 'capital' ? 'Capital' : c, couleur: (C.couleurs && C.couleurs[c]) || COULEURS_COMPARAISON[k % COULEURS_COMPARAISON.length], niveaux: niveaux };
  }).filter(function (s) { return s.niveaux.some(function (v) { return !vide(v); }); });

  var ref = null;
  if (refCapital) {
    var niv = [100], k = 100;
    V.capital.pct.slice(debut).forEach(function (p) { if (!vide(p)) k *= 1 + p / 100; niv.push(k); });
    ref = { libelle: 'Mon capital', couleur: 'var(--texte-doux)', niveaux: niv };
    S = { libelle: 'Mon capital' };
  } else if (indiceOk) {
    var base0 = clotureAu(S, axe[0]);
    if (base0) ref = { libelle: S.libelle, couleur: 'var(--texte-doux)', niveaux: axe.map(function (d) { var c = clotureAu(S, d); return c ? c / base0 * 100 : null; }) };
  }

  var h = '<div class="titre-carte"><div><h2>Comparaison aux indices</h2><span class="aide">base 100, versements exclus (TWR) · ETF de référence, dividendes réinvestis</span></div>' +
    '<div class="outils-graphe"><div class="segment" id="periode-comparaison">' + PERIODES_COMPARAISON.map(function (p) {
      return '<button data-periode-comp="' + p.cle + '"' + (p === per ? ' class="actif"' : '') + '>' + p.court + '</button>'; }).join('') + '</div></div></div>' +
    (C.capitalReference ? selecteurReferenceEnveloppe(refChoisie) : selecteurReference().replace('id="ref-capital"', 'id="ref-variations"'));
  if (!series.length) { zone.innerHTML = h + '<p class="attente">Pas de données sur cette période.</p>'; brancherComparaisonIndices(zone); return; }
  h += grapheComparaison(axe, series, ref);
  // Performance de chaque série depuis SON départ, indice recalé sur la même date
  h += '<table class="compact petit" style="margin-top:.6rem"><thead><tr><th>Périmètre</th><th>Depuis</th><th class="num">Performance</th>' +
    (ref ? '<th class="num">' + echapper(S.libelle) + '</th><th class="num">Écart</th>' : '') + '</tr></thead><tbody>' +
    series.map(function (s) {
      var i0 = s.niveaux.findIndex(function (v) { return !vide(v); }), perf = s.niveaux[s.niveaux.length - 1] - 100;
      var ligne = '<tr><td><span class="pastille-serie" style="background:' + s.couleur + '"></span>' + echapper(s.libelle) + '</td><td>' +
        echapper(dateFr(axe[i0])) + '</td><td class="num"><b class="' + (perf >= 0 ? 'positif' : 'negatif') + '">' + signe(perf, 2) + '</b></td>';
      if (ref) {
        var r0 = ref.niveaux[i0], r1 = ref.niveaux[ref.niveaux.length - 1];
        var r = !vide(r0) && !vide(r1) ? (r1 / r0 - 1) * 100 : null;
        ligne += '<td class="num">' + (vide(r) ? nd('L\'ETF ne cotait pas encore') : signe(r, 2)) + '</td><td class="num">' +
          (vide(r) ? '' : '<b class="' + (perf - r >= 0 ? 'positif' : 'negatif') + '">' + (perf - r >= 0 ? '+' : '') + nb(perf - r, 2) + ' pts</b>') + '</td>';
      }
      return ligne + '</tr>';
    }).join('') + '</tbody></table>' +
    '<p class="aide" id="lecture-comparaison">Survolez le graphique pour lire une date ; cliquez et glissez pour mesurer une période.' +
    (raccourci ? ' Départ le <b>' + echapper(dateFr(raccourci)) + '</b>, premier ordre de l\'enveloppe : l\'indice part de 100 à la même date.' : '') +
    (refChoisie && !S ? ' Chargement de l\'indice…' : '') +
    (S && S.erreur ? ' <span class="texte-orange">Indice indisponible : ' + echapper(S.erreur) + '</span>' : '') + '</p>';
  zone.innerHTML = h;
  brancherComparaisonIndices(zone, axe, series, ref);
}

var REF_CAPITAL = 'capital';

function refEnveloppe() {
  if (etat.refEnveloppe === undefined) {
    var r = relire('refEnveloppe');
    etat.refEnveloppe = r === 'aucune' ? '' : (r || etat.referenceCapital || '');
  }
  return etat.refEnveloppe;
}

/* Choix de la référence sur la page d'une enveloppe : les ETF de référence et « Mon capital ». */
function selecteurReferenceEnveloppe(choisie) {
  var liste = [{ ticker: '', court: 'Aucun' }].concat((etat.references || []).map(function (r) {
    return { ticker: r.ticker, court: COURTS_REFERENCE[r.ticker] || r.libelle, titre: r.libelle }; }))
    .concat([{ ticker: REF_CAPITAL, court: 'Mon capital', titre: 'Votre capital entier (TWR) : l\'enveloppe fait-elle mieux que l\'ensemble ?' }]);
  return '<div class="choix-reference"><span class="aide">comparé à</span> <div class="segment petit" id="ref-variations" role="group" aria-label="Référence">' +
    liste.map(function (r) {
      return '<button data-ref="' + echapper(r.ticker) + '" title="' + echapper(r.titre || r.court) + '"' + (r.ticker === choisie ? ' class="actif"' : '') + '>' + echapper(r.court) + '</button>';
    }).join('') + '</div></div>';
}

function grapheComparaison(axe, series, ref) {
  var L = 1000, H = hauteurGraphe(260), haut = 12, bas = 24, gauche = 52, droite = 10, n = axe.length;
  var vals = [];
  series.concat(ref ? [ref] : []).forEach(function (s) { s.niveaux.forEach(function (v) { if (!vide(v)) vals.push(v); }); });
  var min = Math.min.apply(null, vals), max = Math.max.apply(null, vals), marge = (max - min) * 0.08 || 1;
  min -= marge; max += marge;
  function x(i) { return gauche + (n > 1 ? i / (n - 1) : 0) * (L - gauche - droite); }
  function y(v) { return haut + (1 - (v - min) / (max - min)) * (H - haut - bas); }
  var g = '';
  [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
    var v = max - (max - min) * f, yy = y(v);
    g += '<line x1="' + gauche + '" x2="' + (L - droite) + '" y1="' + yy.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="currentColor" stroke-opacity=".08"/>' +
      '<text x="' + (gauche - 6) + '" y="' + (yy + 4).toFixed(1) + '" text-anchor="end" font-size="12" fill="currentColor" opacity=".6">' + nb(v, 0) + '</text>';
  });
  if (min < 100 && max > 100) {
    g += '<line x1="' + gauche + '" x2="' + (L - droite) + '" y1="' + y(100).toFixed(1) + '" y2="' + y(100).toFixed(1) + '" stroke="currentColor" stroke-opacity=".3" stroke-dasharray="2 3"/>';
  }
  var pas = Math.max(1, Math.floor(n / 6));
  for (var i = 0; i < n; i += pas) {
    g += '<text x="' + x(i).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle" font-size="12" fill="currentColor" opacity=".6">' + echapper(dateFr(axe[i])) + '</text>';
  }
  function trace(s, pointilles) {
    var segments = [], cur = [];
    s.niveaux.forEach(function (v, i) {
      if (vide(v)) { if (cur.length) segments.push(cur); cur = []; }
      else cur.push(x(i).toFixed(1) + ',' + y(v).toFixed(1));
    });
    if (cur.length) segments.push(cur);
    return segments.map(function (p) {
      return '<polyline points="' + p.join(' ') + '" fill="none" stroke="' + s.couleur + '" stroke-width="' + (pointilles ? 1.6 : 2.2) + '"' +
        (pointilles ? ' stroke-dasharray="5 4"' : '') + ' vector-effect="non-scaling-stroke"/>';
    }).join('');
  }
  var legende = series.map(function (s) { return '<span><i style="background:' + s.couleur + '"></i>' + echapper(s.libelle) + '</span>'; }).join('') +
    (ref ? '<span><i class="pointille" style="background:' + ref.couleur + '"></i>' + echapper(ref.libelle) + ' (pointillés)</span>' : '');
  return '<div id="conteneur-comparaison" class="conteneur-comparaison"><svg viewBox="0 0 ' + L + ' ' + H + '" preserveAspectRatio="none" style="width:100%;height:' + H + 'px" role="img" aria-label="Comparaison aux indices">' +
    g + (ref ? trace(ref, true) : '') + series.map(function (s) { return trace(s, false); }).join('') +
    '<line id="curseur-comparaison" x1="0" x2="0" y1="' + haut + '" y2="' + (H - bas) + '" stroke="currentColor" stroke-opacity="0"/></svg></div>' +
    '<div class="legende-comparaison aide">' + legende + '</div>';
}

function brancherComparaisonIndices(zone, axe, series, ref) {
  qq('[data-periode-comp]', zone).forEach(function (b) {
    b.addEventListener('click', function () {
      etat.periodeComparaison = b.dataset.periodeComp; memoriser('periodeComparaison', etat.periodeComparaison); dessinerComparaisonVariations();
    });
  });
  qq('#ref-variations button', zone).forEach(function (b) {
    b.addEventListener('click', function () {
      if (etat.comparaisonVar && etat.comparaisonVar.capitalReference) { etat.refEnveloppe = b.dataset.ref; memoriser('refEnveloppe', b.dataset.ref || 'aucune'); }
      else { etat.referenceCapital = b.dataset.ref; memoriser('referenceCapital', etat.referenceCapital || 'aucune'); }
      dessinerComparaisonVariations();
    });
  });
  var boite = q('#conteneur-comparaison'), lecture = q('#lecture-comparaison'), curseur = q('#curseur-comparaison');
  if (!boite || !axe) return;
  function lire(ev) {
    var r = boite.getBoundingClientRect(), px = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) / r.width * 1000;
    var i = Math.max(0, Math.min(axe.length - 1, Math.round((px - 52) / (1000 - 62) * (axe.length - 1))));
    var xx = 52 + (axe.length > 1 ? i / (axe.length - 1) : 0) * (1000 - 62);
    curseur.setAttribute('x1', xx); curseur.setAttribute('x2', xx); curseur.setAttribute('stroke-opacity', '.4');
    bulleGraphe(boite, ev, '<b>' + echapper(jourSemaine(axe[i]) + ' ' + dateFr(axe[i])) + '</b>' + series.concat(ref ? [ref] : []).map(function (s) {
      return vide(s.niveaux[i]) ? '' : ' · ' + echapper(s.libelle) + ' <b>' + signe(s.niveaux[i] - 100, 2) + '</b>';
    }).join(''));
  }
  boite.addEventListener('mousemove', lire);
  boite.addEventListener('touchmove', lire, { passive: true });
  selectionGraphe('comparaison', boite, {
    contexte: etat.comparaisonVar.comptes.join(',') + '|' + etat.periodeComparaison, points: axe, gauche: 52, droite: 10, haut: 12, bas: 24,
    mesurer: function (a, b) {
      var pct = variationEntre(series[0].niveaux, a, b), pctRef = ref ? variationEntre(ref.niveaux, a, b) : null;
      return { pct: pct, lignes: [echapper((series.length > 1 ? series[0].libelle + ' · ' : '') + dateFr(axe[a]) + ' → ' + dateFr(axe[b]))]
        .concat(series.slice(1).map(function (s) {
          var v = variationEntre(s.niveaux, a, b);
          return echapper(s.libelle) + ' <i>' + (vide(v) ? 'n.d.' : (v >= 0 ? '+' : '') + nb(v, 2) + ' %') + '</i>'; }))
        .concat([ref ? ligneEcart(ref.libelle, pct, pctRef) : '']) };
    }
  });
}

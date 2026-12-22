/* Looktrough — Tableau de bord → Répartition : répartition par pays des sociétés,
   ETF ouverts (transparence). Calcul : pays.py (serveur), gardé 12 h.
   Anneau des principaux pays + carte du monde (monde.js, Natural Earth) en nuances,
   pourcentage au survol. Périmètre : capital, CTO ou PEA. */

'use strict';

etat.perimetrePays = relire('perimetrePays') || 'GLOBAL';
etat.resultatsPays = {};
etat.chargementPays = {};

function cartePays() {
  return '<div class="carte" id="carte-pays"><div class="titre-carte"><div><h2>Répartition par pays</h2>' +
    '</div>' +
    '<div class="outils-graphe"><div class="segment" id="perimetre-pays">' + [['GLOBAL', 'Capital'], ['CTO', 'CTO'], ['PEA', 'PEA']].map(function (o) {
      return '<button data-perimetre-pays="' + o[0] + '"' + (o[0] === etat.perimetrePays ? ' class="actif"' : '') + '>' + o[1] + '</button>'; }).join('') +
    '</div><button class="bouton-mini" id="pays-recalculer" title="Recalculer (compositions et pays relus)">↻</button></div></div>' +
    '<div id="zone-pays"><p class="attente">Chargement…</p></div></div>';
}

async function chargerPays(forcer) {
  var per = etat.perimetrePays;
  if (etat.chargementPays[per]) return;
  if (!forcer && etat.resultatsPays[per] && !etat.resultatsPays[per].a_completer) { dessinerPays(); return; }
  etat.chargementPays[per] = true;
  dessinerPays();
  try {
    var r = await appel('/api/patrimoine/pays?perimetre=' + encodeURIComponent(per) + (forcer ? '&forcer=1' : ''));
    etat.resultatsPays[per] = r;
  } catch (e) { etat.resultatsPays[per] = { disponible: false, raison: e.message }; }
  etat.chargementPays[per] = false;
  dessinerPays();
  // Actions en euros encore à identifier (OpenFIGI, ~10 par appel) : on continue tout seul
  var R = etat.resultatsPays[per];
  if (R && R.disponible && R.a_completer && etat.perimetrePays === per && q('#zone-pays')) setTimeout(function () { chargerPays(true); }, 500);
}

function dessinerPays() {
  var zone = q('#zone-pays');
  if (!zone) return;
  qq('[data-perimetre-pays]').forEach(function (b) {
    b.onclick = function () {
      etat.perimetrePays = b.dataset.perimetrePays; memoriser('perimetrePays', etat.perimetrePays);
      qq('[data-perimetre-pays]').forEach(function (x) { x.classList.toggle('actif', x === b); });
      chargerPays();
    };
  });
  var bouton = q('#pays-recalculer');
  if (bouton) bouton.onclick = function () { chargerPays(true); };
  var per = etat.perimetrePays, R = etat.resultatsPays[per], enCours = etat.chargementPays[per];
  if (!R) {
    zone.innerHTML = '<p class="attente">' + (enCours ? 'Ouverture des ETF et recherche du pays de chaque société… ' +
      'Les pays viennent de la base intégrée au logiciel ; le résultat est ensuite gardé 12 heures.' : 'Chargement…') + '</p>';
    if (!enCours) chargerPays();
    return;
  }
  if (!R.disponible) { zone.innerHTML = '<p class="attente">' + echapper(R.raison || 'Indisponible.') + '</p>'; return; }

  var total = R.valeur, libelle = per === 'GLOBAL' ? 'du capital' : 'du ' + per;
  var parts = {}, principaux = R.pays.slice(0, 9), autresPays = R.pays.slice(9);
  principaux.forEach(function (p) { parts[p.nom] = p.poids; });
  var reste = autresPays.reduce(function (s, p) { return s + p.poids; }, 0);
  if (reste > 0.01) parts['Autres pays (' + autresPays.length + ')'] = reste;
  var autre = Object.keys(R.autre).reduce(function (s, k) { return s + R.autre[k].poids; }, 0);
  if (autre > 0.01) parts['Autre (' + Object.keys(R.autre).join(', ').toLowerCase() + ')'] = autre;
  var nonId = Object.keys(R.non_identifie).reduce(function (s, k) { return s + R.non_identifie[k].poids; }, 0);
  if (nonId > 0.01) parts['Non identifié'] = nonId;

  var h = (R.a_completer ? '<p class="message">Identification des actions en euros en cours (place de cotation, OpenFIGI) : encore ' +
      R.a_completer + ' titre(s). La répartition se complète toute seule ; ce qui reste est compté « Non identifié ».</p>' : '') +
    '<div class="grille-pays"><div>' + anneau(parts, 'Par pays', Object.keys(parts).length) + '</div>' +
    '<div>' + carteMonde(R, libelle) + '</div></div>';

  // Tableau : chaque pays, avec la façon dont il a été établi
  h += '<details class="detail-pays"><summary>Tous les pays (' + R.pays.length + ') et méthode de rattachement</summary>' +
    '<table class="compact petit"><thead><tr><th>Pays</th><th class="num">Poids</th><th class="num">Montant</th><th>Rattaché par</th></tr></thead><tbody>' +
    R.pays.map(function (p) {
      return '<tr><td>' + echapper(p.nom) + '</td><td class="num">' + nb(p.poids, 2) + ' %</td><td class="num">' + euros(p.valeur, 0) + '</td><td class="aide">' +
        Object.keys(p.methodes).map(function (m) { return echapper(m) + ' ' + nb(p.methodes[m], 2) + ' %'; }).join(' · ') + '</td></tr>';
    }).join('') +
    Object.keys(R.autre).map(function (k) {
      return '<tr><td><i>Autre : ' + echapper(k) + '</i></td><td class="num">' + nb(R.autre[k].poids, 2) + ' %</td><td class="num">' + euros(R.autre[k].valeur, 0) +
        '</td><td class="aide">sans pays (crypto, or, matières premières)</td></tr>'; }).join('') +
    Object.keys(R.non_identifie).map(function (k) {
      return '<tr><td><i>Non identifié</i></td><td class="num">' + nb(R.non_identifie[k].poids, 2) + ' %</td><td class="num">' + euros(R.non_identifie[k].valeur, 0) +
        '</td><td class="aide">' + echapper(k) + '</td></tr>'; }).join('') +
    '</tbody></table></details>' +
    '<details class="detail-pays"><summary>Comment chaque ligne est traitée</summary><table class="compact petit"><tbody>' +
    R.lignes.map(function (l) {
      return '<tr><td><b>' + echapper(l.nom || l.ticker) + '</b><br><small>' + echapper(l.ticker) + '</small></td><td class="num">' + euros(l.valeur, 0) +
        '</td><td class="aide">' + echapper(l.traitement || '') + '</td></tr>'; }).join('') + '</tbody></table></details>' +
    '<p class="aide info-droite">Méthode et sources' + infoSource('Rattaché à un pays : ' + nb(R.poids_identifie, 1) + ' % ' + libelle + ' (' + nb(total, 0) + ' €). ' +
    'Pays d\'une société : celui de son siège (profil Yahoo) ; sinon devise de cotation locale ou place principale (OpenFIGI). ' +
    'Rien n\'est deviné : sans pays sûr, « Non identifié ». Crypto-actifs et or : « Autre ». ' + (R.sources || '') + ' Calculé le ' + (R.calcule_le || '') + '.') + '</p>';
  zone.innerHTML = h;
  brancherCarteMonde(R, libelle);
}

/* Carte du monde : paliers de poids (un pays à 50 % n'écrase pas ceux à 2 %). */
var PALIERS_PAYS = [0.1, 0.5, 1, 2, 5, 10, 25];
function palierPays(poids) {
  var k = 0;
  while (k < PALIERS_PAYS.length && poids >= PALIERS_PAYS[k]) k++;
  return k;                                    // 0 : moins de 0,1 % … 7 : 25 % et plus
}
function opacitePalier(k) { return (0.14 + k * 0.86 / PALIERS_PAYS.length).toFixed(3); }

function carteMonde(R, libelle) {
  if (typeof MONDE === 'undefined') return '<p class="attente">Carte indisponible.</p>';
  var poids = {};
  R.pays.forEach(function (p) { poids[p.iso] = p; });
  function remplissage(iso) {
    var p = poids[iso];
    if (!p || p.poids <= 0) return 'fill="var(--carte-3)"';
    return 'fill="var(--accent)" fill-opacity="' + opacitePalier(palierPays(p.poids)) + '"';
  }
  var formes = Object.keys(MONDE.pays).map(function (iso) {
    return '<path data-iso="' + iso + '" d="' + MONDE.pays[iso].d + '" ' + remplissage(iso) + ' stroke="var(--carte)" stroke-width=".5"/>';
  }).join('');
  var points = Object.keys(MONDE.points).filter(function (iso) { return poids[iso]; }).map(function (iso) {
    var p = MONDE.points[iso];
    return '<circle data-iso="' + iso + '" cx="' + p.x + '" cy="' + p.y + '" r="4" ' + remplissage(iso) + ' stroke="var(--texte)" stroke-width=".6"/>';
  }).join('');
  return '<div class="conteneur-monde" id="conteneur-monde"><svg viewBox="0 0 ' + MONDE.largeur + ' ' + MONDE.hauteur + '" role="img" aria-label="Carte du monde des expositions">' +
    formes + points + '</svg><div class="bulle-monde" id="bulle-monde" hidden></div></div>' +
    '<div class="legende-monde aide">' + ['< 0,1'].concat(PALIERS_PAYS.map(function (x) { return '≥ ' + nb(x, x < 1 ? 1 : 0); })).map(function (t, k) {
      return '<span class="palier-monde"><i style="opacity:' + opacitePalier(k) + '"></i>' + t + ' %</span>'; }).join('') +
    '<span>' + echapper(libelle) + '</span></div>';
}

function brancherCarteMonde(R, libelle) {
  var boite = q('#conteneur-monde'), bulle = q('#bulle-monde');
  if (!boite) return;
  var poids = {};
  R.pays.forEach(function (p) { poids[p.iso] = p; });
  boite.addEventListener('mousemove', function (ev) {
    var cible = ev.target.closest ? ev.target.closest('[data-iso]') : null;
    if (!cible) { bulle.hidden = true; return; }
    var iso = cible.dataset.iso, p = poids[iso];
    var nom = p ? p.nom : ((MONDE.pays[iso] || MONDE.points[iso] || {}).nom || iso);
    bulle.innerHTML = '<b>' + echapper(nom) + '</b><br>' + (p ? nb(p.poids, 2) + ' % ' + echapper(libelle) + '<br>' + euros(p.valeur, 0) : 'aucune exposition');
    var r = boite.getBoundingClientRect();
    bulle.style.left = Math.min(ev.clientX - r.left + 12, r.width - 170) + 'px';
    bulle.style.top = (ev.clientY - r.top + 12) + 'px';
    bulle.hidden = false;
  });
  boite.addEventListener('mouseleave', function () { bulle.hidden = true; });
}

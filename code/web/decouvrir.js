/* ===============================================================
   Discover : top et flop du jour sur quatre grands indices
   (S&P 500, CAC 40, Euro Stoxx 50, Nikkei 225).
   Données : /api/decouvrir (decouvrir.py). Mise à jour toutes les
   minutes tant que la page est affichée ; un clic sur une société
   ouvre sa fiche (page Entreprises).
   =============================================================== */

var decouvrir = { minuterie: null, enCours: false };

function heureDecouvrir(t) {
  if (!t) return '';
  var d = new Date(t * 1000);
  return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' }) + ' ' +
    d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
}

var ETATS_MARCHE = { REGULAR: 'séance en cours', PRE: 'pré-ouverture', PREPRE: 'pré-ouverture',
  POST: 'après clôture', POSTPOST: 'clôturé', CLOSED: 'clôturé' };

function listeDecouvrir(titre, lignes, classe) {
  var h = '<div class="decouvrir-liste"><h4 class="' + classe + '">' + titre + '</h4>';
  if (!lignes.length) return h + '<p class="aide">Aucune valeur dans ce sens pour le moment.</p></div>';
  h += '<table class="decouvrir-table"><tbody>';
  lignes.forEach(function (l) {
    h += '<tr><td class="decouvrir-nom">' + (window.logoSociete ? logoSociete(l.ticker, l.nom) : '') +
      '<div><a href="#" class="lien-titre" data-societe="' + echapper(l.ticker) + '" title="' + echapper(l.nom + ' — ' + l.ticker) + '">' +
      echapper(l.nom) + '</a><div class="aide">' + echapper(l.ticker) + '</div></div></td>' +
      '<td class="num">' + signe(l.variation_pct) + '<div class="aide">' + nb(l.prix, decimalesCours(l.ticker, l.prix)) + ' ' +
      echapper(l.devise || '') + '</div></td></tr>';
  });
  return h + '</tbody></table></div>';
}

function carteIndiceDecouvrir(x) {
  if (x.erreur) {
    return '<div class="carte"><h3>' + echapper(x.libelle) + '</h3><p class="message erreur">Indisponible pour le moment : ' +
      echapper(x.erreur) + '</p></div>';
  }
  var I = x.indice || {};
  var h = '<div class="carte decouvrir-indice"><div class="titre-avec-action"><h3>' + echapper(x.libelle) +
    infoSource('Membres : ' + x.source_membres + ' · Cours : ' + x.source_cours) + '</h3>' +
    '<div class="decouvrir-niveau">' + (I.niveau != null ? nb(I.niveau, 2) + ' ' : '') + signe(I.variation_pct) + '</div></div>' +
    '<p class="aide">' + (ETATS_MARCHE[I.etat_marche] ? echapper(ETATS_MARCHE[I.etat_marche]) + ' · ' : '') +
    x.en_hausse + ' en hausse, ' + x.en_baisse + ' en baisse sur ' + x.classes + ' valeurs classées' +
    (x.non_classes ? ' (' + x.non_classes + ' sans cours du jour, non classées)' : '') +
    (x.derniere_cotation ? ' · dernier cours ' + heureDecouvrir(x.derniere_cotation) : '') + '</p>' +
    '<div class="decouvrir-colonnes">' + listeDecouvrir('▲ Top 5', x.hausses, 'positif') + listeDecouvrir('▼ Flop 5', x.baisses, 'negatif') + '</div></div>';
  return h;
}

/* Dernier classement connu (gardé par le PC), affiché aussitôt avec son heure pendant que
   les cours frais arrivent : rien d'estimé, seulement plus tôt à l'écran. */
async function afficherDernierDecouvrir(zone) {
  try {
    var d = await appel('/api/decouvrir?dernier=1');
    if (!d.indices || !d.indices.length || zone.querySelector('.decouvrir-indice')) return;
    zone.innerHTML = d.indices.map(carteIndiceDecouvrir).join('');
    q('#decouvrir-etat').textContent = 'Classement de ' + new Date(d.calcule_a * 1000).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) +
      ' · actualisation…';
  } catch (e) { /* rien de gardé : on attend le calcul */ }
}

/* Vos 10 premières expositions indirectes : sociétés détenues seulement via vos fonds
   (transparence du capital), avec la variation du jour. Données : /api/decouvrir/indirectes. */
function nomFonds(ticker) {
  var P = etat.patrimoine, l = P && P.lignes.filter(function (x) { return x.ticker === ticker; })[0];
  return l ? l.nom : ticker;
}
/* Nom court d'un fonds pour une puce : sans « UCITS ETF », « Acc », la société de gestion répétée… */
function nomCourtFonds(ticker) {
  var n = nomFonds(ticker);
  if (n === ticker) return ticker;
  n = n.replace(/^.*? - /, '').replace(/\([^)]*\)/g, ' ').replace(/\b\w-(Acc|Dist)\b/gi, ' ')
    .replace(/\b(UCITS|ETF|ETC|Acc|Dist|Capitalisation|EUR|USD|Hedged|PLC|SICAV|C|D|A)\b/gi, ' ').replace(/\s+/g, ' ').trim();
  return n.length > 24 ? n.slice(0, 23) + '…' : (n || ticker);
}

/* « TAIWAN SEMICONDUCTOR MANUFAC » (fichiers d'émetteurs, en capitales) → « Taiwan Semiconductor Manufac ». */
function nomSocieteLisible(nom) {
  nom = String(nom || '');
  if (nom !== nom.toUpperCase()) return nom;
  return nom.toLowerCase().replace(/(^|[\s\-\/&.(])([a-zà-ÿ])/g, function (m, a, b) { return a + b.toUpperCase(); });
}

function carteIndirectes(E) {
  var h = '<div class="titre-avec-action"><h3>Vos 10 premières expositions via vos fonds' +
    infoSource('Transparence du capital (compositions des ETF aux poids d\'aujourd\'hui) : sociétés que vous détenez uniquement à travers vos fonds. ' +
      'Une société aussi détenue en direct est écartée, l\'or aussi. Variation : Yahoo Finance, cours différés, depuis la clôture de la veille, ' +
      'en devise de cotation. Effet en euros = montant exposé × r ÷ (1 + r), change non compté.' +
      (E.calcule_le ? ' Transparence calculée le ' + E.calcule_le + '.' : '')) + '</h3>' +
    (vide(E.effet_total) ? '' : '<div class="decouvrir-niveau" title="Somme des effets du jour de ces 10 sociétés sur votre patrimoine">' +
      signe(E.effet_total, 2, ' €') + ' <span class="aide">aujourd\'hui</span></div>') + '</div>';
  if (!E.lignes.length) return h + '<p class="aide">Aucune société détenue uniquement via des fonds.</p>';
  h += '<p class="aide">' + nb(E.poids_total, 1) + ' % de votre capital, sans en détenir une seule action en direct.</p>' +
    '<table class="decouvrir-table indirectes-table"><thead><tr><th></th><th>Société</th><th class="num">Poids</th><th>Via</th>' +
    '<th class="num">Variation</th><th class="num">Effet</th></tr></thead><tbody>';
  E.lignes.forEach(function (l, i) {
    var via = l.via.slice(0, 3).map(function (v) {
      return '<span class="puce-via" title="' + echapper(nomFonds(v.ticker) + ' : ' + nb(v.poids, 2) + ' % du capital') + '">' + echapper(nomCourtFonds(v.ticker)) + '</span>'; }).join('') +
      (l.via.length > 3 ? '<span class="aide"> +' + (l.via.length - 3) + '</span>' : '');
    h += '<tr data-societe-ligne="' + echapper(l.ticker) + '"><td class="rang">' + (i + 1) + '</td>' +
      '<td><div class="decouvrir-nom">' + (window.logoSociete ? logoSociete(l.ticker, l.nom) : '') +
      '<div><a href="#" class="lien-titre" data-societe="' + echapper(l.ticker) + '">' + echapper(nomSocieteLisible(l.nom)) + '</a></div></div></td>' +
      '<td class="num"><b>' + nb(l.poids, 2) + ' %</b><div class="aide">' + euros(l.montant, 0) + '</div></td>' +
      '<td class="via">' + via + '</td>' +
      '<td class="num">' + (vide(l.variation_pct) ? '<span title="' + echapper(l.raison || '') + '">n.d.</span>' : signe(l.variation_pct)) + '</td>' +
      '<td class="num">' + (vide(l.effet) ? '<span class="aide">—</span>' : signe(l.effet, 2, ' €')) + '</td></tr>';
  });
  return h + '</tbody></table>';
}

async function chargerIndirectes() {
  var zone = q('#decouvrir-indirectes');
  if (!zone || chargerIndirectes.enCours) return;
  chargerIndirectes.enCours = true;
  if (!zone.innerHTML) zone.innerHTML = '<p class="attente">Ouverture de vos fonds (transparence du capital)…</p>';
  try {
    if (!etat.patrimoine) { try { await chargerPatrimoine(); } catch (e) { /* noms des fonds : tickers */ } }
    zone.innerHTML = carteIndirectes(await appel('/api/decouvrir/indirectes'));
  } catch (e) {
    if (!zone.querySelector('table')) zone.innerHTML = '<h3>Vos 10 premières expositions via vos fonds</h3><p class="aide">Indisponible : ' + echapper(e.message) + '</p>';
  } finally { chargerIndirectes.enCours = false; }
}

async function chargerDecouvrir() {
  chargerIndirectes();
  if (decouvrir.enCours) return;
  decouvrir.enCours = true;
  var zone = q('#decouvrir-contenu'), bouton = q('#btn-decouvrir-maj');
  if (bouton) bouton.disabled = true;
  if (!zone.querySelector('.decouvrir-indice')) afficherDernierDecouvrir(zone);
  try {
    var d = await appel('/api/decouvrir');
    zone.innerHTML = d.indices.map(carteIndiceDecouvrir).join('');
    q('#decouvrir-etat').textContent = 'Actualisé à ' + new Date(d.calcule_a * 1000).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  } catch (e) {
    if (!zone.querySelector('.decouvrir-indice')) {
      zone.innerHTML = '<p class="message erreur">Cours indisponibles pour le moment : ' + echapper(e.message) + '</p>';
    }
  } finally {
    decouvrir.enCours = false;
    if (bouton) bouton.disabled = false;
  }
}

function ouvrirDecouvrir() {
  chargerDecouvrir();
  if (!decouvrir.minuterie) {
    decouvrir.minuterie = setInterval(function () { if (!document.hidden) chargerDecouvrir(); }, 60000);
  }
}

function quitterDecouvrir() {
  if (decouvrir.minuterie) { clearInterval(decouvrir.minuterie); decouvrir.minuterie = null; }
}

/* Deux sous-onglets : 1. top et flop des indices ; 2. vos 10 premières expositions via vos fonds.
   Les deux restent tenus à jour (chaque minute) : passer de l'un à l'autre est immédiat. */
function activerOngletDecouvrir(nom) {
  if (nom !== 'indirectes') nom = 'palmares';
  qq('#sous-decouvrir [data-decouvrir]').forEach(function (b) { b.classList.toggle('actif', b.dataset.decouvrir === nom); });
  q('#decouvrir-vue-palmares').classList.toggle('active', nom === 'palmares');
  q('#decouvrir-vue-indirectes').classList.toggle('active', nom === 'indirectes');
  memoriser('ongletDecouvrir', nom);
}

document.addEventListener('DOMContentLoaded', function () {
  qq('#sous-decouvrir [data-decouvrir]').forEach(function (b) {
    b.addEventListener('click', function () { activerOngletDecouvrir(b.dataset.decouvrir); });
  });
  activerOngletDecouvrir(relire('ongletDecouvrir') || 'palmares');
  var b = q('#btn-decouvrir-maj');
  if (b) b.addEventListener('click', chargerDecouvrir);
});

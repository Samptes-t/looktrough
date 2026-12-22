/* Looktrough — Watchlists (phase 2).
   Listes illimitées, titres réordonnables par glisser-déposer, couleur par
   titre, colonnes choisies et sauvegardées par liste, actualisation
   automatique toutes les 15 s tant que la fenêtre est visible.
   Les cours sont DIFFÉRÉS : l'interface le dit, avec l'heure de la donnée. */

'use strict';

var WL = {
  listes: [], colonnes: [], couleurs: [], active: null,
  donnees: null, minuteur: null, idTableau: null, glisse: null, chargement: false
};
var RAFRAICHISSEMENT = ACTUALISATION_COURS;   // 15 s (app.js)

/* ===============================================================
   1. Ouverture, fermeture, rafraîchissement
   =============================================================== */

async function ouvrirWatchlists() {
  var zone = q('#page-watchlists');
  if (!WL.listes.length) zone.innerHTML = '<p class="attente">Chargement des listes…</p>';
  try {
    var d = await appel('/api/watchlists');
    WL.listes = d.listes; WL.colonnes = d.colonnes; WL.couleurs = d.couleurs;
  } catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
  if (!etat.patrimoine) chargerPatrimoine().then(function () { if (WL.donnees) dessinerTableauListe(); });
  var memo = parseInt(relire('watchlist') || '0', 10);
  if (!WL.listes.some(function (l) { return l.id === WL.active; })) {
    WL.active = WL.listes.some(function (l) { return l.id === memo; }) ? memo : (WL.listes[0] && WL.listes[0].id);
  }
  dessinerWatchlists();
  if (WL.active) chargerListe();
  demarrerRafraichissement();
}

function quitterWatchlists() {
  clearInterval(WL.minuteur);
  WL.minuteur = null;
}

function demarrerRafraichissement() {
  clearInterval(WL.minuteur);
  WL.minuteur = setInterval(function () {
    // Pas d'appel quand l'onglet du navigateur est caché ou la page quittée
    if (document.hidden || etat.pageActive !== 'watchlists' || !WL.active || WL.glisse) return;
    chargerListe(true);
  }, RAFRAICHISSEMENT);
}

document.addEventListener('visibilitychange', function () {
  if (!document.hidden && etat.pageActive === 'watchlists' && WL.active) chargerListe(true);
});

function listeActive() {
  return WL.listes.filter(function (l) { return l.id === WL.active; })[0];
}

async function chargerListe(silencieux) {
  if (WL.chargement) return;
  WL.chargement = true;
  var id = WL.active;
  if (!silencieux) q('#wl-tableau').innerHTML = '<p class="attente">Cotations en cours…</p>';
  try {
    var d = await appel('/api/watchlists/donnees?id=' + id);
    if (id === WL.active) {
      var avant = silencieux ? relevesCours(q('#wl-tableau')) : {};
      WL.donnees = d; dessinerTableauListe();
      flasherCours(q('#wl-tableau'), avant);
    }
  } catch (e) {
    if (!silencieux) q('#wl-tableau').innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>';
  }
  WL.chargement = false;
}

async function actionListe(corps, message) {
  try {
    var d = await poster('/api/watchlists', corps);
    if (d.listes) WL.listes = d.listes;
    if (d.id) { WL.active = d.id; memoriser('watchlist', d.id); }
    if (message) notifier(message, 'succes');
    return d;
  } catch (e) { notifier(e.message, 'erreur'); throw e; }
}

/* ===============================================================
   2. Barre des listes
   =============================================================== */

function dessinerWatchlists() {
  var zone = q('#page-watchlists');
  if (!WL.listes.length) {
    zone.innerHTML = '<div class="carte accueil"><h2>Watchlists</h2><p>Aucune liste pour l\'instant.</p>' +
      '<div class="barre-boutons"><button class="bouton principal" id="wl-premiere">Créer une liste</button></div></div>';
    q('#wl-premiere').addEventListener('click', creerListe);
    return;
  }
  var L = listeActive();
  zone.innerHTML =
    '<div class="carte"><div class="onglets-listes" id="wl-onglets">' + WL.listes.map(function (l) {
      return '<button class="onglet-liste' + (l.id === WL.active ? ' actif' : '') + '" draggable="true" data-liste="' + l.id + '">' +
        echapper(l.nom) + ' <span class="aide">' + l.nombre + '</span></button>';
    }).join('') + '<button class="onglet-liste ajout" id="wl-creer" title="Nouvelle liste">+ Nouvelle liste</button></div>' +
    '<div class="barre-liste">' +
      '<div class="champ-recherche ajout-titre"><input type="text" id="wl-recherche" placeholder="Ajouter un titre : nom ou ticker…" autocomplete="off">' +
      '<div class="suggestions" id="wl-recherche-sugg"></div></div>' +
      '<span class="espaceur"></span>' +
      '<button class="bouton-mini" id="wl-colonnes">Colonnes</button>' +
      '<button class="bouton-mini" id="wl-manuel" title="Revenir à l\'ordre choisi à la main">Ordre manuel</button>' +
      '<button class="bouton-mini" id="wl-renommer">Renommer</button>' +
      '<button class="bouton-mini" id="wl-dupliquer">Dupliquer</button>' +
      '<a class="bouton-mini" href="/api/watchlists/exporter?id=' + L.id + '" download>Exporter CSV</a>' +
      '<label class="bouton-mini">Importer CSV<input type="file" id="wl-importer" accept=".csv,.txt" hidden></label>' +
      '<button class="bouton-mini danger" id="wl-supprimer">Supprimer</button>' +
    '</div>' +
    '<p class="aide etat-cours" id="wl-etat"></p>' +
    '<div id="wl-tableau"></div></div>';
  brancherBarreListes();
}

function brancherBarreListes() {
  qq('[data-liste]').forEach(function (b) {
    b.addEventListener('click', function () {
      WL.active = parseInt(b.dataset.liste, 10);
      memoriser('watchlist', WL.active);
      WL.donnees = null;
      dessinerWatchlists();
      chargerListe();
    });
    // Réordonner les listes par glisser-déposer des onglets
    b.addEventListener('dragstart', function (ev) { WL.glisse = { liste: b.dataset.liste }; ev.dataTransfer.effectAllowed = 'move'; });
    b.addEventListener('dragover', function (ev) { if (WL.glisse && WL.glisse.liste) ev.preventDefault(); });
    b.addEventListener('drop', async function (ev) {
      ev.preventDefault();
      if (!WL.glisse || !WL.glisse.liste || WL.glisse.liste === b.dataset.liste) return;
      var ids = WL.listes.map(function (l) { return String(l.id); }).filter(function (i) { return i !== WL.glisse.liste; });
      ids.splice(ids.indexOf(b.dataset.liste), 0, WL.glisse.liste);
      WL.glisse = null;
      await actionListe({ action: 'ordre_listes', ids: ids });
      dessinerWatchlists(); dessinerTableauListe();
    });
  });
  q('#wl-creer').addEventListener('click', creerListe);
  q('#wl-renommer').addEventListener('click', async function () {
    var nom = prompt('Nouveau nom de la liste', listeActive().nom);
    if (!nom) return;
    await actionListe({ action: 'renommer', id: WL.active, nom: nom });
    dessinerWatchlists(); dessinerTableauListe();
  });
  q('#wl-dupliquer').addEventListener('click', async function () {
    await actionListe({ action: 'dupliquer', id: WL.active }, 'Liste dupliquée.');
    dessinerWatchlists(); chargerListe();
  });
  q('#wl-supprimer').addEventListener('click', async function () {
    if (!confirm('Supprimer la liste « ' + listeActive().nom + ' » ?')) return;
    await actionListe({ action: 'supprimer', id: WL.active }, 'Liste supprimée.');
    WL.active = WL.listes[0] && WL.listes[0].id;
    WL.donnees = null;
    dessinerWatchlists();
    if (WL.active) chargerListe();
  });
  q('#wl-manuel').addEventListener('click', function () {
    if (WL.idTableau && TABLEAUX[WL.idTableau]) TABLEAUX[WL.idTableau].tri = null;
    dessinerTableauListe();
  });
  q('#wl-colonnes').addEventListener('click', ouvrirColonnes);
  q('#wl-importer').addEventListener('change', async function () {
    var f = this.files[0];
    if (!f) return;
    voile(true, 'Vérification des tickers…');
    try {
      var d = await actionListe({ action: 'importer', id: WL.active, contenu: await lireFichier(f) });
      var r = d.rapport;
      notifier(r.ajoutes + ' titre(s) ajouté(s), ' + r.deja_presents + ' déjà présent(s)' +
               (r.refuses.length ? ', refusé(s) car introuvable(s) : ' + r.refuses.join(', ') : '') + '.',
               r.refuses.length ? 'erreur' : 'succes');
      dessinerWatchlists(); chargerListe();
    } catch (e) { /* déjà signalé */ }
    voile(false);
  });
  brancherRechercheWatchlist();
}

async function creerListe() {
  var nom = prompt('Nom de la nouvelle liste', 'Ma liste');
  if (!nom) return;
  await actionListe({ action: 'creer', nom: nom });
  WL.donnees = null;
  dessinerWatchlists();
  chargerListe();
}

function brancherRechercheWatchlist() {
  var champ = q('#wl-recherche'), boite = q('#wl-recherche-sugg'), minuteur = null;
  async function ajouter(ticker) {
    boite.classList.remove('visible');
    champ.value = '';
    try {
      await actionListe({ action: 'ajouter', id: WL.active, ticker: ticker }, ticker + ' ajouté.');
      dessinerWatchlists();
      chargerListe();
    } catch (e) { /* déjà signalé */ }
  }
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
    if (ev.key === 'Enter' && champ.value.trim()) ajouter(champ.value.trim().toUpperCase());
  });
  boite.addEventListener('click', function (ev) {
    var s = ev.target.closest('.suggestion');
    if (s) ajouter(s.dataset.code);
  });
}

function ouvrirColonnes() {
  var L = listeActive();
  var h = '<h2>Colonnes de « ' + echapper(L.nom) + ' »</h2><p class="aide">Enregistrées pour cette liste uniquement.</p>' +
    '<div class="choix-colonnes">' + WL.colonnes.map(function (c) {
      return '<label class="case"><input type="checkbox" value="' + c.cle + '"' + (L.colonnes.indexOf(c.cle) >= 0 ? ' checked' : '') +
             '> ' + echapper(c.titre) + '</label>';
    }).join('') + '</div><div class="barre-boutons"><span class="espaceur"></span>' +
    '<button class="bouton principal" id="wl-colonnes-ok">Enregistrer</button></div>';
  ouvrirModale(h);
  q('#wl-colonnes-ok').addEventListener('click', async function () {
    var cles = qq('.choix-colonnes input:checked').map(function (i) { return i.value; });
    try {
      await actionListe({ action: 'colonnes', id: WL.active, colonnes: cles }, 'Colonnes enregistrées.');
      fermerModale();
      dessinerTableauListe();
    } catch (e) { /* déjà signalé */ }
  });
}

/* ===============================================================
   3. Tableau de la liste
   =============================================================== */

function miniCourbe(c) {
  if (!c || !c.prix || c.prix.length < 2) return nd('Historique indisponible');
  var p = c.prix, min = Math.min.apply(null, p), max = Math.max.apply(null, p), e = (max - min) || 1;
  var pts = p.map(function (v, i) {
    return (i / (p.length - 1) * 78 + 1).toFixed(1) + ',' + (22 - (v - min) / e * 20).toFixed(1);
  }).join(' ');
  var hausse = p[p.length - 1] >= p[0];
  var perf = (p[p.length - 1] / p[0] - 1) * 100;
  return '<svg class="mini-courbe" viewBox="0 0 80 24" role="img" aria-label="Un mois : ' + nb(perf, 1) + ' %">' +
    '<title>' + echapper(c.dates[0] + ' → ' + c.dates[c.dates.length - 1] + ' : ' + (perf >= 0 ? '+' : '') + nb(perf, 1) + ' %') + '</title>' +
    '<polyline points="' + pts + '" fill="none" stroke="' + (hausse ? 'var(--vert)' : 'var(--rouge)') + '" stroke-width="1.5"/></svg>';
}

function presence(ticker) {
  if (!etat.patrimoine) return null;
  var lignes = etat.patrimoine.lignes.filter(function (l) { return l.ticker === ticker; });
  if (!lignes.length) return null;
  return { comptes: lignes.map(function (l) { return l.compte; }),
           poids: lignes.reduce(function (s, l) { return s + (l.poids_global || 0); }, 0) };
}

function colonnesListe() {
  var defs = {
    nom: { cle: 'nom', titre: 'Nom', rendu: function (t) {
      return '<span class="poignee" draggable="true" data-glisser="' + echapper(t.ticker) + '" title="Glisser pour réordonner">⋮⋮</span>' +
        '<button class="pastille-couleur ' + echapper(t.couleur) + '" data-couleur="' + echapper(t.ticker) + '" title="Couleur (cliquer pour changer)"></button>' +
        monogramme(t.ticker) + ' <a href="#" class="lien-titre" title="' + echapper(t.nom + ' — ' + t.ticker) + '" data-societe="' + echapper(t.ticker) + '">' + echapper(t.nom) + '</a>' +
        (t.trouve ? '' : ' <span class="etiq rouge">introuvable</span>'); } },
    ticker: { cle: 'ticker', titre: 'Ticker' },
    place: { cle: 'place', titre: 'Place', rendu: function (t) { return t.place ? echapper(t.place) : nd(); } },
    prix: { cle: 'prix', titre: 'Prix', num: true, rendu: function (t) {
      return vide(t.prix) ? nd() : '<span title="' + echapper(heureCotation(t)) + '"' + (t.perime ? ' class="perime"' : '') + attributCours(t.ticker, t.prix) + '>' +
        nb(t.prix, decimalesCours(t.ticker, t.prix)) + ' ' + echapper(t.devise || '') + '</span>'; } },
    variation: { cle: 'variation', titre: 'Var. jour', num: true, rendu: function (t) { return signeNd(t.variation, decimalesCours(t.ticker, t.prix), ''); } },
    variation_pct: { cle: 'variation_pct', titre: 'Var. %', num: true, rendu: function (t) { return pastille(t.variation_pct); } },
    pre_marche: { cle: 'pre_marche', titre: 'Pré-marché', num: true, tri: function (t) { return t.pre_marche ? t.pre_marche.variation_pct : null; },
      rendu: function (t) { return horsSeance(t.pre_marche, 'Pré-marché'); } },
    apres_marche: { cle: 'apres_marche', titre: 'Après-marché', num: true, tri: function (t) { return t.apres_marche ? t.apres_marche.variation_pct : null; },
      rendu: function (t) { return horsSeance(t.apres_marche, 'Après-marché'); } },
    volume: { cle: 'volume', titre: 'Volume', num: true, rendu: function (t) { return vide(t.volume) ? nd() : grosNombre(t.volume); } },
    capitalisation: { cle: 'capitalisation', titre: 'Capi.', num: true, rendu: function (t) {
      return vide(t.capitalisation) ? nd() : grosNombre(t.capitalisation) + ' ' + echapper(t.devise || ''); } },
    per: { cle: 'per', titre: 'P/E', num: true, rendu: function (t) {
      return t.per_ns ? ns('Bénéfices négatifs : le P/E n\'a pas de sens') : (vide(t.per) ? nd() : nb(t.per, 1)); } },
    rendement: { cle: 'rendement', titre: 'Rdt div.', num: true, rendu: function (t) { return pctNd(t.rendement, 2); } },
    haut52: { cle: 'haut52', titre: '+ haut 52 s', num: true, rendu: function (t) { return vide(t.haut52) ? nd() : nb(t.haut52, 2); } },
    bas52: { cle: 'bas52', titre: '+ bas 52 s', num: true, rendu: function (t) { return vide(t.bas52) ? nd() : nb(t.bas52, 2); } },
    courbe: { cle: 'courbe', titre: '1 mois', tri: function (t) {
      var p = t.courbe && t.courbe.prix; return p && p.length > 1 ? p[p.length - 1] / p[0] : null; },
      rendu: function (t) { return miniCourbe(t.courbe); } },
    portefeuille: { cle: 'portefeuille', titre: 'Portefeuille', tri: function (t) { var p = presence(t.ticker); return p ? p.poids : null; },
      rendu: function (t) {
        var p = presence(t.ticker);
        return p ? '<span class="etiq verte" title="Poids dans le capital">' + echapper(p.comptes.join('+')) + ' · ' + pct(p.poids, 1) + '</span>' : ''; } }
  };
  var L = listeActive();
  var cols = L.colonnes.map(function (c) { return defs[c]; }).filter(Boolean);
  if (L.colonnes.indexOf('nom') < 0) cols.unshift(defs.nom);   // la poignée et la couleur vivent dans « Nom »
  cols.push({ cle: '_retirer', titre: '', rendu: function (t) {
    return '<button class="bouton-suppr" data-retirer="' + echapper(t.ticker) + '" title="Retirer de la liste">×</button>'; } });
  return cols;
}

/* Pré- / après-marché : Yahoo ne les publie que pour certaines places (surtout les États-Unis). */
function horsSeance(h, libelle) {
  if (!h || vide(h.prix)) return '<span class="nd" title="' + libelle + ' non publié pour cette place">n.d.</span>';
  return '<span title="' + echapper(libelle + ' : ' + nb(h.prix, 2) + (h.heure ? ', ' + dateHeure(h.heure) : '') +
    ' — variation par rapport à la clôture de la séance régulière') + '">' + signeNd(h.variation_pct, 2) + '</span>';
}

function heureCotation(t) {
  if (t.perime) return 'Hors ligne : dernier cours connu (cache du ' + (dateHeure(t.horodatage_cache) || '?') + ')';
  return 'Yahoo Finance' + (t.heure_cotation ? ', cotation du ' + dateHeure(t.heure_cotation) : '') +
         (t.differe_minutes ? ' (différé ' + t.differe_minutes + ' min)' : '') +
         (vide(t.cloture_veille) ? '' : ' · variation par rapport à la clôture de la veille (' + nb(t.cloture_veille, 2) + ')');
}

function dessinerTableauListe() {
  var zone = q('#wl-tableau');
  if (!zone || !WL.donnees || WL.donnees.liste_id !== WL.active) return;
  var D = WL.donnees;
  var triPrecedent = WL.idTableau && TABLEAUX[WL.idTableau] ? TABLEAUX[WL.idTableau].tri : null;
  if (!D.titres.length) {
    zone.innerHTML = '<p class="attente">Liste vide : ajoutez un titre avec la recherche ci-dessus.</p>';
  } else {
    zone.innerHTML = tableauTriable(colonnesListe(), D.titres, triPrecedent, 'compact petit watchlist');
    WL.idTableau = 'tbl' + compteurTableau;
  }
  var perimes = D.titres.filter(function (t) { return t.perime; }).length;
  q('#wl-etat').innerHTML = '<span class="etiq grise">Cours différés</span> Yahoo Finance · mis à jour à ' +
    echapper(D.horodatage.slice(11, 19)) + ' · actualisation automatique toutes les 15 s tant que la page est visible' +
    (perimes ? ' · <span class="texte-orange">' + perimes + ' cours non rafraîchi(s) (hors ligne)</span>' : '') +
    '. Le temps réel n\'est pas disponible gratuitement de façon fiable.';
}

/* Interactions du tableau : couleur, retrait, fiche, glisser-déposer.
   Un seul jeu d'écouteurs, posé sur la page (le tableau est redessiné souvent). */
document.addEventListener('click', async function (ev) {
  var page = ev.target.closest ? ev.target.closest('#page-watchlists') : null;
  if (!page) return;
  var c = ev.target.closest('[data-couleur]');
  if (c) {
    var t = WL.donnees.titres.filter(function (x) { return x.ticker === c.dataset.couleur; })[0];
    var suivante = WL.couleurs[(WL.couleurs.indexOf(t.couleur || '') + 1) % WL.couleurs.length];
    t.couleur = suivante;
    dessinerTableauListe();
    try { await poster('/api/watchlists', { action: 'couleur', id: WL.active, ticker: t.ticker, couleur: suivante }); }
    catch (e) { notifier(e.message, 'erreur'); }
    return;
  }
  var r = ev.target.closest('[data-retirer]');
  if (r) {
    WL.donnees.titres = WL.donnees.titres.filter(function (x) { return x.ticker !== r.dataset.retirer; });
    dessinerTableauListe();
    await actionListe({ action: 'retirer', id: WL.active, ticker: r.dataset.retirer });
    dessinerWatchlists(); dessinerTableauListe();
    return;
  }
  var f = ev.target.closest('[data-fiche]');
  if (f) { ev.preventDefault(); ouvrirFicheRapide(f.dataset.fiche); }
});

document.addEventListener('dragstart', function (ev) {
  var p = ev.target.closest ? ev.target.closest('[data-glisser]') : null;
  if (!p) return;
  var T = TABLEAUX[WL.idTableau];
  if (T && T.tri) {
    ev.preventDefault();
    notifier('Revenez à l\'ordre manuel (bouton « Ordre manuel ») pour réordonner à la main.');
    return;
  }
  WL.glisse = { ticker: p.dataset.glisser };
  ev.dataTransfer.effectAllowed = 'move';
  p.closest('tr').classList.add('en-deplacement');
});
document.addEventListener('dragover', function (ev) {
  if (WL.glisse && WL.glisse.ticker && ev.target.closest && ev.target.closest('#wl-tableau tr')) ev.preventDefault();
});
document.addEventListener('drop', async function (ev) {
  if (!WL.glisse || !WL.glisse.ticker) return;
  var tr = ev.target.closest ? ev.target.closest('#wl-tableau tbody tr') : null;
  var source = WL.glisse.ticker;
  WL.glisse = null;
  if (!tr) return;
  ev.preventDefault();
  var cible = (tr.querySelector('[data-glisser]') || {}).dataset;
  cible = cible && cible.glisser;
  if (!cible || cible === source) { dessinerTableauListe(); return; }
  var titres = WL.donnees.titres;
  var deplace = titres.filter(function (t) { return t.ticker === source; })[0];
  titres.splice(titres.indexOf(deplace), 1);
  titres.splice(titres.indexOf(titres.filter(function (t) { return t.ticker === cible; })[0]), 0, deplace);
  if (TABLEAUX[WL.idTableau]) TABLEAUX[WL.idTableau].lignes = titres;
  dessinerTableauListe();
  try { await poster('/api/watchlists', { action: 'ordre_titres', id: WL.active, tickers: titres.map(function (t) { return t.ticker; }) }); }
  catch (e) { notifier(e.message, 'erreur'); }
});
document.addEventListener('dragend', function () {
  qq('.en-deplacement').forEach(function (x) { x.classList.remove('en-deplacement'); });
});

/* Fiche rapide en attendant la page société complète (phase 3). */
function ouvrirFicheRapide(ticker) {
  var t = WL.donnees.titres.filter(function (x) { return x.ticker === ticker; })[0];
  var p = presence(ticker);
  ouvrirModale('<h2>' + echapper(t.nom) + '</h2><p class="aide">' + echapper(t.ticker) + ' · ' + echapper(t.place || '') +
    ' · ' + echapper(heureCotation(t)) + '</p><table class="fiche compact">' +
    '<tr><th>Prix</th><td>' + (vide(t.prix) ? nd() : nb(t.prix, decimalesCours(t.ticker, t.prix)) + ' ' + echapper(t.devise || '')) + ' ' + signeNd(t.variation_pct, 2) + '</td></tr>' +
    '<tr><th>Capitalisation</th><td>' + (vide(t.capitalisation) ? nd() : grosNombre(t.capitalisation) + ' ' + echapper(t.devise || '')) + '</td></tr>' +
    '<tr><th>P/E</th><td>' + (t.per_ns ? ns() : (vide(t.per) ? nd() : nb(t.per, 1))) + '</td></tr>' +
    '<tr><th>Rendement</th><td>' + pctNd(t.rendement, 2) + '</td></tr>' +
    '<tr><th>52 semaines</th><td>' + (vide(t.bas52) ? nd() : nb(t.bas52, 2)) + ' → ' + (vide(t.haut52) ? nd() : nb(t.haut52, 2)) + '</td></tr>' +
    '<tr><th>Un mois</th><td>' + miniCourbe(t.courbe) + '</td></tr>' +
    '<tr><th>Portefeuille</th><td>' + (p ? echapper(p.comptes.join(', ')) + ' · ' + pct(p.poids, 2) + ' du capital' : 'non détenu') + '</td></tr>' +
    '</table><p class="aide">La page société complète (graphiques, états financiers SEC/Yahoo) arrive en phase 3.</p>' +
    '<div class="barre-boutons"><button class="bouton" id="fiche-note">📝 Thèse d\'investissement</button></div>');
  q('#fiche-note').addEventListener('click', function () { ouvrirNotes(t.ticker, t.nom); });
}

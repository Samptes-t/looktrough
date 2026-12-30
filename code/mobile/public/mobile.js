/* Looktrough mobile (phase 4). Lecture du patrimoine ; seules les watchlists
   se modifient ici (journal chiffré séparé, fusionné par le PC).
   1. Le lien de configuration fourni par le PC (#lecture=…) donne le jeton de
      lecture, gardé sur le téléphone.
   2. La phrase secrète, tapée une seule fois, donne une clé non exportable
      gardée dans IndexedDB.
   3. L'instantané chiffré est téléchargé (et gardé pour le hors-ligne), puis
      déchiffré sur le téléphone.
   4. Les valeurs sont recalculées avec des cours frais (quantité × cours ×
      change). Sans réseau, ce sont les cours de l'instantané, datés.
   5. Watchlists : ajout, retrait et ordre des titres sont notés dans un
      JOURNAL d'opérations horodatées, chiffré avec la même clé et déposé sur
      le Worker avec le jeton « modifs » (qui n'ouvre que ce bloc). Le PC le
      fusionne à sa synchronisation (dernière modification gagnante) et
      renvoie dans l'instantané la liste des opérations intégrées. */

'use strict';

var M = { donnees: null, cotations: null, coursFrais: false, horodatageCours: null, ecran: 'accueil', liste: 0, societe: null,
          cle: null, sel: null, journal: [], journalEnvoye: true, edition: false, erreurCours: null,
          recherche: null, resultats: null, live: null, horsSeance: lireLocal('horsSeance') === '1',
          filtreType: 'Tous', filtreTexte: '', focusRecherche: false,
          triListe: lireLocal('triListe') || 'ordre', sensTri: +(lireLocal('sensTri') || -1) };
var CACHE = 'looktrough-instantane';

function q(s) { return document.querySelector(s); }
function qq(s) { return Array.prototype.slice.call(document.querySelectorAll(s)); }
function e(t) { return t === null || t === undefined ? '' : String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
function vide(v) { return v === null || v === undefined || (typeof v === 'number' && isNaN(v)); }
function nb(v, d) { return vide(v) ? '<span class="nd">n.d.</span>' : Number(v).toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d }); }
function eur(v, d) { return vide(v) ? '<span class="nd">n.d.</span>' : nb(v, d === undefined ? 2 : d) + ' €'; }
function pct(v, d) { return vide(v) ? '<span class="nd">n.d.</span>' : nb(v, d === undefined ? 1 : d) + ' %'; }
function sgn(v, d, u) {
  if (vide(v)) return '<span class="nd">n.d.</span>';
  v = Number(Number(v).toFixed(d === undefined ? 2 : d)) || 0;   // pas de « -0,00 »
  return '<span class="' + (v >= 0 ? 'positif' : 'negatif') + '">' + (v >= 0 ? '+' : '') + nb(v, d === undefined ? 2 : d) + (u === undefined ? ' %' : u) + '</span>';
}
function gros(v) {
  if (vide(v)) return '<span class="nd">n.d.</span>';
  var a = Math.abs(v), s = v < 0 ? '-' : '';
  if (a >= 1e9) return s + nb(a / 1e9, 1) + ' Md';
  if (a >= 1e6) return s + nb(a / 1e6, 0) + ' M';
  return s + nb(a, 0);
}
function lireLocal(c) { try { return localStorage.getItem(c); } catch (x) { return null; } }
function ecrireLocal(c, v) { try { localStorage.setItem(c, v); } catch (x) { /* stockage indisponible */ } }

/* ===============================================================
   1. Configuration : jeton de lecture et phrase secrète
   =============================================================== */

function jetonLecture() {
  var m = location.hash.match(/lecture=([A-Za-z0-9_\-]+)/);
  var w = location.hash.match(/modifs=([A-Za-z0-9_\-]+)/);
  if (m) {
    ecrireLocal('lecture', m[1]);
    if (w) ecrireLocal('modifs', w[1]);
    history.replaceState(null, '', location.pathname);   // les jetons ne restent pas dans l'adresse
  }
  return lireLocal('lecture');
}

function demanderPhrase(message) {
  return new Promise(function (ok) {
    q('#contenu').innerHTML = '<div class="carte"><h2>Phrase secrète</h2><p class="petit">' + e(message ||
      'Tapez la phrase secrète choisie sur le PC. Elle ne quitte pas ce téléphone : elle sert à fabriquer une clé ' +
      'gardée ici, non exportable. Vous ne la retaperez pas.') + '</p>' +
      '<input type="password" id="phrase" autocomplete="current-password" autocapitalize="off">' +
      '<button class="bouton principal" id="valider">Déverrouiller</button></div>';
    q('#valider').addEventListener('click', function () { ok(q('#phrase').value); });
    q('#phrase').addEventListener('keydown', function (ev) { if (ev.key === 'Enter') ok(q('#phrase').value); });
    q('#phrase').focus();
  });
}

/* ===============================================================
   2. Instantané : réseau, sinon copie hors ligne
   =============================================================== */

async function telechargerInstantane(jeton) {
  try {
    var r = await fetch('api/instantane', { headers: { 'X-Lecture': jeton }, cache: 'no-store' });
    if (r.status === 401) throw new Error('Lien de configuration invalide : ouvrez de nouveau celui affiché sur le PC.');
    if (r.status === 404) throw new Error('Aucun instantané publié : lancez une synchronisation depuis le PC.');
    if (!r.ok) throw new Error('Serveur : HTTP ' + r.status);
    var texte = await r.text();
    try { var c = await caches.open(CACHE); await c.put('instantane', new Response(texte)); } catch (x) { /* cache indisponible */ }
    return { paquet: JSON.parse(texte), horsLigne: false };
  } catch (err) {
    if (/Lien|Aucun/.test(err.message)) throw err;
    try {
      var c2 = await caches.open(CACHE), r2 = await c2.match('instantane');
      if (r2) return { paquet: JSON.parse(await r2.text()), horsLigne: true };
    } catch (x) { /* pas de copie */ }
    throw new Error('Pas de connexion et aucune copie hors ligne sur ce téléphone.');
  }
}

/* Copie de l'instantané gardée sur le téléphone (chiffrée), ou null. */
async function lireCopie() {
  try { var c = await caches.open(CACHE), r = await c.match('instantane'); return r ? JSON.parse(await r.text()) : null; }
  catch (x) { return null; }
}

/* Ouverture rapide : la dernière copie gardée sur le téléphone est déchiffrée et affichée
   AUSSITÔT (la clé est déjà là), les cours frais sont demandés tout de suite, et
   l'instantané du PC est téléchargé en parallèle : s'il est plus récent, l'écran est
   redessiné (même écran, même défilement). Rien n'est estimé : la copie est datée. */
async function charger() {
  var jeton = jetonLecture();
  if (!jeton) {
    q('#contenu').innerHTML = '<div class="carte"><h2>Configuration</h2><p>Ouvrez sur ce téléphone le <b>lien de configuration</b> ' +
      'affiché dans Looktrough sur le PC (Imports → Accès mobile). Il ne se configure qu\'une fois.</p></div>';
    q('#fraicheur').textContent = 'Non configuré';
    return;
  }
  var memo = await Chiffrement.relire(), affiche = false;
  var copie = memo ? await lireCopie() : null;
  if (copie && copie.sel === memo.sel) {
    try {
      M.donnees = await Chiffrement.dechiffrer(copie, memo.cle);
      M.cle = memo.cle; M.sel = memo.sel; M.horsLigne = false; M.copieLocale = true;
      await chargerJournal();
      dessiner();
      affiche = true;
      rafraichirCours();
    } catch (x) { M.donnees = null; }
  }
  if (!affiche) q('#fraicheur').textContent = 'Téléchargement…';
  var resultat;
  try { resultat = await telechargerInstantane(jeton); }
  catch (err) {
    if (affiche) { M.copieLocale = false; M.erreurInstantane = err.message; dessiner(); return; }
    q('#contenu').innerHTML = '<div class="carte avert"><p>' + e(err.message) + '</p></div>'; q('#fraicheur').textContent = 'Erreur'; return;
  }
  var paquet = resultat.paquet;
  if (affiche && (resultat.horsLigne || (paquet.genere_le === copie.genere_le && paquet.iv === copie.iv))) {
    M.copieLocale = false;                                   // la copie affichée est déjà la dernière
    if (resultat.horsLigne) { M.horsLigne = true; M.coursFrais = false; }
    dessiner();
    return;
  }
  var message = null, donnees = null;
  for (var essai = 0; essai < 5; essai++) {
    if (!memo || memo.sel !== paquet.sel) {
      var phrase = await demanderPhrase(message);
      var cle = await Chiffrement.deriverCle(phrase, paquet.sel);
      memo = { cle: cle, sel: paquet.sel, nouvelle: true };
    }
    try {
      donnees = await Chiffrement.dechiffrer(paquet, memo.cle);
      if (memo.nouvelle) await Chiffrement.memoriser(memo.cle, memo.sel);
      M.cle = memo.cle; M.sel = memo.sel;
      break;
    } catch (err) {
      memo = null;
      message = 'Phrase incorrecte (ou différente de celle du PC). Réessayez.';
    }
  }
  if (!donnees) return;
  M.donnees = donnees;
  M.horsLigne = resultat.horsLigne;
  M.copieLocale = false;
  var defilement = window.scrollY;
  await chargerJournal();
  dessiner();
  if (affiche) window.scrollTo(0, defilement);
  rafraichirCours();
}

/* ===============================================================
   2 bis. Journal des modifications de watchlists
   =============================================================== */

async function lireJournalLocal() {
  var brut = lireLocal('journal');
  if (!brut) return null;
  try { return await Chiffrement.dechiffrer(JSON.parse(brut), M.cle); } catch (x) { return null; }
}

async function chargerJournal() {
  var parId = {}, local = await lireJournalLocal(), distant = null;
  if (!M.horsLigne) {
    try {
      var r = await fetch('api/modifications', { headers: { 'X-Lecture': lireLocal('lecture') }, cache: 'no-store' });
      if (r.ok) distant = await Chiffrement.dechiffrer(await r.json(), M.cle);
    } catch (x) { /* pas de bloc, ou illisible : on garde la copie locale */ }
  }
  [distant, local].forEach(function (j) { ((j && j.operations) || []).forEach(function (o) { parId[o.id] = o; }); });
  var integrees = {};
  (M.donnees.operations_integrees || []).forEach(function (id) { integrees[id] = 1; });
  M.journal = Object.keys(parId).map(function (k) { return parId[k]; })
    .filter(function (o) { return !integrees[o.id]; })
    .sort(function (a, b) { return a.horodatage - b.horodatage; });
  var nbDistant = ((distant && distant.operations) || []).length;
  M.journalEnvoye = !(local && local.non_envoye);
  // Le PC a intégré des opérations, ou la copie locale n'était pas partie : on renvoie le journal
  if (lireLocal('modifs') && (nbDistant !== M.journal.length || !M.journalEnvoye)) await envoyerJournal();
}

async function envoyerJournal() {
  var objet = { format: 'looktrough-modifications', genere_le: new Date().toISOString(), operations: M.journal };
  var paquet = await Chiffrement.chiffrer(objet, M.cle, M.sel);
  try {
    var r = await fetch('api/modifications', { method: 'PUT', body: JSON.stringify(paquet), cache: 'no-store',
      headers: { 'Authorization': 'Bearer ' + lireLocal('modifs'), 'Content-Type': 'application/json' } });
    if (!r.ok) throw new Error(r.status === 401 ? 'jeton refusé : ouvrez le nouveau lien de configuration du PC' :
                               (r.status === 503 ? 'le Worker doit être republié depuis le PC' : 'HTTP ' + r.status));
    M.journalEnvoye = true;
    M.erreurJournal = null;
  } catch (err) {
    M.journalEnvoye = false;
    M.erreurJournal = err.message;
  }
  // Copie locale (chiffrée) : survit au hors-ligne et à la fermeture de l'application
  var copie = M.journalEnvoye ? paquet : await Chiffrement.chiffrer(Object.assign({ non_envoye: true }, objet), M.cle, M.sel);
  ecrireLocal('journal', JSON.stringify(copie));
}

function identifiant() {
  return (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
}

async function noterOperation(op) {
  op.id = identifiant();
  op.horodatage = Date.now();
  M.journal.push(op);
  dessiner();
  await envoyerJournal();
  dessiner();
  rafraichirCours();
}

/* Listes telles qu'affichées : instantané + opérations pas encore intégrées par le PC */
function listesAffichees() {
  var L = (M.donnees.watchlists || []).map(function (l) {
    return { id: l.id, nom: l.nom, titres: l.titres.slice() };
  });
  M.journal.forEach(function (o) {
    var l = L.filter(function (x) { return x.id === o.liste; })[0];
    if (!l) return;
    if (o.type === 'ajouter' && !l.titres.some(function (t) { return t.ticker === o.ticker; })) {
      l.titres.push({ ticker: o.ticker, nom: o.nom || o.ticker, enAttente: true });
    } else if (o.type === 'retirer') {
      l.titres = l.titres.filter(function (t) { return t.ticker !== o.ticker; });
    } else if (o.type === 'ordonner') {
      var rang = {};
      (o.ordre || []).forEach(function (t, i) { rang[t] = i; });
      l.titres.sort(function (a, b) { return (a.ticker in rang ? rang[a.ticker] : 1e6) - (b.ticker in rang ? rang[b.ticker] : 1e6); });
    }
  });
  return L;
}

/* ===============================================================
   3. Cours frais et recalcul des valeurs
   =============================================================== */

/* Symboles des positions (et de leurs changes), dans l'ordre d'affichage. */
function changeDe(devise) { return !devise || devise === 'EUR' ? null : (devise === 'GBp' ? 'GBP' : devise) + 'EUR=X'; }
function symbolesPositions() {
  var vus = {};
  M.donnees.lignes.concat(ventesDuJour()).forEach(function (l) {
    if (l.est_especes || l.prix_estime || !l.ticker) return;
    vus[l.ticker] = 1;
    if (changeDe(l.devise)) vus[changeDe(l.devise)] = 1;
  });
  return Object.keys(vus);
}

function parPaquets(liste, taille) {
  var p = [];
  for (var i = 0; i < liste.length; i += taille) p.push(liste.slice(i, i + taille));
  return p;
}

async function lireWorker(route, symboles) {
  var r = await fetch(route + '?symboles=' + encodeURIComponent(symboles.join(',')), { headers: { 'X-Lecture': lireLocal('lecture') }, cache: 'no-store' });
  var d = await r.json().catch(function () { return {}; });
  if (!r.ok) throw new Error(d.erreur || 'HTTP ' + r.status);
  return d;
}

async function rafraichirCours() {
  var D = M.donnees, liste = symbolesPositions(), vus = {};
  // Positions et changes d'abord (les totaux en dépendent), puis watchlist affichée et indices ;
  // 40 symboles par appel au Worker : autant d'appels que nécessaire, aucune position oubliée.
  liste.forEach(function (s) { vus[s] = 1; });
  function ajouter(t) { if (t.ticker && !vus[t.ticker]) { vus[t.ticker] = 1; liste.push(t.ticker); } }
  (listesAffichees()[M.liste] || { titres: [] }).titres.forEach(ajouter);
  (D.marches || []).forEach(ajouter);
  if (!liste.length || M.horsLigne) { M.coursFrais = false; dessiner(); return; }
  var erreur = null, horodatage = null, recues = {};
  await Promise.all(parPaquets(liste, 40).map(async function (paquet) {
    try {
      var d = await lireWorker('api/cotations', paquet);
      Object.assign(recues, d.cotations);
      horodatage = horodatage === null ? d.horodatage : Math.min(horodatage, d.horodatage);
    } catch (err) { erreur = err.message; }
  }));
  M.coursFrais = Object.keys(recues).some(function (k) { return recues[k].prix != null; });
  M.erreurCours = M.coursFrais ? null : erreur;
  if (M.coursFrais) { M.cotations = recues; M.horodatageCours = new Date(horodatage); }
  dessiner();
  await chargerBarresDuJour();
}

/* ===============================================================
   3 bis. Variation du jour : de minuit à 23 h 59, heure de Paris
   Même règle que le PC (patrimoine.calcul_jour) :
     valeur maintenant − valeur à minuit − argent net placé aujourd'hui.
   À minuit : titre de bourse à sa clôture officielle de la veille s'il a coté
   aujourd'hui (une place fermée garde sa variation jusqu'à minuit), à son cours
   actuel sinon ; crypto et changes, cotés la nuit, à leur cours de minuit.
   =============================================================== */
var FORMAT_PARIS = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Paris', hourCycle: 'h23', year: 'numeric', month: '2-digit',
                                                      day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
function heureParis(t) {        // t : secondes UTC → {jour, h, m, decalage}
  var x = {};
  FORMAT_PARIS.formatToParts(new Date(t * 1000)).forEach(function (p) { x[p.type] = p.value; });
  return { jour: x.year + '-' + x.month + '-' + x.day, h: x.hour, m: x.minute,
           decalage: Date.UTC(+x.year, +x.month - 1, +x.day, +x.hour, +x.minute, +x.second) / 1000 - Math.floor(t) };
}
function minuitParis() {
  var base = Date.parse(heureParis(Date.now() / 1000).jour + 'T00:00:00Z') / 1000;
  return base - heureParis(base - 3600).decalage;
}

/* La cotation date-t-elle d'aujourd'hui, à Paris ? null si l'heure manque. */
function seanceDuJour(heure) {
  if (typeof heure !== 'number') return null;
  return heure >= minuitParis();
}

/* Références de minuit et opérations du jour jointes par le PC : seulement si elles datent d'aujourd'hui. */
function jourDuPc() {
  var J = M.donnees && M.donnees.jour;
  return J && J.minuit === minuitParis() ? J : null;
}
function ventesDuJour() { return (jourDuPc() || {}).soldees || []; }

function barresDe(symbole) {
  var B = M.barresJour, x = B && B.minuit === minuitParis() ? B.series[symbole] : null;
  return x && x.t && x.t.length ? x : null;
}
function coursMinuitBarres(symbole) {      // dernière barre terminée à minuit
  var B = barresDe(symbole), minuit = minuitParis(), p = null;
  if (B) B.t.forEach(function (t, i) { if (t + B.duree <= minuit) p = B.p[i]; });
  return p;
}
function coteLaNuit(l) { return l.categorie === 'Crypto'; }

/* Cours et change d'une ligne, maintenant et à minuit ; null si le cours frais manque. */
function reperesJour(l) {
  if (l.est_especes || l.prix_estime || !M.coursFrais || !M.cotations) return null;
  var c = M.cotations[l.ticker], J = jourDuPc(), f = l.devise === 'GBp' ? 0.01 : 1, paire = changeDe(l.devise);
  if (!c || c.prix == null) return null;
  var passee = seanceDuJour(c.heure) === false, p0 = c.veille;
  if (passee) p0 = c.prix;
  else if (coteLaNuit(l)) p0 = (J && J.cours_minuit && J.cours_minuit[l.ticker]) || coursMinuitBarres(l.ticker) || c.veille;
  var fx = 1, fx0 = 1;
  if (paire) {
    var t = M.cotations[paire];
    if (!t || t.prix == null) return null;
    fx = t.prix * f;
    fx0 = seanceDuJour(t.heure) === false ? fx
      : ((J && J.change_minuit && J.change_minuit[l.devise]) || (coursMinuitBarres(paire) || t.veille || t.prix) * f);
  }
  return { c: c, passee: passee, prix: c.prix, prix0: vide(p0) || !p0 ? null : p0, fx: fx, fx0: fx0, paire: paire, facteur: f };
}

function mouvementsDe(l) {
  var liste = ((jourDuPc() || {}).mouvements || []).filter(function (m) { return m.compte === l.compte && m.ticker === l.ticker; });
  // Dividende détaché aujourd'hui : compté une fois le titre coté sans lui (même règle que
  // patrimoine.mouvements_en_vigueur)
  if (!liste.some(function (m) { return m.detache; })) return liste;
  var R = reperesJour(l), passee = R ? R.passee : seanceDuJour(l.heure_cotation) === false;
  return liste.filter(function (m) { return !m.detache || (!passee && Date.parse(m.instant) <= Date.now()); });
}

/* {euros, base} : base = valeur à minuit + achats du jour (dénominateur du %). null si une donnée manque. */
function calculJour(quantite, prix, fx, prix0, fx0, mouvements) {
  var dq = 0, paye = 0, achats = 0;
  for (var i = 0; i < mouvements.length; i++) {
    if (vide(mouvements[i].paye)) return null;
    dq += mouvements[i].dq; paye += mouvements[i].paye;
    if (mouvements[i].dq > 0) achats += mouvements[i].paye;
  }
  var q0 = quantite - dq;
  if (Math.abs(q0) < 1e-9) q0 = 0;
  if (q0 && !(prix0 && fx0)) return null;
  var v0 = q0 ? q0 * prix0 * fx0 : 0;
  return { euros: (quantite ? quantite * prix * fx : 0) - v0 - paye, base: v0 + achats };
}

/* Barres de 15 minutes : pour la courbe « 1J », et pour le cours de minuit de la crypto et des
   changes quand le PC ne l'a pas donné aujourd'hui. */
async function chargerBarresDuJour() {
  if (M.horsLigne || !M.coursFrais || M.chargementJour) return;
  var minuit = minuitParis(), B = M.barresJour, courbe = (M.ecran === 'accueil' || M.ecran === 'enveloppe') && M.periodeAccueil === '1J';
  if (!B || B.minuit !== minuit) B = M.barresJour = { minuit: minuit, series: {}, le: 0 };
  var J = jourDuPc(), liste = [];
  if (courbe) {
    if (Date.now() - B.le > 240e3) liste = symbolesPositions();
  } else {
    M.donnees.lignes.concat(ventesDuJour()).forEach(function (l) {
      var paire = changeDe(l.devise);
      if (coteLaNuit(l) && !(J && (J.cours_minuit || {})[l.ticker]) && !barresDe(l.ticker)) liste.push(l.ticker);
      if (paire && !(J && (J.change_minuit || {})[l.devise]) && !barresDe(paire)) liste.push(paire);
    });
    liste = liste.filter(function (s, i) { return liste.indexOf(s) === i; });
  }
  if (!liste.length) return;
  M.chargementJour = true; M.erreurJour = null;
  await Promise.all(parPaquets(liste, 20).map(async function (paquet) {
    try {
      var d = await lireWorker('api/jour', paquet);
      Object.keys(d.jour).forEach(function (s) { if (d.jour[s].t) B.series[s] = sansPics(d.jour[s]); });
    } catch (err) { M.erreurJour = err.message; }
  }));
  if (courbe && !M.erreurJour) B.le = Date.now();
  M.chargementJour = false;
  dessiner();
}

/* Barre isolée aberrante (aller-retour de plus de 10 % en un point) : écartée, comme sur le PC. */
function sansPics(B) {
  var garde = B.p.map(function (p, i) {
    var a = B.p[i - 1], z = B.p[i + 1];
    return !(a && z && Math.abs(a / z - 1) < 0.03 && Math.abs(p / a - 1) > 0.1 && Math.abs(p / z - 1) > 0.1);
  });
  return { t: B.t.filter(function (x, i) { return garde[i]; }), p: B.p.filter(function (x, i) { return garde[i]; }), duree: B.duree };
}

/* Variation du jour toutes les 15 minutes depuis minuit : la même règle, appliquée au cours connu
   à chaque instant (dernière barre TERMINÉE). Une opération compte à son heure ; sans heure, à
   l'ouverture du titre. Le dernier point est le chiffre affiché en haut de l'écran. */
function serieDuJour(compte) {
  var minuit = minuitParis(), maintenant = Date.now() / 1000, T = totaux();
  var tetes = compte ? (T.variationCompte[compte] || {}) : { euros: T.variation, pct: T.variationPct };
  if (vide(tetes.euros)) return null;
  var sans = [];
  function lecteur(symbole, avant, apres, quand) {   // cours connu à l'instant t
    var B = symbole ? barresDe(symbole) : null, k = 0, dernier = avant;
    if (symbole && !B && avant !== apres) return function (t) { return t >= quand ? apres : avant; };
    return function (t) {
      while (B && k < B.t.length && B.t[k] + B.duree <= t) { if (B.t[k] + B.duree > minuit) dernier = B.p[k]; k++; }
      return dernier;
    };
  }
  var lignes = [];
  M.donnees.lignes.concat(ventesDuJour()).forEach(function (l) {
    if (l.est_especes || (compte && l.compte !== compte)) return;
    var R = reperesJour(l), mv = mouvementsDe(l);
    if (!R || !calculJour(l.quantite, R.prix, R.fx, R.prix0, R.fx0, mv)) return;
    var B = barresDe(l.ticker);
    if (!B && !R.passee) sans.push(l.ticker);
    var ouverture = B ? (B.t.filter(function (t) { return t >= minuit; })[0] || maintenant) : (R.c.heure || maintenant);
    var q0 = l.quantite - mv.reduce(function (s, m) { return s + m.dq; }, 0);
    if (Math.abs(q0) < 1e-9) q0 = 0;
    lignes.push({ q0: q0, prix0: R.prix0, fx0: R.fx0, facteur: R.facteur,
                  mv: mv.map(function (m) { return { t: m.instant ? Date.parse(m.instant) / 1000 : ouverture, dq: m.dq, paye: m.paye }; }),
                  prix: lecteur(R.passee ? null : l.ticker, R.prix0 || R.prix, R.prix, R.c.heure),
                  fx: R.paire ? lecteur(R.fx === R.fx0 ? null : R.paire, R.fx0 / R.facteur, R.fx / R.facteur, maintenant) : function () { return 1; } });
  });
  if (!lignes.length) return null;
  var temps = [], euros = [], pcts = [];
  for (var t = minuit; t <= maintenant; t += 900) {
    var g = 0, base = 0;
    lignes.forEach(function (x) {
      var q = x.q0, p = x.prix(t), fx = x.fx(t) * x.facteur, v0 = x.q0 ? x.q0 * x.prix0 * x.fx0 : 0, paye = 0;
      base += v0;
      x.mv.forEach(function (m) { if (m.t <= t) { q += m.dq; paye += m.paye; if (m.dq > 0) base += m.paye; } });
      g += (Math.abs(q) > 1e-9 ? q * p * fx : 0) - v0 - paye;
    });
    temps.push(t); euros.push(g); pcts.push(base ? g / base * 100 : null);
  }
  temps.push(maintenant); euros.push(tetes.euros); pcts.push(tetes.pct);
  return { temps: temps, euros: euros, pct: pcts, minuit: minuit, sans: sans };
}

/* Valeur d'une ligne : cours frais si disponible (et son change), sinon l'instantané.
   jour : variation du jour en euros (null si inconnue : jamais une variation d'un autre jour) ;
   varSeance : variation de la dernière séance, montrée dans la liste (grisée si passée) ;
   ouvert : place ouverte en ce moment (inconnu sans cours frais). */
function valeurLigne(l) {
  var R = reperesJour(l);
  if (!R) {
    return { valeur: l.valeur, frais: false, prix: l.prix, passee: seanceDuJour(l.heure_cotation) === false, ouvert: null,
             varSeance: vide(l.variation_derniere_seance_pct) ? l.variation_jour_pct : l.variation_derniere_seance_pct,
             jour: jourDuPc() && !vide(l.variation_jour_eur) ? { euros: l.variation_jour_eur, base: l.base_jour } : null };
  }
  var ref = coteLaNuit(l) && !R.passee ? R.prix0 : R.c.veille;
  return { valeur: l.quantite * R.prix * R.fx, prix: R.prix, frais: true, passee: R.passee, varSeance: ref ? (R.prix / ref - 1) * 100 : null,
           ouvert: R.c.etat ? R.c.etat === 'REGULAR' : null,
           jour: calculJour(l.quantite, R.prix, R.fx, R.prix0, R.fx0, mouvementsDe(l)) };
}

function variationListe(v) {
  return '<span class="var-seance' + (v.passee ? ' passee' : '') + '">' +
    (v.ouvert === null ? '' : '<i class="point-marche' + (v.ouvert ? ' ouvert' : '') + '"></i>') + pilule(v.varSeance) + '</span>';
}

function totaux() {
  var parCompte = {}, jours = {}, total = 0, frais = 0, n = 0, inconnues = [];
  var global = { euros: 0, base: 0, n: 0, titres: {} };
  function compter(compte, j, ticker) {
    var c = jours[compte] || (jours[compte] = { euros: 0, base: 0, n: 0, titres: {} });
    [c, global].forEach(function (x) { x.euros += j.euros; x.base += j.base; x.n++; x.titres[ticker] = (x.titres[ticker] || 0) + j.euros; });
  }
  M.donnees.lignes.forEach(function (l) {
    var v = valeurLigne(l);
    if (vide(v.valeur)) return;
    total += v.valeur; n++;
    if (v.frais) frais++;
    parCompte[l.compte] = (parCompte[l.compte] || 0) + v.valeur;
    if (v.jour) compter(l.compte, v.jour, l.ticker);
    else if (!l.est_especes && !l.prix_estime) inconnues.push(l.ticker);
  });
  ventesDuJour().forEach(function (l) {        // entièrement vendu aujourd'hui : sa journée compte
    var R = reperesJour(l), j = R ? calculJour(0, null, null, R.prix0, R.fx0, mouvementsDe(l))
      : (vide(l.variation_jour_eur) ? null : { euros: l.variation_jour_eur, base: l.base_jour || 0 });
    if (j) compter(l.compte, j, l.ticker); else inconnues.push(l.ticker);
  });
  function resume(x) {
    if (!x || !x.n) return { euros: null, pct: null };
    // Mouvement moyen des titres : même règle que patrimoine.mouvement_moyen
    var hausses = 0, baisses = 0;
    Object.keys(x.titres).forEach(function (t) { if (x.titres[t] > 0) hausses += x.titres[t]; else baisses -= x.titres[t]; });
    return { euros: x.euros, pct: x.base ? x.euros / x.base * 100 : null,
             mouvement: x.base ? (hausses + baisses) / x.base * 100 : null, hausses: hausses, baisses: baisses };
  }
  var variationCompte = {}, G = resume(global);
  Object.keys(jours).forEach(function (c) { variationCompte[c] = resume(jours[c]); });
  return { total: total, parCompte: parCompte, variationCompte: variationCompte, variation: G.euros, variationPct: G.pct, jour: G,
           inconnues: inconnues, frais: frais, lignes: n };
}

/* Capital presque immobile : journée calme, ou variations qui se compensent ? */
function ligneMouvement(V) {
  if (!V || vide(V.mouvement)) return '';
  return '<p class="petit mouvement">Mouvement moyen des titres : <b>' + nb(V.mouvement, 2) + ' %</b>' +
    (V.mouvement < 0.005 || vide(V.pct) ? '' : ' · compensé à ' + nb(Math.max(0, 1 - Math.abs(V.pct) / V.mouvement) * 100, 0) + ' %') +
    '<br>Hausses <span class="positif">+' + nb(V.hausses, 2) + ' €</span> · baisses <span class="negatif">' + (V.baisses >= 0.005 ? '−' : '') + nb(V.baisses, 2) + ' €</span></p>';
}

/* ===============================================================
   4. Écrans
   =============================================================== */

function dessiner() {
  var D = M.donnees;
  var genere = new Date(D.genere_le);
  q('#fraicheur').innerHTML = 'Analyse du ' + e(genere.toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })) +
    (M.copieLocale ? ' (copie du téléphone, mise à jour…)' : '') +
    ' · ' + (M.coursFrais ? 'cours différés de ' + e(M.horodatageCours.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }))
                          : (M.horsLigne ? 'hors ligne' : 'cours de l\'analyse'));
  var ongletActif = M.ecran === 'enveloppe' ? 'accueil' : M.ecran;
  qq('#navigation button').forEach(function (b) { b.classList.toggle('actif', b.dataset.ecran === ongletActif); });
  var h = ({ accueil: ecranAccueil, repartition: ecranRepartition, positions: ecranPositions, transparence: ecranTransparence,
             listes: ecranListes, societes: ecranSocietes, enveloppe: ecranEnveloppe })[M.ecran]();
  q('#contenu').innerHTML = h;
  brancherEcran();
}

function bandeauFraicheur() {
  if (M.coursFrais) return '';
  return '<div class="carte avert petit">' + (M.horsLigne ? 'Hors ligne : dernière copie gardée sur ce téléphone. ' :
    'Cours frais indisponibles' + (M.erreurCours ? ' : ' + e(M.erreurCours) : '') + '. ') +
    'Valeurs au cours de l\'analyse du PC (' + e(new Date(M.donnees.genere_le).toLocaleString('fr-FR')) + ').</div>';
}

var PERIODES_COURBE = [['1J', 1], ['1S', 7], ['1M', 31], ['6M', 183], ['1A', 365], ['MAX', null]];

/* 1J : calculée en direct (variation depuis minuit, toutes les 15 min) ; 1S : si le PC l'a jointe à l'instantané. */
function periodesCourbe(D, sansFines) {
  var F = (D && D.historiques_fins) || {};
  return PERIODES_COURBE.filter(function (p) {
    return p[0] !== '1S' || (!sansFines && F[p[0]] && F[p[0]].disponible);
  });
}
var COULEURS_CLASSES = ['#2bc4f0', '#2fd08a', '#a98ce0', '#f0a64a', '#5c6984', '#f25c66'];

/* Fenêtre de l'historique du capital (calculé par le PC) sur la période choisie. */
function fenetreHistorique(H, cle) {
  var n = H.dates.length, debut = 0, jours = (PERIODES_COURBE.filter(function (p) { return p[0] === cle; })[0] || [])[1];
  if (H.intrajour && H.finesse === cle && H.debut_fenetre) {
    while (debut < n - 1 && H.dates[debut] < H.debut_fenetre) debut++;
  } else if (jours) {
    var seuil = new Date(new Date(H.dates[n - 1]).getTime() - jours * 864e5).toISOString().slice(0, 10);
    while (debut < n - 1 && H.dates[debut] < seuil) debut++;
  }
  while (debut < n - 1 && H.total[debut] == null) debut++;
  // Vrais versements (dépôts − retraits) et valeur espèces comprises, si le PC les fournit :
  // vendre un titre pour en acheter un autre n'est pas un apport. Le TWR (indice) ne change pas.
  var total = H.total, apports = H.apports;
  if (H.versements && H.especes) {
    var dernier = function (t, i) { return t[Math.min(i, t.length - 1)] || 0; };
    var dus = H.a_recevoir && H.a_recevoir.length ? H.a_recevoir : [0];   // dividendes détachés, pas encore encaissés
    total = H.total.map(function (v, i) { return v == null ? null : v + dernier(H.especes, i) + dernier(dus, i); });
    apports = H.dates.map(function (d, i) { return dernier(H.versements, i); });
  }
  // Référence : la veille de la fenêtre ; au tout début, « rien d'investi » (0, 0, base 100)
  var base = { valeur: 0, apports: 0, indice: 100 };
  if (debut > 0 && H.total[debut - 1] != null) {
    base = { valeur: total[debut - 1], apports: apports[debut - 1], indice: H.indice ? H.indice[debut - 1] : null };
  }
  return { dates: H.dates.slice(debut), total: total.slice(debut), apports: apports.slice(debut),
           indice: H.indice ? H.indice.slice(debut) : null, base: base, versementsReels: !!(H.versements && H.especes) };
}

/* 1S (toutes les 2 h), 1M (3 points par jour) : courbes calculées
   par le PC, si l'instantané les a ; sinon les clôtures quotidiennes. */
function courbeDeLaPeriode(D, per) {
  var I = per === '1M' ? D.historique_intrajour : ((D.historiques_fins || {})[per]);
  return I && I.disponible && I.dates && I.dates.length > 2 ? I : D.historique;
}

/* Instant intra-journalier (« 2026-11-12T15:45Z ») : jour et heure locale. */
function libelleDate(d) {
  d = String(d);
  if (d.indexOf('T') < 0) return d;
  var t = new Date(d);      // jour ET heure locaux
  return String(t.getDate()).padStart(2, '0') + '/' + String(t.getMonth() + 1).padStart(2, '0') + ' ' +
    String(t.getHours()).padStart(2, '0') + 'h' + String(t.getMinutes()).padStart(2, '0');
}

/* Dernier point = valeur affichée en haut de l'écran (cours frais) : un seul instant de prix. */
function historiqueAligne(H, valeur) {
  if (!H || !H.disponible || vide(valeur)) return H;
  if (H.intrajour) {
    // Courbe a plusieurs points par jour : le cours du moment devient un point de plus
    var maintenant = new Date().toISOString().slice(0, 16) + 'Z', k = H.dates.length;
    var B = { dates: H.dates.slice(), total: H.total.slice(), apports: H.apports.slice(), indice: H.indice ? H.indice.slice() : null };
    if (maintenant > B.dates[k - 1]) {
      B.dates.push(maintenant); B.total.push(valeur); B.apports.push(B.apports[k - 1]);
      if (B.indice) B.indice.push(B.indice[k - 1] != null && B.total[k - 1] > 1e-9 ? B.indice[k - 1] * valeur / B.total[k - 1] : null);
    }
    return Object.assign({}, H, B);
  }
  var jour = new Date().toISOString().slice(0, 10), n = H.dates.length;
  if (H.dates[n - 1] > jour) return H;
  var A = { dates: H.dates.slice(), total: H.total.slice(), apports: H.apports.slice(), indice: H.indice ? H.indice.slice() : null,
            apports_indice: (H.apports_indice || H.apports).slice() };
  if (A.dates[n - 1] < jour) {
    A.apports_indice.push(A.apports_indice[n - 1]);
    A.dates.push(jour); A.total.push(A.total[n - 1]); A.apports.push(A.apports[n - 1]);
    if (A.indice) A.indice.push(A.indice[n - 1]);
    n++;
  }
  A.total[n - 1] = valeur;
  if (A.indice && n > 1 && A.indice[n - 2] != null && A.total[n - 2] > 1e-9) {
    A.indice[n - 1] = A.indice[n - 2] * (valeur - (A.apports_indice[n - 1] - A.apports_indice[n - 2])) / A.total[n - 2];
  }
  return Object.assign({}, H, A);
}

/* Performance pure (TWR, calculée par le PC), base 100 au début de la fenêtre. */
function base100(F) {
  if (!F.indice) return null;
  var ref = F.base && F.base.indice != null ? F.base.indice : null;
  for (var i = 0; i < F.indice.length && ref == null; i++) ref = F.indice[i];
  if (!ref) return null;
  return F.indice.map(function (v) { return v == null ? null : v / ref * 100; });
}

var VUES_COURBE = [['valeur', 'Valeur'], ['base100', 'Base 100'], ['gain', 'Gain €']];

/* Indice de référence de la base 100 (mêmes ETF que le PC, clôtures ajustées jointes à
   l'instantané). Choix gardé sur le téléphone ; MSCI World par défaut, comme sur le PC. */
function referenceChoisie() {
  var R = (M.donnees && M.donnees.references) || [], t = lireLocal('referenceCapital');
  if (t === 'aucune') return null;
  return R.filter(function (r) { return r.ticker === (t || 'IWDA.AS'); })[0] || R[0] || null;
}

/* Série de référence sur les dates de la fenêtre, base 100 à la même origine que le capital :
   dernière clôture connue à chaque date (rien d'inventé entre deux séances). */
function referenceBase100(F, R) {
  if (!R || !R.dates || R.dates.length < 2) return null;
  var j = 0, n = R.dates.length;
  function cours(jour) {   // dernière clôture <= jour
    while (j + 1 < n && R.dates[j + 1] <= jour) j++;
    return R.dates[j] <= jour ? R.prix[j] : null;
  }
  // Origine : clôture de la veille du début de la fenêtre (comme base.indice), sinon le premier jour
  var premier = String(F.dates[0]).slice(0, 10), k = 0;
  while (k + 1 < n && R.dates[k + 1] < premier) k++;
  var origine = R.dates[k] < premier ? R.prix[k] : null;
  var serie = F.dates.map(function (d) { return cours(String(d).slice(0, 10)); });
  if (origine == null) origine = serie.filter(function (x) { return x != null; })[0];
  if (!origine) return null;
  return serie.map(function (x) { return x == null ? null : x / origine * 100; });
}

/* Réglages du graphique (menu ⚙ de l'en-tête), gardés sur le téléphone. Première ouverture : base 100. */
var COULEURS_REFERENCE = [['orange', 'var(--orange)', 'Orange'], ['violet', '#A98CE0', 'Violet'], ['rose', '#E879B9', 'Rose'],
                          ['bleu', '#5B8DEF', 'Bleu'], ['gris', 'var(--doux)', 'Gris']];
function reglagesCourbe() {
  return { vue: M.vueCourbe || lireLocal('vueCourbe') || 'base100',
           refCouleur: lireLocal('refCouleur') || 'orange', refTrait: lireLocal('refTrait') || 'pointille',
           capStyle: lireLocal('capStyle') || 'rempli', capTrait: lireLocal('capTrait') || 'continu' };
}
function couleurReference(cle) {
  return (COULEURS_REFERENCE.filter(function (c) { return c[0] === cle; })[0] || COULEURS_REFERENCE[0])[1];
}

function courbe(H, cle, vue) {
  var F = fenetreHistorique(H, cle || '1A'), v = F.total, app = F.apports, ref = null, Ref = null, Rg = reglagesCourbe();
  if (vue === 'base100') {
    v = base100(F);
    if (!v) return '<p class="petit">Base 100 disponible après la prochaine synchronisation du PC.</p>';
    app = [];
    Ref = referenceChoisie();
    ref = referenceBase100(F, Ref);
  } else if (vue === 'gain') {
    var g0 = F.base.valeur - F.base.apports;
    v = F.total.map(function (x, i) { return x == null ? null : x - F.apports[i] - g0; });
    app = [];
  }
  var vals = v.filter(function (x) { return x != null; });
  if (vals.length < 2) return '<p class="petit">Pas assez d\'historique sur cette période.</p>';
  var tout = vals.concat(app).concat(ref ? ref.filter(function (x) { return x != null; }) : []), min = Math.min.apply(null, tout), max = Math.max.apply(null, tout), etendue = (max - min) || 1;
  function pts(serie) {
    return serie.map(function (x, i) { return x == null ? null : (i / (serie.length - 1) * 300).toFixed(1) + ',' + (95 - (x - min) / etendue * 88).toFixed(1); })
      .filter(Boolean);
  }
  var p = pts(v), couleurRef = couleurReference(Rg.refCouleur);
  // Données de la courbe affichée, pour l'étiquette au doigt (lireCourbe)
  COURBE_LUE = { dates: F.dates, v: v, app: app, ref: ref, vue: vue, min: min, etendue: etendue };
  var dernier = v[v.length - 1], h = '<div class="valeur-vue">' + (vue === 'base100'
      ? '<b class="' + (dernier >= 100 ? 'positif' : 'negatif') + '">' + nb(dernier, 2) + '</b> <span class="petit">' + sgn(dernier - 100, 2, ' %') + ' (TWR)</span>'
      : (vue === 'gain' ? '<b class="' + (dernier >= 0 ? 'positif' : 'negatif') + '">' + sgn(dernier, 2, ' €') + '</b> <span class="petit">hors apports</span>'
                       : '<b>' + nb(dernier, 2) + ' €</b>')) + '</div>';
  h += '<div class="boite-courbe"><svg class="courbe" viewBox="0 0 300 100" preserveAspectRatio="none" role="img" aria-label="Évolution du capital">' +
    (Rg.capStyle === 'rempli' ? '<path d="M0,100 L' + p.join(' L') + ' L300,100 Z" fill="var(--cyan)" fill-opacity=".10"/>' : '') +
    (ref ? '<polyline class="courbe-reference" points="' + pts(ref).join(' ') + '" fill="none" stroke="' + couleurRef + '" stroke-width="1.8"' +
      (Rg.refTrait === 'pointille' ? ' stroke-dasharray="5 4"' : '') + ' vector-effect="non-scaling-stroke"/>' : '') +
    (app.length ? '<polyline points="' + pts(app).join(' ') + '" fill="none" stroke="currentColor" stroke-opacity=".35" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>' : '') +
    '<polyline class="courbe-capital" points="' + p.join(' ') + '" fill="none" stroke="var(--cyan)" stroke-width="2"' +
      (Rg.capTrait === 'pointille' ? ' stroke-dasharray="6 4"' : '') + ' vector-effect="non-scaling-stroke"/></svg>' +
    '<span class="point-courbe" hidden></span><div class="bulle-courbe" hidden></div></div>';
  // Sous le graphique : seulement l'indice choisi (base 100) ou les versements (valeur)
  if (ref && Ref) {
    h += '<p class="legende-courbe"><i style="border-top:2px ' + (Rg.refTrait === 'pointille' ? 'dashed' : 'solid') + ' ' + couleurRef + '"></i>' +
      e(Ref.libelle.replace(/ \(.*\)$/, '')) + ' · dividendes réinvestis' +
      (ref[ref.length - 1] != null ? ' <b>' + nb(ref[ref.length - 1], 2) + '</b>' : '') + '</p>';
  } else if (app.length) {
    h += '<p class="legende-courbe"><i style="border-top:2px dashed var(--faible)"></i>' + (F.versementsReels ? 'versements nets' : 'apports nets') + '</p>';
  }
  return h;
}

/* « 1J » : variation du jour depuis minuit (Paris), un point toutes les 15 minutes, sur l'axe
   fixe 0 h → 24 h. En euros ou en % (bouton), même calcul et même dernier point que l'en-tête. */
function courbeJour(compte) {
  var S = serieDuJour(compte), enPct = lireLocal('uniteJour') === 'pct';
  if (!S) {
    return '<p class="petit">' + (M.horsLigne || !M.coursFrais ? 'Courbe du jour indisponible sans cours frais.' : 'Aucune variation connue aujourd\'hui.') + '</p>';
  }
  var v = enPct ? S.pct : S.euros, vals = v.filter(function (x) { return x != null; }).concat([0]);
  var min = Math.min.apply(null, vals), max = Math.max.apply(null, vals), etendue = (max - min) || 1;
  var fractions = S.temps.map(function (t) { return Math.min(1, (t - S.minuit) / 86400); });
  function y(x) { return (95 - (x - min) / etendue * 88).toFixed(1); }
  var p = v.map(function (x, i) { return x == null ? null : (fractions[i] * 300).toFixed(1) + ',' + y(x); }).filter(Boolean);
  var dernier = v[v.length - 1], couleur = dernier >= 0 ? 'var(--vert)' : 'var(--rouge)', x1 = (fractions[fractions.length - 1] * 300).toFixed(1);
  COURBE_LUE = { fractions: fractions, temps: S.temps, v: v, autre: enPct ? S.euros : S.pct, enPct: enPct, vue: 'jour', min: min, etendue: etendue };
  return '<div class="valeur-vue"><b class="' + (dernier >= 0 ? 'positif' : 'negatif') + '">' + sgn(dernier, 2, enPct ? ' %' : ' €') + '</b> <span class="petit">depuis minuit</span>' +
      '<span class="onglets puces unite-jour"><button data-unite-jour="eur"' + (enPct ? '' : ' class="actif"') + '>€</button><button data-unite-jour="pct"' + (enPct ? ' class="actif"' : '') + '>%</button></span></div>' +
    '<div class="boite-courbe"><svg class="courbe" viewBox="0 0 300 100" preserveAspectRatio="none" role="img" aria-label="Variation du jour, toutes les 15 minutes">' +
    '<path d="M0,' + y(0) + ' L' + p.join(' L') + ' L' + x1 + ',' + y(0) + ' Z" fill="' + couleur + '" fill-opacity=".12"/>' +
    '<line x1="0" x2="300" y1="' + y(0) + '" y2="' + y(0) + '" stroke="currentColor" stroke-opacity=".35" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>' +
    '<polyline points="' + p.join(' ') + '" fill="none" stroke="' + couleur + '" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>' +
    '<span class="point-courbe" hidden></span><div class="bulle-courbe" hidden></div></div>' +
    '<div class="heures-jour"><span>0 h</span><span>6 h</span><span>12 h</span><span>18 h</span><span>24 h</span></div>' +
    '<p class="petit">Un point toutes les 15 min, heure de Paris. Départ : clôture officielle de la veille ; crypto et devises, cours de minuit. ' +
    'Change compris, achats et ventes du jour neutralisés. Yahoo Finance, cours différés.' +
    (M.chargementJour ? ' Chargement des cours du jour…' : (S.sans.length ? ' Détail de la journée indisponible, compté au dernier cours : ' + e(S.sans.join(', ')) + '.' : '')) + '</p>';
}

/* Total partiel : dit quels titres manquent au lieu de les compter pour zéro en silence. */
function noteInconnues(T) {
  return T.inconnues.length ? '<p class="petit texte-orange">Variation du jour sans ' + e(T.inconnues.join(', ')) + ' : cours frais indisponible.</p>' : '';
}

/* Gain de la période (variation − apports), comme sur le PC. */
function gainPeriode(H, cle) {
  var F = fenetreHistorique(H, cle), n = F.total.length;
  if (n < 2 || F.total[0] == null) return null;
  var apports = F.apports[n - 1] - F.base.apports, gain = F.total[n - 1] - F.base.valeur - apports;
  var B = base100(F);
  // Capital engagé : valeur à la veille de la période + apports nets de la période
  var engage = F.base.valeur + apports;
  return { gain: gain, engage: engage, ratio: engage > 1e-9 ? gain / engage * 100 : null,
           depuisDebut: F.base.valeur === 0 && F.base.apports === 0,
           twr: B && B[B.length - 1] != null ? B[B.length - 1] - 100 : null, depuis: F.dates[0] };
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
      '" fill="none" stroke="' + x.couleur + '" stroke-width="14"/>';
  });
  return '<svg class="donut" viewBox="0 0 100 100" role="img" aria-label="Répartition par classe d\'actifs">' + h + '</svg>';
}

function ecranAccueil() {
  var D = M.donnees, T = totaux(), P = D.patrimoine, per = M.periodeAccueil || '1A';
  if (!periodesCourbe(D).some(function (p) { return p[0] === per; })) per = '1M';
  var jour = per === '1J', H = jour ? null : historiqueAligne(courbeDeLaPeriode(D, per), T.total);
  var h = bandeauFraicheur();
  // 1. Valeur totale, variation du jour, courbe
  h += '<div class="carte"><div class="titre-section"><span class="libelle-kpi">Valeur totale</span>' +
    '<span class="petit">' + T.frais + '/' + T.lignes + ' au cours frais</span></div>' +
    '<div class="montant">' + eur(T.total) + '</div>' + pastilleVar(T.variationPct, T.variation, true) + '<span class="petit"> aujourd\'hui</span>' + noteInconnues(T) + ligneMouvement(T.jour);
  if (jour || (H && H.disponible)) {
    var vue = reglagesCourbe().vue;
    h += '<div class="barre-courbe"><div class="onglets puces periodes">' + periodesCourbe(D).map(function (p) {
      return '<button data-periode-accueil="' + p[0] + '"' + (p[0] === per ? ' class="actif"' : '') + '>' + p[0] + '</button>'; }).join('') + '</div>' +
      '<span class="etiquette-vue">' + (jour ? 'Variation' : e((VUES_COURBE.filter(function (x) { return x[0] === vue; })[0] || ['', ''])[1])) + '</span>' +
      boutonCourbe() + '</div>' + enveloppeCourbe(jour ? courbeJour(null) : courbe(H, per, vue));
  }
  h += '</div>';
  // 2. Performance de la période et gains latents (recalculés au cours frais)
  var G = jour ? (vide(T.variation) ? null : { gain: T.variation, twr: T.variationPct, ratio: T.variationPct })
    : (H && H.disponible ? gainPeriode(H, per) : null);
  var pv = 0, cout = 0, n = 0;
  D.lignes.forEach(function (l) {
    if (l.est_especes || vide(l.pv_latente) || vide(l.valeur)) return;
    var c = l.valeur - l.pv_latente, v = valeurLigne(l).valeur;
    if (vide(v)) return;
    pv += v - c; cout += c; n++;
  });
  h += '<div class="grille">' +
    '<div class="tuile"><span class="libelle-kpi">Performance (TWR) ' + e(per) + '</span><b class="' + (G && G.twr < 0 ? 'negatif' : 'positif') + '">' +
      (G && !vide(G.twr) ? (G.twr > 0 ? '+' : '') + nb(G.twr, 2) + ' %' : '<span class="nd">n.d.</span>') + '</b>' +
      '<span class="petit">' + (G ? sgn(G.gain, 2, ' €') + ' sur la période' +
        '<br>Gain / capital engagé ' + sgn(G.ratio) : 'historique indisponible') + '</span></div>' +
    '<div class="tuile"><span class="libelle-kpi">Gains latents</span><b class="' + (pv < 0 ? 'negatif' : 'positif') + '">' +
      (n ? (pv > 0 ? '+' : '') + nb(pv, 2) + ' €' : '<span class="nd">n.d.</span>') + '</b>' +
      '<span class="petit">' + (cout ? sgn(pv / cout * 100) + ' sur ' + nb(cout, 0) + ' € investis' : 'prix de revient inconnus') + '</span></div></div>';
  // 3. Enveloppes
  var env = P.enveloppes.filter(function (x) { return x.nombre_lignes; });
  h += '<div class="carte compacte"><div class="titre-section"><h2>Enveloppes</h2><span class="petit">aujourd\'hui</span></div><ul class="lignes">' +
    env.map(function (x) {
      var v = T.variationCompte[x.code] || {};
      return '<li><button class="ligne-actif sans-courbe" data-enveloppe="' + e(x.code) + '">' + pastilleEnveloppe(x) +
        '<span class="ident"><span class="nom">' + e(x.code) + '</span><span class="tick">' + (x.courtier_nom ? e(x.courtier_nom) + ' · ' : '') + eur(T.parCompte[x.code], 2) + ' · ' +
        pct(T.total ? (T.parCompte[x.code] || 0) / T.total * 100 : null) + ' du total</span></span>' +
        '<span class="cours">' + pilule(v.pct) + '<span class="hs ' + (vide(v.euros) ? '' : (v.euros >= 0 ? 'positif' : 'negatif')) + '">' +
        (vide(v.euros) ? '' : (v.euros > 0 ? '+' : '') + nb(v.euros, 2) + ' €') + '</span></span></button></li>';
    }).join('') + '</ul></div>';
  // 4. Positions : toutes, ou celles d'une enveloppe (même choix que l'onglet Positions)
  var S = positionsChoisies(T);
  h += '<div class="titre-section"><h2>Positions</h2><span class="petit">' + S.lignes.length + ' ligne(s)</span></div>' + choixEnveloppe(S) +
    blocLignes(S.lignes, S.total, S.choix === 'TOUS' ? 'le capital' : 'l\'enveloppe');
  // 5. Répartition : écran dédié (deuxième onglet)
  h += '<p class="petit">Analyse lourde (transparence, ratios) du ' + e(new Date(D.genere_le).toLocaleString('fr-FR')) +
    ' : dernière synchronisation du PC.' + (P.exclus && P.exclus.length ? ' Hors calculs : ' + P.exclus.map(function (x) { return e(x.nom); }).join(', ') + '.' : '') + '</p>';
  return h;
}

/* Répartition (comme l'onglet « Répartition » du tableau de bord du PC) : par classe, par
   enveloppe (valeurs recalculées au cours frais), par devise, par pays (calcul du PC), et
   les 10 premières lignes. */
function blocDonut(titre, parts) {
  if (!parts.length) return '';
  return '<h3>' + titre + '</h3><div class="repartition">' + donut(parts) + '<div class="legende">' + parts.map(function (x) {
    return '<div><i style="background:' + x.couleur + '"></i><span>' + e(x.nom) + '</span><b>' + nb(x.poids, 1) + ' %</b></div>'; }).join('') + '</div></div>';
}

function ecranRepartition() {
  var D = M.donnees, P = D.patrimoine, T = totaux();
  var h = bandeauFraicheur() + '<div class="tete-ecran"><h2>Répartition</h2></div>';
  var classes = (P.repartition_classes || []).filter(function (r) { return r.poids; }).map(function (r, i) {
    return { nom: r.nom, poids: r.poids, couleur: COULEURS_CLASSES[i % COULEURS_CLASSES.length] }; });
  var envs = Object.keys(T.parCompte).filter(function (c) { return T.parCompte[c] > 0; })
    .sort(function (a, b) { return T.parCompte[b] - T.parCompte[a]; })
    .map(function (c, i) { return { nom: c, poids: T.total ? T.parCompte[c] / T.total * 100 : 0, couleur: COULEURS_CLASSES[(i + 1) % COULEURS_CLASSES.length] }; });
  h += '<div class="carte">' + blocDonut('Par classe d\'actifs', classes) + blocDonut('Par enveloppe', envs) +
    ((P.repartition_devises || []).length ? '<h3>Par devise de cotation</h3>' + barres(P.repartition_devises) : '') + '</div>';
  var R = D.pays;
  if (R && R.pays && R.pays.length) {
    var autres = Object.keys(R.autre || {}).map(function (k) { return { nom: k, poids: R.autre[k].poids }; })
      .concat(Object.keys(R.non_identifie || {}).map(function (k) { return { nom: 'Non identifié (' + k + ')', poids: R.non_identifie[k].poids }; }));
    h += '<div class="carte"><div class="titre-section"><h2>Par pays</h2><span class="petit">sièges des sociétés, fonds ouverts</span></div>' +
      barres(R.pays.slice(0, 12).map(function (p) { return { nom: p.nom, poids: p.poids }; })) +
      (R.pays.length > 12 ? '<p class="petit">+ ' + (R.pays.length - 12) + ' autres pays</p>' : '') +
      (autres.length ? '<h3>Hors pays</h3>' + barres(autres) : '') +
      '<p class="petit">Calcul du PC' + (R.calcule_le ? ' du ' + e(R.calcule_le) : '') + '.</p></div>';
  } else {
    h += '<div class="carte petit">Répartition par pays disponible après la prochaine synchronisation du PC.</div>';
  }
  var top = D.lignes.filter(function (l) { return !l.est_especes; })
    .map(function (l) { return { l: l, v: valeurLigne(l).valeur }; })
    .filter(function (x) { return !vide(x.v); })
    .sort(function (a, b) { return b.v - a.v; }).slice(0, 10);
  if (top.length) {
    h += '<div class="carte compacte"><div class="titre-section"><h2>10 premières lignes</h2><span class="petit">poids dans le capital</span></div><ul class="lignes">' +
      top.map(function (x) {
        return '<li><div class="ligne-actif sans-courbe" role="button" tabindex="0" data-ouvrir="' + e(x.l.ticker) + '" data-nom="' + e(x.l.nom) + '">' +
          monogramme(x.l.ticker) + '<span class="ident"><span class="nom">' + e(x.l.nom) + '</span><span class="tick">' + e(x.l.compte) + ' · ' + eur(x.v, 0) + '</span></span>' +
          '<span class="cours">' + pct(T.total ? x.v / T.total * 100 : null) + '</span></div></li>';
      }).join('') + '</ul></div>';
  }
  return h;
}

/* Lignes de l'enveloppe choisie (ou toutes), des plus grosses aux plus petites. */
function positionsChoisies(T) {
  var D = M.donnees, comptes = D.patrimoine.enveloppes.filter(function (x) { return x.nombre_lignes; });
  var choix = M.envPositions && comptes.some(function (c) { return c.code === M.envPositions; }) ? M.envPositions : 'TOUS';
  return { comptes: comptes, choix: choix, total: choix === 'TOUS' ? T.total : (T.parCompte[choix] || 0),
           lignes: D.lignes.filter(function (l) { return choix === 'TOUS' || l.compte === choix; })
             .map(function (l) { return { l: l, v: valeurLigne(l) }; })
             .sort(function (a, b) { return (b.v.valeur || 0) - (a.v.valeur || 0); }) };
}
function choixEnveloppe(S) {
  return '<div class="onglets" role="tablist">' + [{ code: 'TOUS', lib: 'Tous' }].concat(S.comptes.map(function (c) { return { code: c.code, lib: c.code }; })).map(function (c) {
    return '<button role="tab" aria-selected="' + (c.code === S.choix) + '" data-env="' + e(c.code) + '"' + (c.code === S.choix ? ' class="actif"' : '') + '>' + e(c.lib) + '</button>';
  }).join('') + '</div>';
}

function ecranPositions() {
  var T = totaux(), S = positionsChoisies(T), choix = S.choix;
  var V = choix === 'TOUS' ? T.jour : (T.variationCompte[choix] || {});
  var h = bandeauFraicheur() + '<div class="tete-ecran"><h2>Positions</h2></div>' + choixEnveloppe(S);
  h += '<div class="carte"><span class="libelle-kpi">' + (choix === 'TOUS' ? 'Toutes les enveloppes' : e(choix)) + '</span>' +
    '<div class="montant">' + eur(S.total) + '</div>' + pastilleVar(V.pct, V.euros, false) + '<span class="petit"> aujourd\'hui · ' + S.lignes.length + ' ligne(s)</span>' +
    ligneMouvement(V) + '</div>';
  return h + blocLignes(S.lignes, S.total, choix === 'TOUS' ? 'le capital' : 'l\'enveloppe');
}

/* Liste des lignes (positions, page d'une enveloppe) : valeur au cours frais, poids, +/- depuis PRU. */
function blocLignes(lignes, total, poidsDans) {
  var h = '';
  h += '<div class="carte compacte"><ul class="lignes">' + lignes.map(function (x) {
    var l = x.l, v = x.v, poids = total && !vide(v.valeur) ? v.valeur / total * 100 : null;
    var pvPct = !vide(l.pv_latente) && !vide(l.valeur) && l.valeur - l.pv_latente
      ? ((v.valeur - (l.valeur - l.pv_latente)) / (l.valeur - l.pv_latente)) * 100 : null;
    return '<li><div class="ligne-actif sans-courbe"' + (l.est_especes ? '' : ' role="button" tabindex="0" data-ouvrir="' + e(l.ticker) + '" data-nom="' + e(l.nom) + '"') + '>' +
      (l.est_especes ? '<span class="monogramme" style="background:var(--faible)">€</span>' : monogramme(l.ticker)) +
      '<span class="ident"><span class="nom">' + e(l.nom) + '</span>' +
      '<span class="tick">' + eur(v.valeur) + ' · ' + pct(poids) + (vide(pvPct) ? '' : ' · <span class="' + (pvPct >= 0 ? 'positif' : 'negatif') + '">' + (pvPct > 0 ? '+' : '') + nb(pvPct, 1) + ' %</span>') + '</span></span>' +
      '<span class="cours">' + (l.est_especes ? '' : prixCourt(v.prix) + (v.frais || vide(v.prix) ? '' : '*') + variationListe(v)) + '</span></div></li>';
  }).join('') + '</ul><p class="note-liste">Poids dans ' + poidsDans +
    '. En couleur à côté : gain depuis votre prix d\'achat (PRU). À droite, dernière séance : point vert, place ouverte ; grisée, séance passée (non comptée aujourd\'hui). * cours de l\'analyse du PC.</p></div>';
  return h;
}

/* Page d'une enveloppe (depuis l'accueil) : sa courbe, comme celle du capital, puis ses
   positions. Séries de l'enveloppe calculées par le PC (valeur des titres, espèces,
   versements, rendements quotidiens) ; seul le dernier point suit les cours frais. */
function historiqueEnveloppe(D, code) {
  var H = D.historique;
  if (!H || !H.disponible || !H.par_compte || !H.par_compte[code]) return null;
  var V = H.variations, rendements = V && V.comptes && V.comptes[code] ? V.comptes[code].pct : null;
  var parDate = {};
  if (rendements) V.dates.forEach(function (d, i) { parDate[d] = rendements[i]; });
  var indice = null;
  if (rendements) {
    var k = null;
    indice = H.dates.map(function (d, i) {
      if (H.par_compte[code][i] == null) { k = null; return null; }
      if (k === null) k = 100;
      var p = parDate[d];
      if (!vide(p)) k *= 1 + p / 100;
      return k;
    });
  }
  return { disponible: true, dates: H.dates, total: H.par_compte[code],
           apports: (H.versements_par_compte || {})[code] || H.dates.map(function () { return 0; }),
           versements: (H.versements_par_compte || {})[code] || null, especes: (H.especes_par_compte || {})[code] || null,
           a_recevoir: (H.a_recevoir_par_compte || {})[code] || null,
           indice: indice };
}

function ecranEnveloppe() {
  var D = M.donnees, T = totaux(), code = M.enveloppe;
  var x = D.patrimoine.enveloppes.filter(function (c) { return c.code === code; })[0];
  var h = '<button class="bouton retour" id="retour-enveloppe">‹ Accueil</button>' +
    '<div class="onglets" role="tablist">' + D.patrimoine.enveloppes.filter(function (c) { return c.nombre_lignes; }).map(function (c) {
      return '<button role="tab" aria-selected="' + (c.code === code) + '" data-enveloppe="' + e(c.code) + '"' + (c.code === code ? ' class="actif"' : '') + '>' + e(c.code) + '</button>';
    }).join('') + '</div>';
  if (!x) return h + '<div class="carte petit">Enveloppe introuvable dans la dernière synchronisation.</div>';
  var total = T.parCompte[code] || 0, V = T.variationCompte[code] || {}, per = M.periodeAccueil || '1A';
  if (per === '1S') per = '1M';        // enveloppe : clôtures quotidiennes, et la journée en direct
  var jour = per === '1J';
  var Hb = historiqueEnveloppe(D, code), H = Hb && !jour ? historiqueAligne(Hb, total) : null;
  h += bandeauFraicheur();
  h += '<div class="carte"><div class="tete-enveloppe">' + pastilleEnveloppe(x) + '<div><h2>' + e(x.nom || x.code) + '</h2>' +
    '<span class="petit">' + (x.courtier_nom ? 'chez ' + e(x.courtier_nom) + ' · ' : '') + pct(T.total ? total / T.total * 100 : null) + ' du capital</span></div></div>' +
    '<div class="montant">' + eur(total) + '</div>' + pastilleVar(V.pct, V.euros, true) + '<span class="petit"> aujourd\'hui</span>' + ligneMouvement(V);
  if (H || jour) {
    var vue = reglagesCourbe().vue;
    h += '<div class="barre-courbe"><div class="onglets puces periodes">' + periodesCourbe(D, true).map(function (p) {
      return '<button data-periode-accueil="' + p[0] + '"' + (p[0] === per ? ' class="actif"' : '') + '>' + p[0] + '</button>'; }).join('') + '</div>' +
      '<span class="etiquette-vue">' + (jour ? 'Variation' : e((VUES_COURBE.filter(function (y) { return y[0] === vue; })[0] || ['', ''])[1])) + '</span>' +
      boutonCourbe() + '</div>' + enveloppeCourbe(jour ? courbeJour(code) : courbe(H, per, vue));
  } else {
    h += '<p class="petit">Courbe de l\'enveloppe disponible après la prochaine synchronisation du PC.</p>';
  }
  h += '</div>';
  // Performance de la période (courbe) et depuis l'ouverture (calcul du PC), plus-values au cours frais
  var G = jour ? (vide(V.euros) ? null : { gain: V.euros, twr: V.pct }) : (H ? gainPeriode(H, per) : null), P = x.performance || {};
  var lignes = D.lignes.filter(function (l) { return l.compte === code; })
    .map(function (l) { return { l: l, v: valeurLigne(l) }; })
    .sort(function (a, b) { return (b.v.valeur || 0) - (a.v.valeur || 0); });
  var pv = 0, cout = 0, n = 0;
  lignes.forEach(function (y) {
    var l = y.l;
    if (l.est_especes || vide(l.pv_latente) || vide(l.valeur) || vide(y.v.valeur)) return;
    var c = l.valeur - l.pv_latente; pv += y.v.valeur - c; cout += c; n++;
  });
  h += '<div class="grille">' +
    '<div class="tuile"><span class="libelle-kpi">Performance (TWR) ' + e(per) + '</span><b class="' + (G && G.twr < 0 ? 'negatif' : 'positif') + '">' +
      (G && !vide(G.twr) ? (G.twr > 0 ? '+' : '') + nb(G.twr, 2) + ' %' : '<span class="nd">n.d.</span>') + '</b>' +
      '<span class="petit">' + (G ? sgn(G.gain, 2, ' €') + ' sur la période' : 'historique indisponible') + '</span></div>' +
    '<div class="tuile"><span class="libelle-kpi">Plus-values latentes</span><b class="' + (pv < 0 ? 'negatif' : 'positif') + '">' +
      (n ? (pv > 0 ? '+' : '') + nb(pv, 2) + ' €' : '<span class="nd">n.d.</span>') + '</b>' +
      '<span class="petit">' + (cout ? sgn(pv / cout * 100) + ' sur ' + nb(cout, 0) + ' € investis' : 'prix de revient inconnus') + '</span></div>' +
    (P.disponible ? '<div class="tuile"><span class="libelle-kpi">Depuis l\'ouverture</span><b class="' + (P.twr < 0 ? 'negatif' : 'positif') + '">' +
      sgn(P.twr, 2, ' %') + '</b><span class="petit">TWR' + (P.depuis ? ' depuis le ' + e(new Date(P.depuis + 'T12:00:00').toLocaleDateString('fr-FR')) : '') + '</span></div>' +
      '<div class="tuile"><span class="libelle-kpi">Rendement annualisé</span><b class="' + (P.xirr_annualise < 0 ? 'negatif' : 'positif') + '">' +
      (vide(P.xirr_annualise) ? '<span class="nd">n.d.</span>' : sgn(P.xirr_annualise, 2, ' %')) + '</b><span class="petit">XIRR (calcul du PC)</span></div>' : '') +
    '</div>';
  h += '<div class="titre-section"><h2>Positions</h2><span class="petit">' + lignes.length + ' ligne(s)</span></div>' + blocLignes(lignes, total, 'l\'enveloppe');
  return h;
}

/* Couleurs des répartitions (secteurs, zones) : mêmes teintes dans les deux thèmes. */
var COULEURS_REPARTITION = ['#12C8DB', '#31CD92', '#A98CE0', '#E0A43C', '#F26470', '#5B8DEF', '#E5804E', '#4DB6A0', '#C77DBA', '#8C9BAD'];

function ecranTransparence() {
  var cles = Object.keys(M.donnees.transparence || {});
  if (!cles.length) return '<div class="tete-ecran"><h2>Transparence</h2></div><div class="carte etat-vide"><b>Pas encore d\'analyse</b>Lancez-en une sur le PC (onglet Transparence), puis synchronisez.</div>';
  var T = M.donnees.transparence[cles[0]];
  var h = '<div class="tete-ecran"><h2>Transparence</h2></div>';
  // 1. En-tête : ce que contient réellement le portefeuille
  h += '<div class="carte transp-tete"><span class="libelle-kpi">Vous détenez en réalité</span>' +
    '<div class="montant">' + nb(T.nombre_titres, 0) + ' <small>sociétés</small></div>' +
    '<p class="petit">à travers vos ' + (T.lignes ? T.lignes.length : 'n.d.') + ' lignes · ' + e(T.perimetre || '') + ' · calculée le ' + e(T.calcule_le) + ' sur le PC</p>' +
    '<div class="grille trois">' +
      '<div class="tuile accent-1"><span class="libelle-kpi">Équivalent</span><b>' + nb(T.equivalent_lignes, 0) + ' lignes</b><span class="petit">même diversification</span></div>' +
      '<div class="tuile accent-2"><span class="libelle-kpi">Couverture</span><b>' + pct(T.couverture, 0) + '</b><span class="petit">du capital détaillé</span></div>' +
      '<div class="tuile accent-3"><span class="libelle-kpi">Hors actions</span><b>' + pct(T.poids_hors_actions, 1) + '</b><span class="petit">crypto, obligations…</span></div></div>';
  // Jauge de concentration : poids des 10 premières expositions
  if (!vide(T.poids_top10)) {
    h += '<div class="jauge-concentration"><div class="titre-section"><span class="libelle-kpi">Concentration</span><b>' + pct(T.poids_top10, 1) + '</b></div>' +
      '<span class="piste"><i style="width:' + Math.min(100, T.poids_top10).toFixed(1) + '%"></i></span>' +
      '<span class="petit">dans les 10 premières sociétés</span></div>';
  }
  h += '</div>';
  // 2. Exposition réelle : logo, barre de poids, lignes qui la portent
  var max = Math.max.apply(null, T.sous_jacents.slice(0, 25).map(function (s) { return s.poids || 0; }).concat([1]));
  h += '<div class="carte compacte"><div class="titre-section"><h2>Exposition réelle</h2><span class="petit">poids dans le capital</span></div><ul class="lignes expositions">' +
    T.sous_jacents.slice(0, 25).map(function (s, i) {
      return '<li><div class="ligne-actif sans-courbe exposition">' + monogramme(s.ticker || s.nom) +
        '<span class="ident"><span class="nom">' + e(nomLisible(s.nom)) + '</span>' +
        '<span class="piste-poids"><i style="width:' + ((s.poids || 0) / max * 100).toFixed(1) + '%;background:' + COULEURS_REPARTITION[i % COULEURS_REPARTITION.length] + '"></i></span>' +
        '<span class="tick">' + e(s.pays || '') + (s.via && s.via.length > 1 ? ' · via ' + s.via.length + ' lignes' : '') + '</span></span>' +
        '<span class="cours"><b>' + pct(s.poids, 2) + '</b></span></div></li>';
    }).join('') + '</ul></div>';
  // 3. Secteurs en anneau, zones en barres colorées
  var secteurs = Object.keys(T.secteurs || {}).map(function (k) { return { nom: k, poids: T.secteurs[k] }; })
    .sort(function (a, b) { return b.poids - a.poids; });
  var grands = secteurs.slice(0, 8), reste = secteurs.slice(8).reduce(function (t, x) { return t + (x.poids || 0); }, 0);
  if (reste > 0.05) grands.push({ nom: 'Autres secteurs', poids: reste });
  grands.forEach(function (x, i) { x.couleur = COULEURS_REPARTITION[i % COULEURS_REPARTITION.length]; });
  var zones = Object.keys(T.zones || {}).map(function (k) { return { nom: k, poids: T.zones[k] }; })
    .sort(function (a, b) { return b.poids - a.poids; }).slice(0, 8)
    .map(function (x, i) { x.couleur = COULEURS_REPARTITION[(i + 3) % COULEURS_REPARTITION.length]; return x; });
  if (grands.length) h += '<div class="carte"><h2>Secteurs</h2>' + blocDonut('', grands).replace('<h3></h3>', '') + '</div>';
  if (zones.length) h += '<div class="carte"><h2>Zones géographiques</h2>' + barres(zones) + '</div>';
  // 4. Sociétés détenues plusieurs fois
  if (T.doublons && T.doublons.length) {
    h += '<div class="carte compacte"><div class="titre-section"><h2>Détenues via plusieurs lignes</h2><span class="petit">' + T.doublons.length + '</span></div>' +
      T.doublons.slice(0, 15).map(function (s) {
        return '<div class="ligne-compacte doublon"><span class="nom">' + e(nomLisible(s.nom)) + '<span class="puces-via">' +
          s.via.map(function (v) { return '<span class="etiq">' + e(v) + '</span>'; }).join('') + '</span></span><span></span>' +
          '<span class="cours">' + pct(s.poids, 2) + '</span></div>';
      }).join('') + '</div>';
  }
  return h;
}

/* « MASTERCARD INC   A » -> « Mastercard Inc A » (noms des fournisseurs d'ETF, souvent en capitales). */
function nomLisible(n) {
  n = String(n || '').replace(/\s+/g, ' ').trim();
  if (n !== n.toUpperCase()) return n;
  return n.toLowerCase().replace(/(^|[\s\-'(&\/])([a-zà-ÿ])/g, function (m, a, b) { return a + b.toUpperCase(); })
    .replace(/\b(Inc|Corp|Plc|Ltd|Sa|Se|Nv|Ag|Co|Asa|Ab|Spa)\b/g, function (m) { return m.length <= 3 && m !== 'Inc' && m !== 'Ltd' ? m.toUpperCase() : m; });
}

function pastilleVar(p, euros, grande) {
  if (vide(p)) return '<span class="pastille-var neutre"><span class="nd">n.d.</span></span>';
  var sens = p > 0 ? 'hausse' : (p < 0 ? 'baisse' : 'neutre');
  return '<span class="pastille-var ' + sens + (grande ? ' grande' : '') + '">' + (p > 0 ? '▲ +' : (p < 0 ? '▼ ' : '')) +
    nb(p, 2) + ' %<small>' + (vide(euros) ? '' : (euros > 0 ? '+' : '') + nb(euros, 2) + ' €') + '</small></span>';
}

function barres(liste) {
  var max = Math.max.apply(null, liste.map(function (r) { return r.poids || 0; }).concat([1]));
  return liste.map(function (r) {
    return '<div class="barre"><span class="nom">' + e(r.nom) + '</span><span class="piste"><i style="width:' + ((r.poids || 0) / max * 100).toFixed(1) +
      '%' + (r.couleur ? ';background:' + r.couleur : '') + '"></i></span><span class="v">' + pct(r.poids) + '</span></div>';
  }).join('');
}

/* Variation du jour : par rapport à la clôture de la veille (regularMarketPreviousClose). */
function variationTitre(t) {
  var c = M.coursFrais && M.cotations && M.cotations[t.ticker];
  if (c && c.prix != null) return { prix: c.prix, pct: c.veille ? (c.prix / c.veille - 1) * 100 : null, frais: true, c: c };
  return { prix: t.prix, pct: t.variation_pct, frais: false, c: null };
}

/* Pré- / après-marché : null quand la place ne les publie pas → n.d. */
function horsSeance(t, cle) {
  var c = M.coursFrais && M.cotations && M.cotations[t.ticker];
  var h = c ? c[cle] : (cle === 'pre' ? t.pre_marche : t.apres_marche);
  if (!h || vide(h.prix)) return '<span class="nd">n.d.</span>';
  return sgn(h.variation_pct);
}

/* ---------------------------------------------------------------
   Écran Watchlists : composants
   --------------------------------------------------------------- */

var TYPES_ACTIF = { EQUITY: 'Actions', ETF: 'ETF', CRYPTOCURRENCY: 'Crypto', MUTUALFUND: 'Fonds', INDEX: 'Indices', FUTURE: 'Matières' };
var ORDRE_TYPES = ['Actions', 'ETF', 'Crypto', 'Fonds', 'Indices', 'Matières', 'Autres'];
var TEINTES = ['#3567c9', '#7a4fc4', '#b8437f', '#c4642f', '#2a8f82', '#4f8a32', '#9a7420', '#56688c'];

function categorie(t) { return t.type ? (TYPES_ACTIF[t.type] || 'Autres') : null; }

/* Monogramme tiré du ticker (couleur stable), et par-dessus le logo de la société quand le PC
   l'a joint à l'instantané (logos.py : images embarquées, aucun site contacté par le téléphone). */
function monogramme(ticker, sansLogo) {
  ticker = String(ticker || '?');
  var base = ticker.replace(/^\^/, '').split(/[.\-=]/)[0] || '?';
  var texte = base.length <= 3 ? base : base.slice(0, 2);
  var h = 0;
  for (var i = 0; i < ticker.length; i++) h = (h * 31 + ticker.charCodeAt(i)) >>> 0;
  var logo = sansLogo ? null : ((M.donnees && M.donnees.logos) || {})[ticker];
  return '<span class="monogramme" aria-hidden="true" style="background:' + TEINTES[h % TEINTES.length] + '">' + e(texte) +
    (logo && /^data:image\//.test(logo) ? '<img src="' + e(logo) + '" alt="">' : '') + '</span>';
}

/* Enveloppe : icône de sa banque ou de son courtier (jointe par le PC), sinon monogramme du code. */
function pastilleEnveloppe(x) {
  var m = monogramme(x.code, true), logo = x.courtier_cle && ((M.donnees && M.donnees.logos) || {})['courtier:' + x.courtier_cle];
  return logo && /^data:image\//.test(logo) ? m.replace(/<\/span>$/, '<img class="logo-courtier" src="' + e(logo) + '" alt=""></span>') : m;
}

/* Mini-graphe : clôtures du dernier mois, calculées par le PC à la synchronisation. */
function miniCourbe(c) {
  if (!c || !c.prix || c.prix.length < 2) return '<span class="mini-courbe" aria-hidden="true"></span>';
  var p = c.prix, min = Math.min.apply(null, p), max = Math.max.apply(null, p), et = (max - min) || 1;
  var pts = p.map(function (x, i) { return (i / (p.length - 1) * 56).toFixed(1) + ',' + (22 - (x - min) / et * 20).toFixed(1); }).join(' ');
  var perf = (p[p.length - 1] / p[0] - 1) * 100;
  return '<svg class="mini-courbe" viewBox="0 0 56 24" role="img" aria-label="1 mois : ' + (perf >= 0 ? '+' : '') + nb(perf, 1) + ' %">' +
    '<title>' + e(c.dates[0] + ' → ' + c.dates[c.dates.length - 1]) + ' : ' + (perf >= 0 ? '+' : '') + perf.toFixed(1).replace('.', ',') + ' %</title>' +
    '<polyline points="' + pts + '" fill="none" stroke="' + (perf >= 0 ? 'var(--vert)' : 'var(--rouge)') + '" stroke-width="1.6" stroke-linejoin="round"/></svg>';
}

/* Pastille de variation compacte (listes). */
function pilule(p) {
  if (vide(p)) return '<span class="var neutre">n.d.</span>';
  p = Number(p.toFixed(2)) || 0;
  var sens = p > 0 ? 'hausse' : (p < 0 ? 'baisse' : 'neutre');
  return '<span class="var ' + sens + '">' + (p > 0 ? '+' : '') + nb(p, 2) + ' %</span>';
}

/* Paire de devises proche de 1 (EUR/USD, EUR/CHF…) : 4 décimales (même règle que le PC). */
function decimalesCours(ticker, v) {
  if (vide(v)) return 2;
  var a = Math.abs(v);
  return (/=X$/i.test(ticker || '') && a >= 0.1 && a < 10) || a < 1 ? 4 : 2;
}
function prixCourt(v, ticker) { return vide(v) ? '<span class="nd">n.d.</span>' : nb(v, decimalesCours(ticker, v)); }

function ligneActif(t, i, n, gerer) {
  var v = variationTitre(t);
  var h = '<li><div class="ligne-actif' + (gerer ? ' gerer' : '') + (t.enAttente ? ' en-attente' : '') + '" role="button" tabindex="0" data-ouvrir="' +
    e(t.ticker) + '" data-nom="' + e(t.nom || t.ticker) + '">' + monogramme(t.ticker) +
    '<span class="ident"><span class="nom">' + e(t.nom || t.ticker) + '</span>' +
    (t.enAttente ? '<span class="tick">en attente du PC</span>' : '') + '</span>';
  if (gerer) {
    return h + '<span class="gestion"><button data-monter="' + i + '" aria-label="Monter"' + (i ? '' : ' disabled') + '>▲</button>' +
      '<button data-descendre="' + i + '" aria-label="Descendre"' + (i < n - 1 ? '' : ' disabled') + '>▼</button>' +
      '<button data-retirer="' + e(t.ticker) + '" aria-label="Retirer ' + e(t.nom || t.ticker) + '" class="retirer">✕</button></span></div></li>';
  }
  return h + miniCourbe(t.courbe) +
    '<span class="cours"' + (v.frais ? '' : ' title="Cours de l\'analyse du PC"') + '>' + prixCourt(v.prix, t.ticker) + (v.frais || vide(v.prix) ? '' : '*') + pilule(v.pct) +
    (M.horsSeance ? '<span class="hs">pré ' + horsSeance(t, 'pre') + '</span><span class="hs">après ' + horsSeance(t, 'post') + '</span>' : '') +
    '</span></div></li>';
}

/* Tri d'affichage (ne modifie pas l'ordre enregistré de la liste). n.d. toujours en bas. */
var TRIS = [['ordre', 'Ordre'], ['nom', 'Nom'], ['var', 'Variation']];
function trier(visibles) {
  var tri = M.triListe || 'ordre', sens = M.sensTri || -1;
  if (tri === 'ordre') return visibles;
  return visibles.slice().sort(function (a, b) {
    if (tri === 'nom') return (a.t.nom || a.t.ticker).localeCompare(b.t.nom || b.t.ticker, 'fr', { sensitivity: 'base' });
    var va = variationTitre(a.t).pct, vb = variationTitre(b.t).pct;
    if (vide(va)) return vide(vb) ? 0 : 1;
    if (vide(vb)) return -1;
    return sens < 0 ? vb - va : va - vb;
  });
}

/* Titres de la liste active après filtres (type, texte). */
function titresFiltres(liste) {
  var texte = (M.filtreTexte || '').trim().toLowerCase();
  return liste.titres.map(function (t, i) { return { t: t, i: i }; }).filter(function (x) {
    if (M.filtreType && M.filtreType !== 'Tous' && categorie(x.t) !== M.filtreType) return false;
    return !texte || (x.t.nom || '').toLowerCase().indexOf(texte) >= 0 || x.t.ticker.toLowerCase().indexOf(texte) >= 0;
  });
}

function lignesListe() {
  var L = listesAffichees(), liste = L[M.liste];
  var gerer = M.edition && !!lireLocal('modifs');
  var visibles = titresFiltres(liste);
  if (!liste.titres.length) return '<div class="etat-vide"><b>Liste vide</b>Recherchez un titre ci-dessus pour l\'ajouter.</div>';
  if (!visibles.length) return '<p class="note-liste">Aucun titre de « ' + e(liste.nom) + ' » ne correspond' + (M.filtreTexte ? ' à « ' + e(M.filtreTexte.trim()) + ' »' : ' à ce filtre') + '.</p>';
  // En gestion, l'ordre se change sur la liste complète : ni filtre ni tri
  if (gerer) visibles = liste.titres.map(function (t, i) { return { t: t, i: i }; });
  else visibles = trier(visibles);
  return '<ul class="lignes">' + visibles.map(function (x) { return ligneActif(x.t, x.i, liste.titres.length, gerer); }).join('') + '</ul>';
}

/* Marchés : indices choisis sur le PC (cours frais si disponibles) et plus fortes variations de VOS titres. */
function sectionMarches() {
  var D = M.donnees, h = '';
  var indices = (D.marches || []).map(function (m) {
    var c = M.coursFrais && M.cotations && M.cotations[m.ticker];
    var frais = c && c.prix != null;
    return { ticker: m.ticker, nom: m.nom, prix: frais ? c.prix : m.prix, devise: m.devise,
             pct: frais ? (c.veille ? (c.prix / c.veille - 1) * 100 : null) : m.variation_pct, frais: frais };
  });
  if (indices.length) {
    h += '<div class="carte compacte"><div class="titre-section"><h2>Marchés</h2><span class="petit">clôture de la veille</span></div>' +
      indices.map(function (m) {
        return '<button class="ligne-compacte" data-ouvrir="' + e(m.ticker) + '" data-nom="' + e(m.nom) + '"><span class="nom">' + e(m.nom) + '</span>' +
          '<span class="cours">' + prixCourt(m.prix, m.ticker) + (m.frais || vide(m.prix) ? '' : '*') + '</span>' + pilule(m.pct) + '</button>';
      }).join('') + '</div>';
  }
  // Vos titres (toutes watchlists + portefeuille), une fois chacun
  var vus = {}, titres = [];
  listesAffichees().forEach(function (l) { l.titres.forEach(function (t) { if (!vus[t.ticker]) { vus[t.ticker] = 1; titres.push(t); } }); });
  D.lignes.forEach(function (l) {
    if (l.est_especes || l.prix_estime || !l.ticker || vus[l.ticker]) return;
    vus[l.ticker] = 1;
    titres.push({ ticker: l.ticker, nom: l.nom, prix: l.prix, variation_pct: l.variation_jour_pct });
  });
  var avec = titres.map(function (t) { return { t: t, pct: variationTitre(t).pct }; }).filter(function (x) { return !vide(x.pct); });
  var hausses = avec.filter(function (x) { return x.pct > 0; }).sort(function (a, b) { return b.pct - a.pct; }).slice(0, 3);
  var baisses = avec.filter(function (x) { return x.pct < 0; }).sort(function (a, b) { return a.pct - b.pct; }).slice(0, 3);
  function bloc(titre, liste) {
    return '<div class="carte compacte"><div class="titre-section"><h2>' + titre + '</h2></div>' + (liste.length ? liste.map(function (x) {
      return '<button class="ligne-compacte" data-ouvrir="' + e(x.t.ticker) + '" data-nom="' + e(x.t.nom || x.t.ticker) + '"><span class="nom">' +
        e(x.t.nom || x.t.ticker) + '</span><span></span>' + pilule(x.pct) + '</button>';
    }).join('') : '<p class="note-liste">Aucune aujourd\'hui.</p>') + '</div>';
  }
  if (avec.length) h += '<div class="grille-marches">' + bloc('Meilleures performances', hausses) + bloc('Plus fortes baisses', baisses) + '</div>';
  return h ? '<h3>Marchés et performances</h3>' + h + '<p class="petit">Vos titres : watchlists et portefeuille. * cours de l\'analyse du PC.</p>' : '';
}

var LIBELLES_ECRANS = { accueil: 'Accueil', repartition: 'Répartition', positions: 'Positions', transparence: 'Transparence', listes: 'Watchlists',
                        enveloppe: 'Enveloppe' };

var ICONES = {
  agrandir: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/></svg>',
  reduire: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 11h-6V5M5 13h6v6M13 11l7-7M11 13l-7 7"/></svg>',
  gerer: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L18.5 9.5a2.1 2.1 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/></svg>',
  loupe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/></svg>',
  ok: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>'
};

function ecranListes() {
  var L = listesAffichees();
  if (!L.length) return '<div class="tete-ecran"><h2>Watchlists</h2></div><div class="carte etat-vide"><b>Aucune watchlist</b>Créez-en une sur le PC (onglet Watchlists), puis synchronisez.</div>' + sectionMarches();
  if (M.liste >= L.length) M.liste = 0;
  var liste = L[M.liste], modifiable = !!lireLocal('modifs');
  // Filtres de type : seulement ceux réellement présents dans la liste
  var comptes = {};
  liste.titres.forEach(function (t) { var c = categorie(t); if (c) comptes[c] = (comptes[c] || 0) + 1; });
  var types = ORDRE_TYPES.filter(function (c) { return comptes[c]; });
  if (M.filtreType && M.filtreType !== 'Tous' && !comptes[M.filtreType]) M.filtreType = 'Tous';

  var h = '<div id="wl"><div class="tete-ecran"><h2>Watchlists</h2>' +
    '<button class="bouton-icone' + (M.edition ? ' actif' : '') + '" id="wl-gerer" aria-label="' + (M.edition ? 'Terminer la gestion' : 'Gérer la liste') + '" aria-pressed="' + !!M.edition + '">' +
    (M.edition ? ICONES.ok : ICONES.gerer) + '</button></div>';
  h += '<div class="onglets" role="tablist">' + L.map(function (x, i) {
    return '<button role="tab" aria-selected="' + (i === M.liste) + '" data-liste="' + i + '"' + (i === M.liste ? ' class="actif"' : '') + '>' + e(x.nom) +
      '<span class="compte">' + x.titres.length + '</span></button>'; }).join('') + '</div>';
  h += '<div class="recherche">' + ICONES.loupe + '<input type="search" id="wl-recherche" placeholder="' +
    (modifiable ? 'Filtrer ou ajouter un actif' : 'Filtrer ou rechercher un actif') + '" value="' + e(M.filtreTexte || '') +
    '" autocomplete="off" autocapitalize="characters" enterkeyhint="search"></div>';
  if (M.edition && !modifiable) {
    h += '<div class="carte avert petit">Gestion impossible : ce téléphone a été configuré avec un ancien lien. Ouvrez de nouveau le lien ' +
      'de configuration affiché sur le PC (Imports → Accès mobile).</div>';
  }
  if (!M.edition) {
    h += '<div class="barre-filtres">' + (types.length > 1 ? '<div class="onglets puces">' + ['Tous'].concat(types).map(function (c) {
      var actif = (M.filtreType || 'Tous') === c;
      return '<button data-type="' + c + '"' + (actif ? ' class="actif"' : '') + '>' + c + (c === 'Tous' ? '' : '<span class="compte">' + comptes[c] + '</span>') + '</button>';
    }).join('') + '</div>' : '<span></span>') +
      '<label class="interrupteur"><input type="checkbox" id="hors-seance"' + (M.horsSeance ? ' checked' : '') + '>Pré / après</label></div>' +
      '<div class="barre-tri"><span class="petit">Trier</span><div class="onglets puces">' + TRIS.map(function (x) {
        var actif = (M.triListe || 'ordre') === x[0];
        return '<button data-tri="' + x[0] + '"' + (actif ? ' class="actif"' : '') + (x[0] === 'var' ? ' aria-label="Trier par variation, ' +
          ((M.sensTri || -1) < 0 ? 'plus fortes hausses en premier' : 'plus fortes baisses en premier') + '"' : '') + '>' + x[1] +
          (x[0] === 'var' && actif ? ((M.sensTri || -1) < 0 ? ' ↓' : ' ↑') : '') + '</button>';
      }).join('') + '</div></div>';
  }
  h += '<div class="carte compacte"><div id="wl-lignes">' + lignesListe() + '</div>' +
    '<p class="note-liste">' + (M.edition ? 'Gestion : ▲ ▼ pour l\'ordre, ✕ pour retirer. Le PC intègre ces changements à sa synchronisation.'
      : 'Variation depuis la clôture de la veille · cours différés (Yahoo) · courbe : 1 mois' +
        (M.coursFrais ? '' : ' · * cours de l\'analyse du PC') + (M.horsSeance ? ' · pré / après-marché : n.d. hors places qui les publient' : '')) + '</p>' +
    '<div id="wl-yahoo" class="resultats-yahoo"></div></div>';
  if (M.journal.length) {
    h += '<p class="petit">' + M.journal.length + ' modification(s) en attente de fusion par le PC' +
      (M.journalEnvoye ? ' (déposées, chiffrées).' : ' — <span class="negatif">non envoyées' + (M.erreurJournal ? ' : ' + e(M.erreurJournal) : '') +
        '</span>, nouvel essai à la prochaine ouverture.') + ' En cas de conflit, la modification la plus récente l\'emporte.</p>';
  }
  if (!M.edition) h += sectionMarches();
  return h + '</div>';
}

/* Recherche : filtre la liste à chaque frappe, puis propose les autres actifs trouvés chez Yahoo. */
var minuteurWl = null;
function rechercheWatchlist(texte) {
  M.filtreTexte = texte;
  q('#wl-lignes').innerHTML = lignesListe();
  clearTimeout(minuteurWl);
  var zone = q('#wl-yahoo');
  if (texte.trim().length < 2) { zone.innerHTML = ''; return; }
  minuteurWl = setTimeout(async function () {
    zone.innerHTML = '<h3>Autres actifs</h3><p class="note-liste attente">Recherche…</p>';
    try {
      var d = await appelApi('api/recherche?q=' + encodeURIComponent(texte.trim()));
      if (M.filtreTexte !== texte) return;
      var liste = listesAffichees()[M.liste], dedans = {};
      liste.titres.forEach(function (t) { dedans[t.ticker] = 1; });
      var autres = d.resultats.filter(function (x) { return !dedans[x.ticker]; }).slice(0, 6);
      var modifiable = !!lireLocal('modifs');
      zone.innerHTML = autres.length ? '<h3>Autres actifs (Yahoo)</h3><ul class="lignes">' + autres.map(function (x) {
        return '<li><div class="ligne-actif sans-courbe" role="button" tabindex="0" data-ouvrir="' + e(x.ticker) + '" data-nom="' + e(x.nom) + '">' +
          monogramme(x.ticker) + '<span class="ident"><span class="nom">' + e(x.nom || x.ticker) + '</span><span class="tick">' + e(x.ticker) +
          ' · ' + e(x.place || '') + ' · ' + e(TYPES_ACTIF[x.type] || x.type) + '</span></span>' +
          (modifiable ? '<button class="bouton-ajout" data-ajouter="' + e(x.ticker) + '" data-nom="' + e(x.nom) + '" aria-label="Ajouter ' + e(x.nom) + ' à ' + e(liste.nom) + '">+</button>' : '') +
          '</div></li>';
      }).join('') + '</ul>' : '';
    } catch (err) { zone.innerHTML = '<p class="note-liste negatif">' + e(err.message) + '</p>'; }
  }, 350);
}

/* Un seul écouteur pour tout l'écran (les lignes sont redessinées pendant la frappe). */
function brancherWatchlist() {
  var racine = q('#wl');
  if (!racine) return;
  racine.addEventListener('click', function (ev) {
    var b = ev.target.closest('button, [data-ouvrir]');
    if (!b || !racine.contains(b)) return;
    var liste = listesAffichees()[M.liste];
    if (b.id === 'wl-gerer') { M.edition = !M.edition; M.filtreTexte = ''; dessiner(); return; }
    if (b.dataset.liste !== undefined) { M.liste = +b.dataset.liste; M.filtreType = 'Tous'; M.filtreTexte = ''; rafraichirCours(); return; }
    if (b.dataset.type) { M.filtreType = b.dataset.type; dessiner(); return; }
    if (b.dataset.tri) {
      // Variation : un second appui inverse le sens (hausses d'abord, puis baisses d'abord)
      if (b.dataset.tri === 'var' && M.triListe === 'var') M.sensTri = -(M.sensTri || -1);
      else if (b.dataset.tri === 'var') M.sensTri = -1;
      M.triListe = b.dataset.tri;
      ecrireLocal('triListe', M.triListe); ecrireLocal('sensTri', String(M.sensTri || -1));
      dessiner(); return;
    }
    if (b.dataset.monter !== undefined) { ev.stopPropagation(); deplacer(+b.dataset.monter, -1); return; }
    if (b.dataset.descendre !== undefined) { ev.stopPropagation(); deplacer(+b.dataset.descendre, 1); return; }
    if (b.dataset.retirer) { ev.stopPropagation(); noterOperation({ type: 'retirer', liste: liste.id, ticker: b.dataset.retirer }); return; }
    if (b.dataset.ajouter) {
      ev.stopPropagation();
      M.filtreTexte = '';
      noterOperation({ type: 'ajouter', liste: liste.id, ticker: b.dataset.ajouter, nom: b.dataset.nom });
      return;
    }
    if (b.dataset.ouvrir && !M.edition) ouvrirSociete(b.dataset.ouvrir, b.dataset.nom);
  });
  racine.addEventListener('keydown', function (ev) {
    var l = ev.target.closest('[data-ouvrir]');
    if (l && (ev.key === 'Enter' || ev.key === ' ') && !M.edition) { ev.preventDefault(); ouvrirSociete(l.dataset.ouvrir, l.dataset.nom); }
  });
  var champ = q('#wl-recherche');
  champ.addEventListener('input', function () { rechercheWatchlist(champ.value); });
  if (M.focusRecherche) { champ.focus(); champ.setSelectionRange(champ.value.length, champ.value.length); }
  champ.addEventListener('focus', function () { M.focusRecherche = true; });
  champ.addEventListener('blur', function () { M.focusRecherche = false; });
  if (M.filtreTexte && M.filtreTexte.trim().length >= 2) rechercheWatchlist(M.filtreTexte);
  var hs = q('#hors-seance');
  if (hs) hs.addEventListener('change', function () { M.horsSeance = hs.checked; ecrireLocal('horsSeance', hs.checked ? '1' : '0'); dessiner(); });
}

function deplacer(i, sens) {
  var liste = listesAffichees()[M.liste], ordre = liste.titres.map(function (t) { return t.ticker; });
  var j = i + sens;
  if (j < 0 || j >= ordre.length) return;
  var x = ordre[i]; ordre[i] = ordre[j]; ordre[j] = x;
  noterOperation({ type: 'ordonner', liste: liste.id, ordre: ordre });
}

/* ===============================================================
   4 bis. Recherche de sociétés (Yahoo via le Worker)
   =============================================================== */

async function appelApi(chemin) {
  var r = await fetch(chemin, { headers: { 'X-Lecture': lireLocal('lecture') }, cache: 'no-store' });
  var d = await r.json().catch(function () { return {}; });
  if (!r.ok) throw new Error(d.erreur || 'HTTP ' + r.status);
  return d;
}

var minuteurRecherche = null;
function rechercher(texte, zone, action) {
  clearTimeout(minuteurRecherche);
  if (texte.trim().length < 2) { q(zone).innerHTML = ''; return; }
  minuteurRecherche = setTimeout(async function () {
    q(zone).innerHTML = '<p class="note-liste attente">Recherche…</p>';
    try {
      var d = await appelApi('api/recherche?q=' + encodeURIComponent(texte.trim()));
      q(zone).innerHTML = d.resultats.length ? '<ul class="lignes">' + d.resultats.map(function (x) {
        return '<li><button class="ligne-actif sans-courbe" data-' + action + '="' + e(x.ticker) + '" data-nom="' + e(x.nom) + '">' + monogramme(x.ticker) +
          '<span class="ident"><span class="nom">' + e(x.nom || x.ticker) + '</span><span class="tick">' +
          e(x.ticker) + ' · ' + e(x.place || '') + ' · ' + e(TYPES_ACTIF[x.type] || x.type) + '</span></span><span class="cours">›</span></button></li>';
      }).join('') + '</ul>' : '<p class="note-liste">Aucun résultat.</p>';
      qq(zone + ' [data-' + action + ']').forEach(function (b) {
        b.addEventListener('click', function () {
          if (action === 'ajouter') noterOperation({ type: 'ajouter', liste: listesAffichees()[M.liste].id, ticker: b.dataset.ajouter, nom: b.dataset.nom });
          else ouvrirSociete(b.dataset.choisir, b.dataset.nom);
        });
      });
    } catch (err) { q(zone).innerHTML = '<p class="note-liste negatif">' + e(err.message) + '</p>'; }
  }, 350);
}

async function ouvrirSociete(ticker, nom) {
  M.retour = M.ecran === 'societes' ? M.retour : M.ecran;
  M.ecran = 'societes';
  M.societe = ticker;
  M.live = { ticker: ticker, nom: nom || ticker, periode: M.live && M.live.periode || '6M', cot: null, graphique: null, erreur: null };
  dessiner();
  window.scrollTo(0, 0);
  chargerLive();
}

async function chargerLive() {
  var L = M.live;
  try {
    var res = await Promise.all([
      appelApi('api/cotations?symboles=' + encodeURIComponent(L.ticker)),
      appelApi('api/graphique?symbole=' + encodeURIComponent(L.ticker) + '&periode=' + L.periode)]);
    if (M.live !== L) return;
    L.cot = res[0].cotations[L.ticker];
    L.mode = res[0].mode;
    L.graphique = res[1];
    if (L.cot && L.cot.nom) L.nom = L.cot.nom;
  } catch (err) { if (M.live === L) L.erreur = err.message; }
  if (M.ecran === 'societes') dessiner();
}

/* Courbes agrandies (bouton ⤢) : un seul réglage pour toutes les courbes du téléphone. */
function boutonCourbe() {
  var grand = lireLocal('grandeCourbe') === '1';
  return '<button class="bouton-agrandir" data-agrandir-courbe aria-label="' + (grand ? 'Réduire' : 'Agrandir') + ' les graphiques">' +
    (grand ? ICONES.reduire : ICONES.agrandir) + '</button>';
}

function enveloppeCourbe(html) {
  return '<div class="' + (lireLocal('grandeCourbe') === '1' ? 'courbe-grande' : '') + '">' + html + '</div>';
}

function grapheCours(G) {
  if (!G || G.prix.length < 2) return '<p class="petit">Pas assez de cours sur la période.</p>';
  var p = G.prix, min = Math.min.apply(null, p), max = Math.max.apply(null, p), et = (max - min) || 1;
  var pts = p.map(function (x, i) { return (i / (p.length - 1) * 300).toFixed(1) + ',' + (95 - (x - min) / et * 90).toFixed(1); }).join(' ');
  var hausse = p[p.length - 1] >= p[0];
  function date(t) { return new Date(t * 1000).toLocaleDateString('fr-FR'); }
  return '<div class="barre-courbe">' + boutonCourbe() + '</div>' + enveloppeCourbe('<svg class="courbe" viewBox="0 0 300 100" preserveAspectRatio="none"><polyline points="' + pts +
    '" fill="none" stroke="' + (hausse ? 'var(--vert)' : 'var(--rouge)') + '" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>') +
    '<p class="petit">Du ' + date(G.temps[0]) + ' au ' + date(G.temps[G.temps.length - 1]) + ' : ' + sgn((p[p.length - 1] / p[0] - 1) * 100) +
    ' · min ' + nb(min, 2) + ' · max ' + nb(max, 2) + ' ' + e(G.devise || '') + ' · clôtures non ajustées</p>';
}

function blocLive() {
  var L = M.live;
  if (!L) return '';
  var h = '<div class="carte"><h2>' + e(L.nom) + '</h2><p class="petit">' + e(L.ticker) + (L.cot && L.cot.place ? ' · ' + e(L.cot.place) : '') + '</p>';
  if (L.erreur) return h + '<div class="avert carte petit">' + e(L.erreur) + ' Cours et graphique indisponibles pour le moment.</div></div>';
  if (!L.cot) return h + '<p class="attente">Cours…</p></div>';
  if (L.cot.erreur) return h + '<p class="petit">Pas de cours pour ce titre (' + e(L.cot.erreur) + ').</p></div>';
  var c = L.cot, pct = c.veille ? (c.prix / c.veille - 1) * 100 : null;
  h += '<div class="montant">' + nb(c.prix, decimalesCours(L.ticker, c.prix)) + ' <small>' + e(c.devise || '') + '</small></div>' +
    pastilleVar(pct, c.veille ? c.prix - c.veille : null, false).replace(' €', ' ' + e(c.devise || '')) +
    '<p class="petit">Par rapport à la clôture de la veille (' + nb(c.veille, 2) + ')' +
    (c.heure ? ' · cotation du ' + e(new Date(c.heure * 1000).toLocaleString('fr-FR')) : '') + ' · différé</p>' +
    '<p class="petit">Pré-marché ' + (c.pre ? nb(c.pre.prix, 2) + ' (' + sgn(c.pre.variation_pct) + ')' : '<span class="nd">n.d.</span>') +
    ' · après-marché ' + (c.post ? nb(c.post.prix, 2) + ' (' + sgn(c.post.variation_pct) + ')' : '<span class="nd">n.d.</span>') +
    (c.source === 'graphique' ? ' · <span class="petit">mode de secours du Worker : pré/après-marché non disponibles</span>' : '') + '</p>' +
    '<div class="onglets">' + ['1M', '6M', '1A', '5A'].map(function (p) {
      return '<button data-periode="' + p + '"' + (p === L.periode ? ' class="actif"' : '') + '>' + p + '</button>'; }).join('') + '</div>' +
    (L.graphique ? grapheCours(L.graphique) : '<p class="attente">Graphique…</p>');
  var listes = listesAffichees();
  if (lireLocal('modifs') && listes.length) {
    h += '<div class="ajout-liste"><select id="liste-cible">' + listes.map(function (l, i) {
      return '<option value="' + i + '">' + e(l.nom) + '</option>'; }).join('') + '</select>' +
      '<button class="bouton" id="ajouter-a-liste">Ajouter à la liste</button></div>';
  }
  return h + '</div>';
}

function ecranSocietes() {
  var S = M.donnees.societes || {}, cles = Object.keys(S);
  // Plus d'onglet « Sociétés » : la fiche s'ouvre depuis une ligne (positions, répartition, watchlists)
  var h = '<button class="bouton retour" id="retour-listes">‹ ' + e(M.retour === 'enveloppe' ? M.enveloppe : (LIBELLES_ECRANS[M.retour] || 'Retour')) + '</button>';
  var t = M.societe;
  if (M.live && M.live.ticker === t) h += blocLive();
  if (!t) return h;
  if (!S[t]) {
    return h + '<div class="carte petit">Fiche complète disponible après synchronisation du PC. ' +
      'Les fondamentaux (comptes, ratios) ne sont calculés que sur le PC, à partir de sources vérifiées ; ' +
      'ajoutez ce titre à une watchlist pour qu\'il soit inclus à la prochaine synchronisation.</div>';
  }
  var f = S[t], C = f.chiffres_cles || {};
  function val(c, d) {
    var x = C[c] || {};
    if (x.statut === 'n.s.') return '<span class="ns">n.s.</span>';
    return nb(x.valeur, d === undefined ? 1 : d);
  }
  h += '<div class="carte"><h2>' + e(f.nom) + '</h2><p class="petit">' + e(t) + ' · capitalisation ' + gros(f.capitalisation) + ' ' + e(f.devise_capitalisation || '') + '</p>' +
    '<div class="grille"><div class="tuile"><span class="petit">P/E</span><b>' + val('per') + '</b></div>' +
    '<div class="tuile"><span class="petit">Marge nette</span><b>' + val('marge_nette') + ' %</b></div>' +
    '<div class="tuile"><span class="petit">Marge FCF</span><b>' + val('marge_fcf') + ' %</b></div>' +
    '<div class="tuile"><span class="petit">ROE</span><b>' + val('roe') + ' %</b></div></div></div>';
  if (f.ratios) {
    h += '<div class="carte"><h2>Ratios</h2><table><tbody>' + f.ratios.map(function (r) {
      var v = r.statut === 'n.s.' ? '<span class="ns">n.s.</span>' : (vide(r.valeur) ? '<span class="nd">n.d.</span>' :
        (r.cle === 'dette_nette_ebitda' && r.valeur < 0 ? 'trésorerie nette' : nb(r.valeur, r.cle === 'ca_capitalisation' ? 3 : 2)));
      return '<tr><td>' + e(r.libelle) + '<br><small>' + e(r.periode || '') + ' · ' + e(r.source) + '</small></td><td class="n">' + v + '</td></tr>';
    }).join('') + '</tbody></table></div>';
  }
  if (f.etats) {
    var E = f.etats;
    h += '<div class="carte"><h2>Comptes (' + e(E.devise) + ')</h2><table><thead><tr><th></th>' + E.periodes.slice(-4).map(function (p) { return '<th class="n">' + e(p.slice(4, 8)) + '</th>'; }).join('') +
      '</tr></thead><tbody>' + [['chiffre_affaires', 'CA'], ['resultat_net', 'Résultat net'], ['fcf', 'FCF'], ['marge_nette', 'Marge nette %']].map(function (m) {
        return '<tr><td>' + m[1] + '</td>' + (E.series[m[0]] || []).slice(-4).map(function (v) { return '<td class="n">' + (m[0] === 'marge_nette' ? nb(v, 1) : gros(v)) + '</td>'; }).join('') + '</tr>';
      }).join('') + '</tbody></table><p class="petit">' + e(E.source) + '</p></div>';
  }
  return h;
}

function brancherEcran() {
  if (M.ecran === 'listes') { brancherWatchlist(); return; }
  qq('[data-periode-accueil]').forEach(function (b) {
    b.addEventListener('click', function () { M.periodeAccueil = b.dataset.periodeAccueil; dessiner(); chargerBarresDuJour(); });
  });
  qq('[data-unite-jour]').forEach(function (b) {
    b.addEventListener('click', function () { ecrireLocal('uniteJour', b.dataset.uniteJour); dessiner(); });
  });
  qq('[data-agrandir-courbe]').forEach(function (b) {
    b.addEventListener('click', function () { ecrireLocal('grandeCourbe', lireLocal('grandeCourbe') === '1' ? '0' : '1'); dessiner(); });
  });
  qq('[data-enveloppe]').forEach(function (b) {
    b.addEventListener('click', function () { M.enveloppe = b.dataset.enveloppe; M.ecran = 'enveloppe'; dessiner(); window.scrollTo(0, 0); });
  });
  qq('[data-env]').forEach(function (b) {
    b.addEventListener('click', function () { M.envPositions = b.dataset.env; dessiner(); });
  });
  if (M.ecran === 'accueil' || M.ecran === 'positions' || M.ecran === 'repartition' || M.ecran === 'enveloppe') {
    qq('[data-ouvrir]').forEach(function (l) {
      function ouvrir() { ouvrirSociete(l.dataset.ouvrir, l.dataset.nom); }
      l.addEventListener('click', ouvrir);
      l.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ouvrir(); } });
    });
  }
  var s = q('#choix-societe');
  if (s) s.addEventListener('change', function () { if (s.value) ouvrirSociete(s.value, null); });
  var re = q('#retour-enveloppe');
  if (re) re.addEventListener('click', function () { M.ecran = 'accueil'; dessiner(); window.scrollTo(0, 0); });
  var rl = q('#retour-listes');
  if (rl) rl.addEventListener('click', function () { M.ecran = M.retour && M.retour !== 'societes' ? M.retour : 'accueil'; M.retour = null; dessiner(); window.scrollTo(0, 0); });
  var rs = q('#recherche-societe');
  if (rs) rs.addEventListener('input', function () { M.texteRecherche = rs.value; rechercher(rs.value, '#resultats-societe', 'choisir'); });
  qq('[data-periode]').forEach(function (b) {
    b.addEventListener('click', function () { M.live.periode = b.dataset.periode; M.live.graphique = null; dessiner(); chargerLive(); });
  });
  var al = q('#ajouter-a-liste');
  if (al) al.addEventListener('click', function () {
    var l = listesAffichees()[+q('#liste-cible').value];
    if (l.titres.some(function (t) { return t.ticker === M.live.ticker; })) { al.textContent = 'Déjà dans la liste'; return; }
    noterOperation({ type: 'ajouter', liste: l.id, ticker: M.live.ticker, nom: M.live.nom });
    al.textContent = 'Ajouté ✓';
  });
}

qq('#navigation button').forEach(function (b) {
  b.addEventListener('click', function () { M.ecran = b.dataset.ecran; M.retour = null; if (M.donnees) { dessiner(); window.scrollTo(0, 0); } });
});
q('#actualiser').addEventListener('click', function () { if (M.donnees) rafraichirCours(); else charger(); });

/* Panneau ⚙ : vue (valeur, base 100, gain), indice de référence, styles des deux courbes. */
function panneauReglages() {
  var Rg = reglagesCourbe(), R = (M.donnees && M.donnees.references) || [], actif = referenceChoisie(), t = actif ? actif.ticker : 'aucune';
  function choix(nom, valeur, options) {
    return '<div class="choix-reglage">' + options.map(function (o) {
      return '<button data-reglage="' + nom + '" data-valeur="' + e(o[0]) + '"' + (o[0] === valeur ? ' class="actif"' : '') + '>' + o[1] + '</button>';
    }).join('') + '</div>';
  }
  return '<div class="voile-reglages" data-fermer-reglages></div><section class="feuille-reglages" role="dialog" aria-modal="true" aria-label="Réglages du graphique">' +
    '<div class="titre-section"><h2>Réglages du graphique</h2><button class="bouton-icone petit-bouton" data-fermer-reglages aria-label="Fermer">✕</button></div>' +
    '<h3>Affichage</h3>' + choix('vueCourbe', Rg.vue, VUES_COURBE) +
    '<h3>Comparer à</h3>' + (R.length ? choix('referenceCapital', t, [['aucune', 'Aucun']].concat(R.map(function (r) { return [r.ticker, e(r.libelle.replace(/ \(.*\)$/, ''))]; })))
      : '<p class="petit">Indices disponibles après la prochaine synchronisation du PC.</p>') +
    '<p class="petit">L\'indice s\'affiche en base 100 (dividendes réinvestis).</p>' +
    '<h3>Courbe de l\'indice</h3>' + choix('refCouleur', Rg.refCouleur, COULEURS_REFERENCE.map(function (c) {
      return [c[0], '<i class="pastille-couleur" style="background:' + c[1] + '"></i>' + c[2]]; })) +
    choix('refTrait', Rg.refTrait, [['continu', 'Continue'], ['pointille', 'Pointillés']]) +
    '<h3>Courbe du capital</h3>' + choix('capStyle', Rg.capStyle, [['rempli', 'Remplie'], ['ligne', 'Ligne seule']]) +
    choix('capTrait', Rg.capTrait, [['continu', 'Continue'], ['pointille', 'Pointillés']]) +
    '</section>';
}
function ouvrirReglages() {
  var z = q('#zone-reglages');
  z.innerHTML = panneauReglages();
  z.hidden = false;
  qq('#zone-reglages [data-fermer-reglages]').forEach(function (b) { b.addEventListener('click', fermerReglages); });
  qq('#zone-reglages [data-reglage]').forEach(function (b) {
    b.addEventListener('click', function () {
      ecrireLocal(b.dataset.reglage, b.dataset.valeur);
      if (b.dataset.reglage === 'vueCourbe') M.vueCourbe = b.dataset.valeur;
      if (M.donnees && M.ecran === 'accueil') dessiner();
      ouvrirReglages();       // le panneau reste ouvert : on voit l'effet derrière
    });
  });
}
function fermerReglages() { var z = q('#zone-reglages'); z.hidden = true; z.innerHTML = ''; }
q('#bouton-reglages').addEventListener('click', function () { if (q('#zone-reglages').hidden) ouvrirReglages(); else fermerReglages(); });
document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape' && !q('#zone-reglages').hidden) fermerReglages(); });

/* Thème : sombre (défaut) ou clair, gardé sur le téléphone. Les couleurs glissent ensemble en 1 s. */
function appliquerTheme(theme, doux) {
  var html = document.documentElement;
  if (doux) { html.classList.add('theme-en-transition'); void html.offsetWidth; }
  html.setAttribute('data-theme', theme);
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', theme === 'clair' ? '#F4EFE6' : '#071722');
  var b = q('#bouton-theme');
  if (b) b.setAttribute('aria-label', theme === 'clair' ? 'Passer au thème sombre' : 'Passer au thème clair');
  if (doux) { clearTimeout(appliquerTheme.minuterie); appliquerTheme.minuterie = setTimeout(function () { html.classList.remove('theme-en-transition'); }, 1100); }
}
appliquerTheme(lireLocal('theme') === 'clair' ? 'clair' : 'sombre', false);
q('#bouton-theme').addEventListener('click', function () {
  var t = document.documentElement.getAttribute('data-theme') === 'clair' ? 'sombre' : 'clair';
  ecrireLocal('theme', t);
  appliquerTheme(t, true);
});
document.addEventListener('visibilitychange', function () { if (!document.hidden && M.donnees) rafraichirCours(); });
/* Application laissée ouverte : cours relus chaque minute (le PC, lui, toutes les 15 s), sur les
   écrans de lecture seulement, jamais pendant qu'un doigt lit la courbe ni, dans la watchlist,
   pendant une recherche ou une modification de la liste. */
setInterval(function () {
  if (document.hidden || !M.donnees || M.horsLigne || ['accueil', 'enveloppe', 'positions', 'listes'].indexOf(M.ecran) < 0) return;
  if (M.ecran === 'listes' && (M.edition || M.filtreTexte || (document.activeElement || {}).tagName === 'INPUT')) return;
  if (document.querySelector('.bulle-courbe:not([hidden])')) return;
  rafraichirCours();
}, 60000);

if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(function () { /* facultatif */ });
charger();

/* ===============================================================
   Animations (fluidité) : un graphique ou une carte qui apparaît juste après une
   apparaît se construit à l'écran (courbes de gauche à droite, cartes en fondu).
   =============================================================== */
/* À l'apparition seulement : quand on change d'écran. Un écran redessiné sur place
   (actualisation, changement de période) ne rejoue pas l'animation. */
var DERNIER_ECRAN_ANIME = null;
var ANIMATIONS = [['svg.courbe', 'anime-trace'], ['.carte', 'anime-entree']];

(function () {
  if (!window.MutationObserver || !document.body) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  new MutationObserver(function (mutations) {
    var ecran = (M && M.ecran) + '|' + (M && M.societe ? M.societe.ticker || '' : '');
    if (ecran === DERNIER_ECRAN_ANIME) return;
    var anime = false;
    mutations.forEach(function (m) {
      m.addedNodes.forEach(function (n) {
        if (n.nodeType !== 1) return;
        ANIMATIONS.forEach(function (a) {
          if (n.matches && n.matches(a[0])) { n.classList.add(a[1]); anime = true; }
          if (n.querySelectorAll) n.querySelectorAll(a[0]).forEach(function (x) { x.classList.add(a[1]); anime = true; });
        });
      });
    });
    if (anime) DERNIER_ECRAN_ANIME = ecran;
  }).observe(document.body, { childList: true, subtree: true });
})();


/* Étiquette au doigt (ou à la souris) sur la courbe du capital : date, valeur, point posé
   sur la courbe ; elle disparaît quand le doigt quitte l'écran. */
var COURBE_LUE = null;

function lireCourbe(ev) {
  var boite = ev.target.closest ? ev.target.closest('.boite-courbe') : null, C = COURBE_LUE;
  if (!boite || !C) return;
  var svg = boite.querySelector('svg'), r = svg.getBoundingClientRect();
  var cx = ev.touches ? ev.touches[0].clientX : ev.clientX, n = C.v.length, fraction = (cx - r.left) / r.width;
  var i = Math.max(0, Math.min(n - 1, Math.round(fraction * (n - 1))));
  if (C.fractions) {              // « 1J » : axe des heures, le point le plus proche du doigt
    i = 0;
    C.fractions.forEach(function (f, k) { if (Math.abs(f - fraction) < Math.abs(C.fractions[i] - fraction)) i = k; });
  }
  while (i > 0 && C.v[i] == null) i--;
  if (C.v[i] == null) return;
  var x = (C.fractions ? C.fractions[i] : i / (n - 1)) * r.width, y = (95 - (C.v[i] - C.min) / C.etendue * 88) / 100 * r.height;
  var point = boite.querySelector('.point-courbe'), bulle = boite.querySelector('.bulle-courbe');
  point.style.left = x + 'px'; point.style.top = y + 'px'; point.hidden = false;
  var valeur = C.vue === 'jour' ? '<b>' + sgn(C.v[i], 2, C.enPct ? ' %' : ' €') + '</b> <span class="petit">' + sgn(C.autre[i], 2, C.enPct ? ' €' : ' %') + '</span>'
    : C.vue === 'base100' ? 'Performance <b>' + sgn(C.v[i] - 100, 2, ' %') + '</b>' +
      (C.ref && C.ref[i] != null ? '<br><span class="petit">Référence ' + sgn(C.ref[i] - 100, 2, ' %') + '</span>' : '')
    : (C.vue === 'gain' ? 'Gain <b>' + sgn(C.v[i], 2, ' €') + '</b>' : 'Valeur <b>' + nb(C.v[i], 2) + ' €</b>' +
       (C.app && C.app[i] != null ? '<br><span class="petit">Versements ' + nb(C.app[i], 2) + ' €</span>' : ''));
  var d = C.vue === 'jour' ? '' : String(C.dates[i]);
  var jour = C.vue === 'jour' ? heureParis(C.temps[i]).h + ' h ' + heureParis(C.temps[i]).m : d.indexOf('T') < 0 ? new Date(d + 'T12:00:00').toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' })
                                 : libelleDate(d);
  bulle.innerHTML = '<span class="petit">' + e(jour) + '</span><br>' + valeur;
  bulle.hidden = false;
  var l = bulle.offsetWidth;
  bulle.style.left = Math.max(0, Math.min(r.width - l, x - l / 2)) + 'px';
  bulle.style.top = Math.max(0, y - bulle.offsetHeight - 12) + 'px';
}

function cacherCourbe() {
  document.querySelectorAll('.boite-courbe .point-courbe, .boite-courbe .bulle-courbe').forEach(function (x) { x.hidden = true; });
}

document.addEventListener('touchstart', lireCourbe, { passive: true });
document.addEventListener('touchmove', lireCourbe, { passive: true });
document.addEventListener('touchend', function () { setTimeout(cacherCourbe, 1200); });
document.addEventListener('mousemove', function (ev) {
  if (ev.target.closest && ev.target.closest('.boite-courbe')) lireCourbe(ev); else cacherCourbe();
});

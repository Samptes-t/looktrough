/* ===============================================================
   Patrimoine → Enveloppes : une page par enveloppe (CTO, PEA, CRYPTO…).
   Bandeau d'identité (banque, valeur, variation du jour, chiffres clés),
   comparaison à l'indice choisi (base 100, versements exclus), composition
   et mouvements du jour de l'enveloppe, puis ses lignes avec prix de revient
   et plus-values latentes (ce que le tableau de bord ne montre pas).
   Données : /api/patrimoine (etat.patrimoine) et l'historique du capital
   (variations quotidiennes par enveloppe, comme Patrimoine → Variations).
   =============================================================== */

'use strict';

function enveloppesAffichees(P) {
  return (P.enveloppes || []).filter(function (e) { return e.nombre_lignes || e.valeur || e.cloturee; });
}

/* Ouvre la page d'une enveloppe (barre latérale, tableau de bord). */
function ouvrirEnveloppe(code) {
  etat.enveloppeChoisie = code;
  memoriser('enveloppeChoisie', code);
  activerPage('patrimoine');
  activerSousVue('enveloppes');
}

function couleurClasse(P, nom) {
  var i = (P.repartition_classes || []).map(function (r) { return r.nom; }).indexOf(nom);
  return COULEURS_CLASSES[(i < 0 ? 5 : i) % COULEURS_CLASSES.length];
}

async function dessinerEnveloppes() {
  var zone = q('#pat-enveloppes');
  if (!etat.patrimoine) {
    zone.innerHTML = '<p class="attente">Valorisation en cours (cours et changes)…</p>';
    try { await chargerPatrimoine(); } catch (e) { /* message ci-dessous */ }
    if (!etat.patrimoine) { zone.innerHTML = '<div class="carte"><p class="message erreur">Patrimoine indisponible.</p></div>'; return; }
  }
  var P = etat.patrimoine, liste = enveloppesAffichees(P);
  if (!liste.length) {
    zone.innerHTML = '<div class="carte accueil"><h2>Aucune enveloppe</h2><p>Créez votre première enveloppe (compte-titres, PEA, crypto…), ' +
      'puis importez l\'export de votre banque ou courtier. Un export Trade Republic qui contient plusieurs enveloppes est découpé à l\'import.</p>' +
      '<div class="barre-boutons"><button class="bouton principal" data-nouvelle-enveloppe>＋ Créer une enveloppe</button>' +
      '<button class="bouton" data-page-aller="imports">Importer un fichier</button></div></div>';
    brancherAller(zone);
    brancherNouvelleEnveloppe(zone);
    return;
  }
  var code = etat.enveloppeChoisie || relire('enveloppeChoisie');
  if (!liste.some(function (e) { return e.code === code; })) code = liste[0].code;
  etat.enveloppeChoisie = code;
  var e = liste.filter(function (x) { return x.code === code; })[0];
  var lignes = P.lignes.filter(function (l) { return l.compte === code && !l.est_especes; });

  var h = '<div class="onglets-enveloppes" role="tablist">' + liste.map(function (x) {
    return '<button class="onglet-enveloppe' + (x.code === code ? ' actif' : '') + (x.cloturee ? ' cloturee' : '') + '" data-choix-enveloppe="' + echapper(x.code) + '">' +
      pastilleEnveloppe(x) + '<span><b>' + echapper(x.code) + '</b><small>' + (x.cloturee ? 'clôturée' : euros(x.valeur, 0)) + '</small></span>' +
      (x.cloturee ? '' : pastille((x.variation_jour || {}).pct)) + '</button>';
  }).join('') + '<button class="onglet-enveloppe onglet-ajout" data-nouvelle-enveloppe title="Créer une enveloppe, puis y importer un fichier">' +
    '<span class="plus">＋</span><span><b>Nouvelle</b><small>enveloppe</small></span></button></div>';
  h += bandeauEnveloppe(P, e, lignes);
  h += '<div class="grille-enveloppe"><div class="carte" id="carte-comparaison-var"><p class="attente">Reconstitution de l\'historique…</p></div>' +
    '<div class="colonne-enveloppe">' + carteCompositionEnveloppe(P, e, lignes) + carteJourEnveloppe(e, lignes) + '</div></div>';
  h += carteLignesEnveloppe(P, e, lignes);
  zone.innerHTML = h;
  brancherAller(zone);
  qq('[data-choix-enveloppe]', zone).forEach(function (b) {
    b.addEventListener('click', function () {
      etat.enveloppeChoisie = b.dataset.choixEnveloppe; memoriser('enveloppeChoisie', etat.enveloppeChoisie);
      dessinerEnveloppes(); dessinerLateral(etat.patrimoine);
    });
  });
  brancherNouvelleEnveloppe(zone);
  dessinerLateral(P);
  chargerComparaisonEnveloppe(code);
}

/* Création d'une enveloppe (fenêtre) : code, nom, type, banque. Ensuite, au choix, on reste sur
   sa page ou on va directement l'alimenter dans Imports. */
function brancherNouvelleEnveloppe(zone) {
  qq('[data-nouvelle-enveloppe]', zone).forEach(function (b) { b.addEventListener('click', ouvrirNouvelleEnveloppe); });
}

async function ouvrirNouvelleEnveloppe() {
  if (!etat.courtiers) { try { await chargerComptes(); } catch (e) { /* « Autre » reste possible */ } }
  ouvrirModale('<h2>Nouvelle enveloppe</h2><p class="aide">Une enveloppe = un compte chez une banque ou un courtier ' +
    '(compte-titres, PEA, portefeuille crypto, assurance vie…). Vous pourrez ensuite y importer un fichier ou saisir vos positions.</p>' +
    '<div class="formulaire formulaire-enveloppe">' +
    '<label>Type <select id="nv-type"><option value="CTO">Compte-titres (CTO)</option><option value="PEA">PEA</option>' +
      '<option value="CRYPTO">Crypto</option><option value="AUTRE">Autre (assurance vie, PEA-PME…)</option></select></label>' +
    '<label>Banque / courtier ' + champCourtier('id="nv-courtier"') + '</label>' +
    '<label>Code court <input id="nv-code" placeholder="ex. PEA-TR" maxlength="20"></label>' +
    '<label>Nom affiché <input id="nv-nom" placeholder="ex. PEA Trade Republic"></label></div>' +
    '<p class="aide" id="nv-message"></p>' +
    '<div class="barre-boutons"><button class="bouton" data-fermer-modale>Annuler</button><span class="espaceur"></span>' +
    '<button class="bouton" id="nv-creer">Créer</button><button class="bouton principal" id="nv-creer-importer">Créer et importer un fichier</button></div>');
  var codes = (etat.comptes || []).map(function (c) { return c.code; }).concat(((etat.patrimoine || {}).enveloppes || []).map(function (e) { return e.code; }));
  var libres = { CTO: 'Compte-titres', PEA: 'PEA', CRYPTO: 'Crypto', AUTRE: 'Enveloppe' };
  var touche = { code: false, nom: false };
  function proposer() {
    var t = q('#nv-type').value, c = q('#nv-courtier').value.trim();
    var sigle = c ? c.split(/\s+/).map(function (m) { return m[0]; }).join('').toUpperCase().replace(/[^A-Z0-9]/g, '') : '';
    if (!touche.code) {
      var code = t === 'AUTRE' ? 'AV' : t;
      if (codes.indexOf(code) >= 0 && sigle) code += '-' + sigle;
      var k = 2, base = code;
      while (codes.indexOf(code) >= 0) code = base + k++;
      q('#nv-code').value = code;
    }
    if (!touche.nom) q('#nv-nom').value = (libres[t] + (c ? ' ' + c : '')).trim();
  }
  q('#nv-type').addEventListener('change', proposer);
  q('#nv-courtier').addEventListener('input', proposer);
  q('#nv-code').addEventListener('input', function () { touche.code = true; });
  q('#nv-nom').addEventListener('input', function () { touche.nom = true; });
  qq('[data-fermer-modale]').forEach(function (b) { b.addEventListener('click', fermerModale); });
  proposer();
  async function creer(puisImporter) {
    var code = q('#nv-code').value.trim().toUpperCase();
    if (!code) { q('#nv-message').textContent = 'Donnez un code court à l\'enveloppe.'; return; }
    if (codes.indexOf(code) >= 0) { q('#nv-message').textContent = 'Le code ' + code + ' existe déjà : choisissez-en un autre.'; return; }
    try {
      await poster('/api/comptes', { action: 'creer', code: code, nom: q('#nv-nom').value.trim(), type: q('#nv-type').value,
                                     courtier: q('#nv-courtier').value.trim() });
      fermerModale();
      notifier('Enveloppe ' + code + ' créée.', 'succes');
      invaliderPatrimoine();
      try { await chargerComptes(); } catch (e) { /* liste relue plus tard */ }
      etat.enveloppeChoisie = code; memoriser('enveloppeChoisie', code);
      if (puisImporter) { activerPage('imports'); activerOngletImports('fichiers'); }
      else dessinerEnveloppes();
    } catch (e) { q('#nv-message').textContent = e.message; }
  }
  q('#nv-creer').addEventListener('click', function () { creer(false); });
  q('#nv-creer-importer').addEventListener('click', function () { creer(true); });
}

function chiffreEnveloppe(libelle, valeur, detail, aide, classe) {
  return '<div class="chiffre-enveloppe"' + (aide ? ' title="' + echapper(aide) + '"' : '') + '><span class="libelle">' + libelle + (aide ? ' ⓘ' : '') + '</span>' +
    '<span class="valeur' + (classe ? ' ' + classe : '') + '">' + valeur + '</span>' + (detail ? '<span class="detail">' + detail + '</span>' : '') + '</div>';
}

function classeSigne(v) { return vide(v) ? '' : (v >= 0 ? 'positif' : 'negatif'); }

function bandeauEnveloppe(P, e, lignes) {
  var v = e.variation_jour || {}, p = e.performance || {}, V = p.sur_versements;
  var avecCout = lignes.filter(function (l) { return !vide(l.pv_latente) && !vide(l.cout_total); });
  var pv = avecCout.reduce(function (s, l) { return s + l.pv_latente; }, 0), cout = avecCout.reduce(function (s, l) { return s + l.cout_total; }, 0);
  var T = ((P.tresorerie || {}).par_enveloppe || []).filter(function (x) { return x.code === e.code; })[0];
  var h = '<div class="carte bandeau-enveloppe"><div class="identite-enveloppe">' + pastilleEnveloppe(e) +
    '<div><h2>' + echapper(e.code) + (e.cloturee ? ' <span class="etiq grise">clôturée</span>' : '') + '</h2>' +
    '<p class="aide">' + echapper(e.nom || e.type || '') + (e.courtier_nom ? ' chez <b>' + echapper(e.courtier_nom) + '</b>' : '') +
    (p.depuis ? ' · depuis le ' + echapper(dateFr(p.depuis)) : '') + ' · ' + lignes.length + ' ligne(s)</p></div>' +
    '<div class="valeur-enveloppe"><span class="montant">' + euros(e.valeur, 2) + '</span>' +
    '<span class="sous">' + pastille(v.pct) + ' ' + signeNd(v.euros, 2, ' €') + ' <span class="aide">aujourd\'hui</span></span>' + ligneMouvement(v) +
    '<span class="aide">' + pctNd(e.poids, 1) + ' du patrimoine</span></div></div>';
  h += '<div class="chiffres-enveloppe">' +
    chiffreEnveloppe('Performance (TWR)', p.disponible ? signeNd(p.twr, 2) : 'n.d.', p.depuis ? 'depuis le ' + echapper(dateFr(p.depuis)) : echapper(p.raison || ''),
      'Rendement pondéré dans le temps, cumulé depuis le début : la qualité des placements, sans effet des versements.', classeSigne(p.twr)) +
    chiffreEnveloppe(p.xirr_annualise ? 'Rendement annualisé' : 'Rendement de la période', p.disponible ? signeNd(p.xirr, 2) + (p.xirr_annualise ? ' /an' : '') : 'n.d.', 'XIRR, dates des versements comprises',
      'Taux qui égalise versements et valeur actuelle, en tenant compte de la date de chaque flux.' + (p.xirr_annualise ? '' : ' Moins d\'un an d\'historique : non annualisé.'), classeSigne(p.xirr)) +
    chiffreEnveloppe('Gain réel', V ? signeNd(V.gain, 2, ' €') : (p.disponible ? signeNd(p.gain, 2, ' €') : 'n.d.'), V ? signeNd(V.pct, 2) + ' des versements' : '',
      V ? 'Valeur des titres + espèces (' + nb(V.especes, 2) + ' €) − versements nets (' + nb(V.versements, 2) + ' €). Hors intérêts des espèces : ' + nb(V.pct_hors_interets, 2) + ' %.' : 'Valeur − apports nets.', classeSigne(V ? V.gain : p.gain)) +
    chiffreEnveloppe('Plus-values latentes', avecCout.length ? signe(pv, 2, ' €').replace(/<[^>]+>/g, '') : 'n.d.', cout ? signe(pv / cout * 100, 2) + ' sur ' + euros(cout, 0) + ' investis' : '',
      'Valeur − prix de revient (PRU) des lignes encore détenues' + (lignes.length > avecCout.length ? ' ; ' + (lignes.length - avecCout.length) + ' ligne(s) sans PRU non comptée(s)' : '') + '.', classeSigne(pv)) +
    chiffreEnveloppe('Versements nets', V ? euros(V.versements, 2) : 'n.d.', 'dépôts − retraits', 'Argent réellement versé sur l\'enveloppe, retraits déduits.') +
    chiffreEnveloppe('Espèces', T ? (T.versement_manquant ? '<span class="texte-orange">à compléter</span>' : euros(T.especes, 2)) : 'n.d.', 'tenues à part',
      'Espèces reconstituées à partir des transactions ; comptées dans la trésorerie, jamais dans la valeur de l\'enveloppe.') +
    '</div></div>';
  return h;
}

/* Colonne de droite : de quoi est faite l'enveloppe (classes et principales lignes). */
function carteCompositionEnveloppe(P, e, lignes) {
  var total = lignes.reduce(function (s, l) { return s + (l.valeur || 0); }, 0);
  if (!total) return '<div class="carte"><h2>Composition</h2><p class="aide">Aucune ligne détenue.</p></div>';
  var classes = {};
  lignes.forEach(function (l) { if (l.valeur) classes[l.categorie] = (classes[l.categorie] || 0) + l.valeur; });
  var parts = Object.keys(classes).sort(function (a, b) { return classes[b] - classes[a]; }).map(function (nom) {
    return { nom: nom, poids: classes[nom] / total * 100, couleur: couleurClasse(P, nom) }; });
  var top = lignes.slice().sort(function (a, b) { return (b.valeur || 0) - (a.valeur || 0); }).slice(0, 5);
  return '<div class="carte composition-enveloppe"><h2>Composition</h2><div class="kpi-repartition">' + donut(parts) +
    '<div class="legende">' + parts.map(function (x) {
      return '<div><i style="background:' + x.couleur + '"></i><span>' + echapper(x.nom) + '</span><b>' + nb(x.poids, 1) + ' %</b></div>'; }).join('') + '</div></div>' +
    '<h3>Principales lignes</h3>' + top.map(function (l) {
      var pds = l.valeur / total * 100;
      return '<div class="barre-ligne" data-societe-ligne="' + echapper(l.ticker) + '" title="' + echapper(l.nom) + '">' + monogramme(l.ticker) +
        '<span class="nom">' + echapper(l.nom) + '</span><b>' + nb(pds, 1) + ' %</b>' +
        '<span class="jauge"><i style="width:' + Math.min(100, pds).toFixed(1) + '%;background:' + couleurClasse(P, l.categorie) + '"></i></span></div>';
    }).join('') + '</div>';
}

/* Ce qui a fait bouger l'enveloppe : effet en euros de chaque ligne sur la séance du jour ;
   places fermées (week-end, nuit) : la dernière séance de chaque titre, signalée comme telle.
   Effet = valeur × r ÷ (1 + r) (la valeur est aux cours actuels). */
function carteJourEnveloppe(e, lignes) {
  var duJour = lignes.filter(function (l) { return !vide(l.variation_jour_eur) && Math.abs(l.variation_jour_eur) >= 0.005; });
  var derniere = !duJour.length;
  var avec = (derniere ? lignes.map(function (l) {
      var r = variationSeance(l);
      return vide(r) || vide(l.valeur) ? null : { l: l, eur: l.valeur * r / (100 + r) };
    }).filter(Boolean) : duJour.map(function (l) { return { l: l, eur: l.variation_jour_eur }; }))
    .filter(function (x) { return Math.abs(x.eur) >= 0.005; })
    .sort(function (a, b) { return b.eur - a.eur; });
  var h = '<div class="carte jour-enveloppe"><div class="titre-carte"><h2>' + (derniere ? 'Dernière séance' : 'Aujourd\'hui') + '</h2>' +
    '<span class="aide">' + (derniere ? 'places fermées · effet de chaque ligne' : 'effet de chaque ligne') + '</span></div>';
  if (!avec.length) return h + '<p class="aide">Aucune variation de cours connue pour les titres de cette enveloppe.</p></div>';
  var choix = avec.length > 6 ? avec.slice(0, 3).concat(avec.slice(-3)) : avec;
  var maxi = Math.max.apply(null, choix.map(function (x) { return Math.abs(x.eur); })) || 1;
  var total = avec.reduce(function (s, x) { return s + x.eur; }, 0);
  return h + choix.map(function (x) {
    var v = x.eur, larg = Math.abs(v) / maxi * 50;
    return '<div class="effet-ligne" data-societe-ligne="' + echapper(x.l.ticker) + '"><span class="nom" title="' + echapper(x.l.nom) + '">' + echapper(x.l.nom) + '</span>' +
      '<span class="barre-effet"><i class="' + (v >= 0 ? 'positif' : 'negatif') + '" style="width:' + larg.toFixed(1) + '%;' + (v >= 0 ? 'left:50%' : 'right:50%') + '"></i></span>' +
      '<b class="' + (v >= 0 ? 'positif' : 'negatif') + '">' + (v >= 0 ? '+' : '') + nb(v, 2) + ' €</b></div>';
  }).join('') + '<p class="aide">' + (avec.length > 6 ? '3 plus forts effets positifs et négatifs sur ' + avec.length + ' lignes. ' : '') +
    (derniere ? 'Somme des dernières séances : ' : 'Total : ') + '<b>' + (total >= 0 ? '+' : '') + nb(total, 2) + ' €</b>' +
    (derniere ? ' (chaque titre sur sa propre dernière séance, au change actuel)' : '') + '.</p></div>';
}

function carteLignesEnveloppe(P, e, lignes) {
  var h = '<div class="carte"><div class="titre-carte"><div><h2>Lignes de l\'enveloppe ' + echapper(e.code) + '</h2>' +
    '<span class="aide">prix de revient et plus-values latentes · cliquez une ligne pour ouvrir sa fiche</span></div></div>';
  if (!lignes.length) return h + '<p class="aide">Aucune ligne détenue.</p></div>';
  var col = [
    { cle: 'nom', titre: 'Titre', rendu: function (l) {
        return '<span class="cellule-titre" data-societe-ligne="' + echapper(l.ticker) + '">' + monogramme(l.ticker) +
          '<span><span class="nom">' + echapper(l.nom) + '</span><span class="tick">' + echapper(l.categorie || '') + '</span></span></span>'; } },
    { cle: 'quantite', titre: 'Qté', num: true, rendu: function (l) { return quantite(l.quantite); } },
    { cle: 'pru', titre: 'PRU', num: true, aide: 'Prix de revient unitaire, en euros, frais compris', rendu: function (l) { return vide(l.pru) ? nd('Prix de revient inconnu') : nb(l.pru, l.pru < 1 ? 4 : 2) + ' €'; } },
    { cle: 'prix', titre: 'Cours', num: true, rendu: function (l) {
        if (vide(l.prix)) return nd(infoCours(l));
        return '<span title="' + echapper(infoCours(l)) + '"' + (l.cours_perime || l.prix_estime ? ' class="perime"' : '') + attributCours(l.ticker, l.prix) + '>' +
          nb(l.prix, l.prix < 1 ? 4 : 2) + ' ' + echapper(l.devise || '') + '</span>'; } },
    { cle: 'valeur', titre: 'Valeur', num: true, rendu: function (l) { return euros(l.valeur, 2); } },
    { cle: 'variation_jour_pct', titre: 'Séance', num: true, tri: variationSeance, rendu: function (l) { return celluleVariation(l); } },
    { cle: 'pv_latente', titre: '+/- latente', num: true, aide: 'Valeur − prix de revient', rendu: function (l) {
        return vide(l.pv_latente) ? nd('Prix de revient inconnu') : '<span class="cellule-jour"><b>' + signe(l.pv_latente, 2, ' €') + '</b><small>' + signeNd(l.pv_latente_pct, 1) + '</small></span>'; } },
    { cle: 'poids_compte', titre: 'Poids', num: true, aide: 'Poids dans l\'enveloppe', rendu: function (l) { return pctNd(l.poids_compte, 1); } }
  ];
  var total = lignes.reduce(function (s, l) { return s + (l.valeur || 0); }, 0);
  return h + tableauTriable(col, lignes, { cle: 'valeur', sens: -1 }, 'compact petit table-positions') +
    '<div class="pied-positions"><span>Total ' + echapper(e.code) + ' · ' + lignes.length + ' ligne(s)</span><span>' + euros(total, 2) + '</span></div></div>';
}

/* Comparaison à l'indice : l'enveloppe seule, base 100, versements exclus ; « Mon capital » est
   proposé comme référence, à côté des ETF de référence. */
async function chargerComparaisonEnveloppe(code) {
  if (!etat.historiqueCapital) {
    try { etat.historiqueCapital = await appel('/api/patrimoine/historique'); }
    catch (e) { var z = q('#carte-comparaison-var'); if (z) z.innerHTML = '<p class="message erreur">Historique indisponible : ' + echapper(e.message) + '</p>'; return; }
  }
  var H = etat.historiqueCapital, z2 = q('#carte-comparaison-var');
  if (!z2 || etat.enveloppeChoisie !== code) return;
  if (!H.disponible || !H.variations || !H.variations.comptes[code]) {
    z2.innerHTML = '<h2>Comparaison aux indices</h2><p class="aide">' + echapper(H.raison || 'Pas encore d\'historique pour cette enveloppe.') + '</p>';
    return;
  }
  etat.comparaisonVar = { V: H.variations, comptes: [code], capitalReference: true };
  dessinerComparaisonVariations();
}

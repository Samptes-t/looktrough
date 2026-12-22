/* Looktrough — Patrimoine → Réconciliation du gain.
   Décompose le gain de chaque enveloppe et du total, au même instant de prix que
   le tableau de bord, et vérifie au centime :
     gain = valeur − apports nets = latent + réalisé + dividendes − frais isolés.
   Calcul : patrimoine.reconciliation_gain (serveur). */

'use strict';

async function dessinerReconciliationGain() {
  var zone = q('#pat-gain');
  zone.innerHTML = '<p class="attente">Réconciliation en cours…</p>';
  var R;
  try { R = await appel('/api/patrimoine/reconciliation-gain'); }
  catch (e) { zone.innerHTML = '<div class="carte"><p class="message erreur">Réconciliation impossible : ' + echapper(e.message) + '</p></div>'; return; }
  zone.innerHTML = rendreReconciliationGain(R);
  brancherAller(zone);
  var b = q('#btn-recalculer-gain');
  if (b) b.addEventListener('click', dessinerReconciliationGain);
}

function montantRec(v, signeVisible) {
  if (vide(v)) return nd();
  if (signeVisible) return signe(v, 2, ' €');
  return nb(v, 2) + ' €';
}

function rendreReconciliationGain(R) {
  var E = R.enveloppes, T = R.total, colonnes = E.concat([Object.assign({ code: 'Total', total: true }, T)]);
  var P = etat.patrimoine;
  var memeInstant = P && !vide(P.valeur_totale) && Math.abs(P.valeur_totale - R.valeur_totale_tableau) < 0.005;
  var h = '<div class="titre-carte"><div><h2 style="margin:0">Réconciliation du gain</h2>' +
    '<p class="aide" style="margin:.2rem 0 0">Cours du ' + echapper(R.date) + ' — les mêmes que le tableau de bord' +
    (P && !memeInstant ? ' <span class="texte-orange">(le tableau de bord affiché date d\'un autre instant : actualisez-le pour comparer)</span>' : '') +
    '.</p></div><button class="bouton" id="btn-recalculer-gain">↻ Recalculer</button></div>';

  // Verdict
  var fautes = colonnes.filter(function (c) { return !c.conforme; });
  h += '<div class="carte ' + (fautes.length ? 'alerte' : 'verdict-ok') + '"><p style="margin:0"><b>' +
    (fautes.length ? fautes.length + ' écart(s) détecté(s)' : 'Identité vérifiée au centime pour chaque enveloppe et pour le total') + '</b> : ' +
    'gain = valeur actuelle − apports nets = latent + plus-values réalisées + dividendes − frais isolés.</p>' +
    fautes.map(function (c) {
      return '<p style="margin:.4rem 0 0"><b>' + echapper(c.code) + '</b> : écart ' + montantRec(c.ecart, true) + (c.cause ? ' — ' + echapper(c.cause) : '') + '</p>';
    }).join('') + '</div>';

  // Tableau principal
  function ligne(libelle, cle, options) {
    options = options || {};
    return '<tr class="' + (options.classe || '') + '"><th>' + libelle + (options.aide ? ' <span class="aide" title="' + echapper(options.aide) + '">ⓘ</span>' : '') + '</th>' +
      colonnes.map(function (c) {
        var v = typeof cle === 'function' ? cle(c) : c[cle];
        return '<td class="num">' + (typeof v === 'string' ? v : montantRec(v, options.signe)) + '</td>';
      }).join('') + '</tr>';
  }
  h += '<div class="carte"><div class="defilement"><table class="compact table-rec"><thead><tr><th></th>' +
    colonnes.map(function (c) { return '<th class="num">' + echapper(c.code) + (c.mode ? '<br><span class="aide">' + echapper(c.mode) + '</span>' : '') + '</th>'; }).join('') +
    '</tr></thead><tbody>' +
    ligne('Valeur actuelle', 'valeur') +
    ligne('Apports nets', 'apports_nets', { aide: 'Argent mis dans l\'enveloppe moins argent récupéré. Sans suivi des espèces : achats (frais compris) − ventes − dividendes + frais isolés. Avec suivi : dépôts − retraits + intérêts.' }) +
    ligne('<b>Gain</b> = valeur − apports', 'gain', { signe: true, classe: 'rec-total' }) +
    ligne('Gain latent', 'latent', { signe: true, aide: 'Valeur − prix de revient (frais d\'achat compris) des lignes détenues.' }) +
    ligne('+ Plus-values réalisées', 'realise', { signe: true, aide: 'Ventes (frais de vente déduits) − prix de revient sorti, lignes soldées comprises.' }) +
    ligne('+ Dividendes', 'dividendes', { signe: true, aide: 'Nets des retenues et frais.' }) +
    ligne('− Frais isolés', function (c) { return vide(c.frais_isoles) ? null : (-c.frais_isoles || 0); }, { signe: true, aide: 'Frais et taxes hors achat / vente (droits de garde…). Les frais d\'achat et de vente sont déjà dans le prix de revient et le réalisé.' }) +
    ligne('<b>= Somme</b>', 'somme', { signe: true, classe: 'rec-total' }) +
    ligne('Écart', function (c) {
      return vide(c.ecart) ? nd() : (c.conforme ? '<span class="positif">0,00 € ✓</span>' : '<b class="negatif">' + signe(c.ecart, 2, ' €').replace(/<[^>]+>/g, '') + '</b>');
    }) +
    '</tbody><tbody class="rec-info">' +
    ligne('Frais d\'achat / vente (pour info)', 'frais_transactions', { aide: 'Déjà inclus dans le prix de revient et le réalisé : ne pas les retrancher une seconde fois.' }) +
    ligne('Intérêts des espèces (pour info)', function (c) {
      return c.total ? (vide(c.interets) ? nd() : nb(c.interets, 2) + ' €') : nb(c.interets || 0, 2) + ' € <span class="aide">' + echapper(c.interets_traitement) + '</span>';
    }) +
    ligne('Suivi depuis', function (c) { return c.total ? '' : echapper(c.depuis || 'n.d.'); }) +
    '</tbody></table></div></div>';

  // Lignes soldées
  var soldees = [];
  E.forEach(function (e) { e.soldees.forEach(function (s) { soldees.push(Object.assign({ compte: e.code }, s)); }); });
  h += '<div class="carte"><div class="titre-carte"><h2>Lignes vendues (plus-values réalisées)</h2><span class="aide">absentes du gain latent</span></div>' +
    (soldees.length ? '<table class="compact petit"><thead><tr><th>Titre</th><th>Enveloppe</th><th class="num">Réalisé</th><th class="num">Dividendes</th></tr></thead><tbody>' +
      soldees.map(function (s) {
        return '<tr><td class="nom-actif" title="' + echapper(s.ticker) + '">' + echapper(s.nom) + '</td><td>' + echapper(s.compte) + '</td>' +
          '<td class="num">' + montantRec(s.realise, true) + '</td><td class="num">' + montantRec(s.dividendes) + '</td></tr>';
      }).join('') + '</tbody></table>' : '<p class="attente">Aucune ligne entièrement vendue.</p>') + '</div>';

  // Périmètre
  var Pm = R.perimetre;
  var sansPru = [], sansCours = [];
  E.forEach(function (e) { e.sans_pru.forEach(function (t) { sansPru.push(t + ' (' + e.code + ')'); }); e.sans_cours.forEach(function (t) { sansCours.push(t + ' (' + e.code + ')'); }); });
  h += '<div class="carte"><h2>Périmètre exact</h2><ul class="perimetre-rec">' +
    '<li><b>Lignes exclues des calculs</b> : ' + (Pm.exclus.length ? Pm.exclus.map(function (x) {
      return echapper(x.nom) + ' (' + echapper(x.compte) + ', ' + quantite(x.quantite) + ' parts)'; }).join(', ') +
      ' — ni dans la valeur, ni dans les apports, ni dans le gain. <a href="#" data-aller="positions">Modifier</a>' : 'aucune') + '</li>' +
    '<li><b>Espèces suivies</b> : ' + (Pm.especes_suivies.length ? echapper(Pm.especes_suivies.join(', ')) : 'aucune enveloppe') +
    ' · <b>non suivies</b> : ' + (Pm.especes_non_suivies.length ? echapper(Pm.especes_non_suivies.join(', ')) + ' (solde espèces et intérêts ignorés ; les achats comptent comme apports)' : 'aucune') + '</li>' +
    '<li><b>Lignes sans prix de revient</b> : ' + (sansPru.length ? echapper(sansPru.join(', ')) + ' — absentes du latent, donc écart attendu' : 'aucune') + '</li>' +
    '<li><b>Lignes sans cours</b> : ' + (sansCours.length ? echapper(sansCours.join(', ')) + ' — hors valeur' : 'aucune') + '</li></ul></div>';

  // Pourquoi les chiffres du tableau de bord pouvaient différer
  h += '<div class="carte"><h2>Pourquoi des chiffres différents ailleurs</h2><ul class="perimetre-rec">' +
    '<li><b>Gain latent (' + montantRec(T.latent, true) + ') ≠ gain total (' + montantRec(T.gain, true) + ')</b> : le latent ne voit que les lignes encore détenues. ' +
      'La différence est le réalisé (' + montantRec(T.realise, true) + '), les dividendes (' + montantRec(T.dividendes, true) + ') et les frais isolés (' + montantRec(T.frais_isoles) + ').</li>' +
    '<li><b>Somme des enveloppes = total</b> : ' + montantRec(E.reduce(function (s, e) { return s + (e.gain || 0); }, 0), true) + ' = ' + montantRec(T.gain, true) +
      '. Avant correction, la courbe du capital valorisait le dernier jour aux cours de clôture (et non aux cours du tableau de bord) ' +
      'et ignorait la perte ou le gain du tout premier jour : d\'où un « gain depuis le début » légèrement différent.</li>' +
    '<li><b>« Variation » du graphique ≠ valeur totale</b> : sur une période, la variation est valeur de fin − valeur de la veille du début. ' +
      'Depuis le début, elle vaut désormais la valeur totale (rien n\'était investi la veille) et le graphique affiche valeur = apports nets + gain.</li>' +
    '<li><b>Performance en %</b> : TWR (apports sans effet), à distinguer de gain / apports nets = ' +
      (T.apports_nets ? signe(T.gain / T.apports_nets * 100, 2) : nd()) + ' (« ce que j\'ai gagné rapporté à ce que j\'ai mis »).</li>' +
    '</ul></div>';
  return h;
}

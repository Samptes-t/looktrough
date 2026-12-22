/* Looktrough — Patrimoine → Trésorerie et gain réel.
   Ce que chaque enveloppe a réellement rapporté à partir de l'argent versé :
     gain réel = valeur des titres + espèces reconstituées − (versements − retraits − coût des lignes exclues).
   Un achat payé par une vente n'est pas un nouvel apport (contrairement aux « apports
   nets » quand les espèces ne sont pas suivies). Calcul : patrimoine.tresorerie_enveloppes. */

'use strict';

async function dessinerTresorerie() {
  var zone = q('#pat-tresorerie');
  zone.innerHTML = '<p class="attente">Reconstitution de la trésorerie…</p>';
  var R;
  try { R = await appel('/api/patrimoine/tresorerie'); }
  catch (e) { zone.innerHTML = '<div class="carte"><p class="message erreur">Calcul impossible : ' + echapper(e.message) + '</p></div>'; return; }
  zone.innerHTML = rendreTresorerie(R);
  brancherTresorerie(R);
}

function rendreTresorerie(R) {
  var E = R.enveloppes, T = R.total, cols = E.concat([Object.assign({ code: 'Total', total: true }, T)]);
  function euro(v, signeVisible) { return vide(v) ? nd() : (signeVisible ? signe(v, 2, ' €') : nb(v, 2) + ' €'); }
  function ligne(libelle, f, o) {
    o = o || {};
    return '<tr class="' + (o.classe || '') + '"><th>' + libelle + (o.aide ? ' <span class="aide" title="' + echapper(o.aide) + '">ⓘ</span>' : '') + '</th>' +
      cols.map(function (c) { var v = typeof f === 'function' ? f(c) : c[f]; return '<td class="num">' + (typeof v === 'string' ? v : euro(v, o.signe)) + '</td>'; }).join('') + '</tr>';
  }
  var h = '<div class="titre-carte"><div><h2 style="margin:0">Trésorerie et gain réel</h2>' +
    '<p class="aide" style="margin:.2rem 0 0">À partir de l\'argent réellement versé et retiré, espèces comprises. Cours du ' + echapper(R.date || '') +
    ' (ceux du tableau de bord).</p></div><button class="bouton" id="btn-recalculer-treso">↻ Recalculer</button></div>';

  var alertes = [];
  E.forEach(function (e) { e.alertes.forEach(function (a) { alertes.push('<p style="margin:.3rem 0"><b>' + echapper(e.code) + '</b> : ' + echapper(a) + '</p>'); }); });
  if (alertes.length) h += '<div class="carte alerte">' + alertes.join('') + '</div>';

  h += '<div class="carte"><div class="defilement"><table class="compact table-rec"><thead><tr><th></th>' +
    cols.map(function (c) { return '<th class="num">' + echapper(c.code) + '</th>'; }).join('') + '</tr></thead><tbody>' +
    ligne('Versements', 'depots', { aide: 'Dépôts sur l\'enveloppe (virements entrants), y compris les transferts depuis une autre enveloppe.' }) +
    ligne('− Retraits', function (c) { return -c.retraits || 0; }, { signe: true }) +
    ligne('<span class="aide">dont transferts internes</span>', 'transferts_internes', { signe: true,
      aide: 'Argent passé d\'une enveloppe à une autre (ex. achat de crypto payé par le compte espèces du CTO) : il s\'annule dans le total.' }) +
    ligne('<b>= Versements nets</b>', 'versements_nets', { classe: 'rec-total' }) +
    ligne('− Coût net des lignes exclues', function (c) { return -c.cout_exclus || 0; }, { signe: true,
      aide: 'Argent parti dans les lignes exclues des calculs (private equity) : retiré du capital engagé, ni gagné ni perdu ici.' }) +
    ligne('<b>= Capital engagé</b>', 'capital_engage', { classe: 'rec-total' }) +
    ligne('Valeur des titres', 'valeur_titres') +
    ligne('+ Espèces reconstituées', 'especes', { aide: 'Solde de tous les mouvements d\'argent : versements − retraits − achats (frais compris) + ventes + dividendes nets + intérêts − frais.' }) +
    ligne('<b>= Valeur totale</b>', 'valeur', { classe: 'rec-total' }) +
    ligne('<b>Gain réel</b>', 'gain', { signe: true, classe: 'rec-total', aide: 'Valeur totale − capital engagé : ce que vous avez gagné par rapport à ce que vous avez réellement mis.' }) +
    ligne('<span class="aide">dont intérêts des espèces</span>', 'interets', { signe: true, aide: 'Rémunération du compte espèces : comptée dans le gain réel, mais pas dans la performance des placements.' }) +
    ligne('Gain des placements (hors intérêts)', 'gain_hors_interets', { signe: true }) +
    ligne('Rendement sur capital engagé', function (c) { return vide(c.rendement) ? nd() : signeNd(c.rendement, 2); }) +
    '</tbody></table></div>' +
    '<p class="aide">Le rendement rapporte le gain au capital engagé, sans tenir compte du moment des versements : un versement récent pèse autant ' +
    'qu\'un ancien. Pour juger les placements, le TWR (tableau de bord) neutralise ce moment.</p></div>';

  // Saisie d'un versement / retrait
  h += '<div class="carte"><h2>Ajouter un versement ou un retrait</h2>' +
    '<div class="formulaire ligne-formulaire">' +
    '<label>Enveloppe <select id="treso-compte">' + E.map(function (e) {
      return '<option value="' + e.compte_id + '">' + echapper(e.code) + '</option>'; }).join('') + '</select></label>' +
    '<label>Opération <select id="treso-type"><option value="DEPOT">Versement</option><option value="RETRAIT">Retrait</option></select></label>' +
    '<label>Date <input type="date" id="treso-date"></label>' +
    '<label>Montant (€) <input type="number" id="treso-montant" step="0.01" min="0"></label>' +
    '<button class="bouton principal" id="treso-ajouter">Enregistrer</button></div>' +
    '<p class="aide">À la date réelle du virement : elle compte pour la reconstitution des espèces jour par jour. ' +
    'Les versements importés (Trade Republic) sont déjà là ; inutile de les ressaisir.</p></div>';

  // Contrôle avec le solde du courtier
  h += '<div class="carte"><h2>Contrôle des espèces</h2><p class="aide">Saisissez le solde d\'espèces affiché par votre courtier : l\'écart avec ' +
    'la reconstitution révèle une opération manquante.</p><div class="defilement"><table class="compact"><thead><tr><th>Enveloppe</th>' +
    '<th class="num">Reconstitué</th><th class="num">Relevé chez le courtier</th><th class="num">Écart</th></tr></thead><tbody>' +
    E.map(function (e) {
      var r = e.releve || {};
      var ecart = vide(e.ecart_releve) ? '<span class="aide">—</span>' : (Math.abs(e.ecart_releve) < 0.005 ? '<span class="positif">0,00 € ✓</span>'
        : '<b class="negatif">' + signe(e.ecart_releve, 2, ' €').replace(/<[^>]+>/g, '') + '</b>');
      return '<tr><td>' + echapper(e.code) + '</td><td class="num">' + euro(e.especes) + '</td>' +
        '<td class="num"><input type="number" step="0.01" class="treso-releve" data-code="' + echapper(e.code) + '" value="' +
        (vide(r.montant) ? '' : r.montant) + '" style="width:8rem"> <span class="aide">' + echapper(r.date || '') + '</span></td>' +
        '<td class="num">' + ecart + '</td></tr>';
    }).join('') + '</tbody></table></div>' +
    '<div class="barre-boutons"><button class="bouton" id="treso-releves">Enregistrer les relevés</button></div></div>';
  return h;
}

function brancherTresorerie(R) {
  q('#btn-recalculer-treso').addEventListener('click', dessinerTresorerie);
  q('#treso-date').value = new Date().toISOString().slice(0, 10);
  q('#treso-ajouter').addEventListener('click', async function () {
    var montant = parseFloat(q('#treso-montant').value), date = q('#treso-date').value;
    if (!(montant > 0) || !date) { notifier('Indiquez une date et un montant positif.', 'erreur'); return; }
    try {
      await poster('/api/transactions', { action: 'ajouter', compte_id: parseInt(q('#treso-compte').value, 10),
        transaction: { type: q('#treso-type').value, date: date, montant: montant, devise: 'EUR' } });
      notifier('Enregistré.', 'succes');
      invaliderPatrimoine(); chargerPatrimoine(); etat.historiqueCapital = null;
      dessinerTresorerie();
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  q('#treso-releves').addEventListener('click', async function () {
    var releves = {}, jour = new Date().toISOString().slice(0, 10);
    qq('.treso-releve').forEach(function (i) {
      var v = parseFloat(i.value);
      if (!isNaN(v)) releves[i.dataset.code] = { montant: v, date: jour };
    });
    try { await poster('/api/reglages', { cle: 'soldes_courtier', valeur: releves }); notifier('Relevés enregistrés.', 'succes'); dessinerTresorerie(); }
    catch (e) { notifier(e.message, 'erreur'); }
  });
}

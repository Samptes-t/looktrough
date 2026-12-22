/* Looktrough — Imports → Accès mobile (phase 4), côté PC.
   Le navigateur du PC chiffre l'instantané avec la clé dérivée de la phrase
   secrète (Chiffrement, /mobile/chiffrement.js), puis le confie au serveur
   local qui le dépose sur le Worker. Ni le serveur local ni Cloudflare ne
   voient la phrase ou le contenu en clair. */

'use strict';

var MOB = { etat: null, cle: null, minuteur: null, enCours: false };
var SYNCHRO_MINUTES = 15;

async function cleMobile() {
  if (MOB.cle) return MOB.cle;
  var memo = await Chiffrement.relire();
  if (memo && MOB.etat && memo.sel === MOB.etat.sel) MOB.cle = memo.cle;
  return MOB.cle;
}

async function dessinerMobile() {
  var zone = q('#pat-mobile');
  zone.innerHTML = '<p class="attente">Chargement…</p>';
  try { MOB.etat = await appel('/api/mobile/etat'); }
  catch (e) { zone.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; return; }
  var E = MOB.etat, cle = await cleMobile();
  var h = '<div class="carte"><h2>Accès mobile</h2><p class="aide">Consultez votre patrimoine sur le téléphone, même PC éteint. ' +
    'Le PC calcule, <b>chiffre</b> un instantané dans ce navigateur et le dépose chez Cloudflare (gratuit), qui ne peut pas le lire. ' +
    'Le téléphone le déchiffre avec votre phrase secrète et recalcule les valeurs avec des cours frais (différés). ' +
    'Seules les watchlists se modifient depuis le téléphone ; le PC intègre ces changements à sa synchronisation.</p>' +
    '<div class="etapes">' +
      etape(1, 'Phrase secrète', !!cle) +
      etape(2, 'Aperçu sur ce PC', false, true) +
      etape(3, 'Publication chez Cloudflare', E.deploye) +
      etape(4, 'Téléphone configuré', false, true) +
    '</div></div>';

  // 1. Phrase secrète
  h += '<div class="carte"><h3>1. Phrase secrète</h3>' + (cle
    ? '<p><span class="etiq verte">Clé présente dans ce navigateur</span> (non exportable). <button class="bouton-mini" id="mob-oublier">Changer de phrase</button></p>'
    : (E.deploye ? '<p class="message erreur">Le téléphone est déjà configuré, mais la clé n\'est pas dans ce navigateur (nouvelle ' +
        'fenêtre du logiciel, autre navigateur…) : <b>aucune synchronisation n\'est possible</b>. Saisissez <b>la même phrase</b> ' +
        'que sur le téléphone : la même clé en sera tirée, et le téléphone sera de nouveau mis à jour.</p>' : '') +
      '<p class="aide">Choisissez une phrase longue (au moins 5 mots, ou 20 caractères). Elle n\'est stockée nulle part : ' +
      'seule une clé non exportable en est tirée, ici et sur le téléphone. <b>Perdue, elle ne se récupère pas</b> : il suffira ' +
      'd\'en choisir une autre et de reconfigurer le téléphone.</p><div class="formulaire">' +
      '<label class="large">Phrase secrète <input type="password" id="mob-phrase" autocomplete="new-password"></label>' +
      '<label class="large">Confirmation <input type="password" id="mob-phrase2" autocomplete="new-password"></label>' +
      '<button class="bouton principal" id="mob-cle">Enregistrer la clé</button></div>') + '</div>';

  // 2. Aperçu local
  h += '<div class="carte"><h3>2. Aperçu sur ce PC</h3><p class="aide">Ouvre l\'application mobile telle qu\'elle sera publiée, ' +
    'servie par ce PC, avec le vrai chiffrement : idéal pour vérifier avant de créer le compte Cloudflare. Réduisez la ' +
    'fenêtre ou passez le navigateur en affichage téléphone.</p><button class="bouton" id="mob-apercu"' + (cle ? '' : ' disabled') +
    '>Préparer l\'aperçu et l\'ouvrir</button></div>';

  // 3. Publication
  h += '<div class="carte"><h3>3. Publication chez Cloudflare</h3>' + (E.deploye
    ? '<p><span class="etiq verte">Publié</span> <a href="' + echapper(E.url) + '" target="_blank" rel="noopener">' + echapper(E.url) + '</a></p>' +
      '<p class="aide">Dernière synchronisation : <b>' + echapper(E.derniere_publication || 'jamais') + '</b>' +
      (E.derniere_taille ? ' · ' + nb(E.derniere_taille / 1024, 0) + ' Ko chiffrés' : '') + '</p>' +
      '<div class="barre-boutons"><button class="bouton principal" id="mob-synchro"' + (cle ? '' : ' disabled') + '>Synchroniser maintenant</button>' +
      '<label class="case"><input type="checkbox" id="mob-auto"' + (E.synchro_auto ? ' checked' : '') + '> Toutes les ' + SYNCHRO_MINUTES +
      ' min tant que Looktrough est ouvert, et à l\'ouverture</label>' +
      '<button class="bouton" id="mob-diag">Tester les cours depuis Cloudflare</button></div><div id="mob-diag-resultat"></div>' +
      '<details><summary>Republier (mise à jour de l\'application mobile)</summary>' + formulairePublication() + '</details>'
    : formulairePublication()) + '</div>';

  // 4. Téléphone
  h += '<div class="carte"><h3>4. Téléphone</h3>' + (E.lien_telephone
    ? '<p class="aide">Envoyez-vous ce lien (par exemple dans une note ou un message à vous-même) et ouvrez-le sur le téléphone, ' +
      'une seule fois. Il contient le jeton de lecture : ne le partagez pas. Tapez ensuite la phrase secrète, puis ' +
      '« Ajouter à l\'écran d\'accueil » dans le menu du navigateur.</p>' +
      '<div class="formulaire"><label class="large">Lien de configuration <input type="password" id="mob-lien" value="' + echapper(E.lien_telephone) + '" readonly></label>' +
      '<button class="bouton-mini" id="mob-voir">Afficher</button><button class="bouton-mini" id="mob-copier">Copier</button></div>' +
      '<p class="aide">Téléphone perdu ? <button class="bouton-mini danger" id="mob-revoquer">Révoquer ce lien</button> puis republiez : ' +
      'l\'ancien lien cessera de fonctionner. Changez aussi la phrase secrète si elle a pu être vue.</p>'
    : '<p class="attente">Disponible après la publication.</p>') + '</div>';
  // 5. Section « Marchés » du téléphone
  h += '<div class="carte"><h3>Indices affichés sur le téléphone</h3><p class="aide">Section « Marchés » de l\'écran Watchlists. ' +
    'Une ligne par indice : <code>SYMBOLE ; Nom</code> (symbole Yahoo Finance, ex. <code>^FCHI ; CAC 40</code>). ' +
    'Prise en compte à la prochaine synchronisation.</p><textarea id="mob-indices" rows="6" class="large">' +
    echapper((E.indices || []).map(function (i) { return i.ticker + ' ; ' + i.nom; }).join('\n')) + '</textarea>' +
    '<div class="barre-boutons"><button class="bouton" id="mob-indices-ok">Enregistrer les indices</button></div></div>';
  zone.innerHTML = h;
  brancherMobile();
  var bi = q('#mob-indices-ok');
  if (bi) bi.addEventListener('click', async function () {
    try {
      var r = await poster('/api/mobile/indices', { texte: q('#mob-indices').value });
      notifier(r.indices.length + ' indice(s) enregistré(s).', 'succes');
    } catch (e) { notifier(e.message, 'erreur'); }
  });
}

function etape(n, titre, fait, neutre) {
  return '<span class="etape' + (fait ? ' faite' : '') + '">' + (fait ? '✓' : n) + ' ' + titre + '</span>';
}

function formulairePublication() {
  return '<p class="aide">Publie l\'application et l\'espace de stockage chiffré sur votre compte Cloudflare gratuit, par l\'API ' +
    'officielle (rien à installer). Le jeton d\'API sert une fois et <b>n\'est pas enregistré</b>. Marche à suivre détaillée : ' +
    '<code>code/mobile/GUIDE_DEPLOIEMENT.md</code>.</p><div class="formulaire">' +
    '<label class="large">Identifiant du compte (Account ID) <input id="mob-compte" value="' + echapper((MOB.etat && MOB.etat.compte) || '') + '" autocomplete="off"></label>' +
    '<label class="large">Jeton d\'API <input type="password" id="mob-jeton" autocomplete="off"></label>' +
    '<button class="bouton principal" id="mob-publier">Publier</button></div>';
}

function brancherMobile() {
  function sur(id, f) { var el = q('#' + id); if (el) el.addEventListener('click', f); }
  sur('mob-cle', async function () {
    var p1 = q('#mob-phrase').value, p2 = q('#mob-phrase2').value;
    if (p1 !== p2) { notifier('Les deux saisies diffèrent.', 'erreur'); return; }
    if (p1.length < 20 && p1.trim().split(/\s+/).length < 5) { notifier('Phrase trop courte : au moins 5 mots ou 20 caractères.', 'erreur'); return; }
    voile(true, 'Dérivation de la clé…');
    q('#voile-detail').textContent = Chiffrement.ITERATIONS.toLocaleString('fr-FR') + ' itérations PBKDF2';
    try {
      var cle = await Chiffrement.deriverCle(p1, MOB.etat.sel);
      await Chiffrement.memoriser(cle, MOB.etat.sel);
      MOB.cle = cle;
      notifier('Clé enregistrée dans ce navigateur.', 'succes');
      alerteCleMobile(false);
    } catch (e) { notifier(e.message, 'erreur'); }
    voile(false);
    if (MOB.cle && MOB.etat.deploye) { await synchroniser(true); programmerSynchro(); }
    dessinerMobile();
  });
  sur('mob-oublier', async function () {
    if (!confirm('Oublier la clé de ce navigateur ? Il faudra choisir une phrase et reconfigurer le téléphone.')) return;
    await Chiffrement.oublier(); MOB.cle = null; dessinerMobile();
  });
  sur('mob-apercu', async function () {
    var paquet = await preparerPaquet();
    if (!paquet) return;
    try {
      await poster('/api/mobile/apercu', { paquet: paquet });
      window.open('/mobile/#lecture=apercu-local', '_blank');
    } catch (e) { notifier(e.message, 'erreur'); }
  });
  sur('mob-publier', async function () {
    var compte = q('#mob-compte').value.trim(), jeton = q('#mob-jeton').value.trim();
    if (!compte || !jeton) { notifier('Identifiant du compte et jeton d\'API requis.', 'erreur'); return; }
    voile(true, 'Publication chez Cloudflare…');
    try {
      await poster('/api/mobile/deployer', { compte: compte, jeton: jeton });
      q('#mob-jeton').value = '';
      notifier('Application publiée.', 'succes');
      MOB.etat = await appel('/api/mobile/etat');
      if (await cleMobile()) await synchroniser();
    } catch (e) { notifier(e.message, 'erreur'); }
    voile(false);
    dessinerMobile();
  });
  sur('mob-synchro', async function () { await synchroniser(true); dessinerMobile(); });
  sur('mob-diag', async function () {
    var z = q('#mob-diag-resultat');
    z.innerHTML = '<p class="attente">Interrogation de Yahoo depuis les serveurs de Cloudflare…</p>';
    try {
      var d = await appel('/api/mobile/diagnostic');
      z.innerHTML = d.yahoo_accessible
        ? '<p class="message succes">Yahoo répond depuis Cloudflare (' + d.reussis + '/' + d.essais + ', ' + d.duree_ms + ' ms) : le téléphone aura des cours frais (différés).</p>'
        : '<p class="message erreur">Yahoo ne répond pas correctement depuis Cloudflare (' + (d.reussis || 0) + '/' + (d.essais || 4) + ') : ' +
          'le téléphone affichera les cours de la dernière synchronisation, datés.</p><pre class="aide">' + echapper(JSON.stringify(d.detail || d, null, 1)).slice(0, 800) + '</pre>';
    } catch (e) { z.innerHTML = '<p class="message erreur">' + echapper(e.message) + '</p>'; }
  });
  var auto = q('#mob-auto');
  if (auto) auto.addEventListener('change', async function () {
    await poster('/api/reglages', { cle: 'mobile_synchro_auto', valeur: auto.checked });
    MOB.etat.synchro_auto = auto.checked; programmerSynchro();
  });
  sur('mob-revoquer', async function () {
    if (!confirm('Révoquer le lien du téléphone ? Il faudra republier (jeton d\'API) puis reconfigurer le téléphone.')) return;
    await poster('/api/mobile/revoquer'); dessinerMobile();
  });
  sur('mob-voir', function () { var c = q('#mob-lien'); c.type = c.type === 'password' ? 'text' : 'password'; });
  sur('mob-copier', async function () {
    try { await navigator.clipboard.writeText(q('#mob-lien').value); notifier('Lien copié.', 'succes'); }
    catch (e) { q('#mob-lien').type = 'text'; q('#mob-lien').select(); notifier('Copie automatique refusée : copiez le lien sélectionné.'); }
  });
}

/* Instantané en clair (serveur local) → chiffré ici. Retourne le paquet, ou null. */
async function preparerPaquet(silencieux) {
  var cle = await cleMobile();
  if (!cle) { if (!silencieux) notifier('Enregistrez d\'abord la phrase secrète.', 'erreur'); return null; }
  if (!silencieux) { voile(true, 'Préparation de l\'instantané…'); q('#voile-detail').textContent = 'Calcul, compression et chiffrement'; }
  try {
    var instantane = await appel('/api/mobile/instantane');
    return await Chiffrement.chiffrer(instantane, cle, MOB.etat.sel);
  } catch (e) {
    if (!silencieux) notifier('Préparation impossible : ' + e.message, 'erreur');
    return null;
  } finally { if (!silencieux) voile(false); }
}

async function synchroniser(manuel) {
  if (MOB.enCours) return;
  MOB.enCours = true;
  try {
    await fusionnerModifications(manuel);
    var paquet = await preparerPaquet(!manuel);
    if (!paquet) return;
    MOB.etat = await poster('/api/mobile/publier', { paquet: paquet });
    if (manuel) notifier('Instantané chiffré publié (' + nb(MOB.etat.derniere_taille / 1024, 0) + ' Ko).', 'succes');
  } catch (e) {
    if (manuel) notifier('Synchronisation impossible : ' + e.message, 'erreur');
  } finally { MOB.enCours = false; }
}

/* Modifications de watchlists faites sur le téléphone : bloc chiffré relu sur le Worker,
   déchiffré ici, fusionné par le serveur local (dernière modification gagnante). */
async function fusionnerModifications(manuel) {
  var cle = await cleMobile();
  if (!cle) return;
  try {
    var r = await appel('/api/mobile/modifications');
    if (!r.paquet) return;
    var journal = await Chiffrement.dechiffrer(r.paquet, cle);
    var rapport = await poster('/api/mobile/fusionner', { journal: journal });
    if (manuel && (rapport.appliquees || rapport.ignorees.length)) {
      notifier(rapport.appliquees + ' modification(s) du téléphone intégrée(s)' + (rapport.ignorees.length
        ? ', ' + rapport.ignorees.length + ' écartée(s) : ' + rapport.ignorees.map(function (x) {
            return (x.ticker || x.type) + ' (' + x.raison + ')'; }).join(', ') : '') + '.', 'succes');
    }
    if (rapport.appliquees && typeof chargerListes === 'function') chargerListes();
  } catch (e) {
    if (manuel) notifier('Modifications du téléphone non lues : ' + e.message, 'erreur');
  }
}

function programmerSynchro() {
  clearInterval(MOB.minuteur);
  MOB.minuteur = null;
  if (!MOB.etat || !MOB.etat.deploye || !MOB.etat.synchro_auto) return;
  MOB.minuteur = setInterval(function () { synchroniser(false); }, SYNCHRO_MINUTES * 60000);
}

/* Au démarrage de Looktrough : synchronisation si tout est en place */
/* La clé (dérivée de la phrase secrète) est gardée par le NAVIGATEUR : une autre fenêtre,
   un autre profil Edge ou un autre port ne l'ont pas. Sans elle, aucune synchronisation n'est
   possible : on le dit au lieu d'échouer en silence (vu le 12/11/2026 : téléphone figé au 29/10,
   date de création de la fenêtre du logiciel). */
function alerteCleMobile(visible) {
  if (relire('capture') === '1') visible = false;      // captures d'écran de démonstration
  var b = q('#alerte-mobile');
  if (!visible) { if (b) b.remove(); return; }
  if (b) return;
  b = document.createElement('div');
  b.id = 'alerte-mobile';
  b.className = 'alerte-mobile';
  b.innerHTML = '<span><b>Téléphone non mis à jour</b> depuis le ' + echapper(MOB.etat.derniere_publication || '?') +
    ' : la phrase secrète n\'est pas mémorisée dans cette fenêtre.</span>' +
    '<button class="bouton principal" id="alerte-mobile-ok">Saisir la phrase</button>' +
    '<button class="bouton-icone" id="alerte-mobile-fermer" title="Masquer jusqu\'au prochain démarrage">×</button>';
  document.body.appendChild(b);
  q('#alerte-mobile-ok').addEventListener('click', function () { activerPage('patrimoine'); activerSousVue('mobile'); });
  q('#alerte-mobile-fermer').addEventListener('click', function () { alerteCleMobile(false); });
}

async function demarrerMobile() {
  try { MOB.etat = await appel('/api/mobile/etat'); } catch (e) { return; }
  if (MOB.etat.deploye && MOB.etat.synchro_auto && !(await cleMobile())) alerteCleMobile(true);
  if (!MOB.etat.deploye || !MOB.etat.synchro_auto || !(await cleMobile())) return;
  setTimeout(function () { synchroniser(false); }, 20000);   // après le préchauffage des calculs
  programmerSynchro();
}
document.addEventListener('DOMContentLoaded', demarrerMobile);

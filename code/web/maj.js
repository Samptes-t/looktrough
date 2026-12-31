/* Looktrough — mises à jour : bandeau quand une version plus récente est publiée, carte
   « Version » (Patrimoine > Contrôles et sauvegardes > Données et sauvegardes). Voir maj.py. */
'use strict';

var MAJ_ETAPES = {
  telechargement: 'Téléchargement de la nouvelle version…',
  verification: 'Essai de la nouvelle version avant de l\'installer…',
  installation: 'Sauvegarde de vos données et installation…',
  redemarrage: 'Redémarrage de Looktrough…'
};

function majNotes(texte) {
  var lignes = String(texte || '').split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean);
  if (!lignes.length) return '';
  return '<ul class="maj-notes">' + lignes.map(function (l) {
    return '<li>' + echapper(l.replace(/^[-*#]+\s*/, '').replace(/\*\*/g, '')) + '</li>';
  }).join('') + '</ul>';
}

function majBouton(E) {
  return E.installable ? '<button class="bouton principal maj-installer">Mettre à jour</button>'
    : '<a class="bouton" href="' + echapper(E.page) + '" target="_blank" rel="noopener">Voir sur GitHub</a>';
}

function majBrancher(zone) {
  var b = zone.querySelector('.maj-installer');
  if (b) b.addEventListener('click', majInstaller);
}

function majBandeau(E) {
  var ancien = q('#bandeau-maj');
  if (ancien) ancien.remove();
  var refusee = null;
  try { refusee = localStorage.getItem('looktrough.maj-plus-tard'); } catch (e) { /* stockage indisponible */ }
  if (!E.disponible || refusee === E.nouvelle) return;
  var b = document.createElement('div');
  b.id = 'bandeau-maj';
  b.className = 'carte bandeau-maj';
  b.innerHTML = '<div><b>Looktrough ' + echapper(E.nouvelle) + ' est disponible</b> ' +
    '<span class="aide">(vous avez la ' + echapper(E.version) + '). Vos données ne changent pas.</span>' +
    (E.raison ? '<p class="aide">' + echapper(E.raison) + '</p>' : '') +
    (E.notes ? '<details><summary>Nouveautés</summary>' + majNotes(E.notes) + '</details>' : '') + '</div>' +
    '<div class="barre-boutons">' + majBouton(E) + '<button class="bouton fantome maj-tard">Plus tard</button></div>';
  var main = q('main');
  main.insertBefore(b, main.firstChild);
  majBrancher(b);
  b.querySelector('.maj-tard').addEventListener('click', function () {
    memoriser('maj-plus-tard', E.nouvelle);
    b.remove();
  });
}

async function majInstaller() {
  if (!confirm('Installer la nouvelle version ?\nLooktrough se ferme puis se rouvre tout seul. Vos données sont sauvegardées avant.')) return;
  voile(true, MAJ_ETAPES.telechargement);
  q('#voile-detail').textContent = 'Une minute environ. Ne fermez pas la fenêtre.';
  try { await poster('/api/maj/installer'); } catch (e) { voile(false); notifier(e.message, 'erreur'); return; }
  var silences = 0;
  var minuteur = setInterval(async function () {
    var E;
    try { E = await appel('/api/maj'); silences = 0; } catch (e) { silences++; }
    if (E && E.etape === 'echec') {
      clearInterval(minuteur); voile(false); notifier(E.erreur, 'erreur'); return;
    }
    if (E && E.etape !== 'repos') voile(true, MAJ_ETAPES[E.etape] || '');
    if (E && E.etape === 'redemarrage' || silences > 2) {
      clearInterval(minuteur);
      majAttendreRetour();
    }
  }, 700);
}

/* Fenêtre du logiciel : elle se ferme et la nouvelle version ouvre la sienne. Dans un onglet, qui ne
   se ferme pas seul, la page se recharge dès que la nouvelle version répond. */
function majAttendreRetour() {
  voile(true, MAJ_ETAPES.redemarrage);
  setTimeout(function () { window.close(); }, 600);
  setTimeout(function () {
    setInterval(function () {
      fetch('/api/identite', { cache: 'no-store' }).then(function (r) { if (r.ok) location.reload(); }).catch(function () { /* pas encore */ });
    }, 1500);
  }, 5000);
}

async function dessinerCarteMaj(forcer) {
  var zone = q('#carte-maj');
  if (!zone) return;
  var E;
  try { E = await appel('/api/maj' + (forcer ? '?forcer=1' : '')); }
  catch (e) {
    zone.innerHTML = '<h2>Version et mises à jour</h2><p class="message erreur">' + echapper(e.message) + '</p>' +
      '<div class="barre-boutons"><button class="bouton fantome" id="maj-chercher">Réessayer</button></div>';
    q('#maj-chercher').addEventListener('click', function () { dessinerCarteMaj(true); });
    return;
  }
  zone.innerHTML = '<h2>Version et mises à jour</h2><p>Version installée : <b>' + echapper(E.version) + '</b>' +
    (E.disponible ? ' · version <b>' + echapper(E.nouvelle) + '</b> disponible' : forcer ? ' · c\'est la plus récente' : '') + '</p>' +
    (E.raison ? '<p class="aide">' + echapper(E.raison) + '</p>' : '') + majNotes(E.notes) +
    '<p class="aide">Looktrough demande à GitHub, quelques fois par jour au plus, le numéro de la dernière version. Aucune de ' +
    'vos données n\'est envoyée. Une mise à jour ne remplace que le programme, après une sauvegarde de votre base.</p>' +
    '<div class="barre-boutons">' + (E.disponible ? majBouton(E) : '') +
    '<button class="bouton fantome" id="maj-chercher">Rechercher une mise à jour</button></div>';
  majBrancher(zone);
  q('#maj-chercher').addEventListener('click', function () { dessinerCarteMaj(true); });
  if (forcer) majBandeau(E);
}

/* Après le premier affichage : la recherche ne retarde pas l'ouverture. */
document.addEventListener('DOMContentLoaded', function () {
  function chercher() { appel('/api/maj').then(majBandeau).catch(function () { /* hors ligne */ }); }
  setTimeout(chercher, 4000);
  setInterval(chercher, 6 * 3600 * 1000);
});

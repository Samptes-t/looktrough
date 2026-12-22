/* ==========================================================================
   LOOKTROUGH — navigation mobile (design system, toutes les éditions).

   Chargé par index.html. Ne fait
   qu'ajouter de l'interface : une barre de navigation basse (Accueil,
   Patrimoine, Watchlists, Plus) et un tiroir pour la barre latérale sur
   téléphone. Chaque bouton CLIQUE le bouton de navigation existant : aucune
   logique de page n'est dupliquée, aucune donnée n'est lue.
   ========================================================================== */
(function () {
  'use strict';
  var html = document.documentElement;
  var ICONES = {
    tableau: '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    patrimoine: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
    watchlists: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
    imports: '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 17v3h16v-3"/>',
    plus: '<path d="M4 7h16M4 12h16M4 17h16"/>'
  };
  // Papers n'a pas de Watchlists : la troisième entrée devient Imports
  var TROISIEME = html.getAttribute('data-edition') === 'papers' ? ['imports', 'Imports'] : ['watchlists', 'Watchlists'];
  var ENTREES = [['tableau', 'Accueil'], ['patrimoine', 'Patrimoine'], TROISIEME, ['plus', 'Plus']];

  function svg(nom) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + ICONES[nom] + '</svg>';
  }
  function boutonPage(page) { return document.querySelector('.nav-page[data-page="' + page + '"]'); }

  function fermerTiroir() {
    html.classList.remove('tiroir-ouvert');
    var plus = document.querySelector('.nav-mobile [data-cible="plus"]');
    if (plus) plus.setAttribute('aria-expanded', 'false');
  }
  function basculerTiroir() {
    var ouvert = html.classList.toggle('tiroir-ouvert');
    var plus = document.querySelector('.nav-mobile [data-cible="plus"]');
    if (plus) plus.setAttribute('aria-expanded', ouvert ? 'true' : 'false');
  }

  /* L'onglet actif de la barre basse suit la page active (pages hors barre → « Plus »). */
  function synchroniser() {
    var actif = document.querySelector('.nav-page.actif');
    var page = actif ? actif.getAttribute('data-page') : 'tableau';
    var direct = ['tableau', 'patrimoine', TROISIEME[0]].indexOf(page) >= 0;
    document.querySelectorAll('.nav-mobile button').forEach(function (b) {
      var c = b.getAttribute('data-cible');
      var estActif = direct ? c === page : c === 'plus';
      b.classList.toggle('actif', estActif);
      if (c !== 'plus') b.setAttribute('aria-current', estActif ? 'page' : 'false');
    });
  }

  function installer() {
    if (document.querySelector('.nav-mobile')) return;

    var barre = document.createElement('nav');
    barre.className = 'nav-mobile';
    barre.setAttribute('aria-label', 'Navigation mobile');
    barre.innerHTML = ENTREES.map(function (e) {
      return '<button type="button" data-cible="' + e[0] + '"' + (e[0] === 'plus' ? ' aria-expanded="false" aria-controls="navigation"' : '') + '>' + svg(e[0]) + '<span>' + e[1] + '</span></button>';
    }).join('');
    document.body.appendChild(barre);

    var voile = document.createElement('div');
    voile.className = 'tiroir-voile';
    voile.addEventListener('click', fermerTiroir);
    document.body.appendChild(voile);

    /* Marque compacte dans la barre du haut (la barre latérale est masquée sur téléphone). */
    var entete = document.querySelector('.entete');
    if (entete && !entete.querySelector('.marque-mobile')) {
      var marque = document.createElement('div');
      marque.className = 'marque-mobile';
      var logo = document.querySelector('.barre-laterale .logo');
      marque.innerHTML = (logo ? logo.outerHTML : '') + '<span>' + (document.querySelector('.barre-laterale .marque h1') || {}).textContent + '</span>';
      entete.insertBefore(marque, entete.firstChild);
    }

    barre.addEventListener('click', function (ev) {
      var b = ev.target.closest('button');
      if (!b) return;
      var cible = b.getAttribute('data-cible');
      if (cible === 'plus') { basculerTiroir(); return; }
      fermerTiroir();
      var bouton = boutonPage(cible);
      if (bouton) bouton.click();
      window.scrollTo(0, 0);
    });

    /* Dans le tiroir : choisir une page ou une enveloppe le referme. */
    var laterale = document.querySelector('.barre-laterale');
    if (laterale) laterale.addEventListener('click', function (ev) {
      if (ev.target.closest('.nav-page, .portefeuille-lateral, button, a')) setTimeout(fermerTiroir, 0);
    });
    document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') fermerTiroir(); });
    window.addEventListener('resize', function () { if (window.innerWidth >= 768) fermerTiroir(); });

    var nav = document.getElementById('navigation');
    if (nav && window.MutationObserver) {
      new MutationObserver(synchroniser).observe(nav, { subtree: true, attributes: true, attributeFilter: ['class'] });
    }
    synchroniser();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', installer);
  else installer();
})();

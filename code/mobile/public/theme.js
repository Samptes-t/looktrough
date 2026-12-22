/* Thème choisi, appliqué avant le premier affichage (pas d'éclair sombre en thème clair). */
(function () {
  try {
    if (localStorage.getItem('theme') === 'clair') document.documentElement.setAttribute('data-theme', 'clair');
  } catch (e) { /* stockage indisponible : thème sombre */ }
})();

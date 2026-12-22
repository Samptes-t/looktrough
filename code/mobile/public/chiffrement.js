/* Looktrough — chiffrement de l'instantané (PC et téléphone).

   WebCrypto, rien d'autre :
   - clé AES-GCM 256 bits dérivée de la phrase secrète par PBKDF2-SHA-256,
     600 000 itérations (recommandation OWASP 2023 pour PBKDF2-SHA256), sel
     aléatoire de 16 octets ;
   - la clé est créée NON EXPORTABLE et gardée dans IndexedDB : la phrase
     n'est tapée qu'une fois par appareil et n'est jamais stockée ;
   - IV aléatoire de 12 octets à chaque chiffrement ; GCM authentifie : une
     mauvaise phrase ou un paquet altéré fait échouer le déchiffrement ;
   - compression gzip avant chiffrement (un texte chiffré ne se compresse plus).
   Disponible dans un « contexte sécurisé » : https, ou http://127.0.0.1. */

'use strict';

var Chiffrement = (function () {
  var ITERATIONS = 600000;
  var BASE = 'looktrough', MAGASIN = 'cles', CLE = 'principale';

  function versBase64(octets) {
    var s = '', pas = 0x8000;
    for (var i = 0; i < octets.length; i += pas) s += String.fromCharCode.apply(null, octets.subarray(i, i + pas));
    return btoa(s);
  }
  function depuisBase64(texte) {
    var s = atob(texte), o = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) o[i] = s.charCodeAt(i);
    return o;
  }
  function depuisHex(h) {
    var o = new Uint8Array(h.length / 2);
    for (var i = 0; i < o.length; i++) o[i] = parseInt(h.substr(i * 2, 2), 16);
    return o;
  }
  async function transformer(octets, flux) {
    return new Uint8Array(await new Response(new Blob([octets]).stream().pipeThrough(flux)).arrayBuffer());
  }

  async function deriverCle(phrase, selHex) {
    if (!window.crypto || !crypto.subtle) throw new Error('Chiffrement indisponible : ouvrez la page en https (ou sur 127.0.0.1).');
    var materiau = await crypto.subtle.importKey('raw', new TextEncoder().encode(phrase), 'PBKDF2', false, ['deriveKey']);
    return crypto.subtle.deriveKey({ name: 'PBKDF2', salt: depuisHex(selHex), iterations: ITERATIONS, hash: 'SHA-256' },
                                   materiau, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  }

  async function chiffrer(objet, cle, selHex) {
    var clair = await transformer(new TextEncoder().encode(JSON.stringify(objet)), new CompressionStream('gzip'));
    var iv = crypto.getRandomValues(new Uint8Array(12));
    var chiffre = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: iv }, cle, clair));
    return { format: 'looktrough-chiffre', version: 1, sel: selHex, iv: versBase64(iv),
             genere_le: objet.genere_le || null, donnees: versBase64(chiffre) };
  }

  async function dechiffrer(paquet, cle) {
    var clair;
    try {
      clair = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: depuisBase64(paquet.iv) }, cle, depuisBase64(paquet.donnees));
    } catch (e) {
      throw new Error('Déchiffrement impossible : phrase secrète différente de celle du PC, ou données altérées.');
    }
    var json = await transformer(new Uint8Array(clair), new DecompressionStream('gzip'));
    return JSON.parse(new TextDecoder().decode(json));
  }

  /* --- Clé gardée sur l'appareil (IndexedDB) ------------------------------ */
  function ouvrir() {
    return new Promise(function (ok, ko) {
      var r = indexedDB.open(BASE, 1);
      r.onupgradeneeded = function () { r.result.createObjectStore(MAGASIN); };
      r.onsuccess = function () { ok(r.result); };
      r.onerror = function () { ko(r.error); };
    });
  }
  async function memoriser(cle, selHex) {
    var db = await ouvrir();
    return new Promise(function (ok, ko) {
      var t = db.transaction(MAGASIN, 'readwrite');
      t.objectStore(MAGASIN).put({ cle: cle, sel: selHex, le: new Date().toISOString() }, CLE);
      t.oncomplete = function () { ok(); };
      t.onerror = function () { ko(t.error); };
    });
  }
  async function relire() {
    try {
      var db = await ouvrir();
      return await new Promise(function (ok) {
        var r = db.transaction(MAGASIN, 'readonly').objectStore(MAGASIN).get(CLE);
        r.onsuccess = function () { ok(r.result || null); };
        r.onerror = function () { ok(null); };
      });
    } catch (e) { return null; }
  }
  async function oublier() {
    try {
      var db = await ouvrir();
      db.transaction(MAGASIN, 'readwrite').objectStore(MAGASIN).delete(CLE);
    } catch (e) { /* rien à oublier */ }
  }

  return { deriverCle: deriverCle, chiffrer: chiffrer, dechiffrer: dechiffrer,
           memoriser: memoriser, relire: relire, oublier: oublier, ITERATIONS: ITERATIONS };
})();

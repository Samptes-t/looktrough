/* Looktrough — Worker Cloudflare (accès mobile, phase 4).

   Rôle volontairement minimal :
   - servir l'application mobile (fichiers embarqués à la publication) ;
   - garder l'instantané CHIFFRÉ déposé par le PC (stockage KV) et le rendre
     au téléphone. Le Worker ne peut pas le lire : il n'a ni la phrase secrète
     ni la clé ;
   - relayer des cotations Yahoo (différées) pour recalculer les valeurs sur
     le téléphone, la recherche de sociétés et les graphiques de cours ;
   - garder le bloc CHIFFRÉ des modifications de watchlists faites sur le
     téléphone, que le PC relit et fusionne à la synchronisation.
   Jetons (secrets du Worker, jamais dans le code) :
     JETON_ECRITURE (PC)        : écrit l'instantané, lit les modifications ;
     JETON_LECTURE (téléphone)  : lit l'instantané, les cours, les modifications ;
     JETON_MODIFS (téléphone)   : écrit le SEUL bloc des modifications. */

const FICHIERS = /*__FICHIERS__*/null;
const CLE_KV = 'instantane';
const CLE_MODIFS = 'modifications';
const TAILLE_MAX = 20 * 1024 * 1024;
const TAILLE_MAX_MODIFS = 512 * 1024;
const UA = { 'User-Agent': 'Mozilla/5.0 (Looktrough, usage personnel)', 'Accept': 'application/json' };
const PERIODES_GRAPHIQUE = { '1M': ['1mo', '1d'], '6M': ['6mo', '1d'], '1A': ['1y', '1d'], '5A': ['5y', '1wk'] };
const MAX_SYMBOLES = 40;
const SYMBOLE = /^[A-Z0-9^][A-Z0-9.\-=^]{0,23}$/;

function egal(a, b) {
  // Comparaison à durée constante : ne révèle pas la longueur du préfixe commun
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

function json(donnees, code, entetes) {
  return new Response(JSON.stringify(donnees), {
    status: code || 200,
    headers: Object.assign({ 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' }, entetes || {})
  });
}

const SECURITE = {
  'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  'Strict-Transport-Security': 'max-age=31536000',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=()',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer'
};

function lecteurAutorise(requete, env) {
  return egal(requete.headers.get('X-Lecture') || '', env.JETON_LECTURE || '');
}

function nombre(v) { return typeof v === 'number' && isFinite(v) ? v : null; }

/* ---- 1. Cotations ---------------------------------------------------------
   Variation du jour = par rapport à la CLÔTURE DE LA VEILLE
   (regularMarketPreviousClose de l'API « quote »). Jamais chartPreviousClose :
   c'est la clôture qui précède la FENÊTRE du graphique (sur 5 jours, celle
   d'il y a cinq séances — constaté le 19/10/2026 : 336,64 au lieu de 342,00
   pour AAPL).

   L'API « quote » exige un cookie et un jeton « crumb » (comme sur le PC).
   S'ils ne s'obtiennent pas depuis Cloudflare, repli : graphique de la DERNIÈRE
   SÉANCE (range=1d), dont `previousClose` est la clôture officielle de la veille.
   L'ancien repli la cherchait dans les barres quotidiennes sur 5 jours : le
   22/12/2026, Yahoo n'y publiait pas les clôtures des 18 et 21/12 de dix ETF, et
   la variation « du jour » en comptait trois (+16 € au lieu de −8 €).
   Pré- et après-marché ne sont alors pas connus (null). */

let SESSION = { crumb: null, cookie: null, le: 0, echec: 0 };

async function sessionYahoo() {
  if (SESSION.crumb && Date.now() - SESSION.le < 3600e3) return SESSION;
  if (!SESSION.crumb && Date.now() - SESSION.echec < 300e3) return null;
  try {
    const amorce = await fetch('https://fc.yahoo.com', { headers: UA, redirect: 'manual' });
    // getSetCookie() rend chaque cookie à part ; get() les joint par des virgules,
    // qu'on ne coupe que devant « nom= » (les dates d'expiration en contiennent).
    const liste = typeof amorce.headers.getSetCookie === 'function' ? amorce.headers.getSetCookie()
      : (amorce.headers.get('set-cookie') || '').split(/,(?=\s*[A-Za-z0-9_]+=)/);
    const cookie = liste.map(function (c) { return c.split(';')[0].trim(); }).filter(Boolean).join('; ');
    const r = await fetch('https://query2.finance.yahoo.com/v1/test/getcrumb', { headers: Object.assign({ Cookie: cookie }, UA) });
    const crumb = r.ok ? (await r.text()).trim() : '';
    if (crumb && crumb.length < 40 && crumb.indexOf('<') < 0) {
      SESSION = { crumb: crumb, cookie: cookie, le: Date.now(), echec: 0 };
      return SESSION;
    }
  } catch (e) { /* repli ci-dessous */ }
  SESSION = { crumb: null, cookie: null, le: 0, echec: Date.now() };
  return null;
}

function horsSeance(q, prefixe, reference) {
  const prix = nombre(q[prefixe + 'Price']);
  if (prix === null) return null;
  return { prix: prix, heure: q[prefixe + 'Time'] || null,
           variation_pct: reference ? (prix / reference - 1) * 100 : null };
}

export function depuisQuote(q) {
  const prix = nombre(q.regularMarketPrice), veille = nombre(q.regularMarketPreviousClose);
  if (prix === null) return { erreur: 'réponse sans cours' };
  return { prix: prix, veille: veille, devise: q.currency || null, heure: q.regularMarketTime || null,
           decalage: typeof q.gmtOffSetMilliseconds === 'number' ? q.gmtOffSetMilliseconds / 1000 : null,
           nom: q.longName || q.shortName || null, place: q.fullExchangeName || null, etat: q.marketState || null,
           pre: horsSeance(q, 'preMarket', prix), post: horsSeance(q, 'postMarket', prix), source: 'quote' };
}

/* Repli sans crumb : graphique d'UNE séance ; sa clôture précédente est celle de la veille.
   Sur toute autre plage, chartPreviousClose serait la clôture d'avant la plage : refusée. */
export function depuisGraphique(d) {
  const res = ((d.chart || {}).result || [])[0] || {};
  const m = res.meta || {};
  const prix = nombre(m.regularMarketPrice);
  if (prix === null) return { erreur: 'réponse sans cours' };
  const veille = m.range === '1d' ? (nombre(m.previousClose) || nombre(m.chartPreviousClose)) : null;
  return { prix: prix, veille: veille, devise: m.currency || null, heure: m.regularMarketTime || null,
           decalage: typeof m.gmtoffset === 'number' ? m.gmtoffset : null,
           nom: m.longName || m.shortName || null, place: m.fullExchangeName || null, etat: null,
           pre: null, post: null, source: 'graphique' };
}

/* Yahoo muet : Kraken (crypto en euros ou dollars) et taux officiel de la BCE (changes vers
   l'euro), gratuits et sans clé, comme sur le PC (secours.py). Sans clôture de la veille :
   la variation du jour reste inconnue plutôt que fausse. */
export function depuisKraken(d, devise) {
  const r = Object.values((d || {}).result || {})[0];
  const prix = r && r.c ? nombre(parseFloat(r.c[0])) : null;
  return prix === null ? null : { prix: prix, veille: null, devise: devise, heure: Math.floor(Date.now() / 1000), decalage: 0,
    nom: null, place: 'Kraken', etat: null, pre: null, post: null, source: 'Kraken' };
}

export function depuisBce(xml, devise) {
  const jour = /time=['"](\d{4}-\d\d-\d\d)['"]/.exec(xml), t = new RegExp("currency=['\"]" + devise + "['\"] rate=['\"]([\\d.]+)['\"]").exec(xml);
  const taux = t ? nombre(parseFloat(t[1])) : null;
  if (!jour || !taux || Date.now() - Date.parse(jour[1]) > 7 * 86400e3) return null;
  return { prix: 1 / taux, veille: null, devise: 'EUR', heure: Math.floor(Date.parse(jour[1] + 'T13:15:00Z') / 1000), decalage: 0,
    nom: null, place: 'BCE', etat: null, pre: null, post: null, source: 'BCE' };
}

async function secours(x) {
  try {
    const crypto = /^([A-Z0-9]{2,10})-(EUR|USD)$/.exec(x), change = /^([A-Z]{3})EUR=X$/.exec(x);
    if (crypto) {
      const base = { BTC: 'XBT', DOGE: 'XDG' }[crypto[1]] || crypto[1];
      const r = await fetch('https://api.kraken.com/0/public/Ticker?pair=' + base + crypto[2], { cf: { cacheTtl: 60, cacheEverything: true } });
      return r.ok ? depuisKraken(await r.json(), crypto[2]) : null;
    }
    if (change) {
      const r = await fetch('https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml', { cf: { cacheTtl: 3600, cacheEverything: true } });
      return r.ok ? depuisBce(await r.text(), change[1]) : null;
    }
  } catch (e) { /* la source de secours est muette elle aussi */ }
  return null;
}

async function cotations(symboles) {
  const sortie = {};
  let erreurQuote = null;
  const s = await sessionYahoo();
  if (s && symboles.length) {
    try {
      const url = 'https://query1.finance.yahoo.com/v7/finance/quote?symbols=' + encodeURIComponent(symboles.join(',')) +
                  '&crumb=' + encodeURIComponent(s.crumb);
      const r = await fetch(url, { headers: Object.assign({ Cookie: s.cookie }, UA) });
      if (r.ok) {
        const d = await r.json();
        (((d.quoteResponse || {}).result) || []).forEach(function (q) {
          if (!q.symbol) return;
          // Yahoo répond parfois « EUR=X » à « USDEUR=X »
          const s = symboles.indexOf(q.symbol) < 0 && symboles.indexOf('USD' + q.symbol) >= 0 ? 'USD' + q.symbol : q.symbol;
          sortie[s] = depuisQuote(q);
        });
      } else {
        erreurQuote = 'HTTP ' + r.status;
        if (r.status === 401 || r.status === 403) SESSION.crumb = null;
      }
    } catch (e) { erreurQuote = String(e && e.message || e); }
  }
  const restants = symboles.filter(function (x) { return !sortie[x]; });
  await Promise.all(restants.map(async function (x) {
    try {
      const url = 'https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(x) + '?range=1d&interval=15m';
      const r = await fetch(url, { headers: UA, cf: { cacheTtl: 60, cacheEverything: true } });
      sortie[x] = r.ok ? depuisGraphique(await r.json()) : { erreur: 'HTTP ' + r.status };
    } catch (e) { sortie[x] = { erreur: String(e && e.message || e) }; }
    if (sortie[x].erreur) sortie[x] = (await secours(x)) || sortie[x];
  }));
  return { cotations: sortie, mode: s && !erreurQuote ? 'quote' : 'graphique', erreur_quote: erreurQuote };
}

/* Barres de 15 minutes du jour : courbe « 1J » et cours de minuit (Paris) de ce qui cote la
   nuit (crypto, change : deux jours, car leur journée Yahoo commence à 0 h UTC). `t` : début
   de barre (UTC), `p` : dernier cours de la barre. Le calcul se fait sur le téléphone. */
const MAX_JOUR = 20;

export function barresDuJour(d) {
  const res = ((d.chart || {}).result || [])[0];
  if (!res) return { erreur: 'aucun cours' };
  const temps = res.timestamp || [], closes = (((res.indicators || {}).quote || [])[0] || {}).close || [];
  const t = [], p = [];
  temps.forEach(function (x, i) { if (nombre(closes[i]) !== null) { t.push(x); p.push(closes[i]); } });
  return { t: t, p: p, duree: 900 };
}

async function jour(symboles) {
  const sortie = {};
  await Promise.all(symboles.map(async function (x) {
    try {
      const plage = /=X$|-[A-Z]{3}$/.test(x) ? '2d' : '1d';
      const r = await fetch('https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(x) +
        '?range=' + plage + '&interval=15m&includePrePost=false', { headers: UA, cf: { cacheTtl: 120, cacheEverything: true } });
      sortie[x] = r.ok ? barresDuJour(await r.json()) : { erreur: 'HTTP ' + r.status };
    } catch (e) { sortie[x] = { erreur: String(e && e.message || e) }; }
  }));
  return sortie;
}

/* ---- 2. Recherche et graphique ------------------------------------------ */

async function recherche(texte) {
  const url = 'https://query2.finance.yahoo.com/v1/finance/search?q=' + encodeURIComponent(texte) +
              '&quotesCount=10&newsCount=0&listsCount=0&enableFuzzyQuery=false';
  const r = await fetch(url, { headers: UA });
  if (!r.ok) return { erreur: 'HTTP ' + r.status };
  const d = await r.json();
  return { resultats: (d.quotes || []).filter(function (x) { return x.symbol; }).map(function (x) {
    return { ticker: x.symbol, nom: x.longname || x.shortname || '', type: (x.quoteType || '').toUpperCase(), place: x.exchDisp || null };
  }) };
}

async function graphique(symbole, periode) {
  const p = PERIODES_GRAPHIQUE[periode] || PERIODES_GRAPHIQUE['6M'];
  const url = 'https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(symbole) +
              '?range=' + p[0] + '&interval=' + p[1] + '&includePrePost=false';
  const r = await fetch(url, { headers: UA, cf: { cacheTtl: 300, cacheEverything: true } });
  if (!r.ok) return { erreur: 'HTTP ' + r.status };
  const d = await r.json();
  const res = ((d.chart || {}).result || [])[0];
  if (!res) return { erreur: 'aucun cours' };
  const temps = res.timestamp || [], closes = (((res.indicators || {}).quote || [])[0] || {}).close || [];
  const t = [], prix = [];
  temps.forEach(function (x, i) { if (nombre(closes[i]) !== null) { t.push(x); prix.push(closes[i]); } });
  return { symbole: symbole, periode: periode, devise: (res.meta || {}).currency || null, temps: t, prix: prix };
}

function injoignable(detail) {
  return json({ erreur: 'Yahoo Finance est injoignable depuis Cloudflare (' + detail + ').', yahoo_injoignable: true }, 502);
}

/* ---- 3. Bloc des modifications ------------------------------------------ */

function paquetChiffre(texte) {
  let p;
  try { p = JSON.parse(texte); } catch (e) { return false; }
  return !!p && p.format === 'looktrough-chiffre' && typeof p.donnees === 'string' && typeof p.iv === 'string' &&
         typeof p.sel === 'string' && Object.keys(p).every(function (k) {
           return ['format', 'version', 'sel', 'iv', 'genere_le', 'donnees'].indexOf(k) >= 0; });
}

export async function traiter(requete, env) {
  const url = new URL(requete.url);
  const chemin = url.pathname;

  if (chemin === '/api/instantane') {
    if (requete.method === 'PUT') {
      const auth = requete.headers.get('Authorization') || '';
      if (!egal(auth, 'Bearer ' + (env.JETON_ECRITURE || ''))) return json({ erreur: 'non autorisé' }, 401);
      const texte = await requete.text();
      if (texte.length > TAILLE_MAX) return json({ erreur: 'trop volumineux' }, 413);
      // Le Worker refuse tout ce qui ne ressemble pas à un paquet chiffré. Vérification
      // sur l'en-tête plutôt qu'un JSON.parse complet : l'offre gratuite n'accorde que
      // 10 ms de calcul par requête, et l'instantané pèse plusieurs centaines de Ko.
      if (!texte.startsWith('{"format": "looktrough-chiffre"') || texte.indexOf('"donnees": "') < 0 ||
          texte.indexOf('"iv": "') < 0 || texte.indexOf('"sel": "') < 0) {
        return json({ erreur: 'paquet non chiffré refusé' }, 400);
      }
      await env.INSTANTANES.put(CLE_KV, texte);
      return json({ ok: true, taille: texte.length });
    }
    if (requete.method === 'GET') {
      if (!lecteurAutorise(requete, env)) return json({ erreur: 'non autorisé' }, 401);
      const texte = await env.INSTANTANES.get(CLE_KV);
      if (!texte) return json({ erreur: 'aucun instantané' }, 404);
      return new Response(texte, { headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' } });
    }
    return json({ erreur: 'méthode non permise' }, 405);
  }

  if (chemin === '/api/modifications') {
    if (requete.method === 'PUT') {
      // Jeton d'écriture du TÉLÉPHONE : il n'ouvre que ce bloc-ci (jamais l'instantané)
      if (!env.JETON_MODIFS) return json({ erreur: 'Worker à republier depuis le PC (jeton des modifications absent)' }, 503);
      const auth = requete.headers.get('Authorization') || '';
      if (!egal(auth, 'Bearer ' + env.JETON_MODIFS)) return json({ erreur: 'non autorisé' }, 401);
      const texte = await requete.text();
      if (texte.length > TAILLE_MAX_MODIFS) return json({ erreur: 'trop volumineux' }, 413);
      if (!paquetChiffre(texte)) return json({ erreur: 'paquet non chiffré refusé' }, 400);
      await env.INSTANTANES.put(CLE_MODIFS, texte);
      return json({ ok: true, taille: texte.length });
    }
    if (requete.method === 'GET') {
      const auth = requete.headers.get('Authorization') || '';
      if (!lecteurAutorise(requete, env) && !egal(auth, 'Bearer ' + (env.JETON_ECRITURE || ''))) return json({ erreur: 'non autorisé' }, 401);
      const texte = await env.INSTANTANES.get(CLE_MODIFS);
      if (!texte) return json({ erreur: 'aucune modification' }, 404);
      return new Response(texte, { headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' } });
    }
    return json({ erreur: 'méthode non permise' }, 405);
  }

  if (chemin === '/api/cotations') {
    if (!lecteurAutorise(requete, env)) return json({ erreur: 'non autorisé' }, 401);
    const symboles = (url.searchParams.get('symboles') || '').split(',').map(function (s) { return s.trim().toUpperCase(); })
      .filter(function (s) { return SYMBOLE.test(s); }).slice(0, MAX_SYMBOLES);
    const c = await cotations(symboles);
    const ok = Object.values(c.cotations).some(function (x) { return x.prix != null; });
    if (symboles.length && !ok) return injoignable(c.erreur_quote || Object.values(c.cotations).map(function (x) { return x.erreur; })[0] || 'aucune réponse');
    return json({ source: 'Yahoo Finance via le Worker (cours différés)', horodatage: Date.now(), mode: c.mode,
                  cotations: c.cotations });
  }

  if (chemin === '/api/jour') {
    if (!lecteurAutorise(requete, env)) return json({ erreur: 'non autorisé' }, 401);
    const symboles = (url.searchParams.get('symboles') || '').split(',').map(function (s) { return s.trim().toUpperCase(); })
      .filter(function (s) { return SYMBOLE.test(s); }).slice(0, MAX_JOUR);
    return json({ source: 'Yahoo Finance via le Worker (cours différés)', jour: await jour(symboles) });
  }

  if (chemin === '/api/recherche') {
    if (!lecteurAutorise(requete, env)) return json({ erreur: 'non autorisé' }, 401);
    const texte = (url.searchParams.get('q') || '').trim().slice(0, 60);
    if (texte.length < 2) return json({ resultats: [] });
    let r;
    try { r = await recherche(texte); } catch (e) { return injoignable(String(e && e.message || e)); }
    if (r.erreur) return injoignable(r.erreur);
    return json({ source: 'Yahoo Finance via le Worker', resultats: r.resultats });
  }

  if (chemin === '/api/graphique') {
    if (!lecteurAutorise(requete, env)) return json({ erreur: 'non autorisé' }, 401);
    const symbole = (url.searchParams.get('symbole') || '').trim().toUpperCase();
    if (!SYMBOLE.test(symbole)) return json({ erreur: 'symbole invalide' }, 400);
    let r;
    try { r = await graphique(symbole, url.searchParams.get('periode') || '6M'); } catch (e) { return injoignable(String(e && e.message || e)); }
    if (r.erreur) return injoignable(r.erreur);
    return json(r);
  }

  if (chemin === '/api/diagnostic') {
    if (!lecteurAutorise(requete, env)) return json({ erreur: 'non autorisé' }, 401);
    const t0 = Date.now();
    const c = await cotations(['AAPL', 'MC.PA', '^GSPC', 'EURUSD=X']);
    const ok = Object.values(c.cotations).filter(function (x) { return x.prix != null; }).length;
    return json({ yahoo_accessible: ok === 4, reussis: ok, essais: 4, duree_ms: Date.now() - t0, mode: c.mode,
                  erreur_quote: c.erreur_quote, detail: c.cotations, jeton_modifs: !!env.JETON_MODIFS,
                  instantane_present: !!(await env.INSTANTANES.get(CLE_KV, { type: 'text' })) });
  }

  if (requete.method !== 'GET') return json({ erreur: 'méthode non permise' }, 405);
  const f = FICHIERS && FICHIERS[chemin];
  if (!f) return new Response('Introuvable', { status: 404 });
  // Icônes PNG : embarquées en base64 (le module du Worker est du texte)
  const corps = f.base64 ? Uint8Array.from(atob(f.contenu), function (c) { return c.charCodeAt(0); }) : f.contenu;
  return new Response(corps, {
    headers: Object.assign({ 'Content-Type': f.type, 'Cache-Control': chemin === '/sw.js' ? 'no-cache' : 'public, max-age=300' }, SECURITE)
  });
}

export default { fetch: traiter };

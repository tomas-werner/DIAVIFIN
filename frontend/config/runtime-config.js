/* Public UI runtime config: same-origin only. Never reads .env or arbitrary URLs. */
(() => {
  'use strict';
  const fallback = Object.freeze({app:'DIAVIFIN',release:'4.0-rc22',environment_label:'Hors connexion',scope:'offline',api_base_path:'/api',production_authorized:false});
  let config = fallback;
  const label = () => 'V' + config.release.replace('-rc',' RC').toUpperCase() + ' · ' + config.environment_label;
  window.diavifinRuntimeLabel = label;
  const apply = () => {
    document.querySelectorAll('[data-runtime-release]').forEach(node => { node.textContent = label(); });
    document.documentElement.dataset.runtimeScope = config.scope;
  };
  const valid = d => d && d.app === 'DIAVIFIN' && /^\d+\.\d+-rc\d+$/.test(d.release) &&
    ((['Recette','Developpement','Demonstration'].includes(d.environment_label) && ['local-only','tls-pilot'].includes(d.scope)) ||
     (d.scope === 'tls-registry' && d.environment_label === 'Registre privé')) &&
    d.api_base_path === '/api' && d.production_authorized === false;
  const ready = async () => {
    if (!['http:','https:'].includes(window.location.protocol)) { apply(); return fallback; }
    try {
      const response = await fetch('/api/public-config', {credentials:'same-origin',cache:'no-store',redirect:'error'});
      if (!response.ok) throw new Error('Configuration indisponible');
      const d = await response.json();
      if (!valid(d)) throw new Error('Configuration non reconnue');
      // Copy only the documented fields; never keep an arbitrary server object.
      config = Object.freeze({app:d.app,release:d.release,environment_label:d.environment_label,scope:d.scope,api_base_path:'/api',production_authorized:false});
    } catch (_) { config = fallback; }
    apply();
    return config;
  };
  window.diavifinRuntimeReady = ready();
})();

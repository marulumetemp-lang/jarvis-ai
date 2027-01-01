/* Página /app (download do APK): só o botão de copiar o SHA-256. */
(function () {
  'use strict';

  const button = document.getElementById('copyShaBtn');
  const code = document.getElementById('apkSha256');
  const label = document.getElementById('copyShaLabel');
  if (!button || !code) return;

  let timer = null;

  function announce(text) {
    if (!label) return;
    label.textContent = text;
    button.classList.toggle('is-copied', text === 'Copiado!');
    if (timer) window.clearTimeout(timer);
    timer = window.setTimeout(function () {
      if (label) label.textContent = 'Copiar';
      button.classList.remove('is-copied');
    }, 1800);
  }

  function fallbackCopy(text) {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.className = 'sr-only';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    document.body.removeChild(area);
    return ok;
  }

  button.addEventListener('click', function () {
    const text = (code.textContent || '').trim();
    if (!text) return;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(text).then(
        function () { announce('Copiado!'); },
        function () { announce(fallbackCopy(text) ? 'Copiado!' : 'Não deu'); }
      );
    } else {
      announce(fallbackCopy(text) ? 'Copiado!' : 'Não deu');
    }
  });
})();

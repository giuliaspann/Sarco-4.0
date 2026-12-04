/* Sarco Workspace su PC: Ctrl K apre la ricerca tra le pagine (file a parte: la sicurezza vieta gli script dentro la pagina) */
(function () {
  var d = document.getElementById('pc-cerca'), t = document.getElementById('pc-cerca-testo');
  var voci = Array.prototype.slice.call(document.querySelectorAll('#pc-cerca-lista li'));
  var vuoto = d.querySelector('.pc-cerca-vuoto');
  function apri(testo) { d.showModal(); t.value = testo || ''; filtra(); t.focus(); }
  function filtra() {
    var q = t.value.trim().toLowerCase(), viste = 0;
    voci.forEach(function (li) { var ok = li.textContent.toLowerCase().indexOf(q) > -1; li.hidden = !ok; if (ok) viste++; });
    vuoto.hidden = viste > 0;
  }
  t.addEventListener('input', filtra);
  t.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { var a = d.querySelector('#pc-cerca-lista li:not([hidden]) a'); if (a) { e.preventDefault(); location.href = a.href; } }
  });
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); apri(); }
  });
  document.querySelectorAll('[data-apri-cerca]').forEach(function (el) {
    el.addEventListener('focus', function () { el.blur(); apri(el.value); });
    el.addEventListener('click', function () { apri(el.value); });
  });
  d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
})();

/* Trasporti: «Copia il messaggio» per gli autisti esterni (step 2) */
(function () {
  document.querySelectorAll('[data-copia]').forEach(function (b) {
    b.addEventListener('click', function () {
      var el = document.getElementById(b.getAttribute('data-copia'));
      if (!el) return;
      var fatto = function () { var t = b.textContent; b.textContent = 'Copiato ✓'; setTimeout(function () { b.textContent = t; }, 1800); };
      if (navigator.clipboard) { navigator.clipboard.writeText(el.textContent).then(fatto); }
      else { var r = document.createRange(); r.selectNodeContents(el); var s = getSelection(); s.removeAllRanges(); s.addRange(r); document.execCommand('copy'); fatto(); }
    });
  });
})();

/* Personale: finestre «Registra inadempienza» / «Registra provvedimento» e periodo che si applica da solo */
(function () {
  document.querySelectorAll('[data-apri]').forEach(function (b) {
    b.addEventListener('click', function () { var d = document.getElementById(b.getAttribute('data-apri')); if (d) d.showModal(); });
  });
  document.querySelectorAll('dialog [data-chiudi]').forEach(function (b) {
    b.addEventListener('click', function () { b.closest('dialog').close(); });
  });
  document.querySelectorAll('dialog.pe-finestra').forEach(function (d) {
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
  });
  document.querySelectorAll('select[data-invia]').forEach(function (s) {
    s.addEventListener('change', function () { s.form.submit(); });
  });
})();

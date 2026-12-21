// Administration : confirmation avant les actions destructrices (CSP : pas de JS inline).
document.addEventListener('submit', function (e) {
  var msg = e.target.getAttribute && e.target.getAttribute('data-confirm');
  if (msg && !window.confirm(msg)) e.preventDefault();
});
document.addEventListener('click', function (e) {
  var t = e.target.closest && e.target.closest('[data-side-toggle]');
  if (t) document.getElementById('side').classList.toggle('is-open');
});

// Chargé de façon synchrone dans <head> : évite le « flash » avant les animations.
(function () {
  var h = document.documentElement;
  h.classList.add('js');
  try { if (sessionStorage.getItem('rs_seen')) h.classList.add('no-preload'); } catch (e) {}
})();

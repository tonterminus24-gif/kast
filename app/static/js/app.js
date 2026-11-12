/* R&S BOUTIQUES — interactions (JS natif, sans dépendance). Respecte prefers-reduced-motion. */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrf = document.body.getAttribute('data-csrf');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var onCartPage = !!$('[data-cart-page]');

  /* ---------- API ---------- */
  function api(url, body) {
    var opts = { headers: { 'X-CSRF-Token': csrf, 'Accept': 'application/json' }, credentials: 'same-origin' };
    if (body) { opts.method = 'POST'; opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) throw new Error(j.error || 'Une erreur est survenue. Réessayez.');
        return j;
      });
    });
  }

  /* ---------- Toasts ---------- */
  function toast(msg, type) {
    var box = $('#toasts'); if (!box) return;
    var t = document.createElement('div');
    t.className = 'toast' + (type === 'error' ? ' toast--error' : '');
    t.setAttribute('role', type === 'error' ? 'alert' : 'status');
    t.textContent = msg;
    box.appendChild(t);
    setTimeout(function () { t.classList.add('is-out'); setTimeout(function () { t.remove(); }, 450); }, 3200);
  }

  /* ---------- Préchargement & entrée ---------- */
  var pre = $('#preloader');
  function revealHero() { $$('.hero, .hero__visual').forEach(function (el) { el.classList.add('in'); }); }
  function endPreload() {
    try { sessionStorage.setItem('rs_seen', '1'); } catch (e) {}
    if (!pre) { revealHero(); return; }
    pre.classList.add('is-done');
    setTimeout(function () { if (pre) pre.remove(); }, 700);
    revealHero();
  }
  var skipPre = document.documentElement.classList.contains('no-preload') || reduce;
  if (skipPre && pre) { pre.remove(); pre = null; }
  if (document.readyState === 'complete') { setTimeout(endPreload, skipPre ? 0 : 350); }
  else window.addEventListener('load', function () { setTimeout(endPreload, skipPre ? 0 : 450); });
  setTimeout(endPreload, 4000); // garde-fou

  /* ---------- En-tête ---------- */
  var header = $('#header');
  var onScroll = function () { header.classList.toggle('is-scrolled', window.scrollY > 8); };
  window.addEventListener('scroll', onScroll, { passive: true }); onScroll();

  /* ---------- Index des collections : l'image suit le survol ---------- */
  var idxImg = $('#index-img'), idxLabel = $('#index-label');
  if (idxImg) {
    var swapTimer;
    var showIndex = function (a) {
      var src = a.getAttribute('data-index-img');
      if (!src || idxImg.getAttribute('src') === src) return;
      clearTimeout(swapTimer); idxImg.classList.add('is-swap');
      swapTimer = setTimeout(function () {
        idxImg.src = src; if (idxLabel) idxLabel.textContent = a.getAttribute('data-index-label') || '';
        idxImg.classList.remove('is-swap');
      }, reduce ? 0 : 220);
    };
    $$('.index__item').forEach(function (a) {
      a.addEventListener('mouseenter', function () { showIndex(a); });
      a.addEventListener('focus', function () { showIndex(a); });
    });
  }

  /* ---------- Révélation au défilement ---------- */
  var io = ('IntersectionObserver' in window) ? new IntersectionObserver(function (entries) {
    var batch = 0;
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      e.target.style.transitionDelay = (batch++ % 4) * 70 + 'ms';
      e.target.classList.add('in');
      io.unobserve(e.target);
    });
  }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 }) : null;
  function watch(root) {
    $$('[data-reveal]:not(.in)', root).forEach(function (el) { if (io) io.observe(el); else el.classList.add('in'); });
  }
  watch();

  /* ---------- Verrouillage du défilement ---------- */
  var locks = 0;
  function lock(on) { locks += on ? 1 : -1; document.body.style.overflow = locks > 0 ? 'hidden' : ''; }

  /* ---------- Menu mobile ---------- */
  var menu = $('#mobile-menu'), burger = $('[data-menu-open]');
  function openMenu() {
    menu.hidden = false; void menu.offsetWidth; menu.classList.add('is-open');
    burger.setAttribute('aria-expanded', 'true'); lock(true);
    var c = $('[data-menu-close]'); if (c) c.focus();
  }
  function closeMenu() {
    if (menu.hidden) return;
    menu.classList.remove('is-open'); burger.setAttribute('aria-expanded', 'false'); lock(false);
    setTimeout(function () { if (!menu.classList.contains('is-open')) menu.hidden = true; }, reduce ? 0 : 650);
    burger.focus();
  }
  if (menu && burger) {
    burger.addEventListener('click', openMenu);
    $('[data-menu-close]').addEventListener('click', closeMenu);
    $$('a', menu).forEach(function (a) { a.addEventListener('click', function () { menu.classList.remove('is-open'); menu.hidden = true; lock(false); }); });
  }

  /* ---------- Panier : état, badge, tiroir ---------- */
  var drawer = $('#cart-drawer'), scrim = $('#scrim'), drawerOpen = false;
  function setCount(n) {
    $$('[data-cart-count]').forEach(function (b) {
      b.textContent = n; b.hidden = !n;
      b.classList.remove('bump'); void b.offsetWidth; b.classList.add('bump');
    });
    var btn = $('.cart-btn'); if (btn) { btn.classList.remove('bump'); void btn.offsetWidth; btn.classList.add('bump'); }
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function icon(path) {
    var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg');
    s.setAttribute('class', 'ic'); s.setAttribute('width', '16'); s.setAttribute('height', '16'); s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor'); s.setAttribute('stroke-width', '1.5'); s.setAttribute('aria-hidden', 'true');
    var p = document.createElementNS(ns, 'path'); p.setAttribute('d', path); s.appendChild(p); return s;
  }
  var ICON = { plus: 'M12 5v14M5 12h14', minus: 'M5 12h14', trash: 'M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13' };
  function btn(attr, label, path) { var b = el('button'); b.type = 'button'; b.setAttribute(attr, ''); b.setAttribute('aria-label', label); b.appendChild(icon(path)); return b; }

  function renderDrawer(st) {
    var body = $('#drawer-body'), foot = $('#drawer-foot');
    body.textContent = ''; foot.textContent = '';
    if (!st.items.length) {
      var em = el('div', 'drawer__empty'); em.appendChild(el('p', null, 'Votre panier est vide.'));
      var a = el('a', 'btn btn--sm'); a.href = '/boutique'; a.appendChild(el('span', null, 'Découvrir la boutique')); em.appendChild(a);
      body.appendChild(em); return;
    }
    var ul = el('ul', 'cart-lines');
    st.items.forEach(function (it) {
      var li = el('li', 'cart-line'); li.setAttribute('data-key', it.key);
      var ia = el('a', 'cart-line__img'); ia.href = it.url; var im = el('img'); im.src = it.image; im.alt = ''; im.width = 72; im.height = 90; ia.appendChild(im);
      var info = el('div', 'cart-line__info'); var na = el('a', 'cart-line__name', it.name); na.href = it.url; info.appendChild(na);
      if (it.variant) info.appendChild(el('span', 'cart-line__variant', it.variant));
      info.appendChild(el('span', 'cart-line__unit', it.unit));
      var q = el('div', 'qty qty--sm'); var dec = btn('data-cart-dec', 'Diminuer la quantité', ICON.minus), inc = btn('data-cart-inc', 'Augmenter la quantité', ICON.plus);
      inc.setAttribute('data-max', it.max); if (it.qty >= it.max) inc.disabled = true;
      var sp = el('span', null, it.qty); sp.setAttribute('aria-live', 'polite'); q.appendChild(dec); q.appendChild(sp); q.appendChild(inc); info.appendChild(q);
      var end = el('div', 'cart-line__end'); end.appendChild(el('strong', null, it.total));
      var rm = el('button', 'link-danger'); rm.type = 'button'; rm.setAttribute('data-cart-remove', ''); rm.appendChild(icon(ICON.trash)); rm.appendChild(document.createTextNode(' Retirer')); end.appendChild(rm);
      li.appendChild(ia); li.appendChild(info); li.appendChild(end); ul.appendChild(li);
    });
    body.appendChild(ul);
    if (st.discount) { var d = el('div', 'drawer__total'); d.appendChild(el('span', null, 'Réduction')); d.appendChild(el('span', null, '−' + st.discount_label)); foot.appendChild(d); }
    var tot = el('div', 'drawer__total'); tot.appendChild(el('span', null, 'Sous-total')); tot.appendChild(el('span', null, st.total_label)); foot.appendChild(tot);
    foot.appendChild(el('p', 'hint', 'Frais de livraison calculés à l’étape suivante.'));
    var go = el('a', 'btn btn--block'); go.href = '/commande'; go.appendChild(el('span', null, 'Commander')); foot.appendChild(go);
    var cart = el('a', 'btn btn--block btn--ghost'); cart.href = '/panier'; cart.appendChild(el('span', null, 'Voir le panier')); foot.appendChild(cart);
  }
  function openDrawer() {
    if (!drawer || drawerOpen) return; drawerOpen = true;
    api('/api/panier').then(renderDrawer).catch(function () {});
    scrim.hidden = false; void scrim.offsetWidth; scrim.classList.add('is-on');
    drawer.classList.add('is-open'); drawer.setAttribute('aria-hidden', 'false'); lock(true); drawer.focus();
  }
  function closeDrawer() {
    if (!drawerOpen) return; drawerOpen = false;
    drawer.classList.remove('is-open'); drawer.setAttribute('aria-hidden', 'true'); scrim.classList.remove('is-on'); lock(false);
    setTimeout(function () { if (!drawerOpen) scrim.hidden = true; }, 420);
  }
  $$('[data-cart-open]').forEach(function (a) {
    a.addEventListener('click', function (e) { if (onCartPage || location.pathname.indexOf('/commande') === 0) return; e.preventDefault(); openDrawer(); });
  });
  $$('[data-drawer-close]').forEach(function (b) { b.addEventListener('click', closeDrawer); });
  if (scrim) scrim.addEventListener('click', function () { closeDrawer(); closeSearch(); });

  function refreshCartPage() {
    return fetch(location.href, { credentials: 'same-origin' }).then(function (r) { return r.text(); }).then(function (html) {
      var doc = new DOMParser().parseFromString(html, 'text/html');
      var next = $('[data-cart-page]', doc), cur = $('[data-cart-page]');
      if (next && cur) cur.innerHTML = next.innerHTML;
    });
  }
  function afterCartChange(st) {
    setCount(st.count);
    if (drawerOpen) renderDrawer(st);
    if (onCartPage) return refreshCartPage();
  }
  function changeQty(key, qty, line) {
    if (qty <= 0 && line && !reduce) line.classList.add('is-removing');
    var go = function () { return api('/api/panier/maj', { key: key, qty: qty }).then(afterCartChange).catch(function (e) { toast(e.message, 'error'); if (line) line.classList.remove('is-removing'); }); };
    return qty <= 0 && line && !reduce ? new Promise(function (r) { setTimeout(r, 280); }).then(go) : go();
  }
  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-cart-inc],[data-cart-dec],[data-cart-remove]'); if (!t) return;
    var line = t.closest('.cart-line'); if (!line) return;
    var cur = parseInt($('.qty span', line).textContent, 10) || 1, key = line.getAttribute('data-key');
    if (t.hasAttribute('data-cart-remove')) changeQty(key, 0, line);
    else if (t.hasAttribute('data-cart-inc')) changeQty(key, cur + 1, line);
    else changeQty(key, cur - 1, line);
  });
  var codeForm = $('[data-code-form]');
  if (codeForm) codeForm.addEventListener('submit', function (e) {
    e.preventDefault();
    var err = $('[data-code-error]'); err.hidden = true;
    api('/api/panier/code', { code: codeForm.elements.code.value }).then(function (st) { toast(st.code ? 'Code appliqué' : 'Code retiré'); return afterCartChange(st); })
      .catch(function (ex) { err.textContent = ex.message; err.hidden = false; });
  });

  /* ---------- Ajout au panier (cartes) + animation ---------- */
  function fly(from) {
    var target = $('.cart-btn'); if (reduce || !target || !from.animate) return;
    var a = from.getBoundingClientRect(), b = target.getBoundingClientRect();
    var dot = el('span'); dot.setAttribute('aria-hidden', 'true');
    dot.style.cssText = 'position:fixed;z-index:400;width:14px;height:14px;border-radius:50%;background:var(--accent);pointer-events:none;left:' + (a.left + a.width / 2 - 7) + 'px;top:' + (a.top + a.height / 2 - 7) + 'px';
    document.body.appendChild(dot);
    var dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
    dot.animate([{ transform: 'translate(0,0) scale(1)', opacity: 1 }, { transform: 'translate(' + dx * 0.5 + 'px,' + (dy * 0.5 - 60) + 'px) scale(1.3)', opacity: 1, offset: .5 }, { transform: 'translate(' + dx + 'px,' + dy + 'px) scale(.3)', opacity: .4 }],
      { duration: 700, easing: 'cubic-bezier(.4,.1,.3,1)' }).onfinish = function () { dot.remove(); };
  }
  function flash(button, text) {
    var s = $('span', button); if (!s) return; var old = s.textContent;
    button.classList.add('is-added'); s.textContent = text;
    setTimeout(function () { button.classList.remove('is-added'); s.textContent = old; }, 1600);
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-add]'); if (!b || b.disabled) return;
    b.disabled = true;
    api('/api/panier/ajouter', { product_id: parseInt(b.getAttribute('data-add'), 10), qty: 1 }).then(function (st) {
      fly(b); setCount(st.count); flash(b, 'Ajouté'); toast('« ' + (b.getAttribute('data-name') || 'Produit') + ' » ajouté au panier');
      if (drawerOpen) renderDrawer(st);
    }).catch(function (ex) { toast(ex.message, 'error'); }).then(function () { b.disabled = false; });
  });

  /* ---------- Recherche instantanée ---------- */
  var sm = $('#search-modal'), si = $('#search-input'), sr = $('#search-results'), timer, lastQ = '';
  function openSearch() { sm.hidden = false; void sm.offsetWidth; sm.classList.add('is-open'); lock(true); si.focus(); }
  function closeSearch() { if (!sm || sm.hidden) return; sm.classList.remove('is-open'); lock(false); setTimeout(function () { sm.hidden = true; }, reduce ? 0 : 350); }
  $$('[data-search-open]').forEach(function (b) { b.addEventListener('click', openSearch); });
  $$('[data-search-close]').forEach(function (b) { b.addEventListener('click', closeSearch); });
  if (si) si.addEventListener('input', function () {
    clearTimeout(timer); var v = si.value.trim();
    if (v.length < 2) { sr.textContent = ''; lastQ = ''; return; }
    timer = setTimeout(function () {
      lastQ = v;
      api('/api/search?q=' + encodeURIComponent(v)).then(function (d) {
        if (v !== lastQ) return; sr.textContent = '';
        if (!d.results.length) { sr.appendChild(el('li', 'none', 'Aucun résultat pour « ' + v + ' ».')); return; }
        d.results.forEach(function (r) {
          var li = el('li'), a = el('a'); a.href = r.url;
          var im = el('img'); im.src = r.image; im.alt = ''; im.width = 56; im.height = 70; im.loading = 'lazy';
          var tx = el('span'); tx.appendChild(el('strong', null, r.name)); if (r.category) tx.appendChild(el('small', null, r.category));
          a.appendChild(im); a.appendChild(tx); a.appendChild(el('b', null, r.price)); li.appendChild(a); sr.appendChild(li);
        });
      }).catch(function () {});
    }, 200);
  });

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return; closeDrawer(); closeSearch(); if (menu && !menu.hidden) closeMenu();
  });

  /* ---------- Catalogue : filtres automatiques & chargement progressif ---------- */
  $$('[data-autosubmit]').forEach(function (c) { c.addEventListener('change', function () { c.form.submit(); }); });
  var grid = $('#product-grid'), more = $('#load-more');
  if (grid && more) {
    var page = parseInt(grid.getAttribute('data-page'), 10), pages = parseInt(grid.getAttribute('data-pages'), 10);
    var wrap = more.parentNode; if (page < pages) wrap.hidden = false;
    more.addEventListener('click', function () {
      more.disabled = true; page += 1;
      var p = new URLSearchParams(location.search); p.set('page', page); p.set('partial', '1');
      fetch(location.pathname + '?' + p.toString(), { credentials: 'same-origin' }).then(function (r) {
        var hasMore = r.headers.get('X-Has-More') === '1';
        return r.text().then(function (html) {
          var doc = new DOMParser().parseFromString(html, 'text/html');
          $$('.card', doc).forEach(function (c) { grid.appendChild(document.importNode(c, true)); });
          watch(grid); if (!hasMore) wrap.hidden = true;
        });
      }).catch(function () { toast('Chargement impossible. Réessayez.', 'error'); page -= 1; }).then(function () { more.disabled = false; });
    });
  }

  /* ---------- Fiche produit ---------- */
  var form = $('#buy-form');
  if (form) {
    var pid = parseInt($('[data-product]').getAttribute('data-product'), 10), qty = $('#qty');
    var minus = $('[data-qty-minus]'), plus = $('[data-qty-plus]');
    var clamp = function () { var v = parseInt(qty.value, 10) || 1, mx = parseInt(qty.max, 10) || 20; qty.value = Math.max(1, Math.min(v, mx)); updWa(); };
    minus.addEventListener('click', function () { qty.value = (parseInt(qty.value, 10) || 1) - 1; clamp(); });
    plus.addEventListener('click', function () { qty.value = (parseInt(qty.value, 10) || 1) + 1; clamp(); });
    qty.addEventListener('change', clamp);
    var wa = $('#wa-order');
    function selected() { var r = $('input[name=variant]:checked', form); return r ? r.value : ''; }
    function updWa() {
      if (!wa) return; var v = selected(), t = wa.getAttribute('data-wa-text');
      if (v) t += '\n' + wa.getAttribute('data-wa-label') + ' : ' + v;
      t += '\nQuantité : ' + qty.value; wa.href = wa.getAttribute('data-wa-base') + '?text=' + encodeURIComponent(t);
    }
    $$('input[name=variant]', form).forEach(function (r) { r.addEventListener('change', function () { var er = $('#variant-error'); if (er) er.hidden = true; updWa(); }); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var hasVar = !!$('input[name=variant]', form), v = selected();
      if (hasVar && !v) { var er = $('#variant-error'); er.hidden = false; er.scrollIntoView({ block: 'center', behavior: reduce ? 'auto' : 'smooth' }); return; }
      var sub = $('button[type=submit]', form); sub.disabled = true;
      api('/api/panier/ajouter', { product_id: pid, variant: v, qty: parseInt(qty.value, 10) || 1 }).then(function (st) {
        fly(sub); setCount(st.count); flash(sub, 'Ajouté'); openDrawer();
      }).catch(function (ex) { toast(ex.message, 'error'); }).then(function () { sub.disabled = false; });
    });
    updWa();
    var gm = $('#gallery-main');
    $$('.gallery__thumbs button').forEach(function (b) {
      b.addEventListener('click', function () {
        $$('.gallery__thumbs button').forEach(function (x) { x.classList.remove('is-active'); }); b.classList.add('is-active');
        gm.classList.add('is-swap'); setTimeout(function () { gm.src = b.getAttribute('data-full'); gm.classList.remove('is-swap'); }, reduce ? 0 : 180);
      });
    });
    var gmain = $('.gallery__main');
    if (gmain) {
      gmain.addEventListener('click', function () { gmain.classList.toggle('is-zoom'); });
      gmain.addEventListener('mousemove', function (e) {
        if (!gmain.classList.contains('is-zoom')) return; var r = gmain.getBoundingClientRect();
        gm.style.transformOrigin = ((e.clientX - r.left) / r.width * 100) + '% ' + ((e.clientY - r.top) / r.height * 100) + '%';
      });
      gmain.addEventListener('mouseleave', function () { gmain.classList.remove('is-zoom'); });
    }
    var sticky = $('#sticky-buy');
    if (sticky && 'IntersectionObserver' in window) {
      // Barre d'achat collante : visible dès que le formulaire d'achat n'est pas à l'écran.
      new IntersectionObserver(function (en) {
        var show = !en[0].isIntersecting;
        sticky.hidden = false; void sticky.offsetWidth;
        sticky.classList.toggle('is-visible', show); document.body.classList.toggle('is-sticky-on', show);
      }, { threshold: 0 }).observe(form);
      $('[data-scroll-buy]').addEventListener('click', function () {
        if (!$('input[name=variant]', form)) { form.requestSubmit(); return; }  // pas d'option : ajout direct
        form.scrollIntoView({ block: 'center', behavior: reduce ? 'auto' : 'smooth' });
      });
    }
  }

  /* ---------- Commande : frais de livraison et total ---------- */
  var co = $('[data-checkout]');
  if (co) {
    var sum = $('[data-summary]'), zone = $('[data-zone]', co), ship = $('[data-ship]'), total = $('[data-total]');
    var sub = parseInt(sum.getAttribute('data-subtotal'), 10), disc = parseInt(sum.getAttribute('data-discount'), 10) || 0;
    var thr = parseInt(sum.getAttribute('data-threshold'), 10) || 0, cur = sum.getAttribute('data-currency');
    var fmt = function (n) { return n.toLocaleString('fr-FR') + ' ' + cur; };
    var calc = function () {
      var o = zone && zone.selectedOptions[0], base = sub - disc, fee = 0, label = 'Choisissez une zone';
      if (o && o.value) {
        if (thr && base >= thr) label = 'Offerte';
        else if (o.getAttribute('data-fee') === '') label = 'À confirmer par la boutique';
        else { fee = parseInt(o.getAttribute('data-fee'), 10) || 0; label = fee ? fmt(fee) : 'Offerte'; }
      }
      ship.textContent = label; total.textContent = fmt(base + fee);
    };
    if (zone) { zone.addEventListener('change', calc); calc(); }
    co.addEventListener('submit', function (e) {
      if (!co.checkValidity()) { e.preventDefault(); co.reportValidity(); return; }
      var b = $('button[type=submit]', co); b.disabled = true; $('span', b).textContent = 'Envoi en cours…';
    });
  }
})();

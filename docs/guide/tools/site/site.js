/* PathCreators guide: theme toggle, mobile menu, search, table of contents, copy buttons, lightbox. */
(function () {
  'use strict'
  var root = document.documentElement
  var $ = function (s, el) { return (el || document).querySelector(s) }
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)) }
  var base = ($('link[rel="stylesheet"][href$="assets/site.css"]').getAttribute('href') || '').replace('assets/site.css', '')

  // Theme ----------------------------------------------------------------------------------------
  var themeBtn = $('.theme-btn')
  function syncTheme() {
    var dark = root.className !== 'light'
    themeBtn.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme')
  }
  themeBtn.addEventListener('click', function () {
    var next = root.className === 'light' ? 'dark' : 'light'
    root.className = next
    try { localStorage.setItem('pc-guide-theme', next) } catch (e) {}
    syncTheme()
  })
  syncTheme()

  // Mobile menu ----------------------------------------------------------------------------------
  var menuBtn = $('.menu-btn')
  var scrim = $('.scrim')
  var sidebar = $('#sidebar')
  function setMenu(open) {
    document.body.classList.toggle('nav-open', open)
    menuBtn.setAttribute('aria-expanded', String(open))
    menuBtn.setAttribute('aria-label', open ? 'Close the guide menu' : 'Open the guide menu')
    scrim.hidden = !open
    if (open) {
      var cur = $('a[aria-current="page"]', sidebar) || $('a', sidebar)
      if (cur) cur.focus()
    }
  }
  menuBtn.addEventListener('click', function () { setMenu(!document.body.classList.contains('nav-open')) })
  scrim.addEventListener('click', function () { setMenu(false) })
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && document.body.classList.contains('nav-open')) { setMenu(false); menuBtn.focus() }
  })
  var cur = $('a[aria-current="page"]', sidebar)
  if (cur && cur.scrollIntoView) {
    var r = cur.getBoundingClientRect()
    if (r.bottom > window.innerHeight - 40) sidebar.scrollTop = cur.offsetTop - 120
  }

  // Copy buttons ---------------------------------------------------------------------------------
  $$('.code').forEach(function (block) {
    var btn = document.createElement('button')
    btn.type = 'button'
    btn.className = 'copy-btn'
    btn.textContent = 'Copy'
    btn.setAttribute('aria-label', 'Copy this code')
    btn.addEventListener('click', function () {
      var text = $('code', block).innerText
      var done = function () {
        btn.textContent = 'Copied'
        btn.classList.add('done')
        setTimeout(function () { btn.textContent = 'Copy'; btn.classList.remove('done') }, 1600)
      }
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () {})
    })
    block.appendChild(btn)
  })

  // Lightbox -------------------------------------------------------------------------------------
  var box = $('.lightbox')
  if (box && box.showModal) {
    var big = $('img', box)
    var opener = null
    $$('a[data-zoom]').forEach(function (a) {
      a.addEventListener('click', function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey) return
        e.preventDefault()
        var img = $('img', a)
        big.src = a.getAttribute('href')
        big.alt = img ? img.alt : ''
        opener = a
        box.showModal()
      })
    })
    box.addEventListener('click', function (e) { if (e.target === box || e.target === big) box.close() })
    $('.lb-close', box).addEventListener('click', function () { box.close() })
    box.addEventListener('close', function () { if (opener) opener.focus() })
  }

  // On this page: highlight the section being read ------------------------------------------------
  var tocLinks = $$('.toc a')
  if (tocLinks.length && 'IntersectionObserver' in window) {
    var byId = {}
    tocLinks.forEach(function (a) { byId[decodeURIComponent(a.hash.slice(1))] = a })
    var heads = Object.keys(byId).map(function (id) { return document.getElementById(id) }).filter(Boolean)
    var visible = {}
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { visible[en.target.id] = en.isIntersecting })
      var active = null
      for (var k = 0; k < heads.length; k++) {
        if (visible[heads[k].id]) { active = heads[k].id; break }
      }
      if (!active) {
        for (var j = heads.length - 1; j >= 0; j--) {
          if (heads[j].getBoundingClientRect().top < 120) { active = heads[j].id; break }
        }
      }
      tocLinks.forEach(function (a) { a.classList.toggle('active', byId[active] === a) })
    }, { rootMargin: '-64px 0px -60% 0px' })
    heads.forEach(function (h) { io.observe(h) })
  }

  // Search ---------------------------------------------------------------------------------------
  var input = $('#q')
  var list = $('#results')
  var status = $('#results-status')
  var index = window.GUIDE_INDEX || []
  var active = -1
  var shown = []

  function norm(s) { return (s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '') }
  index.forEach(function (d) {
    d._t = norm(d.t)
    d._x = norm(d.x)
    d._h = d.h.map(function (h) { return [norm(h[0]), h[0], h[1]] })
  })
  function reEsc(t) { return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') }
  function wordRe(t) { return new RegExp('(^|[^a-z0-9])' + reEsc(t), 'g') }
  function esc(s) { return s.replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] }) }
  function highlight(text, terms) {
    var out = esc(text)
    terms.forEach(function (t) {
      if (t.length < 2) return
      out = out.replace(new RegExp('(^|[^\\w])(' + reEsc(t) + ')', 'ig'), '$1<mark>$2</mark>')
    })
    return out
  }
  function snippet(d, terms) {
    var i = -1
    for (var k = 0; k < terms.length && i < 0; k++) { var mm = wordRe(terms[k]).exec(d._x); if (mm) i = mm.index }
    if (i < 0) return d.x.slice(0, 140)
    var start = Math.max(0, i - 50)
    return (start ? '…' : '') + d.x.slice(start, start + 160) + '…'
  }
  function search(q) {
    var terms = norm(q).split(/\s+/).filter(function (t) { return t.length > 0 })
    if (!terms.length) return []
    var res = []
    index.forEach(function (d) {
      var score = 0
      var head = null
      for (var k = 0; k < terms.length; k++) {
        var t = terms[k]
        var re = wordRe(t)
        var s = 0
        if (re.test(d._t)) s += d._t.indexOf(t) === 0 ? 14 : 10
        for (var h = 0; h < d._h.length; h++) {
          re.lastIndex = 0
          if (re.test(d._h[h][0])) { s += 4; if (!head) head = d._h[h]; break }
        }
        re.lastIndex = 0
        var c = 0
        while (c < 6 && re.exec(d._x)) c++
        s += c
        if (!s) return
        score += s
      }
      if (/^how to/i.test(d.t)) score += 0.5
      res.push({ d: d, score: score, head: head })
    })
    res.sort(function (a, b) { return b.score - a.score })
    return res.slice(0, 12).map(function (r) { r.terms = terms; return r })
  }
  function setActive(k) {
    var opts = $$('.result', list)
    opts.forEach(function (o, i) { o.setAttribute('aria-selected', String(i === k)) })
    active = k
    if (opts[k]) {
      input.setAttribute('aria-activedescendant', opts[k].id)
      opts[k].scrollIntoView({ block: 'nearest' })
    } else input.removeAttribute('aria-activedescendant')
  }
  function render() {
    var q = input.value.trim()
    if (!q) { close(); return }
    shown = search(q)
    if (!shown.length) {
      list.innerHTML = '<div class="results-empty">Nothing matches “' + esc(q) + '”. Try another word.</div>'
      status.textContent = 'No results'
    } else {
      list.innerHTML = shown.map(function (r, i) {
        var url = base + r.d.u + (r.head ? '#' + r.head[2] : '')
        var head = r.head ? ' <span class="result-head">› ' + highlight(r.head[1], r.terms) + '</span>' : ''
        return '<a class="result" role="option" id="r' + i + '" aria-selected="false" href="' + esc(url) + '">' +
          '<div class="result-sec">' + esc(r.d.s) + '</div>' +
          '<div class="result-title">' + highlight(r.d.t, r.terms) + head + '</div>' +
          '<div class="result-snip">' + highlight(snippet(r.d, r.terms), r.terms) + '</div></a>'
      }).join('')
      status.textContent = shown.length + (shown.length === 1 ? ' result' : ' results')
    }
    list.hidden = false
    input.setAttribute('aria-expanded', 'true')
    setActive(shown.length ? 0 : -1)
  }
  function close() {
    list.hidden = true
    input.setAttribute('aria-expanded', 'false')
    input.removeAttribute('aria-activedescendant')
    active = -1
  }
  input.addEventListener('input', render)
  input.addEventListener('focus', function () { if (input.value.trim()) render() })
  input.addEventListener('keydown', function (e) {
    var n = $$('.result', list).length
    if (e.key === 'ArrowDown') { e.preventDefault(); if (n) setActive((active + 1) % n) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (n) setActive((active - 1 + n) % n) }
    else if (e.key === 'Enter') {
      var opt = $$('.result', list)[active]
      if (opt) { e.preventDefault(); window.location.href = opt.getAttribute('href') }
    } else if (e.key === 'Escape') { if (!list.hidden) { e.stopPropagation(); close() } else input.blur() }
  })
  document.addEventListener('click', function (e) { if (!e.target.closest('.search')) close() })
  document.addEventListener('keydown', function (e) {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)
    if ((e.key === '/' && !typing) || (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey))) {
      e.preventDefault()
      input.focus()
      input.select()
    }
  })
})()

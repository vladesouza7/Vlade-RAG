// Screen "wiki" (templates/wiki/page.html): the filter of the page list and the open page.
//
// The URL names the open page (?page=<path>). This browser also remembers the last page seen in
// localStorage "docmind.wikiPage.<slug>": without ?page=, the screen opens that page.
// The chat saves an answer as a page with POST /f/<slug>/wiki/generate; the answer triggers
// "wiki-page-saved" ({slug, path}), so the wiki opens that page next time.
;(function () {
  'use strict'

  function key(slug) {
    return 'wikiPage.' + slug
  }

  window.addEventListener('wiki-page-saved', function (e) {
    var d = e.detail || {}
    if (d.slug && d.path) window.DocMind.store.set(key(d.slug), d.path)
  })

  document.addEventListener('alpine:init', function () {
    window.Alpine.data('wiki', function () {
      return {
        filter: '',
        current: '',
        slug: '',
        init: function () {
          var d = this.$el.dataset
          var paths = []
          try {
            paths = JSON.parse(d.paths || '[]')
          } catch (e) {
            paths = []
          }
          this.slug = d.slug || ''
          this.current = d.current || ''
          var stored = window.DocMind.store.get(key(this.slug), null)
          if (!d.requested && stored && stored !== this.current && paths.indexOf(stored) >= 0) {
            this.open(stored)
          } else if (this.current) {
            window.DocMind.store.set(key(this.slug), this.current)
          }
        },
        /** The filter of the page list: title and path, without case. */
        matches: function (text) {
          var f = this.filter.toLowerCase()
          return !f || String(text || '').indexOf(f) >= 0
        },
        /** A click in the page list (the link swaps #wiki-view through htmx). */
        select: function (path) {
          this.current = path
          window.DocMind.store.set(key(this.slug), path)
        },
        /** Open the remembered page in place of the first one, and put it in the URL. */
        open: function (path) {
          var url = location.pathname + '?page=' + encodeURIComponent(path)
          this.select(path)
          history.replaceState({ htmx: true }, '', url)
          window.htmx.ajax('GET', url, { target: '#wiki-view', select: '#wiki-view', swap: 'outerHTML' })
        },
      }
    })
  })
})()

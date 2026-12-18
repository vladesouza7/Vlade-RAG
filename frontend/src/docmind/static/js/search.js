// Screen "search" (Buscar trechos): port of SearchPage.tsx. Registers in alpine:init:
//   data  searchPage  the search box and the results (templates/search/page.html)
//
// The searches and their results stay in this browser, in the store "history" of chat.js
// (localStorage keys searches.<slug> and searchActive.<slug>).
;(function () {
  'use strict'

  var AMOUNTS = [
    { value: '3', label: '3 trechos', hint: 'Só os mais certeiros' },
    { value: '8', label: '8 trechos', hint: 'Bom ponto de partida' },
    { value: '15', label: '15 trechos', hint: 'Para comparar partes diferentes' },
    { value: '30', label: '30 trechos', hint: 'Varredura ampla da pasta' },
  ]
  var ORDER = [
    { value: 'auto', label: 'Ordem padrão', hint: 'Como o servidor estiver configurado' },
    { value: 'on', label: 'Reordenar', hint: 'Confere de novo os resultados — mais preciso, mais lento' },
    { value: 'off', label: 'Sem reordenar', hint: 'Mais rápido' },
  ]
  var LEVEL = ['', 'Pouco relevante', 'Relevante', 'Muito relevante', 'Mais relevante']

  /** Relevance against the best result, in 4 bars. */
  function level(score, max) {
    var r = max ? score / max : 0
    return r > 0.85 ? 4 : r > 0.6 ? 3 : r > 0.35 ? 2 : 1
  }

  function maxScore(results) {
    return (
      (results || []).reduce(function (m, h) {
        return Math.max(m, h.score)
      }, 0) || 1
    )
  }

  document.addEventListener('alpine:init', function () {
    var Alpine = window.Alpine

    /** cfg: {slug, name}. */
    Alpine.data('searchPage', function (cfg) {
      var D = window.DocMind
      return {
        AMOUNTS: AMOUNTS,
        ORDER: ORDER,
        LEVEL: LEVEL,
        slug: cfg.slug,
        query: '',
        topK: '8',
        rerank: 'auto',
        loading: false,
        error: null,
        expanded: {},
        names: D.store.get('docNames.' + cfg.slug, {}),

        init: function () {
          var self = this
          var history = this.$store.history
          history.bind('search', this.slug)
          this.show(history.active)
          // Another search opened in the sidebar (or "Nova busca"): the box and the options follow.
          this.$watch('$store.history.activeId', function () {
            self.show(self.$store.history.active)
          })
          this._storage = function (e) {
            if (e.key === 'docmind.docNames.' + self.slug) self.names = D.store.get('docNames.' + self.slug, {})
          }
          window.addEventListener('storage', this._storage)
        },
        destroy: function () {
          window.removeEventListener('storage', this._storage)
        },
        show: function (entry) {
          this.query = entry ? entry.query : ''
          if (entry) {
            this.topK = entry.topK || '8'
            this.rerank = entry.rerank || 'auto'
          }
          this.expanded = {}
          this.error = null
          var el = this.$refs.scroll
          if (el) el.scrollTop = 0
        },

        get entry() {
          return this.$store.history.kind === 'search' ? this.$store.history.active : null
        },
        get result() {
          return this.entry ? this.entry.result : null
        },
        get searched() {
          return this.entry ? this.entry.query : ''
        },
        get max() {
          return maxScore(this.result && this.result.results)
        },
        level: function (h) {
          return level(h.score, this.max)
        },
        levelTitle: function (h) {
          return LEVEL[this.level(h)] + ' (pontuação ' + Number(h.score).toFixed(4) + ')'
        },
        nameOf: function (id, fallback) {
          return (this.names && this.names[id]) || fallback
        },
        toggle: function (id) {
          this.expanded = Object.assign({}, this.expanded, { [id]: !this.expanded[id] })
        },

        run: function () {
          var self = this
          var q = this.query.trim()
          if (!q || this.loading) return
          this.loading = true
          this.error = null
          var body = JSON.stringify({ query: q, top_k: +this.topK, rerank: this.rerank })
          D.call('/f/' + encodeURIComponent(this.slug) + '/search/run', { method: 'POST', body: body })
            .then(function (res) {
              return res.ok ? res.json() : D.errorOf(res).then(Promise.reject.bind(Promise))
            })
            .then(function (result) {
              self.$store.history.add({ query: q, topK: self.topK, rerank: self.rerank, result: result })
            })
            .catch(function (err) {
              if (!D.isSignedOut(err)) self.error = D.messageOf(err)
            })
            .then(function () {
              self.loading = false
            })
        },
      }
    })
  })

  window.DocMind = window.DocMind || {}
  window.DocMind.searchLib = { level: level, maxScore: maxScore }
})()

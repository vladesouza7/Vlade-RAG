// Screen "graph" (templates/graph/page.html). The server computes the layout and draws the SVG;
// here are only the interactions:
//
// graphSearch  the query and the search mode. With a result on the screen, a new mode searches
//              again, so the drawing does not keep the old mode.
// graphView    selection (click, Enter, Space), hover and focus, and the dimming of the nodes and
//              edges that are not linked to the node in focus.
// graphJobs    the progress of the graph jobs this browser follows: the last rebuild or "turn on
//              the graph" (localStorage "docmind.graphReindex.<slug>") and the uploads ("docmind.uploads.<slug>",
//              {id: {graphJob, title}}, written by the documents screen; the names the
//              person gave are in "docmind.docNames.<slug>").
;(function () {
  'use strict'

  document.addEventListener('alpine:init', function () {
    var Alpine = window.Alpine

    Alpine.data('graphSearch', function () {
      return {
        query: '',
        mode: '',
        label: '',
        open: false,
        init: function () {
          var d = this.$root.dataset
          this.query = d.query || ''
          this.mode = d.mode || ''
          this.label = d.label || ''
        },
        hasResult: function () {
          return !!this.$root.querySelector('[data-graph-result]')
        },
        submit: function () {
          var form = this.$refs.form
          this.$nextTick(function () {
            form.requestSubmit()
          })
        },
        /** The empty state suggests the folder name as the first search. */
        search: function (text) {
          this.query = String(text || '').trim()
          if (this.query) this.submit()
        },
        pick: function (value, label) {
          this.open = false
          if (value === this.mode) return
          this.mode = value
          this.label = label
          if (this.query.trim() && this.hasResult()) this.submit()
        },
      }
    })

    Alpine.data('graphView', function () {
      return {
        active: null,
        hover: null,
        neighbors: {},
        init: function () {
          var links = []
          try {
            links = JSON.parse(this.$root.dataset.links || '[]')
          } catch (e) {
            links = []
          }
          var map = {}
          links.forEach(function (l) {
            ;(map[l[0]] = map[l[0]] || {})[l[1]] = true
            ;(map[l[1]] = map[l[1]] || {})[l[0]] = true
          })
          this.neighbors = map
        },
        get focus() {
          return this.hover || this.active
        },
        toggle: function (id) {
          this.active = this.active === id ? null : id
        },
        nodeDim: function (id) {
          var f = this.focus
          return !!f && id !== f && !(this.neighbors[f] && this.neighbors[f][id])
        },
        edgeDim: function (source, target) {
          var f = this.focus
          return !!f && source !== f && target !== f
        },
      }
    })

    Alpine.data('graphJobs', function () {
      return {
        slug: '',
        kind: 'reindex',
        init: function () {
          var d = this.$root.dataset
          this.slug = d.slug || ''
          this.kind = d.kind || 'reindex'
          // "Turn on the graph" goes back to this screen with ?jobs=<ids>: follow them like a
          // rebuild, and take the parameter out of the address.
          if (this.kind === 'reindex' && d.started) {
            window.DocMind.store.set(this.key(), d.started.split(','))
            var url = new URL(window.location.href)
            url.searchParams.delete('jobs')
            window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
          }
          this.load()
        },
        key: function () {
          return 'graphReindex.' + this.slug
        },
        tracked: function () {
          var store = window.DocMind.store
          if (this.kind === 'reindex') {
            var ids = store.get(this.key(), [])
            return { ids: Array.isArray(ids) ? ids : [], titles: [] }
          }
          var ups = store.get('uploads.' + this.slug, {})
          var names = store.get('docNames.' + this.slug, {})
          ups = ups && typeof ups === 'object' ? ups : {}
          names = names && typeof names === 'object' ? names : {}
          var ids = []
          var titles = []
          Object.keys(ups).forEach(function (id) {
            var u = ups[id]
            if (!u || typeof u.graphJob !== 'string' || !u.graphJob) return
            ids.push(u.graphJob)
            titles.push((typeof names[id] === 'string' && names[id]) || u.title || '')
          })
          return { ids: ids, titles: titles }
        },
        load: function () {
          var t = this.tracked()
          var slot = this.$refs.slot
          if (!t.ids.length) {
            slot.innerHTML = ''
            return
          }
          window.htmx.ajax('POST', '/f/' + encodeURIComponent(this.slug) + '/graph/jobs', {
            target: slot,
            swap: 'innerHTML',
            values: { kind: this.kind, ids: t.ids.join(','), titles: t.titles.length ? JSON.stringify(t.titles) : '' },
          })
        },
        /** HX-Trigger "graph-reindex" ({slug, ids}) of POST /f/<slug>/graph/reindex. */
        started: function (detail) {
          if (this.kind !== 'reindex' || !detail || detail.slug !== this.slug) return
          window.DocMind.store.set(this.key(), detail.ids || [])
          this.load()
        },
        dismiss: function () {
          var store = window.DocMind.store
          if (this.kind === 'reindex') {
            store.remove(this.key())
          } else {
            // Forget the graph jobs of the uploads; the documents keep the rest of their data.
            var ups = store.get('uploads.' + this.slug, {})
            var next = {}
            Object.keys(ups && typeof ups === 'object' ? ups : {}).forEach(function (id) {
              next[id] = Object.assign({}, ups[id])
              delete next[id].graphJob
            })
            store.set('uploads.' + this.slug, next)
          }
          this.$refs.slot.innerHTML = ''
        },
      }
    })
  })
})()

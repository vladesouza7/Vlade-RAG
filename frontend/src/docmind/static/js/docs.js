// Screen "docs": Alpine components docsPage and docRow, registered in alpine:init.
//
// The server renders the rows (templates/docs/partials/row.html). The browser keeps what only it
// knows, in localStorage (keys of one folder end with ".<slug>", see app.js):
//   docmind.docNames.<slug>  {document_id: name}  names given to the documents (the API cannot
//                            rename). The chat reads this key: keep its name and shape.
//   docmind.uploads.<slug>   {document_id: {job, size, skipped}}  what an upload from this browser
//                            told: the job (until the document is ready), the size of the file
//                            and "already existed".
;(function () {
  'use strict'

  var FINAL = ['succeeded', 'failed', 'cancelled']
  var TOO_BIG = 'O arquivo é grande demais (limite de 50 MB).'
  var OFFLINE = 'Não foi possível falar com o DocMind. Verifique a conexão e tente novamente.'
  var BAD_ANSWER = 'O servidor não respondeu como esperado. Tente novamente.'
  var EXT = /\.[a-z0-9]{1,8}$/i

  function dm() {
    return window.DocMind
  }

  function plural(n, one, many) {
    return Number(n || 0).toLocaleString('pt-BR') + ' ' + (n === 1 ? one : many)
  }

  // ------------------------------------------------------------------ pure helpers (tested)

  /** Name and extension (".pdf", ".md"…): a rename changes only the name. */
  function splitName(name, filename) {
    var m = name.match(EXT) || (filename || '').match(EXT)
    var ext = m ? m[0] : ''
    var base = ext && name.toLowerCase().slice(-ext.length) === ext.toLowerCase() ? name.slice(0, -ext.length) : name
    return { base: base, ext: ext }
  }

  /** The name to save after a rename. null: forget the local name (it is the server title). */
  function renamed(base, ext, title) {
    var b = (base || '').trim()
    if (!b) return undefined // nothing to save
    var name = b + (ext || '')
    return name === title ? null : name
  }

  /** "3 arquivos · 1 pronto · 2 em leitura" (the same text as routes/docs.py summary). */
  function summary(total, ready, processing) {
    if (!total) return 'Nenhum arquivo ainda'
    var text = plural(total, 'arquivo', 'arquivos') + ' · ' + plural(ready, 'pronto', 'prontos')
    return processing ? text + ' · ' + processing + ' em leitura' : text
  }

  function emptyText(filter, show) {
    if (filter) return 'Nenhum arquivo com “' + filter + '”.'
    return show === 'ready' ? 'Nenhum arquivo pronto ainda.' : 'Todos os arquivos estão prontos.'
  }

  function matches(state, name, show, filter) {
    var ready = state === 'succeeded'
    if (show !== 'all' && (show === 'ready') !== ready) return false
    return !filter || name.toLowerCase().indexOf(filter.toLowerCase()) >= 0
  }

  function meta(label, size, date, skipped) {
    var parts = [label]
    if (size > 0) parts.push(dm().formatBytes(size))
    parts.push(date)
    if (skipped) parts.push('já existia')
    return parts.join(' · ')
  }

  /** One toast per round, not one per file (like DocMind). */
  function doneToasts(ok, failed) {
    var out = []
    if (ok.length) {
      out.push({
        kind: 'success',
        text: ok.length === 1 ? '“' + ok[0] + '” está pronto para perguntas.' : ok.length + ' documentos estão prontos para perguntas.',
      })
    }
    if (failed.length) {
      out.push({
        kind: 'error',
        text: failed.length === 1 ? 'Não foi possível ler “' + failed[0] + '”.' : 'Não foi possível ler ' + failed.length + ' documentos.',
      })
    }
    return out
  }

  /** The error of a file that is not sent, or null. */
  function checkFile(file, maxUpload) {
    return file.size > maxUpload ? TOO_BIG : null
  }

  // ------------------------------------------------------------------ localStorage

  var docNames = {
    all: function (slug) {
      var v = dm().store.get('docNames.' + slug, {})
      return v && typeof v === 'object' ? v : {}
    },
    nameOf: function (slug, id, fallback) {
      var n = docNames.all(slug)[id]
      return typeof n === 'string' && n ? n : fallback
    },
  }

  function uploads(slug) {
    var v = dm().store.get('uploads.' + slug, {})
    return v && typeof v === 'object' ? v : {}
  }

  // A polling row asks for its job: the job tells "queued" from "reading" and explains failures.
  document.addEventListener('htmx:configRequest', function (e) {
    var elt = e.detail.elt
    if (!elt || !elt.hasAttribute || !elt.hasAttribute('data-doc-row')) return
    if (/[?&]job=/.test(e.detail.path || '')) return
    var info = uploads(elt.getAttribute('data-slug'))[elt.getAttribute('data-id')]
    if (info && info.job) e.detail.parameters.job = info.job
  })

  // ------------------------------------------------------------------ Alpine

  document.addEventListener('alpine:init', function () {
    var Alpine = window.Alpine
    var seq = 0

    Alpine.data('docsPage', function (cfg) {
      return {
        slug: cfg.slug,
        docsUrl: cfg.base,
        maxUpload: cfg.maxUpload,
        canUpload: cfg.canUpload,
        rows: {}, // document_id -> {state, title, uid}: every row on the page
        names: docNames.all(cfg.slug),
        uploads: uploads(cfg.slug),
        filter: '',
        show: 'all',
        over: false,
        busy: false,
        progress: { done: 0, total: 0 },
        errors: [],
        queue: [],
        finished: { ok: [], failed: [] },
        finishTimer: null,

        init: function () {
          var self = this
          // After the rows registered: forget what this browser kept about deleted documents.
          if (cfg.complete) {
            this.$nextTick(function () {
              self.prune()
            })
          }
        },

        // -------------------------------------------------- rows

        register: function (id, row) {
          this.rows[id] = row
        },
        unregister: function (id, uid) {
          if (this.rows[id] && this.rows[id].uid === uid) delete this.rows[id]
        },
        nameOf: function (id, title) {
          var n = this.names[id]
          return typeof n === 'string' && n ? n : title
        },
        renameDoc: function (id, name) {
          var next = Object.assign({}, docNames.all(this.slug))
          if (name) next[id] = name
          else delete next[id]
          dm().store.set('docNames.' + this.slug, next)
          this.names = next
        },
        infoOf: function (id) {
          return this.uploads[id] || {}
        },
        jobOf: function (id) {
          return this.infoOf(id).job || ''
        },
        saveUploads: function (next) {
          dm().store.set('uploads.' + this.slug, next)
          this.uploads = next
        },
        remember: function (id, info) {
          var next = Object.assign({}, uploads(this.slug))
          next[id] = info
          this.saveUploads(next)
        },
        /** The graph job of an upload: the graph screen shows its progress (graph.js). */
        rememberGraph: function (id, graphJob, title) {
          var cur = uploads(this.slug)
          if (cur[id] && cur[id].graphJob === graphJob) return
          var next = Object.assign({}, cur)
          next[id] = Object.assign({}, cur[id] || {}, { graphJob: graphJob, title: title })
          this.saveUploads(next)
        },
        forgetJob: function (id) {
          var cur = uploads(this.slug)
          if (!cur[id] || !cur[id].job) return
          var next = Object.assign({}, cur)
          next[id] = Object.assign({}, cur[id])
          delete next[id].job
          this.saveUploads(next)
        },
        /** A deleted document (event docs-deleted): the row leaves, the browser forgets it. */
        forget: function (detail) {
          var id = detail && (detail.id || (detail.value && detail.value.id))
          if (!id) return
          var el = document.getElementById('doc-' + id)
          if (el) el.remove()
          var up = Object.assign({}, uploads(this.slug))
          if (id in up) {
            delete up[id]
            this.saveUploads(up)
          }
          if (id in docNames.all(this.slug)) this.renameDoc(id, null)
        },
        prune: function () {
          var self = this
          var cur = uploads(this.slug)
          var keep = {}
          Object.keys(cur).forEach(function (id) {
            if (self.rows[id]) keep[id] = cur[id]
          })
          if (Object.keys(keep).length !== Object.keys(cur).length) this.saveUploads(keep)
        },

        // -------------------------------------------------- filters

        shown: function (id, title, state) {
          return matches(state, this.nameOf(id, title), this.show, this.filter)
        },
        list: function () {
          var rows = this.rows
          return Object.keys(rows).map(function (id) {
            return Object.assign({ id: id }, rows[id])
          })
        },
        get total() {
          return this.list().length
        },
        get ready() {
          return this.list().filter(function (r) {
            return r.state === 'succeeded'
          }).length
        },
        get processing() {
          return this.list().filter(function (r) {
            return FINAL.indexOf(r.state) < 0
          }).length
        },
        get summary() {
          return summary(this.total, this.ready, this.processing)
        },
        get shownCount() {
          var self = this
          return this.list().filter(function (r) {
            return self.shown(r.id, r.title, r.state)
          }).length
        },
        get emptyText() {
          return emptyText(this.filter, this.show)
        },
        count: function (show) {
          if (show === 'ready') return this.ready
          if (show === 'pending') return this.total - this.ready
          return this.total
        },

        // -------------------------------------------------- jobs that end

        done: function (detail) {
          var d = detail || {}
          if (!d.id) return
          var name = this.nameOf(d.id, d.title || '')
          if (d.ok) this.finished.ok.push(name)
          else this.finished.failed.push(name)
          var self = this
          clearTimeout(this.finishTimer)
          this.finishTimer = setTimeout(function () {
            doneToasts(self.finished.ok, self.finished.failed).forEach(function (t) {
              dm().toast(t.kind, t.text)
            })
            self.finished = { ok: [], failed: [] }
          }, 800)
        },

        // -------------------------------------------------- upload

        dragOver: function () {
          if (this.canUpload) this.over = true
        },
        dragLeave: function (e) {
          if (e.currentTarget === e.target) this.over = false
        },
        drop: function (e) {
          this.over = false
          if (this.canUpload && e.dataTransfer) this.upload(e.dataTransfer.files)
        },
        queueLabel: function (f) {
          return { waiting: 'Na fila', sending: 'Enviando…', sent: 'Enviado', failed: 'Falhou' }[f.state] || ''
        },
        queueIcon: function (f) {
          return {
            waiting: 'li-clock',
            sending: 'li-loader-circle spin',
            sent: 'li-circle-check',
            failed: 'li-circle-x',
          }[f.state]
        },
        upload: function (fileList) {
          var files = Array.prototype.slice.call(fileList || [])
          if (!files.length || this.busy) return
          var self = this
          this.errors = []
          this.busy = true
          this.progress = { done: 0, total: files.length }
          this.queue = files.map(function (f) {
            return { name: f.name, size: f.size, state: 'waiting' }
          })
          var errs = []
          var sent = 0

          function sendOne(i) {
            var file = files[i]
            var item = self.queue[i]
            var refused = checkFile(file, self.maxUpload)
            if (refused) {
              item.state = 'failed'
              errs.push(file.name + ': ' + refused)
              return Promise.resolve()
            }
            item.state = 'sending'
            var body = new FormData()
            body.append('file', file)
            return dm()
              .request(self.docsUrl + '/upload', { method: 'POST', body: body })
              .then(
                function (res) {
                  return res.json().then(
                    function (data) {
                      return { res: res, data: data }
                    },
                    function () {
                      return { res: res, data: null }
                    },
                  )
                },
                function () {
                  throw new Error(OFFLINE)
                },
              )
              .then(function (r) {
                if (!r.data) {
                  // The session ended: the server redirected to the welcome page.
                  if (r.res.redirected) {
                    window.location.href = '/'
                    return
                  }
                  // A reverse proxy in front of DocMind can refuse a big body with its own page.
                  throw new Error(r.res.status === 413 ? TOO_BIG : BAD_ANSWER)
                }
                if (!r.res.ok || r.data.error) throw new Error(r.data.error || BAD_ANSWER)
                self.remember(r.data.document_id, { job: r.data.job_id || '', size: file.size, skipped: !!r.data.skipped })
                item.state = 'sent'
                sent++
              })
              .catch(function (e) {
                item.state = 'failed'
                errs.push(file.name + ': ' + ((e && e.message) || BAD_ANSWER))
              })
          }

          var chain = Promise.resolve()
          files.forEach(function (_, i) {
            chain = chain.then(function () {
              return sendOne(i).then(function () {
                self.progress = { done: i + 1, total: files.length }
              })
            })
          })
          return chain.then(function () {
            self.errors = errs
            self.busy = false
            self.queue = []
            if (sent) {
              dm().toast('info', plural(sent, 'arquivo enviado', 'arquivos enviados') + '. Estamos lendo o conteúdo…')
              return window.htmx.ajax('GET', self.docsUrl + '/list', { target: '#doc-list', swap: 'innerHTML' })
            }
          })
        },
      }
    })

    Alpine.data('docRow', function (d) {
      return {
        id: d.id,
        title: d.title,
        state: d.state,
        label: d.label,
        date: d.date,
        detailed: !!d.detailed,
        graphJob: d.graphJob || '',
        renaming: false,
        base: '',
        ext: '',
        uid: 0,

        init: function () {
          this.uid = ++seq
          if (typeof this.register !== 'function') return // outside docsPage
          this.register(this.id, { state: this.state, title: this.title, uid: this.uid })
          if (this.graphJob) this.rememberGraph(this.id, this.graphJob, this.title)
          if (this.state === 'succeeded') {
            this.forgetJob(this.id)
          } else if (this.state !== 'pending' && this.state !== 'running' && !this.detailed && this.jobOf(this.id)) {
            // A failure rendered without its job (after a reload): ask the server to explain it.
            var el = this.$el
            window.htmx.ajax('GET', el.getAttribute('data-url'), {
              source: el,
              target: el,
              swap: 'outerHTML',
              values: { job: this.jobOf(this.id) },
            })
          }
        },
        destroy: function () {
          if (typeof this.unregister === 'function') this.unregister(this.id, this.uid)
        },
        name: function () {
          return this.nameOf(this.id, this.title)
        },
        meta: function () {
          var info = this.infoOf(this.id)
          return meta(this.label, info.size || 0, this.date, !!info.skipped)
        },
        startRename: function () {
          var parts = splitName(this.name(), this.title)
          this.base = parts.base
          this.ext = parts.ext
          this.renaming = true
        },
        saveRename: function () {
          var name = renamed(this.base, this.ext, this.title)
          if (name !== undefined) this.renameDoc(this.id, name)
          this.renaming = false
        },
      }
    })
  })

  window.DocMind = Object.assign(window.DocMind || {}, {
    docNames: docNames,
    docs: {
      splitName: splitName,
      renamed: renamed,
      summary: summary,
      emptyText: emptyText,
      matches: matches,
      meta: meta,
      doneToasts: doneToasts,
      checkFile: checkFile,
    },
  })
})()

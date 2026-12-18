// Screen "chat" (Perguntar): port of ChatPage.tsx, ScopeMenu.tsx, HistoryList.tsx and
// historyStore.ts. Registers in alpine:init:
//   store  history      recent conversations or searches of the folder (also used by search.js)
//   data   historyList  "Recentes" of the sidebar (templates/chat/_macros.html)
//   data   chat         the conversation (templates/chat/page.html)
//
// Kept in this browser (localStorage, prefix "docmind."). The keys of one folder end with the
// slug, so deleting the folder forgets them: chats.<slug>, chatActive.<slug>, searches.<slug>,
// searchActive.<slug>, chatExcluded.<slug>, okf.<slug>. Global choices: lang, topk.
;(function () {
  'use strict'

  var FILE_KEY = 'chat_file_id' // metadata key written on each upload (Documents screen)
  var SOCIAL_PROMPT = 'social_reply' // a greeting or a thank-you: no search and no sources
  var MAX_CHATS = 50
  var MAX_SEARCHES = 20
  var DAY = 86400000
  var NOT_FOUND = 'não encontrei essa informação'
  var jobSeq = 0

  var STARTERS = [
    { icon: 'li-messages-square', title: 'Tirar uma dúvida', text: 'O que o documento diz sobre ' },
    { icon: 'li-list-checks', title: 'Listar pontos', text: 'Liste os principais pontos sobre ' },
    { icon: 'li-calendar-check', title: 'Prazos e valores', text: 'Qual é o prazo de ' },
  ]
  var DEPTHS = [
    { value: '', label: 'Automática', hint: 'Recomendada — o servidor escolhe quanto ler' },
    { value: '3', label: 'Direta', hint: 'Respostas curtas, como um prazo ou um valor' },
    { value: '8', label: 'Equilibrada', hint: 'Boa para a maioria das perguntas' },
    { value: '16', label: 'Detalhada', hint: 'Resumos, listas e comparações — mais lenta' },
  ]
  var LANGUAGES = [
    { value: '', label: 'Automático', hint: 'Responde no idioma em que você perguntar' },
    { value: 'pt-BR', label: 'Português', hint: 'Sempre em português, mesmo com textos em inglês' },
    { value: 'en', label: 'Inglês', hint: 'Always in English' },
  ]

  // ------------------------------------------------------------------ pure helpers (tested)

  function newId() {
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
  }

  function titleOf(text) {
    var t = String(text || '').trim().replace(/\s+/g, ' ')
    return t.length > 60 ? t.slice(0, 60).replace(/\s+$/, '') + '…' : t || 'Conversa'
  }

  function groupOf(at, now) {
    var today = new Date(now == null ? Date.now() : now)
    today.setHours(0, 0, 0, 0)
    var start = today.getTime()
    if (at >= start) return 'Hoje'
    if (at >= start - DAY) return 'Ontem'
    if (at >= start - 6 * DAY) return 'Últimos 7 dias'
    return 'Mais antigas'
  }

  /** [{label, items}] of the items {id, title, at}, newest first. */
  function groupItems(items, now) {
    var groups = []
    items
      .slice()
      .sort(function (a, b) {
        return b.at - a.at
      })
      .forEach(function (it) {
        var label = groupOf(it.at, now)
        var g = groups[groups.length - 1]
        if (g && g.label === label) g.items.push(it)
        else groups.push({ label: label, items: [it] })
      })
    return groups
  }

  function optionLabel(options, value) {
    var o = options.find(function (x) {
      return x.value === value
    })
    return (o || options[0]).label
  }

  /** Equality on the OKF fields that have a value (ADR-0033). Empty fields filter nothing. */
  function okfFilter(okf) {
    var out = {}
    if (okf && String(okf.type || '').trim()) out.okf_type = okf.type.trim()
    if (okf && String(okf.status || '').trim()) out.okf_status = okf.status.trim()
    return Object.keys(out).length ? out : null
  }

  /** Filter of the chosen files. null when all are chosen: the question uses the whole folder,
   *  also the documents sent by other means (without FILE_KEY). */
  function fileFilter(selected, selectable) {
    var all = selectable.every(function (id) {
      return selected.indexOf(id) >= 0
    })
    if (all) return null
    var f = {}
    f[FILE_KEY] = { in: selected.slice().sort() }
    return f
  }

  function mergeFilters() {
    var out = {}
    for (var i = 0; i < arguments.length; i++) if (arguments[i]) Object.assign(out, arguments[i])
    return Object.keys(out).length ? out : null
  }

  /** {filters, label, ok} of the scope: files is the list of documents with a FILE_KEY value. */
  function scopeOf(files, excluded, okf) {
    var ids = files.map(function (d) {
      return d.file
    })
    var selected = ids.filter(function (id) {
      return excluded.indexOf(id) < 0
    })
    var okfF = okfFilter(okf)
    var parts = []
    if (selected.length < ids.length) {
      parts.push(selected.length + ' de ' + window.DocMind.plural(ids.length, 'arquivo', 'arquivos'))
    }
    if (okfF) parts.push('filtro OKF')
    return {
      filters: mergeFilters(fileFilter(selected, ids), okfF),
      label: parts.length ? parts.join(' · ') : 'Todos os arquivos',
      ok: !ids.length || selected.length > 0,
    }
  }

  /** Incremental reader of Server-Sent Events: push(text) returns the complete events. */
  function sseParser() {
    var buffer = ''
    return {
      push: function (text) {
        buffer += String(text).replace(/\r\n/g, '\n')
        var out = []
        var sep
        while ((sep = buffer.indexOf('\n\n')) >= 0) {
          var block = buffer.slice(0, sep)
          buffer = buffer.slice(sep + 2)
          var event = 'message'
          var data = []
          block.split('\n').forEach(function (line) {
            if (line.indexOf('event:') === 0) event = line.slice(6).trim()
            else if (line.indexOf('data:') === 0) data.push(line.slice(5).replace(/^\s+/, ''))
          })
          if (!data.length && event === 'message') continue
          out.push({ event: event, data: data.length ? JSON.parse(data.join('\n')) : null })
        }
        return out
      },
    }
  }

  function details(a) {
    var u = a.usage || {}
    return 'Modelo ' + a.model + ' · ' + (u.input_tokens || 0) + ' tokens de entrada, ' + (u.output_tokens || 0) + ' de saída'
  }

  // ------------------------------------------------------------------ requests

  function SignedOut() {
    this.name = 'SignedOut'
  }

  /** DocMind.request without following redirects: a redirect means the session ended (the app
   *  answers a 401 of the API, or a missing session, with 303 to "/"). Go to the welcome page. */
  function call(url, init) {
    return window.DocMind.request(url, Object.assign({ redirect: 'manual' }, init || {})).then(function (res) {
      if (res.type === 'opaqueredirect' || res.status === 401 || (res.status >= 300 && res.status < 400)) {
        window.location.href = '/'
        throw new SignedOut()
      }
      return res
    })
  }

  /** The error text of a JSON error answer of DocMind. */
  function errorOf(res) {
    return res
      .json()
      .catch(function () {
        return {}
      })
      .then(function (body) {
        return new Error((body && body.error) || 'O servidor não respondeu como esperado. Tente novamente em instantes.')
      })
  }

  function messageOf(err) {
    if (err instanceof TypeError) return 'Não foi possível falar com o servidor. Verifique a conexão e tente novamente.'
    return (err && err.message) || 'Algo deu errado.'
  }

  // ------------------------------------------------------------------ localStorage

  /** Save a list; without room, drop the oldest half (end of the list) and try again. */
  function saveList(key, list) {
    var store = window.DocMind.store
    while (!store.set(key, list) && list.length > 1) list = list.slice(0, Math.ceil(list.length / 2))
    return list
  }

  function plain(value) {
    return JSON.parse(JSON.stringify(value))
  }

  // ------------------------------------------------------------------ Alpine

  document.addEventListener('alpine:init', function () {
    var Alpine = window.Alpine
    var store = window.DocMind.store

    Alpine.store('history', {
      kind: null,
      slug: null,
      list: [],
      activeId: null,

      init: function () {
        var self = this
        // Another tab changed the list: read it again.
        window.addEventListener('storage', function (e) {
          if (self.slug && e.key && e.key.slice(-(self.slug.length + 1)) === '.' + self.slug) self.reload()
        })
      },
      bind: function (kind, slug) {
        this.kind = kind
        this.slug = slug
        this.reload()
      },
      key: function () {
        return (this.kind === 'chat' ? 'chats.' : 'searches.') + this.slug
      },
      activeKey: function () {
        return (this.kind === 'chat' ? 'chatActive.' : 'searchActive.') + this.slug
      },
      load: function () {
        var list = store.get(this.key(), [])
        return Array.isArray(list) ? list : []
      },
      save: function (list) {
        this.list = saveList(this.key(), list)
      },
      reload: function () {
        if (!this.slug) return
        this.list = this.load()
        var id = store.get(this.activeKey(), null)
        this.activeId = this.list.some(function (x) {
          return x.id === id
        })
          ? id
          : null
      },
      get active() {
        var id = this.activeId
        return (
          this.list.find(function (x) {
            return x.id === id
          }) || null
        )
      },
      select: function (id) {
        store.set(this.activeKey(), id)
        this.activeId = id
      },
      remove: function (id) {
        this.save(
          this.load().filter(function (x) {
            return x.id !== id
          }),
        )
        if (this.activeId === id) this.select(null)
      },
      rename: function (id, title) {
        var t = String(title || '').trim().replace(/\s+/g, ' ')
        if (!t) return
        this.save(
          this.load().map(function (x) {
            return x.id === id ? Object.assign({}, x, { title: t }) : x
          }),
        )
      },
      /** The items of the sidebar: {id, title, at}. */
      items: function () {
        var chat = this.kind === 'chat'
        return this.list.map(function (x) {
          return { id: x.id, title: chat ? x.title : x.title || x.query, at: chat ? x.updatedAt : x.at }
        })
      },

      // Conversations.
      /** The open conversation; without one, a new one named after the question. */
      ensure: function (question) {
        var all = this.load()
        var cur = this.activeId
        if (
          cur &&
          all.some(function (c) {
            return c.id === cur
          })
        )
          return cur
        var conv = { id: newId(), title: titleOf(question), updatedAt: Date.now(), messages: [] }
        this.save([conv].concat(all).slice(0, MAX_CHATS))
        this.select(conv.id)
        return conv.id
      },
      messagesOf: function (id) {
        var conv = this.load().find(function (c) {
          return c.id === id
        })
        return conv ? conv.messages || [] : []
      },
      /** Store the messages of a conversation of a folder (it goes to the top). An answer may end
       *  after the page changed: the keys come from the slug, not from the current binding.
       *  false: the conversation was deleted. */
      update: function (slug, id, messages) {
        var key = 'chats.' + slug
        var all = store.get(key, [])
        if (!Array.isArray(all)) all = []
        var conv = all.find(function (c) {
          return c.id === id
        })
        if (!conv) return false
        var next = Object.assign({}, conv, { messages: plain(messages), updatedAt: Date.now() })
        var list = saveList(
          key,
          [next].concat(
            all.filter(function (c) {
              return c.id !== id
            }),
          ),
        )
        if (this.kind === 'chat' && this.slug === slug) this.list = list
        return true
      },

      // Searches.
      /** Keep a search (the same query again replaces the old one) and open it. */
      add: function (entry) {
        var same = entry.query.trim().toLowerCase()
        var item = Object.assign({}, entry, { id: newId(), at: Date.now() })
        var rest = this.load().filter(function (s) {
          return String(s.query || '').trim().toLowerCase() !== same
        })
        this.save([item].concat(rest).slice(0, MAX_SEARCHES))
        this.select(item.id)
        return item
      },
    })

    /** "Recentes" of the sidebar. cfg: {kind: 'chat' | 'search', slug}. */
    Alpine.data('historyList', function (cfg) {
      return {
        editing: null,
        draft: '',
        init: function () {
          this.$store.history.bind(cfg.kind, cfg.slug)
        },
        get groups() {
          return groupItems(this.$store.history.items())
        },
        open: function (id) {
          this.$store.history.select(id)
          this.$store.prefs.navOpen = false
        },
        edit: function (it) {
          this.draft = it.title
          this.editing = it.id
        },
        commit: function () {
          if (this.editing && this.draft.trim()) this.$store.history.rename(this.editing, this.draft)
          this.editing = null
        },
        remove: function (id) {
          this.$store.history.remove(id)
        },
      }
    })

    /** The conversation. cfg: {slug, name, documents, canWrite}. */
    Alpine.data('chat', function (cfg) {
      return {
        STARTERS: STARTERS,
        DEPTHS: DEPTHS,
        LANGUAGES: LANGUAGES,
        slug: cfg.slug,
        canWrite: !!cfg.canWrite,
        wikiAvailable: false,
        messages: [],
        question: '',
        loading: false,
        depth: store.get('topk', ''),
        language: store.get('lang', ''),
        docs: [],
        excluded: store.get('chatExcluded.' + cfg.slug, []),
        okf: Object.assign({ type: '', status: '' }, store.get('okf.' + cfg.slug, {})),
        names: store.get('docNames.' + cfg.slug, {}),
        job: null, // the answer in progress (see "answer" below)
        ctrl: null,

        init: function () {
          var self = this
          var history = this.$store.history
          history.bind('chat', this.slug)
          this.messages = history.activeId ? history.messagesOf(history.activeId) : []
          this.$watch('depth', function (v) {
            store.set('topk', v)
          })
          this.$watch('language', function (v) {
            store.set('lang', v)
          })
          this.$watch('excluded', function (v) {
            store.set('chatExcluded.' + self.slug, v)
          })
          this.$watch('okf', function (v) {
            store.set('okf.' + self.slug, v)
          })
          // Another conversation opened in the sidebar (or "Nova conversa", or the open one was
          // deleted): stop the answer in progress and show the chosen one.
          this.$watch('$store.history.activeId', function (id) {
            if (self.job && id === self.job.id) return
            if (self.job) {
              // The job ends in the background and writes only to its own conversation.
              self.stop()
              self.job = null
              self.ctrl = null
              self.loading = false
            }
            self.messages = id ? history.messagesOf(id) : []
            self.scrollEnd(false)
          })
          this._storage = function (e) {
            if (e.key === 'docmind.docNames.' + self.slug) self.names = store.get('docNames.' + self.slug, {})
          }
          window.addEventListener('storage', this._storage)
          this.loadDocs()
          this.checkWiki()
          this.scrollEnd(false)
        },
        destroy: function () {
          if (this.ctrl) this.ctrl.abort()
          window.removeEventListener('storage', this._storage)
        },

        // ---------------------------------------------------------------- scope

        get files() {
          return this.docs.filter(function (d) {
            return typeof d.file === 'string'
          })
        },
        get others() {
          return this.docs.length - this.files.length
        },
        get scope() {
          return scopeOf(this.files, this.excluded, this.okf)
        },
        toggleFile: function (id) {
          this.excluded = this.excluded.indexOf(id) >= 0
            ? this.excluded.filter(function (x) {
              return x !== id
            })
            : this.excluded.concat([id])
        },
        loadDocs: function () {
          var self = this
          call('/f/' + encodeURIComponent(this.slug) + '/chat/documents')
            .then(function (res) {
              return res.ok ? res.json() : { documents: [] }
            })
            .then(function (body) {
              self.docs = body.documents || []
            })
            .catch(function (err) {
              if (!(err instanceof SignedOut)) self.docs = []
            })
          this.names = store.get('docNames.' + this.slug, {})
        },
        nameOf: function (id, fallback) {
          return (this.names && this.names[id]) || fallback
        },

        // ---------------------------------------------------------------- wiki

        checkWiki: function () {
          var self = this
          if (!this.canWrite) return
          window.DocMind.request('/f/' + encodeURIComponent(this.slug) + '/wiki/available', { redirect: 'manual' })
            .then(function (res) {
              return res.status === 200 ? res.json() : { available: false }
            })
            .then(function (body) {
              self.wikiAvailable = !!(body && body.available === true)
            })
            .catch(function () {
              self.wikiAvailable = false
            })
        },
        canSaveToWiki: function (m, i) {
          var prev = this.messages[i - 1]
          return this.wikiAvailable && this.canWrite && !m.social && !m.error && !!prev && prev.role === 'user'
        },
        saveToWiki: function (i) {
          var q = this.messages[i - 1] && this.messages[i - 1].text
          if (!q) return
          window.htmx.ajax('GET', '/f/' + encodeURIComponent(this.slug) + '/wiki/generate?subject=' + encodeURIComponent(q), {
            target: '#modal',
          })
        },

        // ---------------------------------------------------------------- view

        busyLast: function (i) {
          return this.loading && i === this.messages.length - 1
        },
        /** While writing, hide a provisional "Não encontrei…": the second chance may replace it. */
        provisional: function (m, i) {
          var t = String(m.text || '').trim().toLowerCase()
          return this.busyLast(i) && (NOT_FOUND.indexOf(t) === 0 || t.indexOf('não encontrei') === 0)
        },
        resize: function (el) {
          el.style.height = 'auto'
          el.style.height = el.scrollHeight + 'px'
        },
        fill: function (text) {
          var self = this
          this.question = text
          requestAnimationFrame(function () {
            var ta = self.$refs.input
            if (!ta) return
            ta.focus()
            ta.setSelectionRange(text.length, text.length)
          })
        },
        /** Scroll to the end: smooth for a new message; while writing, only when near the end. */
        scrollEnd: function (smooth, onlyNear) {
          var self = this
          this.$nextTick(function () {
            var el = self.$refs.scroll
            if (!el) return
            if (onlyNear && el.scrollHeight - el.scrollTop - el.clientHeight >= 160) return
            if (smooth) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
            else el.scrollTop = el.scrollHeight
          })
        },
        /** A citation [n] of an answer: go to its source card and flash it. */
        showSource: function (e) {
          var body = e.target.closest && e.target.closest('[data-msg]')
          if (!body) return
          var el = document.getElementById('src-' + body.getAttribute('data-msg') + '-' + e.detail.id)
          if (!el) return
          el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
          el.classList.remove('flash')
          void el.offsetWidth // restart the animation
          el.classList.add('flash')
        },
        copy: function (text) {
          var toast = window.DocMind.toast
          if (!navigator.clipboard) return toast('error', 'Não foi possível copiar.')
          navigator.clipboard.writeText(text).then(
            function () {
              toast('success', 'Resposta copiada.')
            },
            function () {
              toast('error', 'Não foi possível copiar.')
            },
          )
        },

        // ---------------------------------------------------------------- answer
        // An answer in progress is a "job": {id, messages, timer}. It writes to its own
        // conversation and message list, even when the user opens another conversation.

        persist: function (job, now) {
          var history = this.$store.history
          if (now) {
            clearTimeout(job.timer)
            job.timer = null
            history.update(job.slug, job.id, job.messages)
          } else if (!job.timer) {
            job.timer = setTimeout(function () {
              job.timer = null
              history.update(job.slug, job.id, job.messages)
            }, 600)
          }
        },
        patchLast: function (job, patch) {
          var last = job.messages[job.messages.length - 1]
          if (!last) return
          Object.assign(last, typeof patch === 'function' ? patch(last) : patch)
          this.persist(job, false)
          if (this.job && this.job.seq === job.seq) this.scrollEnd(false, true)
        },
        stop: function () {
          if (this.ctrl) this.ctrl.abort()
        },

        ask: function (text) {
          var self = this
          var q = String(text == null ? this.question : text).trim()
          if (!q || this.loading) return
          var scope = this.scope
          if (!scope.ok) return window.DocMind.toast('error', 'Marque pelo menos um arquivo em “Fontes da resposta”.')
          this.question = ''
          if (this.$refs.input) this.$refs.input.style.height = 'auto'
          this.loading = true
          var history = this.$store.history
          var before = history.activeId
          var id = history.ensure(q)
          if (id !== before) this.messages = []
          this.messages.push({ role: 'user', text: q }, { role: 'assistant', text: '' })
          // Compare jobs by seq: this.job gives back a reactive proxy, never the object itself.
          var job = { seq: ++jobSeq, slug: this.slug, id: id, messages: this.messages, timer: null }
          this.job = job
          this.persist(job, true)
          this.scrollEnd(true)
          var body = JSON.stringify({
            question: q,
            top_k: this.depth ? +this.depth : null,
            language: this.language || null,
            filters: scope.filters,
          })
          var ctrl = new AbortController()
          this.ctrl = ctrl
          this.run(job, body, ctrl)
            .catch(function (err) {
              if (err instanceof SignedOut) return
              if (err && err.name === 'AbortError') self.patchLast(job, { stopped: true, retrying: false })
              else self.patchLast(job, { error: messageOf(err), retrying: false })
            })
            .then(function () {
              self.persist(job, true)
              if (!self.job || self.job.seq !== job.seq) return
              self.job = null
              self.ctrl = null
              self.loading = false
              self.$nextTick(function () {
                if (self.$refs.input) self.$refs.input.focus()
              })
            })
        },

        /** The streamed answer and, when it has no source, the second chance. */
        run: function (job, body, ctrl) {
          var self = this
          var url = '/f/' + encodeURIComponent(this.slug) + '/chat/'
          var final = null
          var patch = function (p) {
            self.patchLast(job, p)
          }
          return call(url + 'stream', { method: 'POST', body: body, signal: ctrl.signal })
            .then(function (res) {
              if (!res.ok) return errorOf(res).then(Promise.reject.bind(Promise))
              if (!res.body) throw new Error('Resposta sem corpo.')
              var reader = res.body.getReader()
              var decoder = new TextDecoder()
              var parser = sseParser()
              function handle(ev) {
                var d = ev.data || {}
                if (ev.event === 'delta') {
                  patch(function (m) {
                    return { text: m.text + (d.text || '') }
                  })
                } else if (ev.event === 'replace') patch({ text: d.text || '' })
                else if (ev.event === 'citations') patch({ citations: ev.data || [] })
                else if (ev.event === 'done') {
                  final = d
                  var social = d.prompt_name === SOCIAL_PROMPT
                  patch({ text: d.answer, grounded: social ? undefined : d.grounded, social: social, details: details(d) })
                } else if (ev.event === 'error') throw new Error(d.message || 'Algo deu errado.')
              }
              function pump() {
                return reader.read().then(function (step) {
                  if (step.done) return
                  parser.push(decoder.decode(step.value, { stream: true })).forEach(handle)
                  return pump()
                })
              }
              return pump().catch(function (err) {
                reader.cancel().catch(function () {})
                throw err
              })
            })
            .then(function () {
              if (!final) throw new Error('A resposta foi interrompida antes de terminar.')
              if (final.grounded !== false || final.prompt_name === SOCIAL_PROMPT) return
              // Second chance: the question in other words, all at once on the server; the first
              // answer with sources wins. Without one, the related chunks are shown.
              patch(function (m) {
                return { retrying: true, firstAnswer: m.text, text: '', citations: undefined, grounded: undefined }
              })
              return call(url + 'retry', { method: 'POST', body: body, signal: ctrl.signal })
                .then(function (res) {
                  return res.ok ? res.json() : errorOf(res).then(Promise.reject.bind(Promise))
                })
                .then(function (out) {
                  var best = out.answer
                  if (best) {
                    patch({ retrying: false, text: best.answer, citations: best.citations, grounded: true, details: details(best) })
                    return
                  }
                  patch(function (m) {
                    return {
                      retrying: false,
                      text: m.firstAnswer || 'Não encontrei essa informação nas fontes disponíveis.',
                      grounded: false,
                      related: out.related || [],
                    }
                  })
                })
            })
        },

        /** "Tentar de novo" / "Perguntar de novo": ask the question of message i again. */
        retry: function (i) {
          var self = this
          var prev = this.messages[i - 1]
          var id = this.$store.history.activeId
          if (!prev || this.loading || !id) return
          this.messages = this.messages.slice(0, i - 1)
          this.$store.history.update(this.slug, id, this.messages)
          setTimeout(function () {
            self.ask(prev.text)
          }, 0)
        },
      }
    })
  })

  window.DocMind = window.DocMind || {}
  window.DocMind.optionLabel = optionLabel
  window.DocMind.call = call
  window.DocMind.isSignedOut = function (err) {
    return err instanceof SignedOut
  }
  window.DocMind.messageOf = messageOf
  window.DocMind.errorOf = errorOf
  window.DocMind.chatLib = {
    titleOf: titleOf,
    groupOf: groupOf,
    groupItems: groupItems,
    okfFilter: okfFilter,
    fileFilter: fileFilter,
    mergeFilters: mergeFilters,
    scopeOf: scopeOf,
    sseParser: sseParser,
    details: details,
  }
})()

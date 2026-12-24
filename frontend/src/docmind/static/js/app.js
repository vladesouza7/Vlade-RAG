// DocMind in the browser: Alpine stores and helpers shared by every page.
// Loaded with `defer` before Alpine, so the `alpine:init` listener exists when Alpine starts.
//
// localStorage keys start with "docmind.". A key of one folder ends with ".<slug>"
// (for example "docmind.chats.vendas"): forgetFolder() removes them when the folder is deleted.
;(function () {
  'use strict'

  // ------------------------------------------------------------------ localStorage

  var store = {
    get: function (key, fallback) {
      try {
        var v = JSON.parse(localStorage.getItem('docmind.' + key) || 'null')
        return v == null ? fallback : v
      } catch (e) {
        return fallback
      }
    },
    set: function (key, value) {
      try {
        localStorage.setItem('docmind.' + key, JSON.stringify(value))
        return true
      } catch (e) {
        return false // quota exceeded or storage disabled
      }
    },
    remove: function (key) {
      localStorage.removeItem('docmind.' + key)
    },
  }

  function forgetFolder(slug) {
    var suffix = '.' + slug
    Object.keys(localStorage)
      .filter(function (k) {
        return k.indexOf('docmind.') === 0 && k.slice(-suffix.length) === suffix && k.split('.').length === 3
      })
      .forEach(function (k) {
        localStorage.removeItem(k)
      })
  }

  function clearBrowserData() {
    var keep = ['docmind.theme', 'docmind.textSize', 'docmind.mascot', 'docmind.mascotImage']
    Object.keys(localStorage)
      .filter(function (k) {
        return k.indexOf('docmind.') === 0 && keep.indexOf(k) < 0
      })
      .forEach(function (k) {
        localStorage.removeItem(k)
      })
  }

  // ------------------------------------------------------------------ requests

  /** fetch() to this server, with the header that the CSRF guard asks for. */
  function request(url, init) {
    init = init || {}
    var headers = new Headers(init.headers || {})
    headers.set('X-DocMind', '1')
    if (init.body && typeof init.body === 'string' && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json')
    }
    return fetch(url, Object.assign({}, init, { headers: headers, credentials: 'same-origin' }))
  }

  function toast(kind, text) {
    window.dispatchEvent(new CustomEvent('toast', { detail: { kind: kind, text: text } }))
  }

  function closeModal() {
    var modal = document.getElementById('modal')
    if (modal) modal.innerHTML = ''
  }

  // ------------------------------------------------------------------ formats

  function plural(n, one, many) {
    return Number(n || 0).toLocaleString('pt-BR') + ' ' + (n === 1 ? one : many)
  }

  function formatBytes(n) {
    if (n == null) return '—'
    var u = ['B', 'KB', 'MB', 'GB', 'TB']
    var i = 0
    var v = n
    while (v >= 1024 && i < u.length - 1) {
      v /= 1024
      i++
    }
    return v.toLocaleString('pt-BR', { maximumFractionDigits: i ? 1 : 0 }) + ' ' + u[i]
  }

  function formatDate(s) {
    if (!s) return '—'
    var d = new Date(s)
    var today = new Date()
    var time = d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
    if (d.toDateString() === today.toDateString()) return 'Hoje, ' + time
    var y = new Date(today)
    y.setDate(today.getDate() - 1)
    if (d.toDateString() === y.toDateString()) return 'Ontem, ' + time
    return d.toLocaleDateString('pt-BR', { day: '2-digit', month: 'short', year: 'numeric' }) + ', ' + time
  }

  // ------------------------------------------------------------------ mascot (pixel art 14 x 12)

  // '#' is the body, painted with the gradient. Other letters have a fixed color.
  var PRESETS = {
    folha: {
      label: 'Folha', dx: 0, from: '#818cf8', to: '#a855f7',
      colors: { f: '#c7d2fe', e: '#1e1b4b', w: '#ffffff', m: '#1e1b4b' },
      map: ['...#######f...', '...########f..', '...#########f.', '...##########.', '...##########.', '...##we##we##.',
        '...##ee##ee##.', '..############', '...####mm####.', '...##########.', '...##########.', '...#.#....#.#.'],
    },
    robo: {
      label: 'Robô', dx: 1, from: '#22d3ee', to: '#3b82f6',
      colors: { a: '#f43f5e', e: '#0f172a', w: '#ffffff', m: '#0f172a' },
      map: ['......aa......', '.......#......', '..##########..', '..##########..', '..##we##we##..', '..##ee##ee##..',
        '..##########..', '..###mmmm###..', '..##########..', '....######....', '..##########..', '..##.####.##..'],
    },
    coruja: {
      label: 'Coruja', dx: 1, from: '#b45309', to: '#78350f',
      colors: { o: '#ffffff', e: '#1c1917', b: '#f59e0b', f: '#fde68a' },
      map: ['..#........#..', '..##......##..', '..##########..', '.##ooo##ooo##.', '.##oeo##oeo##.', '.##ooo##ooo##.',
        '.#####bb#####.', '.##ffffffff##.', '.##ffffffff##.', '..##ffffff##..', '...########...', '....b....b....'],
    },
    gato: {
      label: 'Gato', dx: 1, from: '#fb923c', to: '#ea580c',
      colors: { e: '#1c1917', w: '#ffffff', p: '#f472b6', m: '#1c1917' },
      map: ['..#........#..', '..##......##..', '..###....###..', '..##########..', '.############.', '.###we##we###.',
        '.###ee##ee###.', '.#####pp#####.', '.####m##m####.', '..##########..', '...########...', '..##......##..'],
    },
    balao: {
      label: 'Balão', dx: 1, from: '#34d399', to: '#059669',
      colors: { e: '#022c22', w: '#ffffff', m: '#022c22' },
      map: ['..##########..', '.############.', '.############.', '.###we##we###.', '.###ee##ee###.', '.############.',
        '.####mmmm####.', '.############.', '..##########..', '...###........', '..##..........', '..#...........'],
    },
  }
  var gradientSeq = 0

  function mascotSvg(id, size, forFavicon) {
    var p = PRESETS[id] || PRESETS.folha
    var gid = forFavicon ? 'g' : 'mascot-g' + ++gradientSeq
    var body = ['#'].concat(Object.keys(p.colors)).map(function (c) {
      var d = p.map
        .map(function (row, y) {
          return row
            .split('')
            .map(function (ch, x) {
              return ch === c ? 'M' + x + ' ' + y + 'h1v1h-1z' : ''
            })
            .join('')
        })
        .join('')
      return d ? '<path d="' + d + '" fill="' + (c === '#' ? 'url(#' + gid + ')' : p.colors[c]) + '"/>' : ''
    }).join('')
    var view = forFavicon ? '0 0 16 16' : '0 0 16 14'
    var dims = forFavicon ? '' : ' width="' + size + '" height="' + size + '" aria-hidden="true"'
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + view + '"' + dims + ' shape-rendering="crispEdges">' +
      '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="' + p.from +
      '"/><stop offset="1" stop-color="' + p.to + '"/></linearGradient></defs><g transform="translate(' + p.dx +
      ' 2)">' + body + '</g></svg>'
  }

  function readMascot() {
    var id = store.get('mascot', 'folha')
    if (id === 'image') {
      var src = localStorage.getItem('docmind.mascotImage') || ''
      if (src.indexOf('data:image/') === 0) return { kind: 'image', src: src }
    }
    return { kind: 'preset', id: PRESETS[id] ? id : 'folha' }
  }

  function applyFavicon(choice) {
    var link = document.querySelector('link[rel="icon"]')
    if (!link) return
    if (choice.kind === 'image') {
      link.type = 'image/png'
      link.href = choice.src
    } else {
      link.type = 'image/svg+xml'
      link.href = 'data:image/svg+xml,' + encodeURIComponent(mascotSvg(choice.id, 16, true))
    }
  }

  /** Reduce an uploaded image to a square 128 px PNG, so it fits in localStorage. */
  function imageToIcon(file, size) {
    size = size || 128
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file)
      var img = new Image()
      img.onload = function () {
        URL.revokeObjectURL(url)
        var canvas = document.createElement('canvas')
        canvas.width = size
        canvas.height = size
        var ctx = canvas.getContext('2d')
        if (!ctx || !img.width || !img.height) return reject(new Error('Não foi possível ler a imagem.'))
        var side = Math.min(img.width, img.height) // crop the center, like object-fit: cover
        ctx.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, size, size)
        resolve(canvas.toDataURL('image/png'))
      }
      img.onerror = function () {
        URL.revokeObjectURL(url)
        reject(new Error('Esse arquivo não é uma imagem válida.'))
      }
      img.src = url
    })
  }

  // ------------------------------------------------------------------ Alpine

  document.addEventListener('alpine:init', function () {
    var Alpine = window.Alpine
    var media = matchMedia('(prefers-color-scheme: dark)')

    Alpine.store('prefs', {
      mode: store.get('theme', 'system'),
      textSize: store.get('textSize', 'md'),
      collapsed: store.get('sidebarCollapsed', false),
      navOpen: false,
      init: function () {
        var self = this
        media.addEventListener('change', function () {
          self.apply()
        })
      },
      apply: function () {
        var root = document.documentElement
        root.dataset.theme = this.mode === 'system' ? (media.matches ? 'dark' : 'light') : this.mode
        root.dataset.text = this.textSize
        root.dataset.sidebar = this.collapsed ? 'collapsed' : 'open'
      },
      setMode: function (m) {
        this.mode = m
        store.set('theme', m)
        this.apply()
      },
      setTextSize: function (s) {
        this.textSize = s
        store.set('textSize', s)
        this.apply()
      },
      toggleCollapsed: function () {
        this.collapsed = !this.collapsed
        store.set('sidebarCollapsed', this.collapsed)
        this.apply()
      },
    })

    Alpine.store('toasts', {
      items: [],
      seq: 0,
      push: function (kind, text) {
        if (!text) return
        var id = ++this.seq
        this.items = this.items.slice(-3).concat([{ id: id, kind: kind || 'info', text: text }])
        var self = this
        setTimeout(function () {
          self.remove(id)
        }, kind === 'error' ? 8000 : 5000)
      },
      remove: function (id) {
        this.items = this.items.filter(function (t) {
          return t.id !== id
        })
      },
    })

    Alpine.store('mascot', {
      choice: readMascot(),
      presets: PRESETS,
      ids: Object.keys(PRESETS),
      html: function (size) {
        var c = this.choice
        if (c.kind === 'image') {
          var img = document.createElement('img')
          img.className = 'mascot-img'
          img.src = c.src
          img.width = size
          img.height = size
          img.alt = ''
          return img.outerHTML
        }
        return mascotSvg(c.id, size, false)
      },
      preset: function (id, size) {
        return mascotSvg(id, size, false)
      },
      set: function (choice) {
        if (choice.kind === 'image') {
          localStorage.setItem('docmind.mascotImage', choice.src)
          store.set('mascot', 'image')
        } else {
          localStorage.removeItem('docmind.mascotImage')
          store.set('mascot', choice.id)
        }
        this.choice = choice
        applyFavicon(choice)
      },
    })

    /** <span x-data="mascot(36)" x-html="html"></span> */
    Alpine.data('mascot', function (size) {
      return {
        get html() {
          return Alpine.store('mascot').html(size || 44)
        },
      }
    })

    /** Settings → Appearance → Icon: upload an image as the mascot. */
    Alpine.data('mascotPicker', function () {
      return {
        upload: function (file) {
          if (!file) return
          if (file.type.indexOf('image/') !== 0) return toast('error', 'Escolha um arquivo de imagem (PNG, JPG, SVG ou WebP).')
          if (file.size > 5 << 20) return toast('error', 'A imagem passa de 5 MB. Escolha uma menor.')
          imageToIcon(file).then(
            function (src) {
              Alpine.store('mascot').set({ kind: 'image', src: src })
              toast('success', 'Ícone atualizado.')
            },
            function (e) {
              toast('error', (e && e.message) || 'Não foi possível usar essa imagem.')
            },
          )
        },
      }
    })

    /** A dropdown menu: x-data="menu" with @click="toggle" on the button. */
    Alpine.data('menu', function () {
      return {
        open: false,
        toggle: function () {
          this.open = !this.open
        },
        close: function () {
          this.open = false
        },
      }
    })
  })

  // Toasts from htmx (HX-Trigger: {"toast": {...}} or a list), from fetch code and after redirects.
  window.addEventListener('toast', function (e) {
    var d = e.detail || {}
    var items = Array.isArray(d) ? d : Array.isArray(d.value) ? d.value : [d.value || d]
    items.forEach(function (t) {
      if (window.Alpine && t && t.text) window.Alpine.store('toasts').push(t.kind, t.text)
    })
  })
  window.addEventListener('closeModal', closeModal)
  // HX-Trigger: {"forgetFolder": {"slug": "..."}} after a folder is deleted.
  window.addEventListener('forgetFolder', function (e) {
    if (e.detail && e.detail.slug) forgetFolder(e.detail.slug)
  })
  // A submit button outside its form (form="id", in a modal footer) gets .busy while the form
  // is sent, so it shows its spinner like a button inside the form.
  function outsideButtons(form) {
    return form && form.id ? document.querySelectorAll('button[form="' + form.id + '"]') : []
  }
  document.addEventListener('htmx:beforeRequest', function (e) {
    outsideButtons(e.detail.elt).forEach(function (b) {
      b.classList.add('busy')
    })
  })
  document.addEventListener('htmx:afterRequest', function (e) {
    outsideButtons(e.detail.elt).forEach(function (b) {
      b.classList.remove('busy')
    })
  })

  function readFlash(root) {
    var el = (root || document).querySelector('template[data-flash]')
    if (!el) return
    var kind = el.getAttribute('data-kind')
    var text = el.getAttribute('data-text')
    el.remove()
    // Alpine may start after this: wait one tick.
    setTimeout(function () {
      toast(kind, text)
    }, 0)
  }
  document.addEventListener('DOMContentLoaded', function () {
    readFlash(document)
    applyFavicon(readMascot())
  })
  document.addEventListener('htmx:afterSettle', function (e) {
    readFlash(e.target)
  })
  // A boosted navigation replaces the page: close the mobile menu.
  document.addEventListener('htmx:beforeSwap', function () {
    if (window.Alpine) window.Alpine.store('prefs').navOpen = false
  })
  // Escape closes the open modal.
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && document.querySelector('#modal .modal-backdrop')) closeModal()
  })
  // A failed htmx request (network down, server 5xx without a fragment) gets a toast.
  document.addEventListener('htmx:sendError', function () {
    toast('error', 'Não foi possível falar com o DocMind. Verifique a conexão e tente novamente.')
  })
  // htmx does not swap a 4xx or 5xx answer. The error fragment carries its message in
  // data-message (templates/partials/error.html): show it as a toast.
  document.addEventListener('htmx:responseError', function (e) {
    var text = ''
    var m = /data-message="([^"]*)"/.exec(e.detail.xhr.responseText || '')
    if (m) {
      var t = document.createElement('textarea')
      t.innerHTML = m[1]
      text = t.value
    }
    toast('error', text || 'O servidor não respondeu como esperado. Tente novamente.')
  })

  window.DocMind = Object.assign(window.DocMind || {}, {
    store: store,
    request: request,
    toast: toast,
    closeModal: closeModal,
    forgetFolder: forgetFolder,
    clearBrowserData: clearBrowserData,
    plural: plural,
    formatBytes: formatBytes,
    formatDate: formatDate,
    imageToIcon: imageToIcon,
  })
})()

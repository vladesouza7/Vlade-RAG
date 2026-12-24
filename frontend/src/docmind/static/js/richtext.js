// Rich text shared by the chat, the search and the wiki (port of RichText.tsx and text.ts).
//
// DocMind.richText(text) -> HTML string, safe for x-html: every piece of the text is escaped.
// Simple Markdown: headings, lists, **bold**, *italic* and citations. A citation becomes a
// button: [1] (chat answers) or [^1] (notes of wiki pages). The note lines "[^1]: title" leave
// the text and form the "Fontes" list at the end.
//
// A click on a citation dispatches the bubbling, cancelable event "cite" (detail: {id}) from the
// button. A listener that handles it calls preventDefault (Alpine: @cite.prevent="..."). When
// nobody does, the page scrolls to the note of the same text and flashes it.
;(function () {
  'use strict'

  var ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }
  function escape(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ESC[c]
    })
  }

  // **bold** | *italic* | one or more citations in a row: [1][2] or [^1][^2]
  var INLINE = /\*\*([^*]+)\*\*|\*(?=\S)([^*\n]+?)(?<=\S)\*|((?:\[(?:\^[\w-]+|\d+)\])+)/g

  function citeButton(id) {
    var e = escape(id)
    return '<button type="button" class="cite" data-cite="' + e + '" aria-label="Ver fonte ' + e +
      '" title="Ver fonte ' + e + '">' + e + '</button>'
  }

  function inline(text) {
    var out = ''
    var last = 0
    text.replace(INLINE, function (whole, bold, italic, cites, index) {
      out += escape(text.slice(last, index))
      if (bold) out += '<strong>' + escape(bold) + '</strong>'
      else if (italic) out += '<em>' + escape(italic) + '</em>'
      else {
        var ids = []
        cites.replace(/\[\^?([\w-]+)\]/g, function (_, id) {
          ids.push(citeButton(id))
        })
        out += '<span class="cites">' + ids.join('') + '</span>'
      }
      last = index + whole.length
      return whole
    })
    return out + escape(text.slice(last))
  }

  function richText(text) {
    var blocks = []
    var notes = []
    var list = null
    var para = []
    var lines = String(text || '').replace(/\r\n/g, '\n').split('\n')

    function flushPara() {
      if (para.length) blocks.push('<p>' + inline(para.join('\n')) + '</p>')
      para = []
    }
    function flushList() {
      if (!list) return
      var tag = list.ordered ? 'ol' : 'ul'
      blocks.push('<' + tag + '>' + list.items.map(function (it) {
        return '<li>' + inline(it) + '</li>'
      }).join('') + '</' + tag + '>')
      list = null
    }

    lines.forEach(function (raw) {
      var line = raw.replace(/\s+$/, '')
      var note = /^\[\^([\w-]+)\]:\s*(.*)$/.exec(line)
      var bullet = /^\s*[-*•]\s+(.*)$/.exec(line)
      var number = /^\s*\d+[.)]\s+(.*)$/.exec(line)
      var heading = /^(#{1,6})\s+(.*)$/.exec(line)
      if (note) {
        flushPara()
        flushList()
        notes.push({ id: note[1], text: note[2] })
      } else if (bullet || number) {
        flushPara()
        var ordered = !!number
        if (list && list.ordered !== ordered) flushList()
        if (!list) list = { ordered: ordered, items: [] }
        list.items.push((bullet || number)[1])
      } else if (heading) {
        flushPara()
        flushList()
        // # and ## are sections; ### and below, subsections. The page title is outside the text.
        var h = heading[1].length <= 2 ? 'h3' : 'h4'
        blocks.push('<' + h + '>' + inline(heading[2]) + '</' + h + '>')
      } else if (!line.trim()) {
        flushPara()
        flushList()
      } else if (list && /^\s{2,}/.test(raw)) {
        list.items[list.items.length - 1] += ' ' + line.trim() // continuation of the item
      } else {
        flushList()
        para.push(line)
      }
    })
    flushPara()
    flushList()
    if (notes.length) {
      blocks.push('<section class="notes" aria-label="Fontes"><h4>Fontes</h4><ul>' + notes.map(function (n) {
        return '<li data-note="' + escape(n.id) + '"><span class="cite" aria-hidden="true">' + escape(n.id) +
          '</span><span>' + inline(n.text) + '</span></li>'
      }).join('') + '</ul></section>')
    }
    return blocks.join('')
  }

  /** Replace the list markers of PDFs (private use characters, such as U+F0B7) with "•". */
  function cleanText(text) {
    return String(text || '').replace(/[-]/g, '•')
  }

  /** The text, escaped, with the words of the query (3 letters or more) in <mark>. */
  function highlight(text, query) {
    var terms = String(query || '').toLowerCase().split(/\s+/).filter(function (w) {
      return w.length > 2
    })
    if (!terms.length) return escape(text)
    var re = new RegExp('(' + terms.map(function (t) {
      return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    }).join('|') + ')', 'gi')
    return String(text || '').split(re).filter(Boolean).map(function (t) {
      return terms.indexOf(t.toLowerCase()) >= 0 ? '<mark>' + escape(t) + '</mark>' : escape(t)
    }).join('')
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('button.cite[data-cite]')
    if (!btn) return
    var id = btn.getAttribute('data-cite')
    var ev = new CustomEvent('cite', { bubbles: true, cancelable: true, detail: { id: id } })
    if (!btn.dispatchEvent(ev)) return
    var root = btn.closest('.md') || document
    var note = root.querySelector('[data-note="' + CSS.escape(id) + '"]')
    if (!note) return
    note.scrollIntoView({ behavior: 'smooth', block: 'center' })
    note.classList.remove('flash')
    void note.offsetWidth // restart the animation
    note.classList.add('flash')
  })

  window.DocMind = window.DocMind || {}
  window.DocMind.richText = richText
  window.DocMind.escape = escape
  window.DocMind.cleanText = cleanText
  window.DocMind.highlight = highlight
})()

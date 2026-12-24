// node --test tests/js: the rich text of static/js/richtext.js (port of RichText.test.tsx).
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

const source = readFileSync(new URL('../../src/docmind/static/js/richtext.js', import.meta.url), 'utf8')
const sandbox = { window: {}, document: { addEventListener() {} }, CSS: { escape: (s) => s } }
vm.runInNewContext(source, sandbox)
const { richText, highlight, cleanText } = sandbox.window.DocMind
const buttons = (out) => [...out.matchAll(/<button[^>]*class="cite"[^>]*>([^<]+)<\/button>/g)].map((m) => m[1])

test('chat citations become buttons', () => {
  const out = richText('O prazo é de 7 dias [1][2].')
  assert.deepEqual(buttons(out), ['1', '2'])
  assert.ok(!out.includes('[1]'))
})

test('brackets that are not citations stay', () => {
  const out = richText('Veja [anexo] e [abc][1].')
  assert.ok(out.includes('[anexo]') && out.includes('[abc]'))
  assert.deepEqual(buttons(out), ['1'])
})

test('wiki notes become citations and a "Fontes" list', () => {
  const out = richText('Conto de 1697. [^2][^1]\n\n[^1]: Barba Azul — personagens\n[^2]: *Barba Azul* — resumo')
  assert.ok(!/\[\^\d\]/.test(out))
  const at = out.indexOf('<section')
  assert.deepEqual(buttons(out.slice(0, at)), ['2', '1'])
  const notes = out.slice(at)
  assert.ok(notes.includes('aria-label="Fontes"') && notes.includes('data-note="1"'))
  assert.ok(notes.includes('Barba Azul — personagens'))
  assert.ok(notes.includes('<em>Barba Azul</em> — resumo'))
})

test('italic and bold, without a loose asterisk', () => {
  const out = richText('Do livro *Contos da Mamãe Gansa*, **Perrault**. Conta: 2 * 3 * 4.')
  assert.ok(out.includes('<em>Contos da Mamãe Gansa</em>'))
  assert.ok(out.includes('<strong>Perrault</strong>'))
  assert.ok(out.includes('2 * 3 * 4'))
})

test('headings and lists', () => {
  const out = richText('# Seção\n## Outra seção\n### Subseção')
  assert.ok(out.includes('<h3>Seção</h3>') && out.includes('<h3>Outra seção</h3>') && out.includes('<h4>Subseção</h4>'))
  const lists = richText('- um\n- dois\n\n1. primeiro\n2. segundo')
  assert.ok(lists.includes('<ul><li>um</li><li>dois</li></ul>'))
  assert.ok(lists.includes('<ol><li>primeiro</li><li>segundo</li></ol>'))
})

test('HTML in the text is escaped', () => {
  const out = richText('<img src=x onerror=alert(1)> **<b>x</b>** [^"x]\n\n[^a]: <script>')
  assert.ok(!out.includes('<img') && !out.includes('<script') && !out.includes('<b>'))
  assert.ok(out.includes('&lt;img'))
})

test('highlight marks the query words and escapes the rest', () => {
  assert.equal(highlight('Prazo <de> entrega', 'prazo entrega de'), '<mark>Prazo</mark> &lt;de&gt; <mark>entrega</mark>')
  assert.equal(cleanText(' item'), '• item')
})

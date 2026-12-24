// node --test tests/js: the pure helpers of static/js/chat.js and static/js/search.js.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

const read = (name) => readFileSync(new URL(`../../src/docmind/static/js/${name}`, import.meta.url), 'utf8')
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`
const sandbox = { window: { DocMind: { plural } }, document: { addEventListener() {} }, Date, JSON }
vm.runInNewContext(read('chat.js'), sandbox)
vm.runInNewContext(read('search.js'), sandbox)
const lib = sandbox.window.DocMind.chatLib
const { level, maxScore } = sandbox.window.DocMind.searchLib
const plain = (v) => JSON.parse(JSON.stringify(v))

test('the SSE parser joins events split across chunks', () => {
  const p = lib.sseParser()
  assert.deepEqual(plain(p.push('event: delta\ndata: {"text":')), [])
  assert.deepEqual(plain(p.push(' "O prazo"}\n\nevent: citations\r\ndata: []\r\n\r\nevent: do')), [
    { event: 'delta', data: { text: 'O prazo' } },
    { event: 'citations', data: [] },
  ])
  assert.deepEqual(plain(p.push('ne\ndata: {"grounded": true}\n\n')), [{ event: 'done', data: { grounded: true } }])
})

test('the scope: all files, some files, no file and the OKF filter', () => {
  const files = [{ file: 'a' }, { file: 'b' }, { file: 'c' }]
  assert.deepEqual(plain(lib.scopeOf(files, [], { type: '', status: '' })), { filters: null, label: 'Todos os arquivos', ok: true })
  assert.deepEqual(plain(lib.scopeOf(files, ['b'], { type: ' concept ', status: '' })), {
    filters: { chat_file_id: { in: ['a', 'c'] }, okf_type: 'concept' },
    label: '2 de 3 arquivos · filtro OKF',
    ok: true,
  })
  const none = lib.scopeOf(files, ['a', 'b', 'c'], {})
  assert.equal(none.ok, false)
  assert.deepEqual(plain(lib.scopeOf([], ['x'], { status: 'stable' })), { filters: { okf_status: 'stable' }, label: 'filtro OKF', ok: true })
})

test('history groups, newest first', () => {
  const now = new Date(2026, 11, 17, 15, 0).getTime()
  const day = 86400000
  const groups = lib.groupItems(
    [
      { id: 'old', title: 'a', at: now - 30 * day },
      { id: 'today', title: 'b', at: now - 1000 },
      { id: 'yesterday', title: 'c', at: now - day },
      { id: 'week', title: 'd', at: now - 3 * day },
      { id: 'today2', title: 'e', at: now },
    ],
    now,
  )
  assert.deepEqual(
    plain(groups).map((g) => [g.label, g.items.map((i) => i.id)]),
    [['Hoje', ['today2', 'today']], ['Ontem', ['yesterday']], ['Últimos 7 dias', ['week']], ['Mais antigas', ['old']]],
  )
})

test('conversation titles', () => {
  assert.equal(lib.titleOf('  Qual   o prazo?  '), 'Qual o prazo?')
  assert.equal(lib.titleOf(''), 'Conversa')
  const long = lib.titleOf('palavra '.repeat(20))
  assert.ok(long.endsWith('…') && long.length <= 61)
})

test('answer details', () => {
  assert.equal(lib.details({ model: 'm', usage: { input_tokens: 3, output_tokens: 4 } }), 'Modelo m · 3 tokens de entrada, 4 de saída')
})

test('search relevance in four bars', () => {
  assert.equal(maxScore([]), 1)
  const max = maxScore([{ score: 0.5 }, { score: 0.8 }])
  assert.equal(max, 0.8)
  assert.deepEqual([0.8, 0.6, 0.4, 0.1].map((s) => level(s, max)), [4, 3, 2, 1])
})

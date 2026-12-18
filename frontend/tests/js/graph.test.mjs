// node --test tests/js: the Alpine components of static/js/graph.js and static/js/wiki.js.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

function load(name) {
  const source = readFileSync(new URL(`../../src/docmind/static/js/${name}`, import.meta.url), 'utf8')
  const listeners = {}
  const components = {}
  const sandbox = {
    window: { addEventListener() {}, DocMind: { store: { get: (k, d) => d, set() {}, remove() {} } } },
    document: { addEventListener: (type, fn) => (listeners[type] = fn) },
  }
  sandbox.window.Alpine = { data: (id, fn) => (components[id] = fn) }
  vm.runInNewContext(source, sandbox)
  listeners['alpine:init']()
  return components
}

test('graphView dims the nodes and edges away from the focus', () => {
  const view = load('graph.js').graphView()
  view.$root = { dataset: { links: JSON.stringify([['A', 'B'], ['B', 'C']]) } }
  view.init()
  assert.equal(view.nodeDim('C'), false) // no focus: nothing is dim
  view.toggle('A')
  assert.equal(view.active, 'A')
  assert.equal(view.nodeDim('A'), false)
  assert.equal(view.nodeDim('B'), false)
  assert.equal(view.nodeDim('C'), true)
  assert.equal(view.edgeDim('A', 'B'), false)
  assert.equal(view.edgeDim('B', 'C'), true)
  view.hover = 'C' // hover wins over the selection
  assert.equal(view.nodeDim('A'), true)
  assert.equal(view.nodeDim('B'), false)
  view.hover = null
  view.toggle('A')
  assert.equal(view.active, null)
})

test('graphSearch searches again on a new mode only with a result', () => {
  const search = load('graph.js').graphSearch()
  let submitted = 0
  let result = null
  search.$root = { dataset: { query: 'Barba', mode: '', label: 'Modo da pasta' }, querySelector: () => result }
  search.$refs = { form: { requestSubmit: () => submitted++ } }
  search.$nextTick = (fn) => fn()
  search.init()
  search.pick('local', 'Local')
  assert.equal(search.mode, 'local')
  assert.equal(submitted, 0)
  result = {}
  search.pick('local', 'Local') // the same mode: nothing
  assert.equal(submitted, 0)
  search.pick('global', 'Global')
  assert.equal(submitted, 1)
  assert.equal(search.label, 'Global')
})

test('wiki filter matches title and path without case', () => {
  const wiki = load('wiki.js').wiki()
  assert.equal(wiki.matches('barba azul temas/barba-azul.md'), true)
  wiki.filter = 'AZUL'
  assert.equal(wiki.matches('barba azul temas/barba-azul.md'), true)
  assert.equal(wiki.matches('index.md'), false)
})

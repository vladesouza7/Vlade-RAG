// node --test tests/js: pure helpers of static/js/docs.js (screen "docs").
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

const source = readFileSync(new URL('../../src/docmind/static/js/docs.js', import.meta.url), 'utf8')
const storage = new Map()
const sandbox = {
  document: { addEventListener() {} },
  window: {
    DocMind: {
      store: {
        get: (key, fallback) => (storage.has(key) ? JSON.parse(storage.get(key)) : fallback),
        set: (key, value) => storage.set(key, JSON.stringify(value)),
      },
      formatBytes: (n) => `${n} B`,
    },
  },
}
vm.runInNewContext(source, sandbox)
const { docs, docNames } = sandbox.window.DocMind

test('a rename keeps the extension', () => {
  assert.deepEqual({ ...docs.splitName('relatorio.pdf', 'relatorio.pdf') }, { base: 'relatorio', ext: '.pdf' })
  // A local name without an extension takes the one of the file.
  assert.deepEqual({ ...docs.splitName('Meu relatório', 'a.PDF') }, { base: 'Meu relatório', ext: '.PDF' })
  assert.deepEqual({ ...docs.splitName('Política de devolução', 'Política de devolução') }, { base: 'Política de devolução', ext: '' })
})

test('the name to save', () => {
  assert.equal(docs.renamed('  novo ', '.pdf', 'a.pdf'), 'novo.pdf')
  assert.equal(docs.renamed('a', '.pdf', 'a.pdf'), null) // back to the server title
  assert.equal(docs.renamed('   ', '.pdf', 'a.pdf'), undefined) // nothing to save
})

test('summary and empty texts', () => {
  assert.equal(docs.summary(0, 0, 0), 'Nenhum arquivo ainda')
  assert.equal(docs.summary(3, 1, 2), '3 arquivos · 1 pronto · 2 em leitura')
  assert.equal(docs.summary(1, 1, 0), '1 arquivo · 1 pronto')
  assert.equal(docs.emptyText('abc', 'all'), 'Nenhum arquivo com “abc”.')
  assert.equal(docs.emptyText('', 'ready'), 'Nenhum arquivo pronto ainda.')
  assert.equal(docs.emptyText('', 'pending'), 'Todos os arquivos estão prontos.')
})

test('filters by state and by name', () => {
  assert.ok(docs.matches('succeeded', 'Contrato.pdf', 'all', ''))
  assert.ok(docs.matches('succeeded', 'Contrato.pdf', 'ready', 'contr'))
  assert.ok(!docs.matches('running', 'Contrato.pdf', 'ready', ''))
  assert.ok(docs.matches('failed', 'Contrato.pdf', 'pending', ''))
  assert.ok(!docs.matches('succeeded', 'Contrato.pdf', 'all', 'planilha'))
})

test('meta line of a row', () => {
  assert.equal(docs.meta('PDF', 0, 'Hoje, 10:00', false), 'PDF · Hoje, 10:00')
  assert.equal(docs.meta('PDF', 2048, 'Hoje, 10:00', true), 'PDF · 2048 B · Hoje, 10:00 · já existia')
})

test('one toast per round', () => {
  assert.deepEqual(
    [...docs.doneToasts(['a.pdf'], [])].map((t) => ({ ...t })),
    [{ kind: 'success', text: '“a.pdf” está pronto para perguntas.' }],
  )
  assert.deepEqual(
    [...docs.doneToasts(['a', 'b'], ['c', 'd', 'e'])].map((t) => t.text),
    ['2 documentos estão prontos para perguntas.', 'Não foi possível ler 3 documentos.'],
  )
  assert.equal(docs.doneToasts([], ['x.md'])[0].text, 'Não foi possível ler “x.md”.')
})

test('files over the limit are refused before the upload', () => {
  assert.equal(docs.checkFile({ size: 51 }, 50), 'O arquivo é grande demais (limite de 50 MB).')
  assert.equal(docs.checkFile({ size: 50 }, 50), null)
})

test('names given in the browser: docmind.docNames.<slug> = {id: name}', () => {
  storage.set('docNames.vendas', JSON.stringify({ d1: 'Meu contrato.pdf' }))
  assert.equal(docNames.nameOf('vendas', 'd1', 'contrato.pdf'), 'Meu contrato.pdf')
  assert.equal(docNames.nameOf('vendas', 'd2', 'outro.pdf'), 'outro.pdf')
  assert.equal(docNames.nameOf('compras', 'd1', 'contrato.pdf'), 'contrato.pdf')
})

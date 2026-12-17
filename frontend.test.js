import { test } from 'node:test'
import assert from 'node:assert/strict'
import { initialForm, briefSections, toMarkdown } from './report.js'

test('Markdown and the browser share three sections and real source links', () => {
  const row = (text, keywords = [], source_ids = []) => ({ text, keywords, source_ids })
  const report = {
    role: 'AI Intern', company: 'Fictional Example',
    brief: {
      company: [row('Example builds tools.', [], ['S1'])],
      resume: [row('Built a Python tool.', ['Python'])],
      skills: [row('SQL — write a join.', ['SQL'])],
      basis: 'Supplied job description',
    },
    sources: [{ id: 'S1', url: 'https://example.com/' }],
  }
  const output = toMarkdown(report)
  assert.deepEqual(briefSections(report.brief).map(section => section.title), [
    'Know your company', 'Tailor your resume', 'Prepare for your interview',
  ])
  for (const section of briefSections(report.brief))
    assert.ok(output.includes('## ' + section.title))
  for (const expected of ['**Python**', '**SQL**', 'https://example.com/', 'Supplied job description'])
    assert.ok(output.includes(expected), expected)
  assert.equal(output.split('\n').filter(line => line.startsWith('1. ')).length, 3)
  for (const hidden of ['Keyword coverage', 'Extraction preview', 'Study schedule', 'How this answer was generated'])
    assert.ok(!output.includes(hidden), hidden)
})

test('reset form starts fresh with no documents or company', () => {
  const old = initialForm()
  old.resume = 'private text'
  old.website = 'https://example.com'
  const fresh = initialForm()
  assert.equal(fresh.resume, '')
  assert.equal(fresh.website, '')
  assert.equal(fresh.mode, 'jd')
})

test('numbering continues across groups and exports limitations and the same source IDs', () => {
  const points = ['Background', 'Products', 'Products', 'Technology', 'Technology'].map((group, i) =>
    ({ group, text: 'Finding ' + (i + 1), keywords: [], source_ids: ['S2'] }))
  const output = toMarkdown({ company: 'Example', role: 'Developer', sources: [{ id: 'S2', url: 'https://example.com' }],
    brief: { company: points, resume: [], skills: [], notices: ['Limited evidence'] } })
  assert.equal(output.match(/^### Products$/gm).length, 1)
  assert.ok(output.includes('5. Finding 5 [S2](<https://example.com>)'))
  assert.ok(output.includes('> Limited evidence'))
})

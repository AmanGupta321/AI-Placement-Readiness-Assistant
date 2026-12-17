// Screen and download both render the same ordered sections.
export const initialForm = () => ({
  company: '', role: '', mode: 'jd', website: '', resume: '', jd: '', days: '',
})

export const questionGroups = [
  ['technical', 'Technical'], ['project_questions', 'Project-based'],
  ['company_questions', 'Company-related'], ['behavioural', 'Behavioural'],
  ['ask_interviewer', 'Ask the interviewer'],
]

export function briefSections(brief) {
  return [
    { id: 'company-brief', title: 'Know your company', bullets: brief.company, notes: brief.notices || [] },
    { id: 'resume-brief', title: 'Tailor your resume', bullets: brief.resume },
    { id: 'skills-brief', title: 'Prepare for your interview', basis: brief.basis, bullets: brief.skills },
  ]
}

export function highlightParts(text, keywords) {
  const patterns = [...new Set(keywords)].filter(Boolean)
    .sort((a, b) => b.length - a.length)
    .map(keyword => keyword.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  return patterns.length ? text.split(new RegExp('(?<![\\w+#])(' + patterns.join('|') + ')(?![\\w+#])', 'gi')) : [text]
}

export function toMarkdown(report) {
  const clean = value => String(value).replace(/[\r\n]+/g, ' ').replace(/[\\*_<>\[\]`]/g, '\\$&')
  const sources = new Map(report.sources.map(source => [source.id, source.url]))
  return [
    '# ' + clean(report.role) + ' · ' + clean(report.company),
    ...briefSections(report.brief).map(section => {
      const lines = section.bullets.map((bullet, i) => {
        const text = highlightParts(bullet.text, bullet.keywords)
          .map((part, index) => index % 2 ? '**' + clean(part) + '**' : clean(part)).join('')
        const links = bullet.source_ids.filter(id => sources.has(id))
          .map(id => '[' + id + '](<' + sources.get(id).replace(/[<>]/g, encodeURIComponent) + '>)')
        const group = bullet.group && section.bullets[i - 1]?.group !== bullet.group
          ? '### ' + clean(bullet.group) + '\n\n' : ''
        return group + (i + 1) + '. ' + [text, ...links].join(' ')
      })
      return ['## ' + section.title, section.basis, section.notes?.map(note => '> ' + clean(note)).join('\n\n'), lines.join('\n\n')].filter(Boolean).join('\n\n')
    }),
  ].join('\n\n') + '\n'
}

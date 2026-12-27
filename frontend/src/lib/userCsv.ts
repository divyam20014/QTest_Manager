// Parsing for the bulk user-invite upload. Columns: email, name, role, and an optional
// projects column of project names separated by ";" (header row required, any order, any case). The server validates each row again; this only turns text into rows
// and flags what cannot be read at all.

export interface InviteCsvRow {
  email: string
  name: string
  role: string
  /** Project names separated by ";" or "|"; empty when the column is absent. */
  projects: string
}

export interface InviteCsvParse {
  rows: InviteCsvRow[]
  /** Problems with the file as a whole (missing columns, empty file). */
  errors: string[]
}

export const INVITE_CSV_TEMPLATE =
  'email,name,role,projects\nasha.rao@example.com,Asha Rao,tester,Apollo; Beta\nvikram.shah@example.com,Vikram Shah,manager,\n'

export const MAX_INVITE_ROWS = 500

/** Split CSV text into records, honouring quoted fields, doubled quotes and CRLF. */
export function splitCsv(text: string): string[][] {
  const records: string[][] = []
  let field = ''
  let record: string[] = []
  let quoted = false
  const src = text.replace(/^﻿/, '')
  for (let i = 0; i < src.length; i++) {
    const ch = src[i]
    if (quoted) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          field += '"'
          i++
        } else quoted = false
      } else field += ch
    } else if (ch === '"') quoted = true
    else if (ch === ',') {
      record.push(field)
      field = ''
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && src[i + 1] === '\n') i++
      record.push(field)
      field = ''
      records.push(record)
      record = []
    } else field += ch
  }
  if (field !== '' || record.length > 0) {
    record.push(field)
    records.push(record)
  }
  // Blank lines carry no data.
  return records.filter((r) => r.some((c) => c.trim() !== ''))
}

export function parseInviteCsv(text: string): InviteCsvParse {
  const records = splitCsv(text)
  if (records.length === 0) return { rows: [], errors: ['The file is empty.'] }

  const header = records[0].map((h) => h.trim().toLowerCase())
  const col = (name: string) => header.indexOf(name)
  const iEmail = col('email')
  const iName = col('name')
  const iRole = col('role')
  const iProjects = col('projects') // optional
  const missing = [
    ['email', iEmail],
    ['name', iName],
    ['role', iRole],
  ]
    .filter(([, i]) => i === -1)
    .map(([n]) => n as string)
  if (missing.length > 0) {
    return {
      rows: [],
      errors: [`The first row must have the columns email, name and role (missing: ${missing.join(', ')}).`],
    }
  }

  const rows = records.slice(1).map((r) => ({
    email: (r[iEmail] ?? '').trim(),
    name: (r[iName] ?? '').trim(),
    role: (r[iRole] ?? '').trim(),
    projects: iProjects === -1 ? '' : (r[iProjects] ?? '').trim(),
  }))
  if (rows.length === 0) return { rows: [], errors: ['The file has a header row but no people.'] }
  if (rows.length > MAX_INVITE_ROWS) {
    return { rows: [], errors: [`A single upload can invite at most ${MAX_INVITE_ROWS} people; this file has ${rows.length}.`] }
  }
  return { rows, errors: [] }
}

/** Escape one CSV cell. A leading =, +, - or @ is prefixed so a spreadsheet will not run it as a formula. */
export function csvCell(value: string): string {
  const safe = /^[=+\-@]/.test(value) ? `'${value}` : value
  return /[",\n\r]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe
}

import { describe, expect, it } from 'vitest'

import { csvCell, INVITE_CSV_TEMPLATE, MAX_INVITE_ROWS, parseInviteCsv, splitCsv } from './userCsv'

describe('splitCsv', () => {
  it('handles quotes, doubled quotes, CRLF, a BOM and blank lines', () => {
    const text = '﻿a,b\r\n"x, y","say ""hi"""\r\n\r\nlast,row'
    expect(splitCsv(text)).toEqual([
      ['a', 'b'],
      ['x, y', 'say "hi"'],
      ['last', 'row'],
    ])
  })
})

describe('parseInviteCsv', () => {
  it('reads the template', () => {
    const out = parseInviteCsv(INVITE_CSV_TEMPLATE)
    expect(out.errors).toEqual([])
    expect(out.rows).toEqual([
      { email: 'asha.rao@example.com', name: 'Asha Rao', role: 'tester', projects: 'Apollo; Beta' },
      { email: 'vikram.shah@example.com', name: 'Vikram Shah', role: 'manager', projects: '' },
    ])
  })

  it('reads an optional projects column, and a file without one still works', () => {
    const withProjects = parseInviteCsv('email,name,role,Projects\na@x.com,A,tester,"Apollo; Beta"')
    expect(withProjects.rows).toEqual([{ email: 'a@x.com', name: 'A', role: 'tester', projects: 'Apollo; Beta' }])
    expect(parseInviteCsv('email,name,role\na@x.com,A,tester').rows[0].projects).toBe('')
  })

  it('accepts columns in any order and case, and trims', () => {
    const out = parseInviteCsv('Role , NAME,Email\n Developer , Dev One , dev@x.com ')
    expect(out.rows).toEqual([{ email: 'dev@x.com', name: 'Dev One', role: 'Developer', projects: '' }])
  })

  it('names the missing columns', () => {
    const out = parseInviteCsv('email,name\na@x.com,A')
    expect(out.rows).toEqual([])
    expect(out.errors[0]).toContain('missing: role')
  })

  it('rejects an empty file and a header with no people', () => {
    expect(parseInviteCsv('').errors).toEqual(['The file is empty.'])
    expect(parseInviteCsv('email,name,role\n').errors[0]).toContain('no people')
  })

  it('keeps short rows so the server can report them', () => {
    expect(parseInviteCsv('email,name,role\na@x.com').rows).toEqual([{ email: 'a@x.com', name: '', role: '', projects: '' }])
  })

  it('refuses a file over the row limit', () => {
    const body = Array.from({ length: MAX_INVITE_ROWS + 1 }, (_, i) => `u${i}@x.com,U,tester`).join('\n')
    expect(parseInviteCsv(`email,name,role\n${body}`).errors[0]).toContain('at most')
  })
})

describe('csvCell', () => {
  it('quotes when needed and neutralises formulas', () => {
    expect(csvCell('plain')).toBe('plain')
    expect(csvCell('a,b')).toBe('"a,b"')
    expect(csvCell('say "x"')).toBe('"say ""x"""')
    expect(csvCell('=1+1')).toBe("'=1+1")
  })
})

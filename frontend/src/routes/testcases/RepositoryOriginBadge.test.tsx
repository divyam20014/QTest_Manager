import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { RepositoryOriginBadge } from './RepositoryOriginBadge'

describe('RepositoryOriginBadge', () => {
  it('says which Test Library case a project copy came from', () => {
    render(
      <RepositoryOriginBadge
        origin={{ source_repo_case_id: 'r1', source_repo_display_id: 'TC_000007', source_repo_version: 2, repo_current_version: 2 }}
      />,
    )
    expect(screen.getByText(/From Test Library/i)).toBeInTheDocument()
    expect(screen.getByText(/TC_000007/)).toBeInTheDocument()
    expect(screen.getByText(/v2/)).toBeInTheDocument()
    expect(screen.queryByText(/available/i)).not.toBeInTheDocument()
  })

  it('flags a copy that is behind the Test Library', () => {
    render(
      <RepositoryOriginBadge
        origin={{ source_repo_case_id: 'r1', source_repo_display_id: 'TC_000007', source_repo_version: 1, repo_current_version: 3 }}
      />,
    )
    expect(screen.getByText(/v3 available/i)).toBeInTheDocument()
  })

  it('shows nothing for a case written in the project', () => {
    const { container } = render(
      <RepositoryOriginBadge
        origin={{ source_repo_case_id: null, source_repo_display_id: null, source_repo_version: null, repo_current_version: null }}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})

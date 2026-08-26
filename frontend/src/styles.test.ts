import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
const styles = readFileSync('src/styles.css', 'utf8')

describe('desktop workspace styles', () => {
  it('keeps a fixed three-column viewport with only local scrolling', () => {
    expect(styles).toContain(
      'grid-template-columns: 90px clamp(360px, 24vw, 420px) minmax(0, 1fr);',
    )
    expect(styles).toMatch(/\.app-shell\s*{[^}]*height:\s*100vh/s)
    expect(styles).toMatch(/body\s*{[^}]*overflow:\s*hidden/s)
    expect(styles).not.toMatch(/\.workspace\s*{[^}]*overflow:\s*auto/s)
  })
  it('keeps the independent detail view usable inside the fixed body', () => {
    expect(styles).toMatch(
      /\.task-detail-page\s*{[^}]*height:\s*100vh[^}]*overflow:\s*auto/s,
    )
  })

  it('keeps collection page controls visible below the local video scroller', () => {
    expect(styles).toMatch(/\.collection-videos\s*{[^}]*overflow-y:\s*auto/s)
    expect(styles).toMatch(
      /\.collection-pagination\s*{[^}]*display:\s*flex[^}]*justify-content:\s*space-between/s,
    )
  })


  it('does not reserve or style a deleted right panel', () => {
    expect(styles).not.toContain('.right-panel')
  })
})

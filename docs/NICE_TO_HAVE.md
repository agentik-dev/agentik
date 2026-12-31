# NICE_TO_HAVE

A review's non-blocking notes go here: a refuter's overstated or stale lines that the page kept, and ideas for later pages. Use one line each, with the page and the date.
- 2026-10-14, the glass kit: the vendored files and `design/glass/` name a consuming site in comments. Answered 2026-10-16: the private-term scan, run with the private list, finds 0 private hits, so nothing blocks; the generic wording is asked of the kit in its own repo, the owner's private site kit, as an intake dated 2026-10-16.
- 2026-10-14, the cloud image: `/opt/pw-browsers` holds Chromium build 1194, not the build Playwright 1.64.1 expects (1248). `scripts/lib/site.mjs` falls back to `/opt/pw-browsers/chromium`; the environment's setup script should install the pinned build.
- 2026-10-14, respeak's gate: the splitter does not split after a footnote marker. Moved 2026-10-16 to agentik-respeak's `NICE_TO_HAVE.md` (1ae136d).
- 2026-10-14, docs/tools/decisions.md: its human example, the surgical safety checklist, is the relay page's too (critic round 1, tools 6). A second example from outside software, with its own cited study, would serve the decisions page better; it needs its own refute round.
- 2026-10-14, docs/sources.md: the intro text is written by `scripts/sources-page`, so the editor's pass did not reach it; a pass on the script's strings would.
- 2026-10-16, moved: the glass kit's four findings (the narrow table layout, the `gb-card` class on two roles, the `.gb-asof` contrast, a page size for cards) are an intake in the kit's own repo, the owner's private site kit (`INTAKE-2026-10-16-agentik-research-the-glass-kit.md`).
- 2026-12-29, S4, site build. Verify exact Python dependency versions and action revisions together in a clean CI run before pinning them.
- 2026-12-29, S4, site theme. At the next theme upgrade, check the blog post list, closed diagram roots and responsive view changes against the supported interfaces.
- 2026-12-29, S4, site data loading. Track response status, cancellation on navigation and trusted glyph configuration with the kit maintainer before refreshing the vendored files.

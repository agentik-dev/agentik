Feature: A repository's instruction files are regular files
  Statement 10.1 of spec record 10, proven over `content_fence.validate_instruction_files`
  in a child interpreter.

  Background:
    Given a fixture home

  @adr-10.1
  Scenario: a CLAUDE.md that is a symbolic link is refused
    Given a repository whose CLAUDE.md is a symbolic link to "docs/guide.md"
    When the instruction files are validated
    Then they are refused with "CLAUDE.md must be a regular file, not a symbolic link"

  @adr-10.1
  Scenario: a CLAUDE.md that is a regular file is taken
    Given a repository whose CLAUDE.md is a regular file
    When the instruction files are validated
    Then they are taken

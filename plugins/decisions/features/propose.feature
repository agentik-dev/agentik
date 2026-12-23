Feature: propose writes in a linked worktree, and accept's writing forms run only in the main checkout
  Statement 14.1 of spec record 14, over a format-2 ledger whose repository has a linked
  worktree on a branch of its own. The outline of accept's refusals proves no statement:
  14.2 says accept refuses to run outside the main checkout, and the single form's
  `accept 3 --preview` runs in a linked worktree and exits 0, so 14.2 reads contradicted.

  Background:
    Given a fixture home
    And a repository holding a format-2 ledger with draft 3, committed
    And a linked worktree of it on the branch feature

  @adr-14.1
  Scenario: propose in the linked worktree writes its draft there
    When propose runs in the linked worktree with a title and an area
    Then it exits 0 and prints a draft's path in the worktree's decisions/proposed/
    And that draft is in the worktree and holds the title
    And the main checkout's tree is unchanged

  Scenario Outline: accept run from a linked worktree is refused
    When accept runs in the linked worktree as <form>
    Then it exits 2 naming a linked worktree
    And the main checkout's tree is unchanged
    And the worktree's tree is unchanged

    Examples:
      | form                          |
      | 3 --source the-owner          |
      | DECISIONS.md:3                |
      | DECISIONS.md:3 --preview      |

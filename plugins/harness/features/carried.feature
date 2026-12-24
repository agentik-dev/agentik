Feature: What harness-a's first build left of records 14 and 16
  Statement 14.7 over the hook, 14.16's example shown from the busy conversation itself, and
  16.12 from a checkout reached through a one-level symbolic link, each under the fixture home.

  Background:
    Given a fixture home

  @adr-14.7
  Scenario: no timer turns a handed-over conversation's wakeups back on while its pointer stands
    When timers fire at steps 5, 7, 9 of a handed-over conversation whose successor runs
    Then each timer's turn is ended and the pointer stands after each

  @adr-14.16
  Scenario: shown from the busy conversation itself, the move is here and offers no resume
    When the banner reads a busy blocked conversation and another, shown from the busy one itself
    Then the move is `here` for the busy conversation, with no resume line

  @adr-16.12
  Scenario: the target stub is found from a checkout reached through a one-level symbolic link
    Given a product repository whose target stub names an external checkout with a linked worktree
    When exec plans a run at the checkout reached through a one-level symbolic link
    Then the plan carries the target's prompt

  @adr-16.12
  Scenario: the target stub is found from a subdirectory reached through a one-level symbolic link
    Given a product repository whose target stub names an external checkout with a linked worktree
    When exec plans a run at the checkout reached through a one-level symbolic link to its subdirectory
    Then the plan carries the target's prompt

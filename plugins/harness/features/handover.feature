Feature: A handed-over conversation, its pointer and its successor
  Statements of spec record 14, proven over the hooks, `respawn`, the status bar,
  `handover clear` and the banner, each in a child interpreter under the fixture home.

  Background:
    Given a fixture home

  @adr-14.2
  Scenario: a wakeup whose successor's recorded process is gone is not ended
    Given a handed-over conversation whose successor's recorded process is gone
    When a wakeup starts at invocation 0
    Then the turn is not ended at invocation 0
    And the notice names the successor

  @adr-14.3
  Scenario: a turn above invocation 0 is not ended
    Given a handed-over conversation whose successor runs
    When a wakeup starts at invocations 1, 0
    Then the turn is not ended at invocation 1
    And the turn at invocation 0 is ended

  @adr-14.4
  Scenario Outline: only a whole pid between 2 and 2**31 - 1 is taken
    When the recorded successor pid is <value>
    Then the pid <verdict>

    Examples:
      | value      | verdict          |
      | 1          | is not taken     |
      | 2          | reads 2          |
      | 2147483647 | reads 2147483647 |
      | 2147483648 | is not taken     |
      | "12"       | is not taken     |
      | true       | is not taken     |
      | 1.0        | is not taken     |
      | 4242       | reads 4242       |

  @adr-14.5
  Scenario Outline: a probe that raises leaves the hook's exit 0
    When the successor's process probe raises <error>
    Then the hook exits 0 after probing the successor

    Examples:
      | error         |
      | OverflowError |
      | OSError       |

  @adr-14.6
  Scenario: a person's turn in a handed-over conversation shows the notice naming the successor
    Given a handed-over conversation whose successor runs
    When a person's turn starts at invocation 0
    Then the turn is not ended at invocation 0
    And the notice names the successor

  @adr-14.8
  Scenario: respawn writes the pointer's created_at in UTC
    When respawn hands the conversation over
    Then the pointer's created_at is in UTC

  @adr-14.10
  Scenario Outline: the status bar shows the notice past 15 minutes unattached
    When the status bar reads a pointer created <minutes> minutes ago with its successor unattached
    Then the status bar <verdict> the unattached notice

    Examples:
      | minutes | verdict       |
      | 16      | shows         |
      | 15.1    | shows         |
      | 14.9    | does not show |
      | 14      | does not show |

  @adr-14.11
  Scenario: handover clear removes an abandoned pointer
    When handover clear runs for a handed-over conversation
    Then the pointer is removed

  @adr-14.12
  Scenario Outline: no hook event changes the pointer
    When the hook event <event> runs in a handed-over conversation
    Then the pointer is unchanged

    Examples:
      | event          |
      | SessionStart   |
      | PreInvocation  |
      | PreToolUse     |
      | PostToolUse    |
      | PostInvocation |
      | Stop           |

  @adr-14.16
  Scenario: the banner suppresses a busy resume for the running conversation alone
    When the banner reads a busy blocked conversation and another blocked conversation, shown from no conversation
    Then the banner's move attaches the other conversation

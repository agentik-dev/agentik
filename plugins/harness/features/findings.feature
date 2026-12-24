Feature: The findings verbs keep the backlog's shape and refuse bad text
  Statements 28.1, 17.16 and 17.17, proven over `agentik findings` in a fixture records
  repository, the decisions tool run from this tree.

  Background:
    Given a fixture home
    And a records repository proj
    And its rows are imported

  @adr-28.1
  Scenario: A listed finding holds the backlog's keys
    Given the decisions tool is on PATH from this tree
    When `agentik-decisions backlog --json` and `agentik findings list --json` run in proj
    Then each finding listed holds every key of the backlog's item

  @adr-17.16
  Scenario Outline: A promotion to S1 or S2 needs its reproduction
    When finding n1 is set to level <level> in proj with the reason <reason>
    Then the verb exits <exit>
    And finding n1 reads level <after>

    Examples:
      | level | reason     | exit | after |
      | S1    | seen twice | 2    | S3    |
      | S2    | seen twice | 2    | S3    |

  @adr-17.16
  Scenario: A promotion to S2 with its reproduction is taken
    When finding n1 is set to level S2 in proj with the reason seen twice and the reproduction run it twice
    Then the verb exits 0
    And finding n1 reads level S2

  @adr-17.17
  Scenario Outline: A text holding a control character is refused
    When finding n1 is set to level S4 in proj with the reason "<text>"
    Then the verb exits 2
    And finding n1 reads level S3

    Examples:
      | text      |
      | a\x07bell |
      | a\x1besc  |
      | a\x7fdel  |
      | a\x85nel  |

  @adr-17.17
  Scenario Outline: A reproduction text holding a control character is refused
    When finding n1 is set to level S2 in proj with the reason seen twice and the reproduction "<text>"
    Then the verb exits 2
    And finding n1 reads level S3

    Examples:
      | text        |
      | run\x07it   |
      | run\x1bit   |
      | run\x7fit   |
      | run\x85it   |

  @adr-17.17
  Scenario: The same change with plain text is taken
    When finding n1 is set to level S4 in proj with the reason plain text
    Then the verb exits 0
    And finding n1 reads level S4

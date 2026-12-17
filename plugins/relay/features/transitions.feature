Feature: the engine's rate-limit wake, and round 2's one spec proposal for a work item
  Statements 19.9, 19.19 and 19.21 of spec record 19. agentik_relay.transitions and
  agentik_relay.triage are library modules no verb reaches at the base, so each step calls them
  in a child interpreter under a temporary home, with a stub claude first on PATH.

  @adr-19.9
  Scenario Outline: a rate-limit pause wakes at the limit's reset plus 120 seconds
    Given the engine running at clock 1000
    When a window rate limit with its reset at <reset> reaches the engine
    Then the engine is paused with its wake at <wake>
    And the engine's next move at clock <before> is no wake
    And the engine's next move at clock <wake> is the wake

    Examples:
      | reset | wake | before |
      | 5000  | 5120 | 5119   |
      | 1000  | 1120 | 1119   |

  @adr-19.19
  Scenario Outline: two spec proposals owed for one work item at round 2's end: one is evaluated
    Given a fixture home with a stub claude that answers <answer>
    And work item beta of repository proj at round 2 with an unmet spec-bound criterion
    When round 2's end is resolved twice for work item beta
    Then the stub claude was called once, naming the item's spec_raise triage digest
    And the first resolution reads <state> and the second spawns nothing
    And both resolutions are keyed by the item's spec_raise triage digest

    Examples:
      | answer              | state               |
      | a written proposal  | proposal-raised     |
      | no written proposal | specification-unmet |

  @adr-19.19
  Scenario Outline: each guard alone holds round 2 to one spec proposal for a work item
    Given a fixture home with a stub claude that answers a written proposal
    And work item beta of repository proj at round 2 with an unmet spec-bound criterion
    When round 2's end is resolved once for work item beta with <guard>
    Then the stub claude was not called
    And the resolution spawns nothing and reads specification-unmet, keyed by the item's spec_raise triage digest

    Examples:
      | guard                          |
      | one proposal call already made |
      | its digest already seen        |

  @adr-19.21
  Scenario: a restart finds the in-flight digest already in the proposals log
    Given a fixture home with a stub claude that answers a written proposal
    And work item beta of repository proj at round 2 with an unmet spec-bound criterion
    And the proposals log already holds a proposal for the item's spec_raise triage digest
    When round 2's end is resolved again after a restart
    Then the stub claude was not called
    And the proposals log still holds one line
    And the resolution reads proposal-raised, reconciled from the log

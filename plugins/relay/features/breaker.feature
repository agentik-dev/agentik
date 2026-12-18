Feature: the circuit breaker's mechanical rules on a finding
  Statements 21.1 to 21.5 and 21.7 of spec record 21. agentik_relay.triage is a library no verb
  reaches at the base, so each step calls it in a child interpreter under a temporary home; a
  reproducer runs in a detached worktree of a fixture repository, and a proposal call runs a stub
  claude first on PATH.

  @adr-21.1
  Scenario Outline: an S1 or S2 finding naming no reproducer and no test selector is refused
    Given a fixture home with a detached check worktree of repository proj
    When a <level> finding with a summary and no reproducer or test selector is validated in the worktree
    Then the finding is refused for its reproducer

    Examples:
      | level |
      | S1    |
      | S2    |

  @adr-21.2
  Scenario Outline: an S1 or S2 finding's reproducer runs in the detached check worktree and its exit decides
    Given a fixture home with a detached check worktree of repository proj
    When an <level> finding whose reproducer exits <code> is validated in the worktree
    Then the finding is <verdict>
    And the reproducer ran once, in the detached check worktree

    Examples:
      | level | code | verdict                 |
      | S1    | 0    | refused for its exit 0  |
      | S1    | 126  | refused as not runnable |
      | S1    | 127  | refused as not runnable |
      | S1    | 1    | taken with its exit 1   |
      | S2    | 0    | refused for its exit 0  |
      | S2    | 126  | refused as not runnable |
      | S2    | 127  | refused as not runnable |
      | S2    | 1    | taken with its exit 1   |

  @adr-21.3
  Scenario Outline: an S4 finding is admitted only to a task changing its normalized path within 30 days
    Given a fixture home
    And an S4 finding on src/./app.py made at day 0
    When a task changing <path> asks for the finding at day <day>
    Then the finding <applies> to the task

    Examples:
      | path         | day  | applies        |
      | src/app.py   | 29   | applies        |
      | src/app.py   | 30   | does not apply |
      | src/app.py   | 30.5 | does not apply |
      | src/app.py   | 31   | does not apply |
      | src/other.py | 29   | does not apply |

  @adr-21.3
  Scenario Outline: an S4 finding's own expiry holds within 30 days and is refused past them
    Given a fixture home
    And an S4 finding on src/app.py made at day 0 expiring at day <expiry>
    When a task changing src/app.py asks for the finding at day <day>
    Then the finding <verdict>

    Examples:
      | expiry | day | verdict                               |
      | 20     | 10  | applies to the task                   |
      | 20     | 20  | does not apply to the task            |
      | 45     | 10  | is refused for an expiry past 30 days |
      | 45     | 40  | is refused for an expiry past 30 days |

  @adr-21.4
  Scenario Outline: a finding is marked bound to the spec by a failed check, a criterion or a spec id
    Given a fixture home
    When a finding with <what> is read for its binding
    Then the finding is <bound>

    Examples:
      | what                      | bound      |
      | a failed check            | spec-bound |
      | a failed holdout scenario | spec-bound |
      | a named criterion         | spec-bound |
      | a text naming R2.3        | spec-bound |
      | a text naming @spec-14.3  | spec-bound |
      | a text naming proj:R1.2   | spec-bound |
      | a plain text              | not bound  |

  @adr-21.5
  Scenario Outline: triage output with no criterion field cannot place a bound finding at S3 or S4
    Given a fixture home
    And a finding of a failed check
    When triage output of level <level> with a summary and no criterion field is parsed for the finding
    Then the triage output is <verdict>

    Examples:
      | level | verdict                           |
      | S3    | refused as a spec-bound downgrade |
      | S4    | refused as a spec-bound downgrade |
      | S2    | taken                             |

  @adr-21.7
  Scenario: round 2 ends with an unmet bound criterion and no proposal written: the item stops
    Given a fixture home with a stub claude that answers no written proposal
    And work item beta of repository proj at round 2 with an unmet spec-bound criterion
    When round 2's end is resolved twice for work item beta
    Then the first resolution reads specification-unmet and the second spawns nothing
    And the second resolution reads specification-unmet
    And the proposals log holds no line

Feature: Holdouts report counts alone, retry once, and milestone distill refuses links
  Statements of spec record 21 over `run_holdouts`, called in a child interpreter on a fixture
  product's holdout suite, and over `agentik-harness milestone distill` in a fixture repository.

  Background:
    Given a fixture home

  @adr-21.4
  Scenario: run_holdouts returns the counts and the failed scenario's tag, no assertion diff
    Given a product whose holdout suite for target beta has a passing and a failing scenario
    When run_holdouts runs it with 0 retries
    Then the result holds only the counts and the failed scenario's spec tag
    And no part of the assertion's message is in the result or the child's output

  @adr-21.5
  Scenario: a run that always fails is retried once, not twice
    Given a product whose holdout suite for target beta has a passing and a failing scenario
    When run_holdouts runs it with 1 retry
    Then the suite ran 2 times, attempts 2

  @adr-21.5
  Scenario: a second retry is refused before any run
    Given a product whose holdout suite for target beta has a passing and a failing scenario
    When run_holdouts runs it with 2 retries
    Then run_holdouts is refused as a usage error, the suite never run

  @adr-21.8
  Scenario Outline: distill refuses to write through a symbolic link
    Given a product repository whose <file> is a symbolic link to a file outside it
    When milestone distill 1 runs in it
    Then distill is refused naming a symbolic link, and the link and what it points at are unchanged

    Examples:
      | file                     |
      | STATE.md                 |
      | DELTA-m1.md              |
      | state/snapshot-open.json |
      | state folder             |

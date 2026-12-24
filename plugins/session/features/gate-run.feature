Feature: gate run's exits: queued, waited within a bound, and probed with --no-queue
  Statements 29.6, 29.7, 29.8, 29.11 and 29.12 of spec record 29. `agentik-session gate run`
  runs in a child interpreter over a fixture state root and a fixture repository whose check
  counts its runs. Where a queued job must stay queued the gate's runner is held off; elsewhere
  the runner runs in the child until the queue is empty.

  Background:
    Given a fixture repository with a worktree whose check passes

  @adr-29.6
  Scenario: with neither --no-queue nor --within, run exits 0 once the job is queued
    When `gate run` queues a command in the worktree with no runner, neither --no-queue nor --within given
    Then it exits 0
    And its standard output is the queued line
    And the job is queued and has no result

  @adr-29.7
  Scenario: --within exits 75 when its wait ends before the job does
    When `gate run --within 1` queues a command in the worktree that runs longer, with no runner
    Then it exits 75
    And its standard output says the job is queued, and to end the turn
    And the job is queued and has no result

  @adr-29.8
  Scenario: --no-queue reads no stored result: a green check of the same tree runs again
    Given `gate run --check --no-queue` runs in the worktree
    And it exits 0
    And the check has run 1 time
    When `gate run --check --no-queue` runs in the worktree
    Then it exits 0
    And the check has run 2 times
    When `gate run --check` runs in the worktree, neither --no-queue nor --fresh given
    Then it exits 0
    And the check has run 2 times

  @adr-29.11
  Scenario: --no-queue with the slot busy exits 3 before any work, queues nothing, and under --json prints one object
    Given a job of the worktree is queued and held, with no runner
    When `gate run --no-queue --json` asks to run a command in the worktree
    Then it exits 3
    And its standard output is one JSON object, busy, with the held job alone ahead and the position 2 the job would take
    And nothing more was queued, and the command did not run

  @adr-29.11
  Scenario: --no-queue with the slot busy, in text, exits 3 and queues nothing
    Given a job of the worktree is queued and held, with no runner
    When `gate run --no-queue` asks to run a command in the worktree
    Then it exits 3
    And its standard output says busy, one job ahead at position 2, and that nothing was queued
    And nothing more was queued, and the command did not run

  @adr-29.12
  Scenario: --no-queue exits 0 on a green check it ran
    When `gate run --check --no-queue` runs in the worktree
    Then it exits 0
    And the check has run 1 time

  @adr-29.12
  Scenario: --no-queue exits 1 on a red check it ran, so its 0 is the check's green
    Given the check fails
    When `gate run --check --no-queue` runs in the worktree
    Then it exits 1
    And the check has run 1 time

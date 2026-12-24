Feature: The gate's verbs: only wait waits on a named job, and none reverses a merge or skips the check
  Statements 29.5 and 29.14 of spec record 29. `agentik-session gate` runs in a child
  interpreter over a fixture state root and a fixture repository, the gate's runner held off so
  a queued job stays queued; its parser is read in a child interpreter too. `run --wait` and
  `run --within` wait on the job the call itself queues or finds open, never on a named one.
  Each wait the child takes is logged with the job's id it waits on, and each sleep with the
  wait it sleeps in; a row's bound is the verb's own time, the child's start-up excluded, held
  below the shortest wait a verb could add (`--within 2` waits on its own job).

  Background:
    Given a fixture repository with a worktree whose check passes
    And a job of the worktree is queued and held, with no runner

  @adr-29.5
  Scenario Outline: no subcommand but wait, given a job's id, waits on it
    When `gate <words>` is asked of the held job's id
    Then it is refused, or returns within <bound> seconds
    And no wait was taken on the held job: it is still queued, and no result line of it shows

    Examples:
      | words                                 | bound |
      | run <id>                              | 0.5   |
      | run <id> --wait                       | 0.5   |
      | run <worktree> --within 2 <id>        | 3     |
      | run <worktree> --no-queue <id>        | 0.5   |
      | show <id>                             | 0.5   |
      | status --repo <id>                    | 0.5   |
      | status --repo <id> --json             | 0.5   |
      | status --chain <id>                   | 0.5   |
      | status --repo <worktree> --json       | 0.5   |
      | land <id>                             | 0.5   |
      | train <id>                            | 0.5   |
      | batch-merge <id>                      | 0.5   |
      | publish <id>                          | 0.5   |
      | status <id>                           | 0.5   |
      | drop --wait <id>                      | 0.5   |
      | land --wait <id>                      | 0.5   |
      | train --wait <id>                     | 0.5   |
      | batch-merge --wait <id>               | 0.5   |
      | publish --wait <id>                   | 0.5   |
      | import-results <id>                   | 0.5   |
      | serve <id>                            | 0.5   |

  @adr-29.5
  Scenario: drop, given a job's id, drops it and takes no wait on it
    When `gate drop <id>` is asked of the held job's id
    Then it is refused, or returns within 0.5 seconds
    And no wait was taken on the held job
    And the held job is gone, its result an exit of 130

  @adr-29.5
  Scenario: wait is the subcommand that waits on a named job
    When `gate wait <id> --timeout 1` is asked of the held job's id
    Then it waited on the held job and gave up at its timeout

  @adr-29.14
  Scenario: no gate subcommand offers a flag that reverses a merge or skips the check
    When the gate's parser is read
    Then no verb or flag of any gate subcommand reverses a merge or skips the check
    And no subcommand's help offers to reverse a merge or skip the check

  @adr-29.14
  Scenario: every gate subcommand offers these flags and no other
    When the gate's parser is read
    Then the gate's subcommands and the flags of each are exactly these:
      | verb        | flags                                                                                                                                               |
      | run         | --help -h --check --cpu --fresh --in-job --json --jvm --label --light --lock --mem --no-queue --priority --session --timeout --wait --wall --within |
      | drop        | --help -h                                                                                                                                           |
      | show        | --help -h                                                                                                                                           |
      | wait        | --help -h --chain --json --strict --timeout                                                                                                         |
      | land        | --help -h --cpu --dry-run --fresh --in-job --install --push --session --timeout --wall                                                              |
      | train       | --help -h --cpu --in-job --install --push --session --timeout --wall                                                                                |
      | batch-merge | --help -h --cpu --in-job --install --push --session --timeout --wall                                                                                |
      | publish     | --help -h --dry-run --in-job --install                                                                                                              |
      | status      | --help -h --chain --json --repo                                                                                                                     |
      | import-results | --help -h --check                                                                                                                                |
      | serve       | --help -h --root                                                                                                                                    |

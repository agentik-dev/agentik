Feature: A check's environment holds none of git's inherited config, and the gate reads no posture it does not build
  Statements 30.3, 30.11 and 30.12 of spec record 30. `agentik-session gate run --check
  --no-queue`, and for 30.3 also the command form `gate run <worktree> --no-queue -- make check`,
  runs in a child interpreter over a fixture state root and a fixture repository
  whose check writes its environment to a folder outside the tree; the gate's runner runs inline
  in the child.

  @adr-30.3
  Scenario Outline: git's config variables of the caller reach no check command, in either of the gate's forms
    Given a fixture repository with a worktree whose check passes
    And the caller's environment holds git's config variables:
      | name                  | value                |
      | GIT_CONFIG_PARAMETERS | 'color.ui'='never'   |
      | GIT_CONFIG_COUNT      | 2                    |
      | GIT_CONFIG_KEY_0      | core.abbrev          |
      | GIT_CONFIG_VALUE_0    | 12                   |
      | GIT_CONFIG_KEY_1      | color.diff           |
      | GIT_CONFIG_VALUE_1    | never                |
    When `gate run <form>` runs in the worktree
    Then it exits 0
    And the check has run 1 time
    And the check's environment holds no git config variable

    Examples:
      | form                           |
      | --check --no-queue             |
      | --no-queue -- make check       |

  @adr-30.3
  Scenario Outline: the push barrier's pushurl pair alone is kept, renumbered from 0, in either of the gate's forms
    Given a fixture repository with a worktree whose check passes
    And the caller's environment holds git's config variables:
      | name                  | value                         |
      | GIT_CONFIG_PARAMETERS | 'color.ui'='never'            |
      | GIT_CONFIG_COUNT      | 5                             |
      | GIT_CONFIG_KEY_0      | core.abbrev                   |
      | GIT_CONFIG_VALUE_0    | 12                            |
      | GIT_CONFIG_KEY_1      | remote.upstream.pushurl       |
      | GIT_CONFIG_VALUE_1    | file:///srv/elsewhere.git     |
      | GIT_CONFIG_KEY_2      | remote.origin.pushurl         |
      | GIT_CONFIG_VALUE_2    | relay-denies-push             |
      | GIT_CONFIG_KEY_3      | remote.origin.url             |
      | GIT_CONFIG_VALUE_3    | relay-denies-push             |
      | GIT_CONFIG_KEY_4      | color.diff                    |
      | GIT_CONFIG_VALUE_4    | never                         |
    When `gate run <form>` runs in the worktree
    Then it exits 0
    And the check has run 1 time
    And the check's environment holds exactly these git config variables:
      | name               | value                 |
      | GIT_CONFIG_COUNT   | 1                     |
      | GIT_CONFIG_KEY_0   | remote.origin.pushurl |
      | GIT_CONFIG_VALUE_0 | relay-denies-push     |

    Examples:
      | form                           |
      | --check --no-queue             |
      | --no-queue -- make check       |

  @adr-30.11
  Scenario: a checkout with no role and no .claude/edit-gates is not refused
    Given a fixture repository with a worktree whose check passes
    And the repository names no role and has no .claude/edit-gates
    When `gate run --check --no-queue` runs in the worktree
    Then it exits 0
    And the check has run 1 time

  @adr-30.12
  Scenario: a content repository whose .claude/edit-gates is tracked is not refused
    Given the fixture repository's top holds .claude/agentik/config.yaml with the text "schema: agentik.repo/1\nrole: content\n", tracked
    And the fixture repository's top holds .claude/edit-gates with the text "README.md\n", tracked
    And a fixture repository with a worktree whose check passes
    And the repository's reader reads its role as content
    And its .claude/edit-gates is tracked
    When `gate run --check --no-queue` runs in the worktree
    Then it exits 0
    And the check has run 1 time

  @adr-30.12
  Scenario: a content repository with no .claude/edit-gates is not refused
    Given the fixture repository's top holds .claude/agentik/config.yaml with the text "schema: agentik.repo/1\nrole: content\n", tracked
    And a fixture repository with a worktree whose check passes
    And the repository's reader reads its role as content
    And its .claude/edit-gates is absent
    When `gate run --check --no-queue` runs in the worktree
    Then it exits 0
    And the check has run 1 time

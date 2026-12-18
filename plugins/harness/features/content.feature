Feature: A content repository's configuration, fence and foreground check
  Statements of spec record 9, proven over the strict reader `repo_config`, the fence's
  `content_fence` and its `run_foreground_check`, each in a child interpreter.

  Background:
    Given a fixture home

  @adr-9.1
  Scenario Outline: a content key under a role other than content is refused
    Given a repository whose role line is "<role>" and which holds a content key
    When the strict reader reads the repository
    Then the reader refuses it with exit 2 at line <line>

    Examples:
      | role          | line |
      | role: managed | 3    |
      | role: product | 3    |
      | none          | 2    |

  @adr-9.2
  Scenario Outline: a check timeout outside 5 to 600 seconds is refused
    Given a content repository whose check timeout is <seconds>
    When the strict reader reads the repository
    Then the reader exits <code>

    Examples:
      | seconds | code |
      | 4       | 2    |
      | 601     | 2    |
      | 5       | 0    |
      | 600     | 0    |

  @adr-9.3
  Scenario: an unset check timeout of a content repository reads as 120 seconds
    Given a content repository with no check timeout
    When the strict reader reads the repository
    Then the reader exits 0
    And the reading's check timeout is 120

  @adr-9.4
  Scenario Outline: a configuration that is not block-mapping YAML is refused naming the file and the line
    Given a repository whose config is the <shape> text
    When the strict reader reads the repository
    Then the reader refuses it with exit 2 at line <line>

    Examples:
      | shape        | line |
      | flow mapping | 3    |
      | list         | 1    |

  @adr-9.6
  Scenario: a candidate under a parent that is a symbolic link matches the glob of its realpath
    Given a content repository protecting "design/**" with "notes" a symbolic link to "design"
    When the fence judges a write to "notes/new.md"
    Then the write is refused by the pattern "design/**" at "design/new.md"

  @adr-9.7
  Scenario Outline: a double star matches whole path segments only
    When the glob "a/**/b" is matched against "<path>"
    Then the match reads <verdict>

    Examples:
      | path    | verdict |
      | a/b     | true    |
      | a/x/y/b | true    |
      | a/xb    | false   |
      | ax/b    | false   |

  @adr-9.13
  Scenario: a content check is ended at its check timeout
    Given a content repository whose check timeout is 5
    When a foreground check that sleeps 30 seconds runs with a bound of 600 seconds
    Then the check timed out at 5 seconds

  @adr-9.13
  Scenario: an unset check timeout bounds a content check at 120 seconds
    Given a content repository with no check timeout
    When a foreground check that exits at once runs with a bound of 1000 seconds
    Then the check's bound reads 120 seconds

  @adr-9.14
  Scenario: a content check runs in its checkout and makes no worktree
    Given a content repository whose check timeout is 30
    When a foreground check that prints its working folder runs with a bound of 60 seconds
    Then the check ran in the repository's checkout
    And the repository's worktree list is unchanged

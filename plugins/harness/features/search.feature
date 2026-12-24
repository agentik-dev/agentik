Feature: Search stays in its repository and refuses a malformed query
  Statements 17.23 and 17.25, proven over `agentik search` with two fixture records
  repositories in one store.

  Background:
    Given a fixture home
    And a records repository proj whose finding reads "a widget of proj"
    And a records repository beta whose finding reads "a widget of beta"
    And its rows are imported

  @adr-17.23
  Scenario Outline: Each repository's search returns its own finding alone
    When `agentik search widget --json` runs in <repo>
    Then the verb exits 0
    And the search hits name only <repo>'s finding

    Examples:
      | repo |
      | proj |
      | beta |

  @adr-17.25
  Scenario Outline: A malformed FTS5 query exits 2
    When `agentik search <query> --json` runs in proj
    Then the verb exits 2

    Examples:
      | query        |
      | '"unclosed'  |
      | 'AND OR'     |
      | 'widget AND' |

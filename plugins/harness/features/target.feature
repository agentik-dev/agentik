Feature: An external target is registered and checked without a write inside it
  Statements 18.11 to 18.14, proven over `agentik target add` and `agentik target status` with
  a fixture product checkout and a fixture external checkout.

  Background:
    Given a fixture home
    And a product checkout proj
    And an unconfigured checkout ext

  @adr-18.11
  Scenario: Registering leaves the external checkout as it was
    Given the external checkout ext's tree is recorded
    When `agentik target add beta <ext> --json` runs in proj
    Then the verb exits 0
    And ext's tree is unchanged, `.git` included

  @adr-18.12 @adr-18.13
  Scenario Outline: A suite folder or an untracked suite file fails the check
    Given ext is registered as the external target beta of proj
    And ext holds <entry>
    When `agentik target status beta --json` runs in proj
    Then the verb exits 1
    And the target's remediation is a git inspection line and holds no rm

    Examples:
      | entry                         |
      | `.claude/agentik/config.yaml` |
      | `.augment/`                   |
      | `SPEC.md`                     |
      | `NICE_TO_HAVE.md`             |

  @adr-18.12
  Scenario: A clean external checkout passes the check
    Given ext is registered as the external target beta of proj
    When `agentik target status beta --json` runs in proj
    Then the verb exits 0

  @adr-18.14
  Scenario: An external checkout that is absent exits 3
    Given ext is registered as the external target beta of proj
    And ext's checkout is moved away
    When `agentik target status beta --json` runs in proj
    Then the verb exits 3

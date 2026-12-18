Feature: The suite's two contract verbs run on the standard library and keep their keys
  Statements 8.1, 8.2 and 8.3 of spec record 8. Each verb runs in a fixture home, a temporary
  folder, in one of these states. bare: no state root, so doctor grades the run unknown and exits
  3. session: the session state root holds one session folder, so doctor grades the run ok. full:
  as session, and a relay and a harness state root hold one folder each, the observer's config
  file is present, and stubs of agentik-spec and agentik-agents, each answering describe --json
  with a describe/1 object, are first on PATH. legacy: each
  root is found another way than by its agentik name, and holds two folders: the session root by
  its environment override, the relay root by its old name. readonly: as session, and the state
  home is not writable, so the observer's state root cannot be made and doctor exits 1.

  @adr-8.1
  Scenario Outline: <verb> --json runs on the standard library alone in a <home> home
    Given a <home> fixture home
    When <verb> --json runs as python3 -I -S, recording the modules it imports
    Then it exits <exit>, as the same verb run with site on, and prints the same JSON
    And every module the run imported is of the standard library or the observer's own

    Examples:
      | verb     | home     | exit |
      | describe | bare     | 0    |
      | describe | session  | 0    |
      | describe | full     | 0    |
      | doctor   | bare     | 3    |
      | doctor   | session  | 0    |
      | doctor   | full     | 0    |
      | doctor   | legacy   | 0    |
      | doctor   | readonly | 1    |

  @adr-8.2
  Scenario Outline: doctor --json keeps the root fact keys it printed before the describe contract, in a <home> home
    Given a <home> fixture home
    When doctor --json runs in the fixture home
    Then it exits <exit> with one JSON object
    And the object holds each root fact key doctor --json printed before the describe contract

    Examples:
      | home    | exit |
      | bare     | 3    |
      | session  | 0    |
      | full     | 0    |
      | legacy   | 0    |
      | readonly | 1    |

  @adr-8.3
  Scenario Outline: describe --json prints no table-only spec key in a <home> home
    Given a <home> fixture home
    When describe --json runs in the fixture home
    Then it exits 0 with one JSON object
    And the object is agentik.describe/1 and holds no top-level key spec

    Examples:
      | home    |
      | bare    |
      | session |
      | full    |
      | legacy  |

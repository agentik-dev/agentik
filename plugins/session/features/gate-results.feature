Feature: The gate keeps a result for 14 days
  Statement 29.1 of spec record 29. `gate._prune`, which the gate's runner calls at each start,
  runs in a child interpreter over a fixture state root holding results that ended at given ages.

  @adr-29.1
  Scenario: a result younger than 14 days survives the prune, and one past 14 days does not
    When gate results that ended at these ages are pruned, the clock fixed:
      | age                | kept |
      | 13 days            | yes  |
      | 13.99 days         | yes  |
      | 14 days less 0.5 s | yes  |
      | 15 days            | no   |
    Then each result is kept or pruned as the table says
    And the gate's keep reads 14 days

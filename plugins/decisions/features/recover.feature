Feature: recover finishes a batch's draft clean-up after a crash past the commit marker
  Statement 15.18 of spec record 15: a format-2 write stopped after its journal, the commit
  marker, was in place and its files replaced, before its drafts were removed; `render
  --repair` reads the journal through decisions.recover, asks for the code at a terminal of
  its own, and finishes the clean-up.

  Background:
    Given a fixture home
    And a repository holding a format-2 ledger with drafts 3 and 5, committed
    And a journal of a batch over drafts 3 and 5, written and its file replaced, its drafts not removed

  @adr-15.18
  Scenario: render --repair removes the batch's drafts and the journal
    When render --repair runs at a terminal and the code is typed
    Then it exits 0 naming each draft's removal
    And the batch's drafts are gone
    And the journal is gone
    And the ledger's view holds the bytes the journal names

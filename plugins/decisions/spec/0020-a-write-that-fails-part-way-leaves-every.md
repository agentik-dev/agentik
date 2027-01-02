---
spec: 20
title: A write that fails part-way leaves every file whole
status: accepted
area: Batch acceptance
date: 2027-01-01
source: hq ruling of 2027-01-01 on rows 282 and 283, after the release that holds their code (hq ADRs 173, 175)
---
# Spec record 20: A write that fails part-way leaves every file whole

## Statements
- 20.1 `commit_texts` MUST leave each target, when a replacement fails while the process lives, whole with its previous bytes, whole with its new bytes or, with a journal, missing with its new bytes in the journal's temp file.
- 20.2 `commit_texts` MUST raise a `PartWritten` that names each target that holds its new bytes or is missing, and the kept copy of its previous bytes, when its rollback cannot restore every target.
- 20.3 A caller of `commit_texts` MUST NOT say of a `PartWritten` that nothing was written.
- 20.4 `commit_texts` with a journal MUST keep the journal and its temp files when its rollback cannot restore every target, so that `render --repair` completes the write.

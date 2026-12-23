---
name: AQ-OS acceptance
scopeMode: task
output: classification
passingScore: 1
labels:
  - value: accepted
    score: 1
  - value: incomplete
    score: 0
---
Mark the task accepted when its scope and acceptance criteria are met and the
same diff has passing test evidence, a security check, and independent review.
Otherwise mark it incomplete and identify the missing evidence.

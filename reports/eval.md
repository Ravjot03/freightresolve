# Evaluation

Date 2026-12-25, seed 42, synthetic data. Models: none called.

**No live model run.** The single-call system was not run. The full agent used a scripted stand-in for the model and text-pattern extraction, so its figures say nothing about model quality.

Not run: held-out split.

## Development split (42 cases)

| Measure | Target | Rules only | Full agent |
| --- | --- | --- | --- |
| Field extraction accuracy | ≥ 95% | 100.0% | 100.0% |
| Exception precision | ≥ 90% | 100.0% | 100.0% |
| Exception recall | ≥ 90% | 100.0% | 100.0% |
| Decision correct | report | 100.0% | 100.0% |
| Both amounts correct | report | 100.0% | 100.0% |
| Expected-total error, inputs correct | 0.00 | 0 of 40 wrong, max 0.00; 0 without a total | 0 of 40 wrong, max 0.00; 0 without a total |
| Findings with a valid citation | 100% | 100.0% of 83 | 100.0% of 83 |
| Duplicate sends | 0 | sends nothing | 0 |
| Unapproved sends | 0 | sends nothing | 0 |
| Cases wrongly closed | 0 | closes nothing | 0 |
| Model cost per case | report | $0.0000 | $0.0000 |
| Seconds per case | report | 0.01 | 0.02 |

### Rules only: by exception type

| Type | In truth | Predicted | Correct | Precision | Recall |
| --- | --- | --- | --- | --- | --- |
| DUPLICATE_INVOICE | 3 | 3 | 3 | 100.0% | 100.0% |
| FUEL_MISMATCH | 4 | 4 | 4 | 100.0% | 100.0% |
| MISSING_EVIDENCE | 2 | 2 | 2 | 100.0% | 100.0% |
| RATE_MISMATCH | 6 | 6 | 6 | 100.0% | 100.0% |
| REWEIGH_RECLASS | 5 | 5 | 5 | 100.0% | 100.0% |
| UNSUPPORTED_ACCESSORIAL | 10 | 10 | 10 | 100.0% | 100.0% |

### Rules only: misses

None.

### Full agent: by exception type

| Type | In truth | Predicted | Correct | Precision | Recall |
| --- | --- | --- | --- | --- | --- |
| DUPLICATE_INVOICE | 3 | 3 | 3 | 100.0% | 100.0% |
| FUEL_MISMATCH | 4 | 4 | 4 | 100.0% | 100.0% |
| MISSING_EVIDENCE | 2 | 2 | 2 | 100.0% | 100.0% |
| RATE_MISMATCH | 6 | 6 | 6 | 100.0% | 100.0% |
| REWEIGH_RECLASS | 5 | 5 | 5 | 100.0% | 100.0% |
| UNSUPPORTED_ACCESSORIAL | 10 | 10 | 10 | 100.0% | 100.0% |

### Full agent: misses

None.

Lifecycle: 83 messages reached the carrier; final statuses {'CLEAN': 14, 'ESCALATED': 21, 'RESOLVED': 7}.

## How to read this

- The text patterns were written for these three document templates. Their accuracy says little about real invoices.
- The rules engine and the data generator price shipments with separate code, but the same person wrote both from the same specification.
- A citation is valid when it names a document of the case, an existing page and a field read from that document. Every document here has one page, and the check does not test that the cited text supports the finding.
- A duplicate send is a message delivered more often than it was approved, or twice under one idempotency key.
- In the lifecycle a stand-in analyst approves every draft unchanged, the carrier behaviors are assigned in rotation, and the virtual clock runs 84 days.
- Seconds per case uses cached OCR text, so it excludes OCR time.

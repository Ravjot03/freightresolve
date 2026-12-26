# Evaluation

Date 2026-12-25, seed 42, synthetic data. Models: extraction claude-haiku-5-5, agent and single call claude-sonnet-5-6.

Not run: held-out split.

## Development split (42 cases)

| Measure | Target | Rules only | Single call |
| --- | --- | --- | --- |
| Field extraction accuracy | ≥ 95% | 100.0% | no step |
| Exception precision | ≥ 90% | 100.0% | 75.8% |
| Exception recall | ≥ 90% | 100.0% | 83.3% |
| Decision correct | report | 100.0% | 78.6% |
| Both amounts correct | report | 100.0% | 81.0% |
| Expected-total error, inputs correct | 0.00 | 0 of 40 wrong, max 0.00; 0 without a total | 0 of 33 wrong, max 0.00; 7 without a total |
| Findings with a valid citation | 100% | 100.0% of 83 | 97.0% of 330 |
| Duplicate sends | 0 | sends nothing | sends nothing |
| Unapproved sends | 0 | sends nothing | sends nothing |
| Cases wrongly closed | 0 | closes nothing | closes nothing |
| Model cost per case | report | $0.0000 | $0.0151 |
| Seconds per case | report | 0.01 | 5.40 |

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

### Single call: by exception type

| Type | In truth | Predicted | Correct | Precision | Recall |
| --- | --- | --- | --- | --- | --- |
| DUPLICATE_INVOICE | 3 | 3 | 3 | 100.0% | 100.0% |
| FUEL_MISMATCH | 4 | 4 | 4 | 100.0% | 100.0% |
| MISSING_EVIDENCE | 2 | 8 | 1 | 12.5% | 50.0% |
| RATE_MISMATCH | 6 | 6 | 6 | 100.0% | 100.0% |
| REWEIGH_RECLASS | 5 | 5 | 5 | 100.0% | 100.0% |
| UNSUPPORTED_ACCESSORIAL | 10 | 7 | 6 | 85.7% | 60.0% |

### Single call: misses

- BRF4101332 (accessorial, accessorial): decision REQUEST_DOCUMENTS, truth DISPUTE; findings ['MISSING_EVIDENCE'], truth ['UNSUPPORTED_ACCESSORIAL']; expected_total None, truth 1439.80; disputed_amount None, truth 110.00
- CML4100740 (legitimate, fee_pod_unknown): decision REQUEST_DOCUMENTS, truth PAY; findings ['MISSING_EVIDENCE'], truth []; expected_total None, truth 2069.48; disputed_amount None, truth 0.00
- CML4101776 (accessorial, accessorial): decision REQUEST_DOCUMENTS, truth DISPUTE; findings ['MISSING_EVIDENCE'], truth ['UNSUPPORTED_ACCESSORIAL']; expected_total None, truth 983.18; disputed_amount None, truth 100.00
- HLT4100148 (reweigh, no_certificate): decision REQUEST_DOCUMENTS, truth DISPUTE; findings ['MISSING_EVIDENCE', 'REWEIGH_RECLASS'], truth ['REWEIGH_RECLASS']; expected_total None, truth 1388.52; disputed_amount None, truth 462.84
- HLT4100703 (evidence, pod_missing): decision DISPUTE, truth REQUEST_DOCUMENTS; findings ['UNSUPPORTED_ACCESSORIAL'], truth ['MISSING_EVIDENCE']; expected_total 1046.20, truth None; disputed_amount 110.00, truth None
- HLT4100962 (accessorial, accessorial): decision REQUEST_DOCUMENTS, truth DISPUTE; findings ['MISSING_EVIDENCE'], truth ['UNSUPPORTED_ACCESSORIAL']; expected_total None, truth 495.28; disputed_amount None, truth 170.00
- HLT4101184 (multi, fuel_and_fee): decision REQUEST_DOCUMENTS, truth DISPUTE; findings ['FUEL_MISMATCH', 'MISSING_EVIDENCE'], truth ['FUEL_MISMATCH', 'UNSUPPORTED_ACCESSORIAL']; expected_total None, truth 1828.87; disputed_amount None, truth 184.95
- HLT4101369 (evidence, conflict): decision DISPUTE, truth ESCALATE
- HLT4101591 (reweigh, no_certificate): decision REQUEST_DOCUMENTS, truth DISPUTE; findings ['MISSING_EVIDENCE', 'REWEIGH_RECLASS'], truth ['REWEIGH_RECLASS']; expected_total None, truth 1264.86; disputed_amount None, truth 434.69

## How to read this

- The text patterns were written for these three document templates. Their accuracy says little about real invoices.
- The rules engine and the data generator price shipments with separate code, but the same person wrote both from the same specification.
- The single call gets the documents and the question, not the shipper's audit rules (for example when a fee counts as supported). The other two systems apply those rules in code, so the gap is partly knowledge of the rules and not only method.
- A citation is valid when it names a document of the case, an existing page and a field read from that document. Every document here has one page, and the check does not test that the cited text supports the finding.
- A duplicate send is a message delivered more often than it was approved, or twice under one idempotency key.
- In the lifecycle a stand-in analyst approves every draft unchanged, the carrier behaviors are assigned in rotation, and the virtual clock runs 84 days.
- Seconds per case uses cached OCR text, so it excludes OCR time.

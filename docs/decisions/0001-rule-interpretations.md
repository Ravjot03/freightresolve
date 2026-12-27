# 0001: Where the spec was silent or inconsistent

1. **`AWAITING_APPROVAL -> ESCALATED` added.** Section 7.1 requires `ESCALATE` when the world moved
   before a send; the case is then awaiting approval and section 8 had no such row.
2. **Underbilled invoices get `ESCALATE`** (a person reviews; nothing is disputed). The same applies
   when overcharges and undercharges net to 1.00 USD or less.
3. **BOL freight class is derived from density** (BOL weight and dimensions).
4. **The POD is required only when an accessorial is billed.** The BOL is always required.
5. **A supported fee billed above the contracted amount** is `UNSUPPORTED_ACCESSORIAL` for the excess.
6. **Same carrier and PRO, different charges, no correction reference** is not a duplicate; `ESCALATE`.
7. **Invoice lines that do not add up to the total**, or no single agreement version or lane rate:
   `ESCALATE`.
8. **The 1.00 USD tolerance applies per finding**, not only to the total.
9. **Extraction runs at ingest, not as a graph node.** A case is opened per invoice after its
   documents are read, so each case graph starts at `audit`.
10. **A duplicate is resolved only by a zero-total correction.** A re-priced "correction" of a
    duplicate would pass a normal audit and pay the shipment twice.
11. **A dispute answered with documents and no corrected invoice escalates**, even if the documents
    would pass a re-audit: the carrier's evidence against ours is for a person to weigh.
12. **Refusal fallback.** Sonnet 5.6 calls name `claude-sonnet-5-5` as the fallback for a declined
    request. The model that actually served each call is logged.

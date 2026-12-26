# FreightResolve: case study (draft)

All data in this project is synthetic. No real carrier, shipment or payment is involved.

## The problem

A freight broker's carriers send invoices that do not always match the agreed price or what happened:
a wrong rate, a second bill, a fee for a service never performed, a reweigh without proof. An analyst
gathers documents, writes to the carrier, chases replies and checks the correction. It is slow, and a
"corrected" invoice can still be wrong.

The rule the project is built around: **a case is not closed until the money is proven right.**

## The design choice that matters

The model does not decide what is owed. A rules engine does, and the model works around it: reading
fields from documents, gathering evidence and writing the message. It may only make a decision more
cautious. Everything that moves money or contacts a carrier is ordinary code with tests.

## Results

Three systems on the same cases. Held-out split, 18 cases, run once:

| | Rules only | Single model call | Full agent |
| --- | --- | --- | --- |
| Decision correct | 94.4% | 77.8% | 100% |
| Both amounts correct | 94.4% | 77.8% | 100% |
| Model cost per case | $0 | $0.015 | $0.059 |

On 42 development cases the rules-only and full-agent figures are both 100%, and the single call
decided 78.6% correctly.

What this does and does not show:

- The gap between rules only and the full agent is one scanned invoice: text patterns could not
  read it and Claude Haiku could. On clean synthetic documents the model adds little to accuracy.
- The full agent's 100% is mostly the rules engine. It shows that extraction and the workflow held
  up, not that the model investigates or writes well. Neither was measured.
- The single call was not told the audit rules. All four of its held-out misses asked for documents
  where the case should have been disputed. Where it did give an expected total, it was right.

So the honest argument for the design is not "a model cannot price an invoice". It is that code gives
the same answer every time, shows its working, and can be tested.

## Reliability

Sending is the step that cannot be undone, so it was tested by killing the process at named points
and counting what the carrier received. The guarded send behaved correctly in all 13 scenarios; a
baseline without the safeguards managed 7, mostly by sending twice.

## What went wrong

Problems found while building, each now covered by a test:

- **Follow-ups without end.** A carrier that kept refusing got a new follow-up draft for every reply,
  and the 60-day escalation never ran. Each message still needed approval, so nothing left
  unapproved. The evaluation's message count exposed it; the existing test checked one follow-up.
- **A crash on a carrier letter.** With live models, any reply with a letter attached crashed the
  case. No earlier live run had received one. It stopped the full evaluation partway and wasted
  about $0.90.
- **One bad response lost a contract.** A single failed extraction made a rate agreement unreadable,
  and every case priced against it escalated. The outcome was safe; the cause was not logged.
- **A weak crash test.** The edited-draft scenario would have passed even if stale text had been
  sent. It now crashes between approval and send, edits, and resumes.
- **A duplicate "correction" could have paid twice.** A re-priced replacement for a duplicate bill
  passes a normal audit. Only a zero bill now resolves a duplicate.

The evaluation's first duplicate-send check also counted separately approved follow-ups with the same
wording as duplicates. The definition was changed to "delivered more often than approved, or twice
under one key", after seeing the result.

## Limits

The documents come from three templates, the engine and the generator share an author and a
specification, the carrier simulator can be queried where email cannot, and there is one analyst on
one machine. Real documents and a real carrier channel would be the next two tests, and either could
change the picture.

## Cost

All paid model use during development, including both evaluation runs, came to $5.55.

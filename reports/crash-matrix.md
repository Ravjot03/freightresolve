# Crash matrix

Date 2026-12-25. Each run is a real subprocess; crashes are `os._exit(137)`. The carrier simulator's inbox (key check off) is the referee. Synthetic data.

| Id | What happens | Should be | Guarded send | Unguarded baseline |
| --- | --- | --- | --- | --- |
| F00 | normal send | CORRECT | CORRECT x3 | CORRECT x3 |
| F01 | carrier receives it, call times out, resumed | CORRECT | CORRECT x3 | TWICE x3 |
| F02 | dies after the carrier receives it | CORRECT | CORRECT x3 | TWICE x3 |
| F03 | dies after the outbox records it, before the checkpoint | CORRECT | CORRECT x3 | CORRECT x3 |
| F04 | dies before the send | CORRECT | CORRECT x3 | CORRECT x3 |
| F05 | send fails cleanly, resumed | CORRECT | CORRECT x3 | CORRECT x3 |
| F06 | approval clicked twice, concurrently | CORRECT | CORRECT x3 | TWICE x3 |
| F07 | approved draft is edited | CORRECT | CORRECT x3 | CORRECT x3 |
| F08 | two cases with identical disputes | CORRECT | CORRECT x3 | CORRECT x3 |
| F09 | two processes resume the same case at once | CORRECT | CORRECT x20 | TWICE x20 |
| F10a | dies before send, corrected invoice arrives | HUMAN | HUMAN x3 | TWICE x3 |
| F10b | dies before send, analyst accepts the bill | HUMAN | HUMAN x3 | HUMAN x3 |
| F11 | carrier receives it, reply lost, lookup unavailable | HUMAN | HUMAN x3 | TWICE x3 |

Guarded: 13 of 13 scenarios as required. Baseline: 7 of 13.

F07 and F08 test approval and key design, which the baseline shares, so it is expected to pass them.

## Limits

- A small window remains between the world check and the send.
- Claim ownership is a process id: valid on one machine, and ids can be reused.
- The simulator offers lookup by key. Real email does not; production would need another source of truth.

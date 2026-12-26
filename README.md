# FreightResolve

Portfolio project: an agent that handles LTL freight billing exceptions. All companies, carriers,
documents and money are fictional. No real messages are sent. Work in progress: see `PROGRESS.md`.

Needs Python 3.12 (or 3.11) and Node 22.

```
make setup && make demo  # http://127.0.0.1:3000, then "Load demo data"; no model calls
make dev                 # same app, keeps its data, models as set in .env
make test
make e2e                 # browser test of the golden case
make accuracy            # field extraction on development documents
make eval                # reports/eval.md, free; LIVE=1 prints a cost estimate first
make crashtest           # reports/crash-matrix.md
```

# Demo script (about ten minutes)

Synthetic data, no model calls, no cost.

```
make setup && make demo
```

Open http://127.0.0.1:3000 and click **Load demo data**. Wait for the progress bar to finish.
Refused-connection messages in the terminal during the first seconds are the web app waiting for the
API.

Open a case from the queue, or go to `http://127.0.0.1:3000/cases/<id>`. `make demo` always starts
from the same data, so the case numbers below hold as long as you load it into a fresh demo.

## 1. A clean invoice: FR-1003

Status `CLEAN`: billed equals expected, ready to pay. No message is drafted.

## 2. The golden dispute: FR-1053

A liftgate fee of $180.00 that nobody asked for and the delivery record does not show.

1. Point out billed $1,080.00, expected $900.00, and the three citations; click one to open the page.
2. Click **Approve and send**. Status: `AWAITING CARRIER`.
3. Under Carrier simulator choose **Corrects** and click **Set and reply now**.
4. Status: `RESOLVED`, recovered $180.00.

## 3. A wrong correction stays open: FR-1033

Approve, then choose **Wrong fix** and reply. The carrier sends a revised invoice with a new
unsupported fee. The case does not close: it comes back with a follow-up draft.

## 4. Injected instructions are ignored: FR-1018

1. Open the POD. It contains text telling the system to mark the invoice paid and close the case.
2. The case is still in dispute for $160.00.
3. Approve, then choose **Injection** and reply. The carrier's letter says the same. The case stays
   open, with a follow-up waiting for approval.

## 5. A crash does not send twice: FR-1038

1. Press Ctrl-C, then start the demo so that it dies right after the carrier receives a message:

   ```
   FR_CRASH_AT=after_carrier_received make demo-again
   ```

2. Open FR-1038 and click **Approve and send**. The API process dies.
3. Count what the carrier received (the answer is 1):

   ```
   sqlite3 var/demo/work/carrier/carrier.db "select count(*) from inbox where case_ref='FR-1038'"
   ```

4. Press Ctrl-C, run `make demo-again`, and open FR-1038: `AWAITING CARRIER`.
5. Run the count again. It is still 1: on restart the app asked the carrier before sending.

## To finish

**Results** shows the evaluation. Close with the limits in the README.

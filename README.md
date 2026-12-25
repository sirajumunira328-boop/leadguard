# LeadGuard | Can a CRM lose a reply without duplicating a customer?

A salesperson needs to know whether a website enquiry reached the contact database. A timeout leaves two possibilities. The CRM may have failed before saving, or it may have saved the contact and lost the reply. This local lab lets you trigger both cases and inspect recovery.

Independent portfolio exercise inspired by a [public CRM integration brief](https://www.upwork.com/freelance-jobs/apply/Webhook-CRM-Integration-Specialist_~022100997623885627673/). All customer records are fictional. No client relationship or production deployment is implied.

## Run locally

Extract the whole folder. Open it in VS Code and use Terminal > New Terminal. With Python 3.12 installed, run the following command on Windows.

```powershell
py app.py
```

On macOS or Linux use `python3 app.py`. Open http://127.0.0.1:8765 in a modern browser. No packages or API keys required. Stop with Ctrl+C. If port 8765 is busy, close the previous instance. To reset the lab, stop it and remove only the generated demo.sqlite file.

## One minute customer demo

1. Start with an empty database. Select **Lose first reply**. Send the sample twice unchanged. One contact exists while the event is still waiting. After about two seconds, the second attempt confirms delivery. Expect one accepted event, one ignored repeat and one contact.
2. Switch to **Offline**. Select **New sample** and send once. After four attempts over roughly 14 seconds, the event needs review. Switch to **Online** and click **Requeue reviewed events**. Confirm the second contact appears.
3. Keep the email and change the name. Sending the same ID returns a conflict. Change only the ID now and send again. The contact name changes while the contact count stays at two.

## How it works

```mermaid
flowchart TD
 A[Form or webhook] --> B{Validate and check ID}
 B -->|New| C[SQLite event queue]
 B -->|Repeat or conflict| D[Report to sender]
 C --> E[Simulated CRM upsert]
 E -->|Acknowledged| F[Done]
 E -->|No reply| G{Attempts left?}
 G -->|Yes| C
 G -->|No| H[Manual review]
 H -->|Replay| C
```

The ID identifies a submission. The normalised email identifies a contact under this demo's business rules. The queue commits before HTTP 202. The CRM write commits separately before acknowledgement. A sequence check prevents an older retry from replacing a newer name. The sequence reflects local arrival order. A real integration may need source versions and a different identity key for shared emails.

| Route | JSON body | Result |
|---|---|---|
| POST /leads | `{"id":"web-1","name":"Sam","email":"sam@example.org"}` | 202 stored, 200 repeat, 409 conflicting ID, 400 invalid fields |
| POST /mode | `"online"`, `"offline"` or `"timeout"` | Changes the simulation until restart |
| POST /replay | `{}` | Restarts all reviewed events with a fresh attempt count |
| GET /status | None | Totals and latest 50 events |

Send application/json, up to 4096 bytes. Retry storage errors or ambiguous responses with the original ID. Pending jobs survive restart. Simulation mode resets to online.

## Verify and extend

Run `py -m unittest -v` on Windows or `python3 -m unittest -v` elsewhere. Tests use disposable databases. The HTTP test starts a real loopback server.

First exercise: find `2**attempt` in deliver(). Predict the three retry delays, then check the timestamps in test_review. Change the limit to three attempts and update the test to verify review begins at six seconds. Restore the original limit after the exercise.

## Boundaries

Local, single-process teaching demo. Use fictional data only. Both tables share one SQLite file. The simulator models failures without contacting a vendor. There is no authentication, separate remote service, full audit trail or throughput guarantee. Keep it on loopback. A production pilot would require authenticated webhooks, a sandbox CRM adapter, vendor-specific retry rules, access controls, monitoring and load tests.

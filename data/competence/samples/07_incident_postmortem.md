---
id: incident_postmortem
base_id: incident_postmortem
variant: standard
type: Incident postmortem
intended_quality: mid (some flaws)
---
**Incident:** Checkout errors on the web store, March 4
**Duration:** 09:12 to 10:03 (51 minutes)

**Summary.** For 51 minutes, about 18% of checkout attempts failed with a payment timeout. Roughly 2,300 orders were affected; about 1,400 of those customers retried successfully within the hour, so we estimate around 900 lost orders.

**Timeline.**
- 08:55: A configuration change reduced the connection pool for the payment service from 200 to 50 connections as part of a cost-saving cleanup.
- 09:12: Morning traffic increased and requests began queuing for connections. Error alerts fired at 09:19.
- 09:31: On-call engineer identified the payment service as the source but initially suspected the payment provider.
- 09:48: The configuration change was found in the deploy log.
- 10:03: The pool size was restored and errors returned to normal.

**Root cause.** The pool size change was reviewed, but the reviewer did not have load data showing peak usage of about 140 connections. Our alert also took seven minutes to fire because it averages errors over five minutes.

**What went well.** Rollback was fast once the cause was known, and customer support posted a status update by 09:40.

**Action items.**
1. Add peak connection usage to the payment service dashboard (owner: platform team, by March 18).
2. Require a load check for any change to pool or thread limits (owner: platform team, by March 25).
3. Shorten the checkout error alert window to one minute (owner: on-call rotation, by March 11).

We have not yet decided whether to contact the affected customers with a discount code; that decision is with the e-commerce lead.

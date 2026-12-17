---
id: feature_spec
base_id: feature_spec
variant: standard
type: Feature specification
intended_quality: mid (some flaws)
---
**Feature:** Recurring invoices
**Status:** Draft for review

**Problem.** About 30% of our small-business customers send the same invoice every month, and they create each one by hand. In interviews with 12 customers, 9 said they had forgotten to send at least one monthly invoice in the past year.

**Proposed solution.** Let users mark any invoice as recurring, with a schedule (weekly, monthly or yearly), a start date and an optional end date. On each scheduled date the system creates a copy of the invoice with a new number and date, and either sends it automatically or saves it as a draft, depending on a setting the user chooses.

**Requirements.**
1. Users can create, pause, edit and cancel a recurring schedule.
2. Changes to a schedule apply only to future invoices, never to ones already sent.
3. The customer receives the invoice by email on the scheduled date, before 9 a.m. in the user's time zone.
4. The user gets a weekly summary of invoices sent automatically.
5. If a payment method on file fails, the user is notified within one hour.

**Out of scope.** Usage-based billing and prorated amounts.

**Success metrics.** 20% of eligible customers set up at least one recurring invoice within three months of launch; fewer support tickets about missed invoices.

**Open questions.** How should we handle invoices scheduled on the 29th to 31st in shorter months? Should automatic sending be the default? Requirement 5 depends on the payments team, which has not yet reviewed this spec.

**Estimate.** Engineering estimates six weeks for two developers, not including requirement 5.

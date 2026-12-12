# broker: insurance and reinsurance brokerage for Velora (v0.30.0)

One app, everything included: placement and quotes, policies, billing, premium receipts, commission, claims, reinsurance accounts,
KYC, regulatory reports, a dashboard and a full tutorial (`docs/tutorial.html`). Money documents post through VeloraERP's Financial Posting
Engine. The calculation engine under `broker/engine` is pure Python and tested with plain numbers; the shared masters, rules and
posting adapter that used to be a separate `insurance_core` app now live inside this app (`broker/core`, `broker/insurance_module`).

## Installing (one command)
```bash
velora --company COMP-001 install-app "git+https://github.com/kunleoduntan/broker-suite.git@main#subdirectory=broker"
```
Velora fetches the broker with pip, registers it, installs it on the company (after VeloraERP, which it needs) and restarts. Leave out `--company` to install on every company. To update later: `pip install --upgrade --no-deps` with the same address, then `velora migrate --all-companies` and a restart. This form needs Velora 1.20.0rc7 or newer. With 1.20.0rc6, two commands do the same:
```bash
pip install --no-deps "git+https://github.com/kunleoduntan/broker-suite.git@main#subdirectory=broker"
velora --company COMP-001 install-app broker
```
There is no second app to install. If an earlier build put `insurance_core` on the server, remove it with `pip uninstall insurance_core`.
To start the books: `python -m broker.starter check --company COMP-001`, then `install` (see Starting a new company).

## What it does

| Module | Purpose |
| --- | --- |
| `engine/money.py` | Decimal-only money (floats are refused), rounding modes, largest-remainder `allocate` so parts always add up |
| `engine/rules.py` | Regulation as data: dated, jurisdiction- and class-specific tax, levy and commission-cap rules; company `PolicyOptions` |
| `engine/premium.py` | Gross premium to commission, tax on commission, levies, net premium; co-insurance, co-brokers, admin fee |
| `engine/legs.py` | Balanced ledger legs: Debit Note, Credit Note (one per payee), Return Premium (refund and recoveries) |
| `engine/reinsurance.py` | Periodic reinsurance technical account: cedant balance, one balance per reinsurer, brokerage |
| `engine/recognition.py` | Monthly release of deferred commission and admin fee; pro-rata return premium |
| `engine/currency.py` | Base-currency amounts with exact balance and no plug account |
| `engine/roles.py` | Account roles and `missing_roles()` for `finance_readiness()` |
| `rulepacks/nigeria.py` | First rule pack (VAT 7.5%, 1% levy on commission, commission caps in warn mode) |

## Rules the engine enforces

* A posting that does not balance to the last unit is refused (`ImbalanceError`). There is no rounding plug.
* Net premium is derived (`share - commission - tax`), never separately rounded, so it cannot drift.
* A missing tax rule is an error, never a silent default.
* Commission above a cap blocks or warns, as the rule says.
* Legs name account **roles** (for example `premium_clearing`); the binding maps roles to ERP service items.
* Credit Notes clear the Debit Note's `premium_clearing` and `due_to_co_brokers` legs party by party, so the
  clearing balance is exactly the premium not yet covered by a Credit Note.

## Differences from the old app (all deliberate)

1. **Rounding is per party.** Tax, admin fee and tax on it are rounded per insurer and per co-broker, not once on the
   aggregate. Totals can differ from the old app by a few cents on multi-party notes. Tests prove the difference stays
   within one rounding step per party.
2. **Commission release defaults to daily weighting** (days of cover in each month). The old app's equal monthly rows
   are available as `equal_months`.
3. **Return premium** runs the returned amount through the same rules and shares as the original, then flips the sides.
   Rounding is on the returned amount, so original less return can differ by a cent from recomputing the retained amount.
4. **Co-broker admin fee** is deducted from each co-broker's share; the Credit Note to each co-broker shows only that
   co-broker's figures.

## Values to confirm before go-live

The Nigeria pack's commission caps match section 62 of the NIIRA 2025 text (NAICOM-hosted) and ship in `warn` mode. The remittance period
(section 61: 20 working or 30 calendar days) is the **Remittance Days** setting, default 30. Confirm both against the gazetted Act and any later
NAICOM circular. KYC intervals, risk weights, claim flag thresholds and the 45-day statement match window are defaults the firm should review.

## Run

    python3 -I -m pytest -q tests tests_integration     # 230 tests (the integration tests need Velora and VeloraERP)
    python3 -I examples/demo.py            # prints a Debit Note, its Credit Notes and a commission release

## Company policies (Broker Settings)

| Policy | Values | Default |
|---|---|---|
| `commission_recognition` | `deferred`, `at_placement` | `deferred` |
| `admin_fee_recognition` | `deferred`, `at_placement` | `deferred` |
| `reinsurance_settlement_basis` | `quarterly_account`, `per_placement_statement` | `quarterly_account` |
| `vat_treatment` | see `rules.VAT_TREATMENTS` | `retained_from_premium` |

## Velora binding (`broker/velora_binding/posting_sources.py`)

* `to_instruction(posting, role_map)` turns an engine posting into a VeloraERP `PostingInstruction`, mapping each role to the
  account set in Broker Settings, attaching customer or supplier party ledger entries, and setting a stable idempotency key.
* `BrokerPostingAdapter` implements the ERP `build_posting(source)` contract; `submit_to_ledger(doc, adapter)` calls
  `post_source_document` from the document's submit hook, so a posting failure rolls the submit back.
* `finance_readiness(role_map, rules, opts)` lists every role still without an account; go-live waits until it is empty.

## App layer (first slice)

`broker/broker_module/doctype/` holds Broker Settings (policies plus the role-to-account table), Debit Note with its insurer
and co-broker rows, and Credit Note. Submitting a Debit Note checks readiness, posts through the adapter, then creates and
submits one Credit Note per insurer and co-broker. The controllers are thin; the logic is in `velora_binding/documents.py`.
Written from the VeloraERP 1.19.2 source but not yet installed on a live site, so field types, naming and the
setup-readiness hook still need a first-run check.

Not yet built: Return Premium, Claim Settlement Note, Reinsurance Account and Commission Statement DocTypes, workflow, My Work inbox, commission release schedules, Excel import and export. The binding is tested
against a stand-in for the ERP contract; it still needs a run on a live VeloraERP site.


## Structure (v0.3.1)

The shared parts (first in a sibling `insurance_core` app, since folded into this one) are: money and rules code, the Nigeria rule pack, the generic posting
adapter, and two masters. Debit Note now links to **Insurance Class** (class of business) and **Insurance Party** (insured,
insurers, co-brokers); the ERP Customer or Supplier behind each party carries the ledger entries. Broker keeps its own policy
options, legs, reinsurance, recognition and documents. They now ship inside the broker, so there is nothing else to install.

## Insurance-native screens (v0.3.1)

* **Insured Statement** and **Insurer Statement** (in `broker/insurance_module`) read the same ledger as the ERP statements but are
  chosen by Insurance Party and titled in insurance terms.
* **Premium Control** (broker) lists premium held for each insurer and amounts owed to each co-broker as at a date.
* An **Insurance** workspace is published on install and migrate; widgets a user adds are kept. The ERP's own invoices,
  customers and suppliers are untouched and remain available for ordinary billing.

The ledger query in Premium Control and the workspace publishing follow the ERP source but have not run on a live site.

## Return Premium (v0.4.0)

`Return Premium` refunds premium on a submitted Debit Note, either pro-rata from the date cover ends or as a fixed amount, and
never beyond what earlier returns left. Commission on the returned premium is given back (`full`) or kept by the broker (`none`).
Submitting posts the refund to the insured and creates a Credit Note of kind **Return** for each insurer and co-broker, which
recovers what was credited to them. Tests prove that a full return cancels every account role of the original Debit Note and
its Credit Notes, for single-insurer, co-insured and co-brokered placements.

Known gap: the deferred-commission release schedule is not built yet, and when it is, a return must reduce the amount still to
be released. The posting already reverses the deferred balance.

## Release schedules, reinsurance accounts, claims (v0.5.0)

* **Commission Release:** a Debit Note with deferred commission or admin fee creates a release schedule (daily-weighted or equal
  months, per Broker Settings). A daily job posts each line when its date comes. A Return Premium takes the returned commission
  off the unreleased lines, latest first, and reverses income already released if the return is larger than what is left.
* **Reinsurance Account:** the periodic technical account. Under the quarterly setting the period must be one whole calendar
  quarter; under per-placement statements any period is allowed. Periods for the same cedant and placement cannot overlap.
* **Claim Settlement Note:** a claim the insurer has agreed to pay: due from the insurer and payable to the insured, with no
  income or cost. Payments settle it through the ERP's normal cash documents.
* **Commission Statement:** deferred commission and admin fee, opening, added, released and closing, plus what was earned.
* **Broker Settings** now checks that the accounts for insured, insurer and co-broker balances are party-tracked, and each
  document asks only for the account roles it uses.

Not yet run on a live site: the daily job, the Commission Release writes and the Commission Statement query.

## Approval, My Work, registers, import (v0.7.0)

* **Approval:** Debit Note, Return Premium, Reinsurance Account and Claim Settlement Note carry an approval status. A document
  cannot be submitted until it is approved, and the approver's identity is system-controlled. Who approves is the company's
  workflow (Settings > Workflows); sample workflows are offered switched off, with the person who prepared a document unable
  to approve it.
* **Insurance My Work** workspace: counts of documents awaiting approval and approved-but-not-submitted, per document type.
* **Premium Register** and **VAT Schedule:** premium written, returned, commission, VAT on commission and admin fee, and levies
  by month and class of business, derived from submitted documents. They are the base data for regulatory returns. The exact
  layout of a regulator's return is not built in: it needs the current official template.
* **Excel import and export:** the framework already imports and exports any DocType from Excel, CSV or JSON, with child rows
  as `Table.Field` columns (for example `Insurers.Insurer`). Broker needs nothing extra for this. Import Insurance Classes and
  Insurance Parties first, then Debit Notes.

Not yet run on a live site: the approval checks, the workspaces and the register queries.

## Migration (v0.7.0)

See `MIGRATION.md`. `python -m broker.migration.old_app` converts exports from the old broker app into import files for customers, suppliers, classes of business, insurance parties and an opening balance entry. Historical documents are archived, not re-posted.

## Live verification (v0.8.0)

`tests_integration/` runs the app against a real Velora + VeloraERP install (SQLite, real chart of accounts, real posting engine):
Debit Note submit (posting, Credit Notes, Commission Releases), Return Premium, the daily release job, Claim Settlement Note
and Reinsurance Account. Run with `python -m pytest tests_integration`.

Findings from going live, now fixed:
- Numbers arrive from the database as floats; they are converted to exact decimals at the document boundary.
- Documents have no per-field setter after submit; `posting_sources.persist` writes link and total fields.
- Whether an account is party-tracked comes from its Account Type (Receivable, Payable and similar), not from a switch on the account. Roles that carry parties (receivable, payable, claims, premium clearing) need such account types.
- Commission Release is a schedule, not a submitted document, so each monthly release posts against its Debit Note as a separate part.

## Cancelling (v0.8.1)
Cancelling a Debit Note cancels everything made from it: its Return Premiums, Claim Settlement Notes and Credit Notes (with their ledger entries), and the commission schedule. Cancelling a Return Premium alone cancels its Credit Notes and puts the unreleased commission back to what it was before that return. Reports are checked against a live ledger.

## Policy book, renewals and claims (v0.9.0)
All built as standard Velora forms, workspaces and reports.
- **Policy**: the insured's cover with its insurers, co-brokers, period, sum insured and premium. A **Debit Note** raised against a Policy takes everything it leaves blank from it; submitting the Debit Note makes the Policy Active.
- **Endorsement**: Additional Premium (raises a Debit Note), Return Premium (raises a Return Premium), Extension of Period, Change of Details. Cancelling an endorsement cancels what it created and restores the policy.
- **Renewal** and the **Renewal Diary** report: a daily job opens a Renewal 90 days before expiry, marks expired policies and lapses their open renewals. Setting a Renewal to Renewed creates the next-term draft Policy (same parties and premium, dates moved on by one term).
- **Claim**: refuses a loss outside the policy period, starts a document checklist by class, tracks status and amounts. A **Claim Settlement Note** raised from a Claim takes its parties and amount from it and keeps the Claim's settled amount and status in step, including on cancellation. **Claims Register** shows open claims with ageing.

## What each record captures (v0.10.0)
Everything below is on standard Velora forms; fields appear only when they apply (for example vehicle fields only for a vehicle).
- **Insurance Party** (shared core): type (company, individual, government, non-profit), trading name, registration and tax numbers, dates of birth or incorporation, nationality and residence, occupation or industry, contact details and preferred channel, any number of contacts, addresses, identification documents (with expiry and verification), bank accounts (Nigerian accounts must have 10 digits), directors and beneficial owners (ownership cannot exceed 100%), licence details for insurers and agents, source of funds, relationship manager, referrer.
- **KYC Review**: the checks made (identity, address, sanctions, PEP, adverse media, source of funds, beneficial ownership), a risk rating worked out from the facts (a politically exposed person or sanctions match is always High), what evidence is still missing, and the outcome. Approving is refused while evidence is missing (use Approved with Conditions) and a sanctions match cannot be approved. The result updates the party and sets the next review (36, 24 or 12 months by risk). **KYC Register** lists every party with what needs attention, including identification about to expire.
- **Broker Settings**: *When KYC Is Not Approved* is Off, Warn (default; flagged on the Debit Note) or Block (the Debit Note cannot be submitted). *High-Risk Countries* raise a party's rating. These are defaults for the firm to set, not a statement of any regulator's rule.
- **Policy**: business type, source of business and source party, payment terms and credit days, territory, interest insured, excess, previous insurer and policy number, **risk items** (vehicle, property, marine cargo, person, equipment, with the details that fit each, and a sum insured per item) and **clauses** (conditions, exclusions, warranties, extensions). Risk items and clauses carry over to the renewal.
- **Claim**: cause of loss, where it happened, claimant, third party, injuries, police report number (required for theft and burglary), item affected, adjuster contact, recovery and salvage.

## AI assistance (v0.11.0)
AI is **off by default** and **only suggests**. It never submits, posts, approves, cancels or changes KYC status. Switch it on in Broker Settings (*Use AI Suggestions*).

**Setting up the model.** The connection is Velora's own AI gateway: an administrator adds a provider (OpenAI, Anthropic, Google, Azure or any compatible endpoint, including a model run on your own server) and names the environment variable that holds its key. The key is never stored in the database. Usage is logged by the gateway.

**Where AI is used**
- **AI Intake**: paste a proposal form, identity document text or a loss report. The system suggests values into a table; a person edits them, marks the intake Reviewed, and only then applies it, which creates a **draft** Policy or Claim, or adds to an Insurance Party without overwriting anything already recorded (a new identification stays unverified). Anything the model returns outside the fields we asked for is dropped.
- **Claim**: tick *Ask AI for a Summary* and save for a short summary and what to check next.
- **Renewal**: tick *Draft the Notice* and save. A plain notice is always produced; with AI on, its wording is improved. The model sees placeholders instead of the insured's and broker's names, and a reply that loses them is thrown away.

**Privacy.** Before any text leaves the system, emails, phone numbers and long digit sequences (account and ID numbers) are replaced by placeholders and restored afterwards (*Hide Identifiers from AI*, on by default). Document text is treated as untrusted data, never as instructions. The advisors read only the claim fields they are allowed to, and the gateway refuses sensitive fields in that list.

**Where rules do the job, not AI** (they are predictable and explainable): claim things-to-check (loss soon after the policy started, late notification, claim above sum insured, repeated or duplicate claims, third party recovery), the premium rate warning on a Debit Note (compared with past rates for the class), KYC risk rating, the cover check and every accounting rule.

**Deliberately not built**: AI that answers questions about the books, AI that decides cover or payment, and AI that approves KYC or documents. These are where a wrong answer costs most.

## Quotes and placement (v0.12.0)

A **Risk Submission** records a risk taken to market: the insured, class, cover dates, risk items and one line per insurer asked. Each quote line holds status (Requested, Quoted, Declined, Expired, Accepted), premium for 100%, commission rate, excess, validity, the insurer's reference and terms.

- Saving ranks live quotes by price and writes plain comparison notes: lowest premium, spread, highest commission (with a reminder to choose on cover and price, not commission), excess differences, quotes about to expire, insurers still to reply and declines. The **Quote Comparison** report shows the quotes side by side with the rate on the sum insured.
- Accept one or more quotes and give each insurer's share. Setting the status to **Placed** needs shares adding up to 100% and no expired quote. It then creates a draft Policy carrying the insurers, their proportions (premium quoted times share), the gross premium and the risk items, plus a placement slip. The Policy links back through **Placed From**. Saving again never creates a second Policy.
- A daily job marks quotes past their validity as Expired on open submissions.
- Tick **Ask AI to Summarise the Quotes** to get a plain-language comparison of cover, excess and terms. It never chooses an insurer, and does nothing while AI is off in Broker Settings.

## Statement reconciliation (v0.13.0)

An **Insurer Reconciliation** matches an insurer's statement with our own books for a period. Enter the statement lines (date, the insurer's reference, kind, amount), tick **Match Now** and save.

- **Our side:** submitted Credit Notes to that insurer (Return notes count negative) for premium, and the commission we expect on each Debit Note (gross premium times the insurer's share times its commission rate).
- **Rules, in order:** a quoted reference that matches one of our documents is Matched when the amount agrees within the tolerance, or Amount differs when it does not. With no usable reference, a single item of the same amount and close in date is only Suggested. Several candidates are never guessed; the line is left as Not in our books with the candidates listed. Items of ours that no line matched are listed as in our books but not on the statement.
- **You decide the rest.** Set a line to Confirmed (and enter the document) or Disputed (with a reason). Matching again never overwrites your decisions, and a confirmed document is not offered to another line. The reconciliation cannot be marked Reviewed while any line is Suggested, or differs or is missing without a note from you.
- If you enter the statement total, the premium lines are checked against it.
- **AI (optional):** tick **Ask AI for Suggested Matches** and it looks only at lines the rules could not match, using wording, amount and date. Whatever it returns is checked against the lines and items actually offered, and shown as Suggested for you to confirm. Nothing is posted or changed in the ledger by reconciliation.

## Producers and commission splits (v0.14.0)

Producers are parties marked **agent**. Their commission is agreed in a **Producer Agreement** and paid through a **Producer Statement**.

- **Producer Agreement:** the producer, an optional class, what the rate applies to (our commission or the gross premium), the rate, the tax withheld from the producer, and the dates it runs. A class agreement beats a general one, and two live agreements for the same producer and class cannot overlap.
- **On the Policy:** set the **Producer**, and optionally a rate for that policy only, which beats the agreement.
- **Producer Statement:** choose the producer and period, tick **Load Documents** and save. It lists the period's Debit Notes (commission earned) and Return Premiums (taken back, rated as at the original Debit Note) on the producer's policies that have not been paid on yet. Anything with no agreement and no rate is listed as left out rather than guessed. Tax withheld comes from the agreement; the amount payable is shown.
- **Posting:** submitting posts producer commission as a cost, the amount owed to the producer (a supplier balance) and the tax withheld as its own liability, through the same adapter as the other documents. Two accounts are mapped in Broker Settings: `producer_commission_expense` and `withholding_tax_payable`; they are only required once producers are used. It can go through approval like the other money documents.
- **Safeguards:** a document cannot be paid on twice. A statement with no commission to pay, or nothing payable after tax, cannot be submitted, and its documents roll into the next statement. Cancelling a statement reverses the posting and frees its documents; a Debit Note or Return Premium that has been paid on cannot be cancelled until its statement is.
- The tax rate is whatever you set; confirm it with your tax adviser.

## Opening unearned commission (v0.15.0)

**Opening Commission Balance** brings commission and admin fees that were received under the previous system but not yet earned, and earns them over each policy's unexpired life.

1. Set the **cut-over date** (the date the old balances are as at) and the currency.
2. Paste the list from the old system and tick **Load Rows Into Lines**. Needed columns: `policy_ref`, `expiry_date`, `unearned_amount`. Optional: `insured`, `insurer`, `kind` (Commission or Admin fee), `start_date`, `original_amount`. Dates are day first (`31/12/2026`) or `2026-12-31`; thousands commas are fine. A bad row is reported by row number and nothing is loaded until the list reads cleanly.
3. If you give the original amount and cover start, each line shows what straight-line would give, and the form lists any line that differs by more than 1%. These are notes for you to look at, not blocks.
4. Enter **Total per Old System**. Submission is refused if the lines do not add up to it.
5. Choose how the balance reaches the books:
   - **Post the opening balance:** debits `opening_balance_equity` and credits the deferred commission and deferred admin fee accounts.
   - **Already in the opening balances:** posts nothing; use this only if your opening trial balance already holds the deferred commission, otherwise it would be counted twice. The schedule is created either way.
6. On submit, the unearned amounts of all lines of one kind are spread from the day after cut-over to each expiry (daily or equal months, as set in Broker Settings), added into one monthly schedule per kind. The daily job releases each month to commission income or admin fee income.
- Lines whose cover ended on or before the cut-over date, duplicates, and amounts larger than the original are refused.
- Cancelling stops the schedule and reverses what was posted or released.
- The two accounts `opening_balance_equity` and, as usual, the deferred and income accounts, are mapped in Broker Settings; submission lists any that are missing.

## Hub and workspaces (v0.15.0)

The **Insurance** workspace is the daily starting point: the counts that need attention and the work you open most. Six area workspaces sit beside it: **Clients and KYC**, **Placement and Policies**, **Billing and Commission**, **Claims**, **Reports** and **Setup**. Every working document and report is reachable from at least one of them, and a test keeps it that way.
- Publishing refreshes the widgets we ship, so regrouping reaches sites that already have the old layout. Shortcuts or tiles you added yourself are kept after ours.
- Each workspace is within Velora's 30-widget limit.

## Documents and certificates (v0.16.0)

Eight print formats ship with the app and appear in each document's Print menu:

| Document | Format | For |
|---|---|---|
| Policy | Policy Schedule | The insured: cover, period, sum insured (in words), risk details, insurers and shares, clauses. Marked DRAFT or CANCELLED when it is not in force. |
| Debit Note | Debit Note | The insured: premium, admin fee, tax, levies, total due (in words), insurers. Our commission is not shown. |
| Credit Note | Credit Note | An insurer or co-broker: amount, kind, the Debit Note it came from. |
| Claim | Claim Acknowledgement | The insured: what was recorded and which documents are received or still needed. States that it is not a decision on cover. |
| Renewal | Renewal Notice | The drafted notice text. |
| Producer Statement | Producer Commission Statement | The producer: lines, tax withheld, amount payable. |
| Insurer Reconciliation | Statement Reconciliation | The insurer: each statement line and result, our items not on their statement, summary. |
| Risk Submission | Quotation Summary | The client: live quotes side by side, without commission or our ranking. |

- They are added once. Edit your own copy in Velora's print format designer (letterhead, wording, layout); the app never replaces a format that already exists, even after an upgrade.
- To make these read well, documents now carry names alongside their links (insured, class, insurer, producer, payee), filled automatically.
- The Policy Schedule summarises the cover placed and says the insurer's policy document governs. It is not an insurer-issued certificate: if you need motor certificates on the insurer's stationery, that remains the insurer's document.
- The **Producer** on a Policy is now a proper link to a party marked as agent. In 0.14.0 it was a plain text field by mistake; values already holding a party ID keep working.

## Insured portal and website requests (v0.17.0)

What an insured can see and do is provided as data, not as screens. Velora's shipped portal pages are fixed to customer, supplier and employee, so these providers are for your own website or for a Velora portal page added later. Nothing in Velora itself was changed.

**For a signed-in insured** (key, what it returns):

- `insured.overview`: active policies, premium by currency, renewals due in 90 days, open claims
- `insured.policies`, `insured.debit_notes`, `insured.claims`, `insured.renewals`: their own records only
- action `insured.claim_notify`: they report a loss. It becomes an AI Intake of kind Claim Report, origin Portal, already filled in. No Claim exists until your team reviews and applies it.

**How a person is recognised.** The provider never takes a party from the request. It starts from the signed-in user, finds the ERP customer on their Portal Account, then the Insurance Parties linked to that customer. So to give an insured access: link the Customer on their Insurance Party, then invite that Customer from the ERP Portal Accounts. A policy that belongs to someone else is refused. Up to 20 unprocessed portal loss reports per insured, so the team's queue cannot be flooded.

**For anyone on the website** (not signed in): public forms `quote_request` and `claim_report`. They land in Velora's portal submissions. Switch on **Accept website requests** in Broker Settings (off by default) and an hourly job turns each one into an AI Intake with origin Public form, then marks it imported. Three safeguards: nothing is read by AI (the text of a stranger is never sent to a model), the policy is left blank because a stranger cannot be trusted to name one, and the note tells the team to check who sent it before acting.

The providers register themselves through the `api_routes_provider` hook. AI Intake also gained **Read It With AI** (a tick box on a new intake) so the team can ask for a reading on demand.

## Premium receipts and outstanding premium (v0.18.0)

**Premium Receipt** records money received from an insured and shares it across their Debit Notes.

- Choose the insured, amount, the bank or cash account it went into, the method and the bank reference. Tick **Suggest Allocation** and save: Debit Notes whose number appears in the narration or reference are paid first, then the oldest due. Edit the lines freely. You cannot allocate more than a note still owes, or more than was received.
- Submitting posts Dr the bank account, Cr the insured's receivable, and updates each Debit Note: **Received So Far**, **Payment** (Unpaid, Part Paid, Paid). Any part not allocated stays as credit on the insured's account and is shown on the receipt.
- The same transfer entered twice (same insured, amount and reference) is refused. A receipt is in one currency and only pays Debit Notes in that currency.
- Cancelling a receipt reverses the posting and reopens the notes. A Debit Note that has received money cannot be cancelled until its receipts are, because one receipt can pay several notes.
- A Debit Note now carries **Payment Due**: its date plus the policy's credit days.

**Outstanding Premium** report: premium billed and not yet received per insured and currency, as Not due, 1-30, 31-60, 61-90 and over 90 days late, as of any date. A **Premium Receipt** print format is installed with the others.

The portal's Debit Notes list now shows due date, amount received and payment status. No bank-feed or statement import yet: allocation starts from what the person types or pastes in the narration.


## Regulatory and management reports (v0.19.0)

**Where the code lives.** Each DocType's own folder now holds its definition, controller and browser script together (`<module>/doctype/<name>/<name>.json`, `.py`, `.js`). That is a sound arrangement: everything that changes together sits together, a DocType can be copied or removed as one folder, and the package ships the browser scripts with the wheel (`*.js` is now in package data and a test guards it). The browser scripts are previews only (Premium Receipt allocation totals, Producer Statement withholding); the server remains the authority. Velora has no per-DocType TypeScript; TypeScript exists only in its own front end.

**Ten new reports** (21 in all, grouped in two new workspaces, *Insurance - Regulatory* and *Insurance - Management*):

| Report | For | What it answers |
| --- | --- | --- |
| Regulatory Compliance Status | Compliance | Licence, NCRIB membership and indemnity cover expiry; indemnity against the NIIRA minimum; overdue remittances; commission above caps; audited accounts due date |
| Quarterly Return Pack | Compliance | Production by insurer and class, premium position by insurer, commission by class, for the regulator's periodic return |
| Unremitted Premium | Compliance, finance | Premium received that belongs to insurers and has not reached them, with deadline, days late and the least penalty exposure |
| Clients Account Movement | Compliance, finance | Month by month: received from insureds, the part belonging to insurers, paid to insurers, what is still held |
| Commission Cap Check | Compliance | Each Debit Note's commission rate against the cap for its class |
| Cover Without Premium | Compliance, underwriting | Cover in force whose premium is overdue, and active policies never billed |
| Broker Scorecard | Management | This period against the one before: production, income, collection, remittance, renewals, claims, concentration |
| Production and Income | Management | Premium and brokerage income by class, insurer, producer, insured, month or business source, with share and running share |
| Renewal Retention | Management | Renewals kept and lost, by class, insurer or producer |
| Claims Performance | Management | Claims notified, settled, repudiated and open, by age and class |

**Settings.** Broker Settings has a new section, *Regulatory Details (NAICOM)*: licence number and expiry, NCRIB membership expiry, indemnity policy expiry and amount, remittance days (30), and warning days (60). Cap checks use the class codes `motor`, `workmen_comp`, `group_life` and `annuity`; anything else uses the general non-life cap.

**How remittance is measured.** The insurer's share of each receipt is the receipt line multiplied by that insurer's Credit Note and divided by the Debit Note's receivable. Payments to insurers are the ERP's supplier payments for the insurer, applied oldest deadline first. The deadline is the later of receipt, cover start and due date, plus the days in Broker Settings.

**Limits.** Only sections 39 to 62 of the NIIRA 2025 text were read; the regulator's own return templates were not available, so the Quarterly Return Pack carries the figures that are asked for but not the regulator's layout. Late-payment interest is not computed. Return premiums are not netted against remittance. Remittance is only as complete as the supplier payments recorded in the ERP.


## Standard data import (v0.20.0)

Bring parties, policies, risk items, claims and opening balances in from a spreadsheet, whatever system they came from. Layout and steps are in `MIGRATION.md` (Route 1).

- `python -m broker.migration.run template file.xlsx` writes the workbook; `load file.xlsx --dry-run` checks; `load file.xlsx` loads (`--partial` skips bad rows).
- Headings are matched loosely. Dates are day-first; amounts may carry commas, currency signs or brackets; percentages may be `12.5`, `12.5%` or Excel's 12.5% cell.
- Everything is checked before anything is written. References between sheets (a policy's insured and insurer, a claim's policy) are verified.
- Policy, Claim and Insurance Party carry a **Previous System Reference** so a file can be run again without duplicates.
- Policies loaded this way count as billed in the old system; claims are loaded as history and are not re-judged against cover rules.
- Not done: Debit Notes are not recreated (money owed comes in as a draft Opening Balance Entry); addresses go into Notes; contacts, bank accounts and identification documents are not imported.


## Starting a new company (v0.21.0)

A new broker can get from an empty install to its first Debit Note without help.

1. `python -m broker.starter install` (from the Velora workspace folder; add `--site` or `--company` as for other Velora commands). It creates Broker Settings with the recommended policies if they do not exist, makes the 18 posting accounts the engine needs (receivable and payable control, premium clearing, deferred and earned commission, VAT, levy, claims, producer and opening-balance accounts) and maps them. It only fills gaps: anything already mapped is left alone, an existing control account is reused, a code already in use is skipped to the next free one, and nothing is ever changed or deleted. Accountants can rename or renumber the accounts afterwards. `--required-only` skips the accounts only needed for producers, opening balances and admin fees.
2. `python -m broker.starter check`, or open the **Broker Setup Check** report (first item in the Setup workspace). It lists what is ready, what is missing and what to do: mapped accounts, an open financial year, a bank or cash account, classes of business, insurers and insureds, licence and indemnity details, print formats, KYC setting.
3. Add classes, parties and policies by hand or with the standard import (`MIGRATION.md`).

A live test starts from an empty install, runs steps 1 and 2, loads parties, bills a policy, collects the premium, settles a claim, runs every report and checks the ledger balances.

Limits: the starter accounts use the ERP's standard account types and the first leaf account group of each kind (it creates one if none exists), so a company with an unusual chart may want to map by hand; the bank account is not created because it belongs to the company.


## Dashboard and visualisation (v0.22.0)

* **Insurance - Dashboard** workspace: six tiles (active policies, open claims, Debit Notes not fully paid, renewals to chase, parties awaiting KYC, high-risk parties), eleven charts (policies by class, status and business source; claims by status and cause of loss; Debit Notes by payment status and currency; renewals by stage; risk submissions by status; parties by KYC status and risk rating) and shortcuts to the money reports. Money is never added up across currencies on the dashboard; the reports do that one currency at a time.
* **Broker page in Velora's Visualisation centre** (`broker/hub.py`): policies, claims and submissions by status, record counts, five 30-day and open-item figures, and four report panels.
* **Report charts** for eleven reports (Production and Income, Premium Register, Outstanding Premium, Unremitted Premium, Claims Performance, Renewal Retention, Commission Statement, Clients Account Movement, VAT Schedule, Premium Control, Claims Register). They draw in the Desk of a Velora release that carries the broker chart entries (1.20.0rc7 and later).


## Reinsurance broking (v0.24.0)

The broker places reinsurance for ceding insurers (and for its own direct book), keeps the panel and security list, records what is ceded and recovered, and settles through the existing Reinsurance Account.

**Registers**
* **Reinsurance Treaty**: quota share, surplus, excess of loss (several layers, each with its own panel and reinstatements) and stop loss. Terms: cession percent, retention and lines, ceding commission with optional sliding scale and profit commission, rate and deposit and minimum premium, basis (risks attaching or losses occurring). Written lines are signed down to 100% per layer; the treaty cannot be bound until fully placed unless you allow part placement.
* **Facultative Placement**: a slip for one risk (optionally linked to a Policy in the broker's own book). Each reinsurer's written and signed line, premium, ceding commission, brokerage and net are worked out; a part-placed slip is priced on what is placed.
* **Reinsurer Security**: approval status, rating, approval expiry and maximum line for each reinsurer. Broker Settings says what happens when a reinsurer is not approved: Off, Warn (a warning on the treaty or slip) or Block (cannot bind).
* **Treaty Bordereau**: premium and claims reported under a treaty. Each line shows the ceded share (quota share, or the surplus cession of that risk). A final bordereau cannot overlap another final one.
* **Reinsurance Recovery**: a loss against a treaty or a slip, split by layer and by reinsurer. Excess of loss follows the layers, what each has already paid this year, the annual capacity (limit x (1 + reinstatements)) and the reinstatement premium due. Settlement is **Cash Call** (posts at once: each reinsurer owes the broker, the broker owes the cedant) or **Through Account** (no posting; it flows into the next Reinsurance Account).
* **Reinsurance Account** now takes an optional Treaty and Layer; with "Fill Figures From Treaty" it takes the panel, ceding commission, final bordereaux and through-account recoveries for the period. Excess of loss accounts add the reinstatement premiums plus the instalment premium you enter.

**Reports (11)**: Treaty Register; Placement Status (what is still to place and days to cover start); Treaty Renewal Diary; Layer Capacity (annual capacity, recovered, reinstatements used, capacity left and reinstatement premium for each excess of loss layer); Reinsurance Premium Register (premium ceded by treaty bordereau and bound slip); Reinsurance Brokerage Income (accounts and slips shown separately, because a slip also settled through an account would count twice); Reinsurer Account Balances; Reinsurer Exposure (fac sum reinsured and excess of loss limit carried, with security status); Recoveries Outstanding; Treaty Performance (loss ratio, indicated sliding scale and profit commission); Reinsurer Security Expiry.

**Visuals**: the **Insurance - Reinsurance** workspace (counts, 9 group-by charts, report shortcuts); a **Reinsurance page in the Visualisation centre** (`broker/hub.py`, 14 figures: status of treaties, slips and bordereaux, counts, five open-item figures and five report panels); and report charts for nine of the reports (Reinsurer Exposure, Recoveries Outstanding, Treaty Performance, Placement Status, Layer Capacity, Reinsurance Premium Register, Reinsurer Account Balances, Reinsurance Brokerage Income, Treaty Renewal Diary), which draw in a Velora release that carries the broker chart entries (1.20.0rc7 and later).

**Accounting**: cash calls and account balances that go the other way (the reinsurer owes the broker, or the broker owes the cedant) post to the claims accounts already mapped (`claims_due_from_insurer`, `claims_payable_to_insured`), so no new account mapping is needed. Brokerage on accounts and slips uses the existing `reinsurance_brokerage_income` account.

**Not built yet** (see the status document): treaty and slip print formats, collecting recoveries by receipt (the Collected column is typed in), bordereau import from Excel, annual aggregate deductible, loss corridors, retrocession as its own register, reinsurance claim advices as print, sanctions screening, and treaty renewal.

## Co-insurance and co-brokers (v0.26.0)

**Lead insurer.** Each insurer row on a Policy has a *Lead Insurer* tick and the insurer's own policy number. A sole insurer leads automatically. On a
co-insured policy exactly one insurer leads; if none is ticked the largest share leads, and ticking two is refused. The lead is the insurer a claim
is opened against.

**Share of risk on the Claim.** Saving a Claim builds a table with one row for each insurer on the policy: its share, its own claim number, its share of
the claimed amount, what it assessed, what it has paid and what it still owes, and a status (Not Assessed, Assessed, Part Settled, Settled, Repudiated).
The assessed amount you enter on the Claim is split by share. Tick *Own Assessment* on a row when one insurer allows a different amount, or *Repudiated*
when it declines its share; the others still pay theirs. The Claim shows the total still owed, and its status follows what the insurers have paid.
Claims brought from another system stay single-insurer claims.

**One settlement per insurer.** Tick *Create A Settlement Note For Each Insurer* on a Claim and save: a draft Claim Settlement Note is made for each
insurer that still owes something. A note must name an insurer on the claim and cannot exceed what that insurer still owes.

**Returns and commission.** Whether commission comes back on a Return Premium is a choice, made in three places (the first one set wins):
the Return Premium itself, the Policy ("Commission On Returned Premium"), then Broker Settings. With nothing set, commission is kept.
- *Do not return commission* (default): only the unexpired **net** premium goes back (pro-rata from the date cover ends, or a fixed amount). The insured is refunded
  it and each insurer is credited the same share; commission, VAT on commission and co-broker shares are untouched.
- *Return unexpired commission*: the Debit Note's entries are reversed for the unexpired premium, including its share of deferred commission, VAT, levy and admin fee,
  with a reversing Credit Note for each insurer and each co-broker. Commission already earned on the expired period is not returned.

**Statements.** Every party's statement is its ledger account: credit notes, returns, claim settlements and payments, in date order with a running balance.
The Co-broker Statement shows one line per co-broker (credited, returns and payments, balance owed) and, when you choose a co-broker, its full account.

**Reports.** Co-insurance Claims (claim by insurer), Claims Outstanding By Insurer (ageing), Co-insurance Schedule (policy by insurer, with premium,
commission and net premium on each share) and Co-broker Statement (every credit note, return and payment, with the balance). The charts need the Velora
chart entries shipped with this release.

## Accounts are set up once, then picked (v0.27.0)

Every GL account the app posts to is set up in Broker Settings, never typed on a document.
- **Posting accounts**: Role to Account Mapping (premium receivable, clearing, deferred commission, VAT, levies, claims due and payable, co-broker payable, reinsurance brokerage income and so on). `python -m broker.starter install` makes and maps them on a new company, and only fills gaps.
- **Receiving accounts**: *Where Receipts Are Banked* lists the bank and cash accounts for each payment method, with one default. A Premium Receipt picks from that list: left blank it takes the method's account, and an account that is not on the list is refused.
- **Setup Check** reports any role or receiving account still missing, and it flags a company with no default receiving account.

## Parties, cover days and one insurer (v0.28.0)

**A party needs nothing but a name.** Insurer, co-broker, reinsurer, insured, cedant and agent are not fixed on the party: they are learned from the documents that use it. Name a party as the insurer on a Debit Note and it becomes an insurer; bill it as the insured and it becomes an insured. A party can be several things at once.

**One party, one ERP Customer or Supplier, always in step.**
- Someone who is billed (insured, cedant) gets an ERP Customer; someone who is paid (insurer, co-broker, reinsurer, agent) gets an ERP Supplier. It is made the first time it is needed, in the group **INSURANCE** (created for you), and never twice. Set the *Customer Group* or *Supplier Group* fields on the party before its first save to file it elsewhere.
- Name, tax number, email, phone and disabled are copied both ways: change them on the party and the Customer or Supplier follows; change them on the Customer or Supplier and the party follows. Only real differences are written, so it settles after one round.
- The new ERP record posts to the receivable or payable control account in Broker Settings (Posting Accounts), so those two must be set first.

**Number of days.** Policy, Debit Note and Risk Submission have *Number of Days*. Enter the start date and the days and the end date is worked out, or enter the end date and the days follow. Both days are counted, so 365 days from 1 January ends on 31 December, the same counting a pro-rata return uses. Days and end date that disagree are refused with the date they imply. An extension endorsement recalculates the days.

**One insurer on the form.** A Debit Note and a Policy have an *Insurer* and a *Commission Rate* on the form. The insurer table appears only when *Co-insured* is ticked (at least two insurers, shares totalling 100%, the larger share or the flagged lead shown on the form). A Debit Note raised from a Policy takes its insurer, or its panel, from it. A draft Policy may still be waiting for its insurer; the Debit Note asks for one.

**Entries on the Debit Note.** Before anything posts, the Debit Note shows what it will post: *Accounting Entries* (Gross Premium, Net Premium due to the insurer, Deferred Commission, Due To Other Brokers, Admin Fee, VAT, levy expense and liability, each with its pre-set account, party and Debit or Credit) and the *Revenue Release Schedule* (the date, commission and admin fee that become income). Nothing is typed there.

**Raise all releases on submit (optional).** Off by default: each month's release posts on its own date. Turn on *Raise All Release Entries On Submit* in Broker Settings and every release entry is posted when the Debit Note is submitted, each dated on its release date. A release dated in a year or period that is not open yet is left Pending and the daily job posts it when it opens.

**What a Debit Note does when submitted**, in order, as named steps in `debit_note.py`: record the party roles; post to the ledger (Dr the insured; Cr each insurer's net premium, deferred commission, co-broker share, admin fee, VAT and levies); activate the Policy; plan the commission release; raise one Credit Note per insurer and per co-broker. Document events Broker listens to are all listed in `broker/events.py`.


## 0.29.0: roles, starter masters, branded formats, chart pack

* **Roles.** Every hub section has a User and a Manager role (for example `Broker Claims User`, `Broker Claims Manager`), plus `Broker Viewer`, `Broker Administrator` and the same set for the Reinsurance hub. The roles carry the matching permissions on every DocType, System Manager keeps full access to all of them, and the Finance Manager, Accountant and Auditor rows are unchanged.
* **Starter masters on install.** Twenty classes of business (motor, fire, marine cargo and hull, aviation, engineering, bonds, personal accident, liability, professional indemnity, oil and gas, agricultural, workmen's compensation, miscellaneous, group life, individual life, annuity, health, reinsurance treaty and facultative) and a default Broker Settings record are added once. Existing classes are never changed, and a class you delete does not come back.
* **Print formats.** Thirteen more formats, each using the company's print branding (letterhead, logo, colours): Premium Receipt, Return Premium, Commission Release, Claim Settlement Note, Endorsement, Risk Submission, Reinsurance Treaty, Facultative Placement, Treaty Bordereau, Reinsurance Recovery, Reinsurance Account, KYC Review and Insurance Party. The existing seven formats now take their heading colour from the brand colour on new installs. Branding itself is set once for the company in Print branding (logo, colours, header style, footer, watermark).
* **Chart of accounts is no longer part of installation.** Installing the app creates no accounts. Open Migration Centre, Chart packs, preview the Broker pack and apply it; a missing standard parent account is rebuilt automatically. Then open Broker Settings, tick "Set Up and Map the Standard Accounts When I Save" and save: the pack's accounts are matched by name and mapped to the posting roles. Accounts that do not exist yet are created. The `python -m broker.starter` command still works.
* **Hub sections.** Billing and commission, and Reinsurance, are split into named sections.


## 0.30.0: sales pipeline, complaints and service, follow-ups

* **Broker Opportunity** (`BOPP-`). A prospect moving through Lead, Contacted, Needs Analysed, Quoting, Proposal Sent, Negotiation, Won or Lost. The win chance follows the stage unless you type your own (Won is always 100, Lost 0). It works out the expected commission and the weighted premium and commission, to the kobo. Lost needs a reason, Won gets its date, and a stage that expects a follow-up needs a next step date.
* **Broker Complaint** (`BCMP-`). Records who complained, how serious it is, who handles it and the dates it was received, acknowledged and resolved. The acknowledgement and resolution targets are **your firm's own** (Broker Settings, *Complaints and Service Targets*, default 2 and 10 days); they are not stated as a regulatory rule, so set them to what your regulator or policy requires. The clock stops on the resolve date. A complaint cannot be investigated before it is acknowledged, cannot be resolved without how and when, cannot be closed without a root cause and whether the complainant is satisfied, and an escalation needs the regulator's reference. An acknowledgement letter prints on the company's branding.
* **Broker Follow-up** (`BFUP-`). A dated task, optionally tied to a policy, claim, complaint or opportunity, with an Overdue, Due today, Upcoming or Done state.
* **Seven reports.** Pipeline Summary, Win and Loss Analysis, Stale Opportunities, Complaints Register, Complaints Ageing, Complaints Root Causes and Follow-ups Due; a workspace *Insurance - Sales and Service*; roles `Broker Sales Pipeline User/Manager` and `Broker Complaints And Service User/Manager`; two new hub sections.
* **Tests.** 313 unit tests and four real-database tests (`tests_integration/test_new_records.py`).

Known limits, unchanged: late-payment interest is not computed, return premiums are not netted in remittance, the regulator's own return layout is not built in, and only NIIRA 2025 sections 39 to 62 were read. The older `tests_integration/test_live.py` fails on a duplicate Account Code when seeding the standard chart in the ERP 2.106.37 environment; that failure was there before this release.

# Moving from your old system

There are two routes. Use the first unless you are coming from the old broker app this was redesigned from.

## Route 1: the standard import (any system)

You do not need your old system to match anything. Put your data into the standard workbook; the importer understands many common
heading names (for example "Policy No", "Assured", "Underwriter", "Inception", "Expiry"), so most exports can be pasted in as they are.

1. Write the blank workbook: `python -m broker.migration.run template broker_import.xlsx`. It has a Read Me sheet and one sheet each for
   **Parties, Policies, Risk Items, Claims, Opening Balances**, with a worked example row on each (delete it).
2. Paste your data under the headings. Columns marked * are required; leave out any you do not have. Dates are day/month/year.
   A policy names its insured and insurer by name or by the Reference you gave them on the Parties sheet. A policy can list up to three
   insurers with their shares (which must total 100%). A second insurer with no commission of its own uses the first one's rate.
3. Check it without saving anything: `python -m broker.migration.run load broker_import.xlsx --dry-run` (run from the Velora workspace
   folder; add `--site NAME` or `--company ID` as for other Velora commands). Every problem is listed with its sheet and row.
4. Load it: the same command without `--dry-run`. If any row has a problem, nothing loads, unless you add `--partial` to load the good
   rows and get the rest listed. Running the same file again is safe: whatever is already there is skipped, never duplicated.

What you get: parties (with their ERP customer or supplier records made for you, and **KYC set to Pending** so the KYC Register shows who
still needs a review), classes of business (made if missing), policies with their insurers and risk items, claims, and a **draft**
Opening Balance Entry for a person to approve.

What is not copied: old Debit Notes, Credit Notes and the old accounting entries. Posting them again would count the same money twice.
Money still owed at cut-over goes on the Opening Balances sheet (positive: the party owes you, such as an insured with unpaid premium;
negative: you owe the party, such as premium due to an insurer). Policies loaded this way are treated as already billed, so they do not
appear on the Cover Without Premium report. Old claims are kept as a record of what happened and are not re-judged against cover rules.

After loading, check: the Opening Balance Entry totals against your old trial balance, the count of policies and claims against your old
registers, and the Outstanding Premium and Premium Control reports against what your finance team expects.

## Route 2: from the old broker app's own export

The older converter is still here for the app this one replaces.

## What moves, and what does not
Moves: classes of business, insureds, insurers, co-brokers, cedants, reinsurers, and **opening balances by party**.
Does not move: old Debit Notes, Credit Notes, Return Premiums and their accounting entries. Posting them again would count the
same money twice in the new books. Keep the old system, or a full export of it, as the archive; the new books open with balances.

## Steps
1. In the old system export these as JSON lists: Customer, Supplier, Insurance Class, Reinsurer, Cedant, and a party-level
   balance list (`party_type`, `party`, `account`, `debit`, `credit`) as at the cut-over date.
2. Save them as `customers.json`, `suppliers.json`, `insurance_classes.json`, `reinsurers.json`, `cedants.json`, `balances.json`.
3. Write a small config file (see `examples/migration_config.json`): the control accounts and groups to use, which old supplier
   groups are insurers and co-brokers, the cut-over date, and a map from old account names to new account names.
4. Run `python -m broker.migration.old_app <exports folder> <output folder> <config>`.
5. Load the files in order with `velora import-data`, using `--dry-run` first: Customer, Supplier, Insurance Class, Insurance
   Party, then Opening Balance Entry. The opening entry needs independent approval before it posts.
6. Check: the new Premium Control and statements agree with the old balances by party.

The converter refuses to guess: an old account with no mapping, or opening balances that do not balance, stop the run.
The field names it reads are those of the old app's standard export; check them against a real export before relying on it.

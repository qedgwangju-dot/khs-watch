# Policy Watch Source Contract

The seven existing policy delivery lanes share a fresh-source preflight. The
two independent Medicare collectors retain their source-specific official
document validators and remote receipt/claim ledgers, and share the presentation
floor immediately before sending. Bot identities, recipients, and cadence do not
change.

## Delivery Contract

1. Capture candidates before legacy template and presentation filters.
2. Resolve an aggregator to the publisher; never treat an RSS headline as the
   body. Fetch the actual document again, recording URL, response, timestamp,
   immutable bytes and SHA-256 in the run artifact.
3. Isolate article content, complete paragraphs, lists and company/rate table
   rows. Fetch linked PDF annexes; hold unsupported attachments rather than
   claiming they were checked.
4. Build title, operative core, scope, conditions/exceptions and timeline from
   source blocks. Keep publication, adoption, effective and compliance language
   attached to the source's own dates. Relative deadlines stay relative.
5. Translate complete blocks with numeric, percentage, protected-date and
   conditional-language checks. Reflow complete Korean sentences without
   truncating them. Unspecified fields are explicitly unknown, not inferred.
6. Bind the rendered body to its manifest. After the final HTML/FX formatter,
   require every selected fact and source URL still to be present.
7. Commit delivered facts only after validated Telegram acknowledgments. Freeze
   partial bundles and their parts across retries; newer candidates cannot
   change the already partially delivered bundle.

## Deduplication And Recovery

- The existing event-family detectors and their ledgers remain in place.
- A persistent cross-lane ledger additionally compares normalized material
  source units, independent of publisher URL, title wording or retrieval time.
- Added conditions, exceptions, numbers and legal stages are not automatically
  suppressed merely because the issuer or topic is the same.
- A duplicate of an unacknowledged peer remains pending until actual delivery.
- State persistence merges record keys, not nested lists of message IDs, parts
  or contracts. Each delivery snapshot stays atomic; a completed receipt cannot
  regress to a partial retry, and the first confirmed event receipt is retained.
- Source failure, translation failure, unsupported long documents, missing
  annexes and budget deferral remain recorded as pending, not sent or no news.
- Corrupt history and missing/modified preflight manifests block sending.
- HTTP 200 access-request pages are not documents. The collector records the
  rejected response and may read the separately published official GovInfo copy.
- Date normalization only treats month names as numbers in numeric dates;
  the permission verb `may` is never converted to May (5).
- Reviewed recovery profiles in `khs_policy_recovered_document_facts.json`
  reuse the same original-source and delivery validators. Material-section
  hashes and company/rate pairs must match a freshly fetched original. A changed
  condition is held for review, not silently summarized with an old profile.
- Reviewed non-market exclusions are separate from retrieval/translation
  failures. They apply only when both URL and freshly parsed content match;
  changed content is re-evaluated. Recovery profiles with material hashes use
  the original policy content, not Korean copyediting, as delivery identity.

## Operational Evidence

`out/khs_policy_source_contract.json` records selected contracts, withheld
reasons and duplicates. `out/policy_contract_evidence/` contains fresh sources.
`data/khs_policy_source_contract_state.json` persists delivered, pending and
partial-bundle state using the existing serialized runtime and state merge.

Run the offline suite:

```powershell
python -m unittest tests.test_khs_policy_source_contract
python scripts/khs_cms_ma_star_watch.py --self-test
python scripts/khs_medicare_biosimilar_bill_watch.py --self-test
```

## Boundaries

This is a bounded extractive parser and translation gate, not a proof of legal
interpretation or a guarantee of every future document's completeness. Long or
unsupported documents are held with a reason. The shared deduper establishes
matching material source content; paraphrased or cross-language reports may
still require the existing event-specific detectors or further review. A
successful build is not a Telegram receipt, and a dry run consumes no delivered
event history.

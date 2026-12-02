# Device enrollment ledger

The support depot registers sample assets and records inspection notes from its
fixture stations. Asset identifiers and inspection identifiers are independent.
Station notes record what a fixture reported. A note does not authorize a device
for service. The command works with a local JSON ledger and performs no hardware
or network calls.

Run with Python 3.

```sh
python3 ledger.py --ledger demo.json register examples/scan-unit.json
python3 ledger.py --ledger demo.json inspect examples/check-a12.json
python3 ledger.py --ledger demo.json show SIM-A12
```

An exact retry of registration or inspection can be read back under the original
identifier. Submitting different content with the same identifier is rejected.
Additional stations can provide their own synthetic JSON observations. The
project has no external dependencies.

## Quality-stop simulation (`qstop/`)

A second, self-contained event-sourced simulation answers the assembly-quarantine
scenario. Every state change is an append-only *simulated observation event*;
nothing performs hardware or network calls. Two authorities are separated by
construction:

- the inspection side (监督岗) owns the enrollment ledger, the virtual hardware
  item and its quality-stop function, registered assembly facts (pairings),
  self-check observations, bench component tests, and isolation conclusions;
- the warehouse side owns cells, seals, orders, and issue/substitute receipts.
  It can only consume an isolation conclusion and can never name a faulty part
  from a stock card on its own.

The fault-suspect boundary is derived solely from registered assembly facts and
repeatedly observed real pairings. Without a separate component-test conclusion
on a disassembled part, every part in the boundary remains a candidate only.
Issued assemblies freeze the pairing snapshot at issue time; later local
retests never rewrite it.

Two regimes run as parallel event streams forked from the same prefix:

- `SealWhole` (制度 A): seal the stop batches whole, preserve the untouched
  original chain, suspend the factory-return pressure order;
- `LocalRetest` (制度 B): freeze candidates, swap in control part M under the
  same conditions, release bases exonerated by the controlled comparison, and
  fulfill the outstanding base rush order.

```sh
python3 -m qstop.run                 # full Chinese narrative report
python3 -m qstop.run --json out.json # export all event streams
python3 -m unittest qstop.test_qstop -v
```


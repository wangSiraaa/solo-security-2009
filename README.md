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

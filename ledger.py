#!/usr/bin/env python3
"""Maintain a local inventory of demonstration peripherals and inspection notes."""
import argparse
import json
from pathlib import Path


def empty_ledger():
    return {"units": {}, "inspections": {}}


def load_ledger(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else empty_ledger()


def save_ledger(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary_path.replace(path)


def load_record(path):
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict):
        raise ValueError("record must be a JSON object")
    return record


def require_fields(record, fields):
    absent = [field for field in fields if not isinstance(record.get(field), str) or not record[field].strip()]
    if absent:
        raise ValueError("missing string fields: " + ", ".join(absent))


def register(ledger, record):
    require_fields(record, ("asset_id", "model", "campus"))
    identifier = record["asset_id"]
    original = ledger["units"].get(identifier)
    if original is not None and original != record:
        raise ValueError("asset identifier already refers to another record")
    ledger["units"][identifier] = record
    return record


def record_inspection(ledger, record):
    require_fields(record, ("inspection_id", "asset_id", "station", "result"))
    if record["asset_id"] not in ledger["units"]:
        raise ValueError("inspect a registered asset")
    identifier = record["inspection_id"]
    original = ledger["inspections"].get(identifier)
    if original is not None and original != record:
        raise ValueError("inspection identifier already refers to another record")
    ledger["inspections"][identifier] = record
    return record


def show(ledger, identifier):
    if identifier not in ledger["units"]:
        raise ValueError("asset not found")
    inspections = [row for row in ledger["inspections"].values() if row["asset_id"] == identifier]
    return {"asset": ledger["units"][identifier], "inspections": inspections}


def main():
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--ledger", type=Path, default=Path("inventory.json"))
    actions = command.add_subparsers(dest="action", required=True)
    for name in ("register", "inspect"):
        actions.add_parser(name).add_argument("record", type=Path)
    actions.add_parser("show").add_argument("asset_id")
    arguments = command.parse_args()
    try:
        ledger = load_ledger(arguments.ledger)
        if arguments.action == "register":
            response = register(ledger, load_record(arguments.record))
        elif arguments.action == "inspect":
            response = record_inspection(ledger, load_record(arguments.record))
        else:
            response = show(ledger, arguments.asset_id)
        if arguments.action != "show":
            save_ledger(arguments.ledger, ledger)
    except (OSError, ValueError) as error:
        command.error(str(error))
    print(json.dumps(response, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

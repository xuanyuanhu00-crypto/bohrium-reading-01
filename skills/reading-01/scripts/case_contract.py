"""Read case declarations, fill known result fields and check the final JSON."""

import argparse
import json
from pathlib import Path


CORE = {
    "case_id": None, "status": "string", "status_reason": "string",
    "sources": "array", "uncertainty": "array", "not_reported": "array",
    "change_records": "array",
}
PARSED_FIELDS = {"document", "sections", "tables", "blocks", "evidence"}
SUCCESS = {"success", "succeeded", "completed", "ok"}
TYPES = {
    "array": (list,), "object": (dict,), "string": (str,),
    "boolean": (bool,), "integer": (int,), "number": (int, float), "null": (type(None),),
}


def load(path):
    with Path(path).open(encoding="utf-8-sig") as handle:
        return json.load(handle, parse_constant=reject_constant)


def reject_constant(value):
    raise ValueError(f"Invalid JSON numeric literal: {value}")


def contract_parts(case):
    contract = case.get("output_contract", case.get("outputContract"))
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict) and (
            contract.get("type") == "object" or set(contract) <= {
                "properties", "required", "additionalProperties", "$schema", "description", "title"}
        ):
            declared = contract["properties"]
            required = contract.get("required", [] if contract.get("type") == "object" else list(declared))
            if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
                raise ValueError("output_contract.required must contain field names")
            if set(required) - (declared.keys() | CORE.keys()):
                raise ValueError("output_contract.required refers to undeclared fields")
            return declared, set(required), contract.get("additionalProperties") is False
        return contract, set(contract), False
    if isinstance(contract, list):
        result = {}
        for item in contract:
            name = item.get("name", item.get("field")) if isinstance(item, dict) else item
            if not isinstance(name, str) or not name or name in result:
                raise ValueError(f"Invalid or duplicated output field: {name!r}")
            result[name] = item if isinstance(item, dict) else None
        return result, set(result), False
    raise ValueError("output_contract must declare named fields")


def fields(case):
    return contract_parts(case)[0]


def matches(value, spec):
    if spec is None:
        return True
    if not isinstance(spec, dict):
        spec = {"type": spec}
    rule = spec.get("type")
    if rule is not None:
        names = rule if isinstance(rule, list) else [rule]
        unknown = [name for name in names if name not in TYPES]
        if unknown:
            raise ValueError("Unknown declared type: " + ", ".join(map(str, unknown)))
        types = tuple(TYPES[name] for name in names)
        types = tuple(item for group in types for item in group)
        if type(value) not in types:
            return False
    if "enum" in spec and not any(
        type(value) is type(option) and value == option for option in spec["enum"]
    ):
        return False
    if "required" in spec:
        if not isinstance(value, dict) or any(name not in value for name in spec["required"]):
            return False
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        if spec.get("additionalProperties") is False and value.keys() - properties.keys():
            return False
        for name, nested in properties.items():
            if name in value and not matches(value[name], nested):
                return False
    if isinstance(value, list):
        if "items" in spec and any(not matches(item, spec["items"]) for item in value):
            return False
        if len(value) < spec.get("minItems", 0) or len(value) > spec.get("maxItems", len(value)):
            return False
    if isinstance(value, str) and not (spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", len(value))):
        return False
    if type(value) in (int, float):
        if value < spec.get("minimum", value) or value > spec.get("maximum", value):
            return False
    return True


def declared_shape(value, spec):
    """Project parser-owned objects when the case declares a closed shape."""
    if not isinstance(spec, dict):
        return value
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        return {name: declared_shape(child, properties.get(name)) for name, child in value.items()
                if spec.get("additionalProperties") is not False or name in properties}
    if isinstance(value, list) and "items" in spec:
        return [declared_shape(item, spec["items"]) for item in value]
    return value


def backed_fields(result):
    """Return the answer fields carrying usable original-source coordinates."""
    backed = set()
    sources = result.get("sources")
    if not isinstance(sources, list):
        return backed
    for source in sources:
        if not isinstance(source, dict):
            continue
        field, page, quote, box = (source.get(key) for key in ("field", "page", "quote", "bbox"))
        if (isinstance(field, str) and type(page) is int and page > 0 and isinstance(quote, str) and quote.strip()
                and isinstance(box, list) and len(box) == 4 and all(type(n) in (int, float) for n in box)
                and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
            backed.add(field)
    return backed


def align_status(status, spec):
    if matches(status, spec):
        return status
    options = {
        "success": ("succeeded", "completed", "ok"),
        "partial": ("partially_completed", "partial_completion", "unable_to_determine", "cannot_judge", "failed", "failure", "error"),
        "failed": ("failure", "error", "unable_to_determine", "cannot_judge"),
        "cannot_judge": ("unable_to_determine", "failed"),
    }
    return next((candidate for candidate in options.get(status, ()) if matches(candidate, spec)), status)


def complete(case, result, supplied=None):
    declared, required, closed = contract_parts(case)
    values = supplied or {}
    unknown = values.keys() - declared.keys()
    if unknown:
        raise ValueError("Unrecognized case fields: " + ", ".join(sorted(unknown)))
    backed = backed_fields(result)
    filled = dict(result)
    filled.update({name: value for name, value in values.items() if name not in CORE})
    pending = []
    for name, spec in declared.items():
        if name in CORE:
            continue
        available = name in filled
        value = filled.get(name)
        if name in PARSED_FIELDS and name not in values:
            value = declared_shape(value, spec)
        supported = name in backed or name in PARSED_FIELDS and name not in values
        if available and matches(value, spec) and (value is None or supported):
            filled[name] = value
            if value is None and name in required:
                pending.append(name)
            continue
        filled.pop(name, None)
        if available or name in required:
            pending.append(name)
            if matches(None, spec):
                filled[name] = None
    original = filled["status"]
    if pending:
        names = ", ".join(pending)
        reason = f"案例字段待补、类型不符或缺少绑定证据：{names}"
        filled["uncertainty"].append({"fields": pending, "reason": reason})
        filled["status_reason"] = "。".join(filter(None, (filled["status_reason"], reason)))
        if original in SUCCESS:
            filled["status"] = "partial"
    filled["status"] = align_status(filled["status"], declared.get("status"))
    if filled["status"] != original:
        filled["change_records"].append({"field": "status", "from": original, "to": filled["status"],
                                         "reason": "按案例字段完整性和声明状态调整"})
    priority = ("case_id", "status", "status_reason", *(name for name in declared if name not in CORE), *CORE)
    keys = priority if closed else (*priority, *filled)
    return {name: filled[name] for name in dict.fromkeys(keys) if name in filled}


def validate(case, result, *, allow_partial=False):
    expected = case["case_id"]
    errors = []
    if result.get("case_id") != expected:
        errors.append("case_id differs from input")
    declared, required, closed = contract_parts(case)
    known = CORE.keys() | declared.keys()
    if closed:
        errors.extend(f"unexpected field: {name}" for name in sorted(result.keys() - known))
    backed = backed_fields(result)
    unresolved = set()
    uncertainty = result.get("uncertainty")
    status = result.get("status")
    successful = isinstance(status, str) and status in SUCCESS
    if allow_partial and isinstance(status, str) and not successful and isinstance(uncertainty, list):
        for record in uncertainty:
            if isinstance(record, dict) and isinstance(record.get("fields"), list) and record.get("reason"):
                unresolved.update(name for name in record["fields"] if isinstance(name, str))
    for name in sorted(known):
        if name not in result:
            if name in CORE or name in required and name not in unresolved:
                errors.append(f"missing field: {name}")
        elif not matches(result[name], CORE.get(name)) or not matches(result[name], declared.get(name)):
            errors.append(f"field value does not match the declared type or enum: {name}")
        elif name in required and name not in CORE and result[name] is None and successful:
            errors.append(f"successful result has an unanswered field: {name}")
        elif (name not in CORE and name not in PARSED_FIELDS and result[name] is not None and name not in backed):
            errors.append(f"field has no original-source evidence: {name}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--allow-partial", action="store_true", help="allow required fields explicitly listed as unresolved")
    args = parser.parse_args()
    try:
        errors = validate(load(args.case), load(args.result), allow_partial=args.allow_partial)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, f"Cannot read case or result: {error}\n")
    if errors:
        parser.exit(1, "\n".join(errors) + "\n")
    print("Case ID, field names, declared types and enums checked.")


if __name__ == "__main__":
    main()

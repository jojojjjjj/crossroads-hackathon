"""Validate and freeze a minimal experiment design for one selected adaptation."""

from copy import deepcopy

from records import fingerprint


CONTEXT_FIELDS = ("task_ref", "candidate_ref", "selection_ref", "adaptation_ref",
                  "view_id", "target", "hard_constraints")
MEASUREMENT_FIELDS = ("field", "unit", "scope")
PROTOCOL_SECTIONS = ("inputs", "components", "arms", "comparison", "metrics",
                     "failure_protocol", "constraint_checks", "steps", "decision", "scope")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be nonempty text")
    return value


def _fields(value, label, *, text=(), required=(), optional=()):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    expected = set(text) | set(required)
    missing = sorted(expected - value.keys())
    extra = sorted(value.keys() - expected - set(optional), key=str)
    if missing or extra:
        raise ValueError(f"{label} has missing fields {missing} or unexpected fields {extra}")
    for field in text:
        _text(value[field], f"{label}.{field}")


def _array(value, label, *, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError(f"{label} must be {'a nonempty' if nonempty else 'an'} array")
    return value


def _index(rows, label, *, key="id", nonempty=False):
    indexed = {}
    for row in _array(rows, label, nonempty=nonempty):
        ident = _text(row.get(key) if isinstance(row, dict) else None, f"{label}.{key}")
        if ident in indexed:
            raise ValueError(f"Duplicate {label} identifier: {ident}")
        indexed[ident] = row
    return indexed


def _ids(values, available, label):
    ids = [_text(value, label) for value in _array(values, label)]
    if len(set(ids)) != len(ids) or set(ids) - available.keys():
        raise ValueError(f"{label} must identify distinct declared entries")
    return set(ids)


def _resources(inventory, requirements):
    available = _index(inventory, "resources")
    for resource in available.values():
        _fields(resource, "resource", text=("id", "description", "availability", "basis"))
        if resource["availability"] not in ("available", "unknown", "unavailable"):
            raise ValueError(f"Unsupported availability for resource {resource['id']}")

    return {ident: available[ident] for ident in requirements if ident in available}


def _resource_gaps(resources, requirements):
    gaps = []
    for ident, need in requirements.items():
        _fields(need, "requirement", text=("resource_id", "use"), optional=("question",))
        status = resources.get(ident, {}).get("availability", "unknown")
        if status != "available":
            gaps.append({"resource_id": ident, "availability": status, "use": need["use"],
                         "question": _text(need.get("question"), f"requirement {ident}.question")})
        elif "question" in need:
            _text(need["question"], f"requirement {ident}.question")
    return gaps


def _check_comparison(comparison, arm_components, components):
    _fields(comparison, "comparison",
            text=("baseline_arm_id", "treatment_arm_id", "controls", "available_information", "sampling"),
            optional=("combination",))
    baseline = comparison["baseline_arm_id"]
    treatment = comparison["treatment_arm_id"]
    if baseline == treatment or arm_components.get(baseline) != set():
        raise ValueError("comparison requires a declared baseline arm without the proposed changes")
    if not components or arm_components.get(treatment) != set(components):
        raise ValueError("comparison requires a treatment arm with the proposed changes")
    combination = comparison.get("combination")
    if "combination" not in comparison:
        if len(components) > 1:
            raise ValueError("A combination requires component contrasts or a joint-effect interpretation")
        return
    _fields(combination, "combination", text=("interpretation",), required=("isolations",))
    for isolation in _array(combination["isolations"], "combination.isolations"):
        _fields(isolation, "isolation", text=("from_arm_id", "to_arm_id", "effect"))
        before = arm_components.get(isolation["from_arm_id"])
        after = arm_components.get(isolation["to_arm_id"])
        if before is None or after is None or len(before ^ after) != 1:
            raise ValueError("Each component isolation must compare declared arms differing by one component")


def _check_constraints(checks, constraints, metrics):
    by_id = _index(checks, "constraint_checks", key="constraint_id")
    if by_id.keys() != {item["id"] for item in constraints}:
        raise ValueError("constraint_checks must cover every frozen hard constraint")
    for constraint in constraints:
        check = by_id[constraint["id"]]
        _fields(check, "constraint check", text=("constraint_id", "guard"),
                optional=("metric_id", "verification_limit"))
        bound = constraint.get("measurement")
        if "verification_limit" in check:
            _text(check["verification_limit"], "constraint check.verification_limit")
        if "metric_id" in check:
            metric = metrics.get(_text(check["metric_id"], "constraint check.metric_id"))
            if metric is None:
                raise ValueError(f"Unknown metric for constraint {constraint['id']}")
            if bound and any(metric[key] != bound[key] for key in MEASUREMENT_FIELDS):
                raise ValueError(f"Metric field, unit and scope must match constraint {constraint['id']}")
        elif bound and "verification_limit" not in check:
            raise ValueError(f"Constraint {constraint['id']} needs a matching metric or an explicit verification limit")


def _check_protocol(draft, requirements, constraints):
    for item in _index(draft.get("inputs", []), "inputs", nonempty="inputs" in draft).values():
        _fields(item, "input", text=("id", "resource_id", "selection", "mechanism"))
        if item["resource_id"] not in requirements:
            raise ValueError(f"Input {item['id']} lacks a resource requirement")

    components = _index(draft.get("components", []), "components", nonempty="components" in draft)
    for component in components.values():
        _fields(component, "component", text=("id", "change"))

    arms = _index(draft.get("arms", []), "arms", nonempty="arms" in draft)
    arm_components = {}
    for ident, arm in arms.items():
        _fields(arm, "arm", text=("id", "procedure"), required=("component_ids",))
        arm_components[ident] = _ids(arm["component_ids"], components, f"arm {ident}.component_ids")
    if "comparison" in draft:
        _check_comparison(draft["comparison"], arm_components, components)

    metrics = _index(draft.get("metrics", []), "metrics", nonempty="metrics" in draft)
    for metric in metrics.values():
        _fields(metric, "metric", text=("id", *MEASUREMENT_FIELDS, "calculation", "start", "end"))
    if "constraint_checks" in draft:
        _check_constraints(draft["constraint_checks"], constraints, metrics)
    if "failure_protocol" in draft:
        _fields(draft["failure_protocol"], "failure_protocol", text=("log", "accounting"))

    for step in _index(draft.get("steps", []), "steps", nonempty="steps" in draft).values():
        _fields(step, "step", text=("id", "action"), required=("resource_ids", "outputs"))
        _ids(step["resource_ids"], requirements, f"step {step['id']}.resource_ids")
        for output in _array(step["outputs"], f"step {step['id']}.outputs", nonempty=True):
            _text(output, f"step {step['id']}.output")

    if "decision" in draft:
        decision = draft["decision"]
        _fields(decision, "decision", text=("primary_metric_id", "basis", "continue", "adjust",
                                            "stop", "insufficient_evidence"))
        if decision["primary_metric_id"] not in metrics:
            raise ValueError("The primary decision metric must be defined in metrics")
    if "scope" in draft:
        _fields(draft["scope"], "scope", text=("reduced", "retained", "limits"))
    for assumption in _array(draft.get("assumptions", []), "assumptions"):
        _text(assumption, "assumption")


def _ready_adaptation(stage1, selection, adaptation, current_view_id):
    from transfer_adaptation import validate_adaptation

    checked = validate_adaptation(stage1, selection, adaptation, current_view_id=current_view_id)
    if checked["status"] != "ready_for_design":
        raise ValueError(f"Experiment design requires a ready_for_design adaptation, got {checked['status']}")
    return checked


def _experiment_ref(ident, previous_ref):
    revision = 1
    if previous_ref is not None:
        _fields(previous_ref, "previous_experiment_ref", text=("id", "fingerprint"), required=("revision",))
        previous_revision = previous_ref["revision"]
        digest = previous_ref["fingerprint"]
        if (previous_ref["id"] != ident or type(previous_revision) is not int or previous_revision < 1
                or len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest)):
            raise ValueError("Previous experiment reference must identify a revision for this adaptation")
        revision = previous_revision + 1
    return {"id": ident, "revision": revision}


def _build(adaptation, inventory, draft, previous_ref):
    _fields(draft, "experiment protocol", text=("hypothesis_id",), required=("requirements",),
            optional=(*PROTOCOL_SECTIONS, "assumptions"))
    hypothesis = next((item for item in adaptation["hypotheses"] if item["id"] == draft["hypothesis_id"]), None)
    if hypothesis is None or hypothesis["priority"] != "critical" or hypothesis["status"] != "untested":
        raise ValueError("Experiment design must reference one critical untested adaptation hypothesis")
    linked = {ident for row in [*adaptation["mappings"], *adaptation["joint_checks"]] for ident in row["hypothesis_ids"]}
    if hypothesis["id"] not in linked:
        raise ValueError("The chosen hypothesis must be linked to the adaptation by a mapping or joint check")

    requirements = _index(draft["requirements"], "requirements", key="resource_id", nonempty=True)
    resources = _resources(inventory, requirements)
    gaps = _resource_gaps(resources, requirements)
    missing = [section for section in PROTOCOL_SECTIONS if section not in draft]
    if missing and not gaps:
        raise ValueError(f"A handoff requires protocol sections: {', '.join(missing)}")
    _check_protocol(draft, requirements, adaptation["hard_constraints"])

    ident = f"experiment-{adaptation['adaptation_ref']['fingerprint']}"
    ref = _experiment_ref(ident, previous_ref)
    record = deepcopy({
        **{key: adaptation[key] for key in CONTEXT_FIELDS},
        "schema_version": 1,
        "kind": "experiment_design",
        "status": "draft" if gaps else "ready_for_handoff",
        "execution_status": "not_run",
        "hypothesis": hypothesis,
        "resources": list(resources.values()),
        "resource_gaps": gaps,
        "missing_sections": missing,
        "protocol": draft,
        "previous_experiment_ref": previous_ref,
        "experiment_ref": ref,
    })
    record["experiment_ref"]["fingerprint"] = fingerprint(record)
    return record


def _validate(adaptation, plan, current_resources=None):
    if not isinstance(plan, dict) or plan.get("adaptation_ref") != adaptation["adaptation_ref"]:
        raise ValueError("Experiment plan does not match the current adaptation revision")
    expected = _build(adaptation, plan.get("resources"), plan.get("protocol"), plan.get("previous_experiment_ref"))
    if fingerprint(expected) != fingerprint(plan):
        raise ValueError("Experiment plan content or revision does not match its validated design")
    if current_resources is not None:
        requirements = _index(expected["protocol"]["requirements"], "requirements", key="resource_id")
        resources = _resources(current_resources, requirements)
        if list(resources.values()) != expected["resources"]:
            raise ValueError("Experiment resources changed since this plan revision. Revise the plan before reuse.")
    return expected


def build_experiment_plan(stage1, selection, adaptation, resources, draft, *, previous=None, current_view_id=None):
    """Build a handoff or resource-blocked draft, using the exact C2 adaptation revision."""
    checked = _ready_adaptation(stage1, selection, adaptation, current_view_id)
    previous_ref = _validate(checked, previous)["experiment_ref"] if previous is not None else None
    plan = _build(checked, resources, draft, previous_ref)
    if previous is not None and plan["protocol"] == previous["protocol"] and plan["resources"] == previous["resources"]:
        return deepcopy(previous)
    return plan


def validate_experiment_plan(stage1, selection, adaptation, plan, *, current_view_id=None, current_resources=None):
    """Return the saved design if its content, current adaptation and optional inventory agree."""
    checked = _ready_adaptation(stage1, selection, adaptation, current_view_id)
    return _validate(checked, plan, current_resources)

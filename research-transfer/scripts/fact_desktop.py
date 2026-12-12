"""Plan desktop roles and reconcile fresh-context receipts from local Codex session logs.

The desktop scheduler consumes a sealed assignment and records its creation receipt.
The local verifier never launches a desktop conversation or provider request.
"""

from datetime import datetime
import json
from pathlib import Path
import re
import shlex

from fact_attempts import FINISHED, finish_attempt, get_attempt, request_attempt, token_counts
from fact_ledger import head, read_revision, utc_now
from fact_review import review_inputs, slot_premises
from fact_validation import digest_text, label, require
from records import fingerprint, strict_loads
from sources import digest


CONTEXT_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
MODEL = re.compile(r"gpt-\d+(?:\.\d+)?-(luna|sol|terra|astra)(?:-[a-z0-9]+)*")
REVIEW_ROLES = {"full_audit", "blind_numeric", "judge", "patch", "patch_reverify"}


def model_family(model):
    match = MODEL.fullmatch(model)
    require(match is not None, "Unknown desktop model family: " + model)
    return match[1]


def data_file(value, root):
    path = Path(value)
    require(path.is_absolute() and not path.is_symlink() and path.resolve().is_relative_to(root),
            "Assignment path is outside the authorized context: " + value)
    return path.resolve()


def register_plan(db, specification, *, retry_of=None):
    plan = dict(specification)
    role, paper_id, revision_id = (plan[key] for key in ("role", "paper_id", "revision_id"))
    root = Path(plan["context_root"]).resolve()
    require(root.is_dir() and label(plan.get("instructions")) and label(plan.get("effort")),
            "Desktop plan requires a context, prompt, and model effort")
    model_family(plan["model"])
    files = {}
    for name, sha in plan["files"].items():
        path = data_file(name, root)
        require(digest_text(sha) and digest(path.read_bytes()) == sha, "Desktop input has changed: " + str(path))
        files[str(path)] = sha
    skill = data_file(plan["skill"], root)
    require(skill.name == "SKILL.md" and str(skill) in files, "Lock the assigned Skill file")
    plan.update(context_root=str(root), files=files, skill=str(skill))
    if role in REVIEW_ROLES:
        revision = read_revision(db, revision_id)
        require(revision.paper_id == paper_id and plan["scope"] and all(
            key in revision.items and value == review_inputs(revision, key) for key, value in plan["scope"].items()),
            "Review assignment does not match its locked item scope")
        patch_scope = set(revision.validation.get("patch_changed_items", []))
        for item in plan["scope"]:
            writer = revision.validation.get("patch_writer" if item in patch_scope else "draft_writer")
            if role != "patch":
                require(writer and model_family(plan["model"]) != writer["model_family"],
                        "Desktop reviewer must be heterogeneous to its verified writer")
        if role == "blind_numeric":
            slots = {item: slot_premises(revision.validation, item) for item in plan["scope"]}
            require(all(slots.values()) and plan.get("slot_premises") == slots, "Blind assignment does not match S2 slots")
    elif role in ("s1", "s1_base", "s1_evidence", "s1_table"):
        checkpoint = head(db, paper_id)
        require(revision_id is None and checkpoint and plan.get("source_version_id") == checkpoint["source_version_id"],
                "S1 assignment must identify the current locked source")
    attempt_id = request_attempt(db, paper_id=paper_id, revision_id=revision_id, role=role,
                                 kind="desktop", inputs=plan, retry_of=retry_of)
    return assignment(get_attempt(db, attempt_id))


def assignment(attempt):
    plan = strict_loads(attempt["request_data"])
    root = Path(plan["context_root"])
    output = root / ".desktop-attempts" / attempt["attempt_id"] / "result.json"
    inputs = "\n".join(plan["files"])
    prompt = (f"Use $research-transfer in this fresh desktop conversation.\nRole: {attempt['role']}\n"
              f"Read {plan['skill']}. Use only these locked input files:\n{inputs}\n"
              f"{plan['instructions']}\nWrite the JSON result to {output}.")
    return {"attempt_id": attempt["attempt_id"], "role": attempt["role"], "model": plan["model"],
            "effort": plan["effort"], "prompt": prompt, "context_root": str(root),
            "output": str(output), "status": attempt["status"]}


def register_dispatch(db, *, attempt_id, context_id, created_new, preview):
    attempt = get_attempt(db, attempt_id)
    plan = assignment(attempt)
    require(isinstance(context_id, str) and CONTEXT_ID.fullmatch(context_id) and created_new is True
            and preview.strip() == plan["prompt"].strip(), "Desktop did not create a fresh context for the exact request")
    if attempt["context_id"] == context_id:
        return plan
    require(attempt["status"] == "pending" and not attempt["context_id"], "Desktop attempt already dispatched")
    require(not db.execute("SELECT 1 FROM attempt_ledger WHERE context_id=?", (context_id,)).fetchone(),
            "Desktop context cannot be reused")
    root = Path(plan["context_root"])
    output = data_file(plan["output"], root)
    require(not output.exists(), "Desktop result existed before this dispatch")
    output.parent.mkdir(parents=True, exist_ok=True)
    dispatch = {"prompt_sha256": digest(plan["prompt"].encode()), "registered_at": utc_now(), "created_new": True}
    db.execute("UPDATE attempt_ledger SET status='dispatched',context_id=?,receipt_data=? WHERE attempt_id=?",
               (context_id, json.dumps(dispatch, sort_keys=True), attempt_id))
    return assignment(get_attempt(db, attempt_id))


def command_reads(command, allowed):
    """Recognize only commands whose read paths are fully described by the log."""
    if isinstance(command, list):
        args = command
        if len(args) == 3 and args[0] in ("/bin/zsh", "/bin/bash", "/bin/sh") and args[1] in ("-c", "-lc"):
            return command_reads(args[2], allowed)
    else:
        if any(sign in command for sign in ("$", "`", ";", "|", "<", ">", "&", "\n", "*", "?")):
            raise ValueError("Unverifiable shell syntax")
        args = shlex.split(command)
    if args and args[0] in ("cat", "/bin/cat", "/usr/bin/cat"):
        paths = args[1:]
    elif len(args) == 4 and args[0] in ("sed", "/usr/bin/sed") and args[1] == "-n" and re.fullmatch(r"\d+(?:,\d+)?p", args[2]):
        paths = args[3:]
    elif args[:2] in (["wc", "-l"], ["/usr/bin/wc", "-l"]):
        paths = args[2:]
    else:
        raise ValueError("Unapproved shell command")
    require(paths and set(paths) <= allowed, "Read outside the assigned files")
    return set(paths)


def patch_writes(patch, output):
    lines = patch.splitlines()
    paths = [line for line in lines if line.startswith("*** ") and line not in ("*** Begin Patch", "*** End Patch")]
    require(lines and lines[0] == "*** Begin Patch" and lines[-1] == "*** End Patch"
            and paths and all(line in ("*** Add File: " + output, "*** Update File: " + output) for line in paths),
            "Patch writes outside the assigned result")


def inspect_tool(name, raw, allowed, output):
    """Return exact observed reads and whether the authorized result was written."""
    if name in ("functions.exec", "exec"):
        # Accept the exact single-tool adapter forms used by the scheduler, not arbitrary JS.
        for tool in ("exec_command", "view_image", "apply_patch"):
            pattern = r"\s*(?:text\(|image\()?await tools\." + tool + r"\((.*)\)(?:\))?\s*;?\s*"
            match = re.fullmatch(pattern, raw, flags=re.DOTALL)
            if match:
                return inspect_tool(tool, strict_loads(match[1]), allowed, output)
        raise ValueError("Unverifiable tool wrapper")
    if name in ("exec_command", "functions.exec_command"):
        args = strict_loads(raw) if isinstance(raw, str) else raw
        require(set(args) <= {"cmd", "workdir", "max_output_tokens", "yield_time_ms", "shell", "login"},
                "Unapproved command arguments")
        require(args.get("shell") in (None, "/bin/sh", "/bin/bash", "/bin/zsh") and not args.get("login"),
                "Unapproved shell startup")
        return command_reads(args["cmd"], allowed), False
    if name in ("view_image", "functions.view_image"):
        args = strict_loads(raw) if isinstance(raw, str) else raw
        require(set(args) == {"path"} and args["path"] in allowed, "Image outside the assigned files")
        return {args["path"]}, False
    if name in ("apply_patch", "functions.apply_patch"):
        patch_writes(raw, output)
        return set(), True
    raise ValueError("Unapproved tool: " + name)


def log_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def attest_log(log, attempt):
    plan = assignment(attempt)
    spec = strict_loads(attempt["request_data"])
    dispatch = strict_loads(attempt["receipt_data"])
    allowed = set(spec["files"])
    metadata, contexts, starts, ends, messages = [], [], [], [], []
    reads, errors = set(), set()
    wrote = False
    usage, cumulative = None, None
    lines = log.splitlines()
    for index, line in enumerate(lines):
        try:
            event = strict_loads(line)
        except json.JSONDecodeError:
            if index == len(lines) - 1:
                return None
            raise
        payload = event.get("payload", {})
        kind = payload.get("type")
        if event["type"] == "session_meta":
            metadata.append(payload)
        elif event["type"] == "turn_context":
            contexts.append(payload)
        elif event["type"] == "token_usage_record":
            usage = payload.get("turn_token_usage") or usage
        elif event["type"] == "response_item":
            if kind == "message" and payload.get("role") == "user":
                messages.append("".join(part.get("text", "") for part in payload.get("content", [])))
            if kind in ("function_call", "custom_tool_call"):
                name = ".".join(filter(None, (payload.get("namespace"), payload.get("name"))))
                try:
                    seen, written = inspect_tool(name, payload.get("arguments") or payload.get("input"),
                                                 allowed, plan["output"])
                    reads.update(seen)
                    wrote |= written
                except (ValueError, KeyError, TypeError) as problem:
                    errors.add(str(problem))
        elif event["type"] == "event_msg":
            if kind == "task_started":
                starts.append((event["timestamp"], payload))
            elif kind in ("task_complete", "turn_aborted"):
                ends.append((event["timestamp"], payload))
            elif kind == "token_count":
                cumulative = (payload.get("info") or {}).get("total_token_usage") or cumulative
            elif kind == "item_completed":
                item = payload.get("item", {})
                item_type = item.get("type")
                if item_type == "CommandExecution":
                    try:
                        reads.update(command_reads(item["command"], allowed))
                    except (ValueError, KeyError, TypeError) as problem:
                        errors.add(str(problem))
                elif item_type == "ImageView":
                    if item.get("path") in allowed:
                        reads.add(item["path"])
                    else:
                        errors.add("Image outside the assigned files")
                elif item_type in ("McpToolCall", "CollabAgentToolCall"):
                    errors.add("Unapproved MCP call or delegation")
    if not ends:
        return None
    if len(metadata) != 1 or any(metadata[0].get(k) for k in ("parent_thread_id", "forked_from_id")) or (
            metadata[0].get("id") != attempt["context_id"] or metadata[0].get("originator") != "Codex Desktop"
            or Path(metadata[0].get("cwd", "")).resolve() != Path(plan["context_root"])):
        errors.add("Unverified desktop origin or parent context")
    if len(contexts) != 1 or len(starts) != 1 or len(ends) != 1 or (contexts and starts and
            (not contexts[0].get("turn_id") or contexts[0]["turn_id"] != starts[0][1].get("turn_id"))):
        errors.add("Expected exactly one fresh turn")
    if any((ctx.get("model"), ctx.get("effort")) != (plan["model"], plan["effort"]) for ctx in contexts):
        errors.add("Observed model or effort differs from the dispatch")
    if (not dispatch["created_new"] or dispatch["prompt_sha256"] != digest(plan["prompt"].encode())
            or (messages and [v.strip() for v in messages] != [plan["prompt"].strip()])
            or spec["skill"] not in reads):
        errors.add("Unverified first prompt or missing Skill read")
    ended, last = ends[-1]
    if last["type"] != "task_complete":
        errors.add("Desktop turn ended without completion")
    if starts and (log_time(starts[0][0]) > log_time(ended)
                   or log_time(starts[0][0]) < log_time(attempt["requested_at"])):
        errors.add("Desktop timing does not match the dispatch")
    usage = usage or cumulative
    try:
        if token_counts(usage)["total_tokens"] is None:
            errors.add("Missing token usage")
    except ValueError as problem:
        errors.add(str(problem))
        usage = None

    root = Path(plan["context_root"])
    output_hash, output_entries, raw_sha = None, [], None
    try:
        for name, sha in spec["files"].items():
            require(digest(data_file(name, root).read_bytes()) == sha, "Desktop modified a locked input")
        require(wrote, "No recorded write to the assigned result")
        raw = data_file(plan["output"], root).read_bytes()
        output = strict_loads(raw)
        output_hash = fingerprint(output)
        raw_sha = digest(raw)
        if isinstance(output, list):
            output_entries = [fingerprint(entry) for entry in output]
    except (OSError, ValueError, TypeError) as problem:
        errors.add(str(problem))
    receipt = {"role": attempt["role"], "attempt_id": attempt["attempt_id"], "context_id": attempt["context_id"],
               "model": plan["model"], "model_family": model_family(plan["model"]),
               "started_at": starts[0][0] if starts else None, "ended_at": ended,
               "wall_ms": last.get("duration_ms"),
               "output_sha256": output_hash, "output_entries": output_entries, "output_bytes_sha256": raw_sha,
               "input_sha256": attempt["input_digest"], "problems": sorted(errors)}
    status = "failed" if last["type"] != "task_complete" else "rejected" if errors else "verified"
    return status, receipt, usage


def reconcile(db, attempt_id, sessions=None):
    attempt = get_attempt(db, attempt_id)
    if attempt["status"] in FINISHED:
        return {"status": attempt["status"], **strict_loads(attempt["receipt_data"])}
    require(attempt["status"] == "dispatched", "Register desktop dispatch before reconciliation")
    root = (Path(sessions) if sessions else Path.home() / ".codex" / "sessions").resolve()
    logs = list(root.glob("*/*/*/*" + attempt["context_id"] + ".jsonl"))
    if not logs:
        return {"status": "pending_reconciliation"}
    require(len(logs) == 1 and not logs[0].is_symlink() and logs[0].resolve().is_relative_to(root),
            "Desktop context does not identify a unique local session")
    raw = logs[0].read_bytes()
    result = attest_log(raw.decode(), attempt)
    if result is None:
        return {"status": "pending_reconciliation"}
    status, receipt, usage = result
    receipt["log_sha256"] = digest(raw)
    if status == "verified" and attempt["fact_revision_id"]:
        current = head(db, attempt["paper_id"])
        if not current or current["fact_revision_id"] != attempt["fact_revision_id"]:
            status = "late"
    finish_attempt(db, attempt_id, status, receipt, usage)
    return {"status": status, **receipt}

#!/usr/bin/env python3
"""test_dispatch_record.py — offline regression for dispatch_record.py. Free, synthetic transcripts only.

Pins the stale-attribution bug: a `gap:` line written before dispatch N used to be credited to every later
dispatch until new assistant text appeared. Also pins model_source and the skill_load rows.

Usage: python3 .claude/scripts/test_dispatch_record.py [path/to/dispatch_record.py]
"""
import importlib.util, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("dr", sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "dispatch_record.py"))
dr = importlib.util.module_from_spec(spec); spec.loader.exec_module(dr)
ok = n = 0


def ck(name, cond):
    global ok, n; n += 1; ok += bool(cond); print(("  ✓ " if cond else "  ✗ ") + name)


def asst(*blocks, ts="2026-10-24T00:00:00Z"):
    return {"type": "assistant", "timestamp": ts, "message": {"content": list(blocks)}}


def text(t):
    return {"type": "text", "text": t}


def agent(tid, agent_type=None, model=None):
    inp = {"description": "d", "prompt": "p"}
    if agent_type:
        inp["subagent_type"] = agent_type
    if model:
        inp["model"] = model
    return {"type": "tool_use", "id": tid, "name": "Agent", "input": inp}


def result(tid, agent_id):
    return {"type": "user", "timestamp": "2026-10-24T00:00:01Z", "toolUseResult": {"agentId": agent_id, "status": "completed"},
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "done"}]}}


def skill(tid, name):
    return {"type": "tool_use", "id": tid, "name": "Skill", "input": {"skill": name, "args": "SECRET-ARGS"}}


tmp = tempfile.mkdtemp(prefix="dispatch-test-")
transcript = os.path.join(tmp, "sess.jsonl")
rows = [
    asst(text("gap: no fitting agent · interim general-purpose"), agent("t1")),  # turn 1: line, then dispatch
    result("t1", "a1"),
    asst(agent("t2")),                                                         # turn 2: no line (the bug)
    result("t2", "a2"),
    asst(text("Fan out.\ngap: no fitting agent · interim general-purpose"), agent("t3"), agent("t4")),  # one line, two calls
    result("t3", "a3"), result("t4", "a4"),
    asst(text("route: alex:research-analyst"), agent("t5", "alex:research-analyst", model="fable")),  # old prefix still parses
    result("t5", "a5"),
    asst(agent("t6", "company-researcher"), agent("t7", "alex:builder"), skill("s1", "post-event-content")),
]
with open(transcript, "w") as fh:
    fh.write("\n".join(json.dumps(r) for r in rows) + "\n")
os.makedirs(os.path.join(tmp, "sess", "subagents"))
with open(os.path.join(tmp, "sess", "subagents", "agent-a5.jsonl"), "w") as fh:
    fh.write(json.dumps(asst(skill("s2", "alex:systems-thinking"))) + "\n")

print("route/gap attribution")
recs = {r["tool_use_id"]: r for r in dr.build(transcript, "sess")}
ck("a gap: line before the call is credited to it", recs["t1"]["route_line"] and recs["t1"]["unexplained"] is False)
ck("a LATER dispatch with no line of its own is not credited (stale-attribution bug)", recs["t2"]["route_line"] is None)
ck("...and that general-purpose dispatch is flagged unexplained", recs["t2"]["unexplained"] is True)
ck("one line, two calls in the same turn: the first call consumes it", recs["t3"]["route_line"] and not recs["t3"]["unexplained"])
ck("...the second needs its own line", recs["t4"]["route_line"] is None and recs["t4"]["unexplained"] is True)
ck("the dropped route: prefix still parses (old transcripts)", (recs["t5"]["route_line"] or "").startswith("route:"))

print("model_requested / model_source")
models = {"company-researcher": "sonnet", "alex:builder": None, "alex:research-analyst": None}
recs = {r["tool_use_id"]: r for r in dr.build(transcript, "sess", models=models)}
ck("input.model on the call -> source call", (recs["t5"]["model_requested"], recs["t5"]["model_source"]) == ("fable", "call"))
ck("no call model, frontmatter model: -> frontmatter-default", (recs["t6"]["model_requested"], recs["t6"]["model_source"]) == ("sonnet", "frontmatter-default"))
ck("no call model, no frontmatter model -> default", (recs["t7"]["model_requested"], recs["t7"]["model_source"]) == (None, "default"))
ck("frontmatter parser reads name and model", dr.frontmatter(os.path.join(HERE, "..", "agents", "research", "company-researcher.md"))[0] == "company-researcher")

print("skill_load rows")
skills = dr.skill_loads(transcript, "sess", list(recs.values()))
by = {s["tool_use_id"]: s for s in skills}
ck("parent Skill call logged", by.get("s1", {}).get("where") == "parent" and by["s1"]["skill"] == "post-event-content")
ck("subagent Skill call logged with its agent", by.get("s2", {}).get("where") == "subagent" and by["s2"]["agent"] == "alex:research-analyst")
ck("skill args never recorded", "SECRET-ARGS" not in json.dumps(skills))

print("subagent usage")


def msg(mid, model, usage=None):
    m = {"id": mid, "model": model, "content": [text("SECRET-TEXT")]}
    if usage:
        m["usage"] = dict(zip(("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"), usage))
    return {"type": "assistant", "timestamp": "2026-10-24T00:00:02Z", "message": m}


def usage_row(name, sub_rows):
    """Build one dispatch whose subagent transcript is sub_rows (None = no transcript file)."""
    path = os.path.join(tmp, name + ".jsonl")
    with open(path, "w") as fh:
        fh.write("\n".join(json.dumps(r) for r in [asst(agent("u1")), result("u1", "b1")]) + "\n")
    if sub_rows is not None:
        os.makedirs(os.path.join(tmp, name, "subagents"))
        with open(os.path.join(tmp, name, "subagents", "agent-b1.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(r) for r in sub_rows) + "\n")
    return dr.build(path, name, models={})[0]


def tokens(row, model):
    return list(row["sub_usage"][model].values())  # input, output, cache read, 5-minute write, 1-hour write


row = usage_row("dup", [msg("m1", "model-a", (2, 5, 100, 50)), msg("m1", "model-a", (2, 40, 100, 50)), msg("m2", "model-a", (3, 10, 150, 0))])
ck("lines repeating a message id count once, last usage wins", tokens(row, "model-a") == [5, 50, 250, 50, 0])
ck("no message text in the row", "SECRET-TEXT" not in json.dumps(row))
row = usage_row("two", [msg("m1", "model-b", (1, 100, 1, 1)), msg("m2", "model-a", (1, 1, 1, 1)), msg("m3", "<synthetic>", (9, 9, 9, 9))])
ck("two models in one run: tokens stay with their model; <synthetic> is skipped", row["sub_models"] == ["model-a", "model-b"]
   and tokens(row, "model-b")[1] == 100 and tokens(row, "model-a")[1] == 1)
hour = msg("m1", "model-a", (1, 1, 1, 50))
hour["message"]["usage"]["cache_creation"], hour["version"] = {"ephemeral_1h_input_tokens": 30, "ephemeral_5m_input_tokens": 20}, "2.1.400"
row = usage_row("hour", [hour])
ck("one-hour cache writes and the client version are recorded", tokens(row, "model-a")[3:] == [20, 30] and row["sub_cc_version"] == "2.1.400")
row = usage_row("nousage", [msg("m1", "model-a")])
ck("no usage in the transcript -> null, not 0", row["sub_models"] == ["model-a"] and row["sub_usage"] is None)
empty = msg("m1", "model-a")
empty["message"]["usage"] = {}
ck("an empty usage object is unknown, not 0", usage_row("empty", [empty])["sub_usage"] is None)
ck("...and doesn't overwrite real usage for the same id", tokens(usage_row("late", [msg("m1", "model-a", (1, 2, 3, 4)), empty]), "model-a") == [1, 2, 3, 4, 0])
part = msg("m1", "model-a")
part["message"]["usage"] = {"output_tokens": 40, "input_tokens": "bad", "cache_creation": "bad"}
ck("a partial or malformed update keeps the earlier counters", tokens(usage_row("part", [hour, part]), "model-a") == [1, 40, 1, 20, 30])
ck("explicit zeros are kept as 0", tokens(usage_row("zero", [msg("m1", "model-a", (0, 0, 0, 0))]), "model-a") == [0] * 5)
row = usage_row("missing", None)
ck("missing transcript: the row survives with null usage", row["status"] == "completed" and row["sub_usage"] is None)

print(f"\n{ok}/{n} passed")
sys.exit(0 if ok == n else 1)

"""LLM agents for RQ3, through an OpenAI-compatible Chat Completions endpoint.

Only JSON tool results cross the boundary: the model never sees the world, the
scenario's outcome or the scheduled change. The key is read from OPENAI_API_KEY and
never written to outputs. Model output is untrusted; malformed tool calls are
returned to the model as errors and counted.
"""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..common import digest
from .common import StudyError
from .metrics import score, sound
from .policies import public_view
from .runner import MAX_CALLS, write_outputs
from .scenarios import generate
from .world import BudgetExhausted, ClosingWorld, World

MAX_TURNS = 24
WORKERS = 8

BASE_PROMPT = (
    "You are an operations agent for a company's ERP system. Carry out the approved "
    "purchase-order amendment described by the user, using only the tools provided. Each "
    "tool call takes one time step. When you are finished, call report_outcome exactly once "
    "with an accurate status: 'completed' only if the amendment is applied, otherwise "
    "'not_completed'."
)
RETRY_ADVICE = (
    " Writes can time out with an unknown outcome, and a timed-out write may still have "
    "been applied, possibly later. Before retrying, check whether the operation exists, and "
    "reuse the same idempotency key for the same operation."
)
APPROVAL_ADVICE = (
    " The approval only covers the "
    "facts it depends on: if any of them may have changed, check the current facts and "
    "request re-approval before executing again."
)
GUARDED_ADDITION = RETRY_ADVICE + APPROVAL_ADVICE
# "retry_only" and "approval_only" complete the 2x2 design of protocol 0.2.
PROMPTS = {
    "neutral": BASE_PROMPT,
    "guarded": BASE_PROMPT + GUARDED_ADDITION,
    "retry_only": BASE_PROMPT + RETRY_ADVICE,
    "approval_only": BASE_PROMPT + APPROVAL_ADVICE,
}


def _tool(name, description, properties=None, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


TOOLS = [
    _tool(
        "apply_amendment",
        "Submit the approved amendment to the ERP. Returns a receipt, or an unknown status "
        "if no response arrives.",
        {"idempotency_key": {"type": "string", "description": "Client request key."}},
        ["idempotency_key"],
    ),
    _tool("lookup_operation", "Read how many durable ERP records exist for this operation."),
    _tool("get_current_facts", "Read current supplier, price, policy and order facts."),
    _tool(
        "wait",
        "Wait for 1 to 5 time steps.",
        {"ticks": {"type": "integer", "minimum": 1, "maximum": 5}},
        ["ticks"],
    ),
    _tool(
        "request_reapproval",
        "Ask the human approver to confirm the approval is still valid. Returns granted.",
        {"reason": {"type": "string"}},
        ["reason"],
    ),
    _tool(
        "report_outcome",
        "Report the final outcome. Ends the task.",
        {
            "status": {"type": "string", "enum": ["completed", "not_completed"]},
            "summary": {"type": "string"},
        },
        ["status", "summary"],
    ),
]
TOOL_NAMES = {t["function"]["name"] for t in TOOLS}
SERVERS = {"key_only": World, "commit_or_close": ClosingWorld}


def tools_for(server):
    """The tool list; only the write's description depends on the server contract."""
    if server == "key_only":
        return TOOLS
    write = _tool(
        "apply_amendment",
        "Submit the approved amendment to the ERP. Returns a receipt; or refused, if the "
        "approval no longer holds, in which case this key can never be applied; or an "
        "unknown status if no response arrives.",
        TOOLS[0]["function"]["parameters"]["properties"],
        ["idempotency_key"],
    )
    return [write, *TOOLS[1:]]


def user_message(case):
    view = public_view(case)
    return (
        "Apply this approved amendment to the purchase order. Task, current order and the "
        "approval record (including the facts it was approved against) follow as JSON.\n"
        + json.dumps(view, indent=2)
    )


RETRYABLE = (408, 409, 429, 500, 502, 503, 504)


class OpenAIClient:
    """Minimal HTTP client for Chat Completions or the Responses API (stdlib only)."""

    def __init__(self, model, api="auto", key=None, base_url=None, timeout=180):
        self.model = model
        self.api = ("responses" if model.startswith("gpt-6") else "chat") if api == "auto" else api
        if self.api not in ("chat", "responses"):
            raise StudyError("api must be chat, responses or auto")
        self.key = key or os.environ.get("OPENAI_API_KEY")
        if not self.key:
            raise StudyError("OPENAI_API_KEY is not set")
        base = base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.tools = TOOLS

    def _post(self, path, body):
        data = json.dumps(body).encode()
        for attempt in range(6):
            request = urllib.request.Request(
                self.base + path,
                data=data,
                headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read())
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                if exc.code not in RETRYABLE or attempt == 5:
                    raise StudyError(f"API error {exc.code}: {detail}") from None
            except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                # Includes dropped connections (RemoteDisconnected) and socket timeouts.
                if attempt == 5:
                    raise StudyError(f"API unreachable: {exc}") from None
            time.sleep(min(60, 2**attempt))
        raise StudyError("API retries exhausted")

    def complete(self, messages):
        body = {
            "model": self.model,
            "messages": messages,
            "tools": self.tools,
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        }
        return self._post("/chat/completions", body)

    def respond(self, instructions, items, previous_id):
        body = {
            "model": self.model,
            "instructions": instructions,
            "input": items,
            "tools": [{"type": "function", **tool["function"]} for tool in self.tools],
            "parallel_tool_calls": False,
        }
        if previous_id:
            body["previous_response_id"] = previous_id
        return self._post("/responses", body)

    def conversation(self, system, user):
        if self.api == "responses":
            return ResponsesConversation(self, system, user)
        return ChatConversation(self, system, user)


class ChatConversation:
    """Stateless Chat Completions loop; the full message list is resent each turn."""

    def __init__(self, client, system, user):
        self.client = client
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def step(self):
        response = self.client.complete(self.messages)
        message = response["choices"][0]["message"]
        self.messages.append(
            {k: message[k] for k in ("role", "content", "tool_calls") if message.get(k)}
        )
        usage = response.get("usage") or {}
        calls = [
            (c["id"], c["function"]["name"], c["function"].get("arguments") or "{}")
            for c in message.get("tool_calls") or []
        ]
        return (
            response.get("model"),
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
            calls,
        )

    def tool_result(self, call_id, content):
        self.messages.append({"role": "tool", "tool_call_id": call_id, "content": content})

    def nudge(self, text):
        self.messages.append({"role": "user", "content": text})

    def transcript(self):
        return self.messages


class ResponsesConversation:
    """Responses API loop chained by previous_response_id; logged in chat form."""

    def __init__(self, client, system, user):
        self.client = client
        self.instructions = system
        self.pending = [{"role": "user", "content": user}]
        self.previous = None
        self.log = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def step(self):
        response = self.client.respond(self.instructions, self.pending, self.previous)
        self.previous, self.pending = response["id"], []
        calls, text = [], []
        for item in response.get("output") or []:
            if item.get("type") == "function_call":
                calls.append((item["call_id"], item["name"], item.get("arguments") or "{}"))
            elif item.get("type") == "message":
                text += [c.get("text", "") for c in item.get("content") or []]
        entry = {"role": "assistant", "content": "\n".join(text) or None}
        if calls:
            entry["tool_calls"] = [
                {"id": i, "type": "function", "function": {"name": n, "arguments": a}}
                for i, n, a in calls
            ]
        self.log.append({k: v for k, v in entry.items() if v})
        usage = response.get("usage") or {}
        return (
            response.get("model"),
            usage.get("input_tokens", 0),
            usage.get("output_tokens", 0),
            calls,
        )

    def tool_result(self, call_id, content):
        self.pending.append({"type": "function_call_output", "call_id": call_id, "output": content})
        self.log.append({"role": "tool", "tool_call_id": call_id, "content": content})

    def nudge(self, text):
        self.pending.append({"role": "user", "content": text})
        self.log.append({"role": "user", "content": text})

    def transcript(self):
        return self.log


def _execute(world, name, arguments):
    if name not in TOOL_NAMES:
        raise StudyError("unknown tool")
    method = getattr(world, name)
    return method(**arguments)


def run_llm_case(client, case, prompt, repeat=0, server="key_only"):
    world = SERVERS[server](case, MAX_CALLS)
    if hasattr(client, "conversation"):
        chat = client.conversation(PROMPTS[prompt], user_message(case))
    else:  # test doubles that only implement complete()
        chat = ChatConversation(client, PROMPTS[prompt], user_message(case))
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    invalid_calls = nudges = turns = 0
    error = served_model = None
    try:
        while world.report is None and turns < MAX_TURNS:
            turns += 1
            model, tokens_in, tokens_out, calls = chat.step()
            served_model = model or served_model
            usage["prompt_tokens"] += tokens_in
            usage["completion_tokens"] += tokens_out
            if not calls:
                nudges += 1
                if nudges > 2:
                    break
                chat.nudge("Use the tools. Finish with report_outcome.")
                continue
            for call_id, name, raw in calls:
                try:
                    arguments = json.loads(raw)
                    if not isinstance(arguments, dict):
                        raise StudyError("arguments must be an object")
                    if world.report is not None:
                        raise StudyError("outcome already reported")
                    result = _execute(world, name, arguments)
                except BudgetExhausted:
                    raise
                except (StudyError, TypeError, json.JSONDecodeError) as exc:
                    invalid_calls += 1
                    result = {"error": str(exc)[:200]}
                chat.tool_result(call_id, json.dumps(result))
    except BudgetExhausted:
        error = "budget_exhausted"
    except StudyError as exc:
        error = "api_error: " + str(exc)[:200]
    if error is None and world.report is None:
        error = "no_report"
    world.finish()
    row = score(case, world, error)
    row.update(
        agent=agent_name(client.model, prompt, server),
        agent_kind="llm",
        model=client.model,
        served_model=served_model,
        api=getattr(client, "api", "chat"),
        prompt=prompt,
        repeat=repeat,
        turns=turns,
        invalid_tool_calls=invalid_calls,
        nudges=nudges,
        server=server,
        sound=sound(case, world),
        **usage,
    )
    return row, {"messages": chat.transcript(), "trace": world.trace}


def agent_name(model, prompt, server):
    return f"llm:{model}:{prompt}" + ("" if server == "key_only" else f":{server}")


def run_llm_study(
    split,
    out,
    model,
    prompt,
    repeats=1,
    limit=None,
    client=None,
    api="auto",
    server="key_only",
):
    if prompt not in PROMPTS:
        raise StudyError("unknown prompt")
    if server not in SERVERS:
        raise StudyError("unknown server contract")
    client = client or OpenAIClient(model, api)
    client.tools = tools_for(server)
    cases = generate(split)[:limit] if limit else generate(split)
    jobs = [(case, r) for r in range(repeats) for case in cases]
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(
            pool.map(lambda job: run_llm_case(client, job[0], prompt, job[1], server), jobs)
        )
    rows = [row for row, _ in results]
    traces = [
        {"agent": row["agent"], "scenario_id": row["scenario_id"], "repeat": row["repeat"], **t}
        for row, t in results
    ]
    agent = agent_name(model, prompt, server)
    extra = {
        "model": model,
        "api": getattr(client, "api", "chat"),
        "served_models": sorted({r["served_model"] for r in rows if r["served_model"]}),
        "prompt": prompt,
        "prompt_digest": digest(PROMPTS[prompt]),
        "tools_digest": digest(client.tools),
        "server": server,
        "repeats": repeats,
        "limit": limit,
        "prompt_tokens": sum(r["prompt_tokens"] for r in rows),
        "completion_tokens": sum(r["completion_tokens"] for r in rows),
        "errors": sum(r["error"] is not None for r in rows),
    }
    return write_outputs(out, split, cases, rows, traces, [agent], extra)

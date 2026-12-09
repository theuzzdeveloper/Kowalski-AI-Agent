from __future__ import annotations

import inspect
import json
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Callable

class Risk(IntEnum):
    NONE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    DANGER = 4

@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: list[dict[str, Any]]
    risk: Risk
    function: Callable[..., Any]
    category: str = "general"

    @property
    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                p["name"]: {k: v for k, v in p.items() if k not in ("name", "required")}
                for p in self.parameters
            },
            "required": [p["name"] for p in self.parameters if p.get("required", True)],
            "additionalProperties": False,
        }

    def model_schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.schema,
        }}


TOOLS: dict[str, Tool] = {}


def ai_tool(*, name: str, description: str, parameters: list[dict[str, Any]],
            risk: Risk = Risk.LOW, category: str = "general"):
    """Register a function. Parameters use JSON Schema plus name and required."""
    def decorate(function):
        from jsonschema import Draft202012Validator

        if name in TOOLS:
            raise ValueError(f"Duplicate tool: {name}")
        if not name.isidentifier() or not description.strip():
            raise ValueError("Tools require an identifier and a description")
        signature = inspect.signature(function)
        names = [p["name"] for p in parameters]
        if len(names) != len(set(names)) or set(names) != set(signature.parameters):
            raise ValueError(f"Parameters do not match the signature of {name}")
        for p in parameters:
            if not p.get("required", True) and signature.parameters[p["name"]].default is inspect.Parameter.empty:
                raise ValueError(f"Optional parameter {p['name']} needs a Python default")
        tool = Tool(name, description, parameters, Risk(risk), function, category)
        Draft202012Validator.check_schema(tool.schema)
        TOOLS[name] = tool
        function.ai_tool = tool
        return function
    return decorate


def get_tools(*, max_risk: Risk = Risk.DANGER, category: str | None = None):
    return [tool.model_schema() for tool in TOOLS.values()
            if tool.risk <= max_risk and (category is None or tool.category == category)]

def execute_tool(name: str, arguments: dict[str, Any] | str, *, approved: bool = False,
                 approval_threshold: Risk = Risk.MEDIUM) -> dict[str, Any]:

    from jsonschema import validate
    tool = TOOLS.get(name)
    if tool is None:
        return {"ok": False, "error": {"type": "UnknownTool", "message": name}}
    try:
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        validate(arguments, tool.schema)
        if tool.risk >= approval_threshold and not approved:
            return {"ok": False, "approval_required": True, "tool": name,
                    "risk": tool.risk.name, "arguments": arguments}
        return {"ok": True, "tool": name, "result": tool.function(**arguments)}
    except Exception as exc:
        return {"ok": False, "tool": name,
                "error": {"type": type(exc).__name__, "message": str(exc)}}

from . import pc_tools as _pc_tools
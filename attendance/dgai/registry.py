"""Fixed, server-owned registry for Digi AI tools."""

from contextlib import contextmanager
from dataclasses import dataclass

from attendance.models import OrganizationMembership


READ = "READ"
CONFIRM = "CONFIRM"


class ToolValidationError(ValueError):
    """A tool call is unknown, malformed, or not authorized."""


@dataclass(frozen=True)
class ToolResult:
    data: object
    row_count: int


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: dict
    risk: str
    allowed_roles: tuple
    handler: object
    preview_handler: object = None


_TOOLS = {}
_FORBIDDEN_ARGUMENT_NAMES = {
    "company",
    "company_id",
    "organization",
    "organization_id",
    "user",
    "user_id",
    "id",
    "ids",
}


def _validate_schema(schema):
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ValueError("Tool arguments must use an object JSON schema.")
    if schema.get("additionalProperties") is not False:
        raise ValueError("Tool schemas must reject additional properties.")
    properties = schema.get("properties")
    required = schema.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise ValueError("Tool schemas must define properties and required fields.")
    if set(required) - set(properties):
        raise ValueError("Required fields must be declared in properties.")
    for name in properties:
        normalized = name.casefold()
        if (
            normalized in _FORBIDDEN_ARGUMENT_NAMES
            or normalized.endswith("_id")
            or normalized.endswith("_ids")
            or "company" in normalized
            or "organization" in normalized
            or "user" in normalized
        ):
            raise ValueError("Tool arguments cannot select users, companies, or IDs.")


def register_tool(tool):
    if not isinstance(tool, Tool):
        raise TypeError("tool must be a Tool.")
    if tool.risk not in {READ, CONFIRM}:
        raise ValueError("Tool risk must be READ or CONFIRM.")
    if not callable(tool.handler):
        raise ValueError("Tools require a handler.")
    if tool.risk == CONFIRM and not callable(tool.preview_handler):
        raise ValueError("CONFIRM tools require a preview handler.")
    if not tool.name or not tool.description or not tool.allowed_roles:
        raise ValueError("Tools require a name, description, and allowed roles.")
    _validate_schema(tool.arguments)
    if tool.name in _TOOLS:
        raise ValueError(f"Tool {tool.name} is already registered.")
    _TOOLS[tool.name] = tool
    return tool


def get_tool(name):
    return _TOOLS.get(name)


def openai_tool_definitions(user, organization):
    role = _active_allowed_role(user, organization, ("owner", "hr_admin"))
    if role is None:
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.arguments,
            },
        }
        for tool in _TOOLS.values()
        if role in tool.allowed_roles
    ]


def validate_tool_call(name, arguments, user, organization):
    tool = get_tool(name)
    if tool is None:
        raise ToolValidationError("Unknown tool.")
    role = _active_allowed_role(user, organization, tool.allowed_roles)
    if role is None:
        raise ToolValidationError("You cannot use this tool.")
    _validate_arguments(tool.arguments, arguments)
    return tool


def _active_allowed_role(user, organization, allowed_roles):
    if not getattr(user, "is_authenticated", False) or organization is None:
        return None
    if not getattr(organization, "is_active", True):
        return None
    return OrganizationMembership.objects.filter(
        user=user,
        organization=organization,
        is_active=True,
        role__in=allowed_roles,
    ).values_list("role", flat=True).first()


def _validate_arguments(schema, arguments):
    if not isinstance(arguments, dict):
        raise ToolValidationError("Tool arguments must be an object.")
    if schema.get("type") != "object":
        raise ToolValidationError("Tool schema must describe an object.")
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if schema.get("additionalProperties", True) is not False:
        raise ToolValidationError("Tool schemas must reject additional properties.")
    if set(arguments) - set(properties):
        raise ToolValidationError("Unsupported tool arguments.")
    if set(required) - set(arguments):
        raise ToolValidationError("Required tool arguments are missing.")

    for key, value in arguments.items():
        spec = properties[key]
        value_type = spec.get("type")
        if value_type == "string":
            valid = isinstance(value, str)
        elif value_type == "integer":
            valid = isinstance(value, int) and not isinstance(value, bool)
        elif value_type == "number":
            valid = (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
            )
        elif value_type == "boolean":
            valid = isinstance(value, bool)
        else:
            raise ToolValidationError("Unsupported tool argument schema.")
        if not valid:
            raise ToolValidationError("A tool argument has the wrong type.")
        if value_type == "string":
            if len(value) < spec.get("minLength", 0):
                raise ToolValidationError("A tool argument is too short.")
            if len(value) > spec.get("maxLength", float("inf")):
                raise ToolValidationError("A tool argument is too long.")
        if value_type in {"integer", "number"}:
            if value < spec.get("minimum", float("-inf")):
                raise ToolValidationError("A tool argument is too small.")
            if value > spec.get("maximum", float("inf")):
                raise ToolValidationError("A tool argument is too large.")
        if "enum" in spec and value not in spec["enum"]:
            raise ToolValidationError("A tool argument is not an allowed value.")


@contextmanager
def temporary_tool(tool):
    """Register a tool only for the duration of a test."""
    register_tool(tool)
    try:
        yield tool
    finally:
        _TOOLS.pop(tool.name, None)

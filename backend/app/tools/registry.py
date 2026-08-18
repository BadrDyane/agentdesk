"""
Tool registry.
Defines the available tools, their argument schemas, and dispatch functions.
The agent planner references this registry to know what tools exist.
"""
import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Awaitable

from app.tools.crm import crm_lookup
from app.tools.orders import order_lookup
from app.tools.kb_search import KbSearchError, kb_search

logger = logging.getLogger(__name__)


@dataclass
class ToolDefinition:
    """Schema that gets serialized into the planner's system prompt."""
    name: str
    description: str
    parameters: dict[str, str]  # param_name -> description
    is_async: bool = False


@dataclass
class ToolResult:
    """Uniform result shape returned by every tool call."""
    tool_name: str
    args: dict[str, Any]
    result: dict[str, Any]
    error: str | None = None
    latency_ms: int = 0
    cost_usd: Decimal = Decimal("0")


# --- Tool wrappers ---
# Each wrapper normalizes the tool's native return type into a dict.

async def _kb_search_wrapper(query: str, top_k: int = 5) -> dict:
    result = await kb_search(query, top_k=top_k)
    return {
        "hits": [
            {
                "chunk_id": h.chunk_id,
                "source": h.source,
                "chunk_index": h.chunk_index,
                "text": h.text,
                "similarity": round(h.similarity, 3),
            }
            for h in result.hits
        ],
        "embed_cost_usd": str(result.embed_cost_usd),
        "cost_usd": str(result.embed_cost_usd),
    }


async def _crm_lookup_wrapper(email: str) -> dict:
    return crm_lookup(email)


async def _order_lookup_wrapper(email: str) -> dict:
    return order_lookup(email)


# --- Registry ---

TOOL_DEFINITIONS: list[ToolDefinition] = [
    ToolDefinition(
        name="kb_search",
        description=(
            "Search the Heliograph knowledge base for relevant documentation. "
            "Use this for product questions, how-to guides, feature information, "
            "policies, and troubleshooting steps."
        ),
        parameters={
            "query": "The search query string. Be specific and descriptive.",
            "top_k": "Number of results to return (default: 5, max: 10).",
        },
        is_async=True,
    ),
    ToolDefinition(
        name="crm_lookup",
        description=(
            "Look up a customer's profile by email address. Returns plan, tenure, "
            "account status, tags, and internal notes. Use this to understand who "
            "the customer is before drafting a response."
        ),
        parameters={
            "email": "The customer's email address.",
        },
    ),
    ToolDefinition(
        name="order_lookup",
        description=(
            "Look up a customer's billing and order history by email. Returns "
            "invoices, payment statuses, and plan details. Use this for billing "
            "questions, refund requests, or payment issues."
        ),
        parameters={
            "email": "The customer's email address.",
        },
    ),
]


# Dispatch map: tool_name -> callable
_DISPATCH: dict[str, Callable[..., Awaitable[dict]]] = {
    "kb_search": _kb_search_wrapper,
    "crm_lookup": _crm_lookup_wrapper,
    "order_lookup": _order_lookup_wrapper,
}


def _explicit_result_cost(result: dict[str, Any]) -> Decimal:
    """Return supported explicit tool cost without estimating missing costs."""
    raw_cost = result.get("cost_usd")
    if raw_cost is None:
        return Decimal("0")
    try:
        cost = Decimal(str(raw_cost))
    except (InvalidOperation, TypeError, ValueError):
        logger.warning("Ignoring invalid explicit tool cost", extra={"cost_usd": raw_cost})
        return Decimal("0")
    if not cost.is_finite() or cost < 0:
        logger.warning("Ignoring invalid explicit tool cost", extra={"cost_usd": raw_cost})
        return Decimal("0")
    return cost


async def execute_tool(tool_name: str, args: dict[str, Any]) -> ToolResult:
    """
    Execute a tool by name with the given arguments.
    Returns a ToolResult with the output or error.
    """
    import time

    handler = _DISPATCH.get(tool_name)
    if handler is None:
        return ToolResult(
            tool_name=tool_name,
            args=args,
            result={},
            error=f"Unknown tool: {tool_name}",
        )

    start = time.perf_counter()
    try:
        result = await handler(**args)
        latency_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "Tool executed",
            extra={
                "tool": tool_name,
                "tool_args": args,
                "latency_ms": latency_ms,
            },
        )
        return ToolResult(
            tool_name=tool_name,
            args=args,
            result=result,
            latency_ms=latency_ms,
            cost_usd=_explicit_result_cost(result),
        )
    except KbSearchError as e:
        latency_ms = int((time.perf_counter() - start) * 1000)
        result = {
            "embed_cost_usd": str(e.embed_cost_usd),
            "cost_usd": str(e.embed_cost_usd),
        }
        logger.error(
            "Tool failed",
            extra={
                "tool": tool_name,
                "tool_args": args,
                "error": str(e),
                "latency_ms": latency_ms,
                "cost_usd": str(e.embed_cost_usd),
            },
        )
        return ToolResult(
            tool_name=tool_name,
            args=args,
            result=result,
            error=str(e),
            latency_ms=latency_ms,
            cost_usd=e.embed_cost_usd,
        )
    except Exception as e:
        latency_ms = int((time.perf_counter() - start) * 1000)
        logger.error(
            "Tool failed",
            extra={
                "tool": tool_name,
                "tool_args": args,
                "error": str(e),
                "latency_ms": latency_ms,
            },
        )
        return ToolResult(
            tool_name=tool_name,
            args=args,
            result={},
            error=str(e),
            latency_ms=latency_ms,
        )


def get_tools_description() -> str:
    """
    Generate a human-readable tools description for inclusion
    in the planner's system prompt.
    """
    lines = ["Available tools:\n"]
    for tool in TOOL_DEFINITIONS:
        lines.append(f"**{tool.name}**: {tool.description}")
        lines.append("  Parameters:")
        for param, desc in tool.parameters.items():
            lines.append(f"    - {param}: {desc}")
        lines.append("")
    return "\n".join(lines)

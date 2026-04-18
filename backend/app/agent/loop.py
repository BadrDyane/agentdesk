"""
Agent loop orchestrator.
Hand-rolled ReAct loop: classify → plan → act → observe → draft.
Every step persisted to Postgres. Cost tracked from call #1.
No frameworks. Every line is ours.
"""
import json
import logging
import time
import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.agent.classifier import classify_ticket
from app.agent.drafter import draft_response
from app.agent.planner import plan_next_action
from app.agent.state import AgentState, ToolCallRecord
from app.config import settings
from app.db.models import (
    AgentStep,
    AgentStepType,
    Conversation,
    ConversationStatus,
    FinalDecision,
    Ticket,
    TicketStatus,
    ToolCall,
)
from app.tools.registry import execute_tool

logger = logging.getLogger(__name__)


async def run_agent_loop(session: Session, ticket: Ticket) -> Conversation:
    """
    Run the full agent loop for a ticket.
    Returns the completed Conversation with all steps persisted.
    """
    loop_start = time.perf_counter()

    # --- Initialize state ---
    state = AgentState(
        ticket_id=ticket.id,
        subject=ticket.subject,
        body=ticket.body,
        customer_email=ticket.customer_email,
        model_primary=settings.model_primary,
        max_steps=settings.max_agent_steps,
        max_cost_usd=Decimal(str(settings.max_conversation_cost_usd)),
    )

    # --- Create conversation record ---
    conversation = Conversation(
        id=state.conversation_id,
        ticket_id=ticket.id,
        status=ConversationStatus.running,
        model_primary=state.model_primary,
    )
    session.add(conversation)
    session.flush()

    # Update ticket status
    ticket.status = TicketStatus.processing
    session.flush()

    logger.info(
        "Agent loop started",
        extra={
            "conversation_id": str(conversation.id),
            "ticket_id": str(ticket.id),
            "customer_email": ticket.customer_email,
        },
    )

    try:
        # --- Step 1: Classify ---
        classification = await classify_ticket(
            session=session,
            subject=state.subject,
            body=state.body,
            customer_email=state.customer_email,
        )

        state.category = classification.category
        state.urgency = classification.urgency
        state.sentiment = classification.sentiment
        state.classification_reasoning = classification.reasoning
        state.add_cost(classification.tokens_in, classification.tokens_out, classification.cost_usd)

        _persist_step(
            session, conversation.id, state.step_index,
            AgentStepType.classify,
            input_data={"subject": state.subject, "body": state.body},
            output_data={
                "category": classification.category,
                "urgency": classification.urgency,
                "sentiment": classification.sentiment,
                "reasoning": classification.reasoning,
            },
            model=classification.model,
            tokens_in=classification.tokens_in,
            tokens_out=classification.tokens_out,
            cost_usd=classification.cost_usd,
            latency_ms=classification.latency_ms,
        )
        state.step_index += 1

        # --- Step 2+: Plan → Act → Observe loop ---
        while not state.is_max_steps_reached and not state.is_budget_exceeded:
            # Plan
            tools_called_summary = [
                {"tool_name": tc.tool_name, "args": tc.args}
                for tc in state.tool_calls
            ]

            planner_action = await plan_next_action(
                subject=state.subject,
                body=state.body,
                customer_email=state.customer_email,
                category=state.category,
                urgency=state.urgency,
                sentiment=state.sentiment,
                context_summary=state.get_context_summary(),
                tools_called=tools_called_summary,
            )

            state.add_cost(
                planner_action.tokens_in,
                planner_action.tokens_out,
                planner_action.cost_usd,
            )

            _persist_step(
                session, conversation.id, state.step_index,
                AgentStepType.plan,
                input_data={"context_summary_len": len(state.get_context_summary())},
                output_data={
                    "action_type": planner_action.action_type,
                    "tool_name": planner_action.tool_name,
                    "tool_args": planner_action.tool_args,
                    "reasoning": planner_action.reasoning,
                },
                model=planner_action.model,
                tokens_in=planner_action.tokens_in,
                tokens_out=planner_action.tokens_out,
                cost_usd=planner_action.cost_usd,
                latency_ms=planner_action.latency_ms,
            )
            state.step_index += 1

            if planner_action.action_type == "respond":
                # Planner says we have enough context → draft
                break

            if planner_action.action_type == "tool":
                # Act: execute the tool
                tool_result = await execute_tool(
                    planner_action.tool_name,
                    planner_action.tool_args or {},
                )

                # Record in state
                tc_record = ToolCallRecord(
                    tool_name=tool_result.tool_name,
                    args=tool_result.args,
                    result=tool_result.result,
                    error=tool_result.error,
                    latency_ms=tool_result.latency_ms,
                )
                state.tool_calls.append(tc_record)

                # Update state with tool results
                _update_state_from_tool(state, tool_result.tool_name, tool_result.result)

                # Persist tool_call step
                tool_step = _persist_step(
                    session, conversation.id, state.step_index,
                    AgentStepType.tool_call,
                    input_data={
                        "tool_name": tool_result.tool_name,
                        "tool_args": tool_result.args,
                    },
                    output_data={
                        "result": tool_result.result,
                        "error": tool_result.error,
                    },
                    latency_ms=tool_result.latency_ms,
                )

                # Also persist to tool_calls table for queryability
                tc_row = ToolCall(
                    conversation_id=conversation.id,
                    step_id=tool_step.id,
                    tool_name=tool_result.tool_name,
                    args=tool_result.args,
                    result=tool_result.result,
                    error=tool_result.error,
                    latency_ms=tool_result.latency_ms,
                )
                session.add(tc_row)
                session.flush()

                state.step_index += 1

        # --- Check termination reason ---
        if state.is_budget_exceeded:
            logger.warning(
                "Agent loop terminated: cost budget exceeded",
                extra={"total_cost": str(state.total_cost_usd)},
            )
            _persist_step(
                session, conversation.id, state.step_index,
                AgentStepType.terminate,
                input_data={},
                output_data={"reason": "cost_budget_exceeded", "total_cost": str(state.total_cost_usd)},
            )
            conversation.status = ConversationStatus.completed
            conversation.final_decision = FinalDecision.escalated
            ticket.status = TicketStatus.escalated
            session.flush()
            _finalize_conversation(session, conversation, state, loop_start)
            return conversation

        if state.is_max_steps_reached:
            logger.warning(
                "Agent loop terminated: max steps reached",
                extra={"step_index": state.step_index},
            )
            _persist_step(
                session, conversation.id, state.step_index,
                AgentStepType.terminate,
                input_data={},
                output_data={"reason": "max_steps_reached", "steps": state.step_index},
            )
            conversation.status = ConversationStatus.completed
            conversation.final_decision = FinalDecision.escalated
            ticket.status = TicketStatus.escalated
            session.flush()
            _finalize_conversation(session, conversation, state, loop_start)
            return conversation

        # --- Draft response ---
        draft = await draft_response(
            subject=state.subject,
            body=state.body,
            customer_email=state.customer_email,
            category=state.category,
            urgency=state.urgency,
            sentiment=state.sentiment,
            context_summary=state.get_context_summary(),
        )

        state.draft_response = draft.response_text
        state.add_cost(draft.tokens_in, draft.tokens_out, draft.cost_usd)

        _persist_step(
            session, conversation.id, state.step_index,
            AgentStepType.draft,
            input_data={"context_summary_len": len(state.get_context_summary())},
            output_data={"response_text": draft.response_text},
            model=draft.model,
            tokens_in=draft.tokens_in,
            tokens_out=draft.tokens_out,
            cost_usd=draft.cost_usd,
            latency_ms=draft.latency_ms,
        )
        state.step_index += 1

        # Phase 5 adds validation + scoring + routing here.
        # For Phase 4, we just mark as completed with the draft.
        conversation.status = ConversationStatus.completed
        conversation.final_decision = None  # Phase 5 sets this
        ticket.status = TicketStatus.processing  # Phase 5 updates to resolved/escalated

        _finalize_conversation(session, conversation, state, loop_start)

        logger.info(
            "Agent loop completed",
            extra={
                "conversation_id": str(conversation.id),
                "steps": state.step_index,
                "total_cost": str(state.total_cost_usd),
                "draft_len": len(draft.response_text),
            },
        )

        return conversation

    except Exception as e:
        logger.error(
            "Agent loop failed",
            extra={
                "conversation_id": str(conversation.id),
                "error": str(e),
                "step_index": state.step_index,
            },
        )

        _persist_step(
            session, conversation.id, state.step_index,
            AgentStepType.error,
            input_data={},
            output_data={"error": str(e)},
        )

        conversation.status = ConversationStatus.failed
        ticket.status = TicketStatus.failed
        _finalize_conversation(session, conversation, state, loop_start)
        raise


def _update_state_from_tool(state: AgentState, tool_name: str, result: dict) -> None:
    """Update agent state based on which tool returned what."""
    if tool_name == "crm_lookup":
        state.customer_profile = result
    elif tool_name == "order_lookup":
        state.order_history = result
    elif tool_name == "kb_search":
        hits = result.get("hits", [])
        state.kb_context.extend(hits)


def _persist_step(
    session: Session,
    conversation_id: uuid.UUID,
    step_index: int,
    step_type: AgentStepType,
    input_data: dict,
    output_data: dict,
    model: str | None = None,
    prompt_template_id: uuid.UUID | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cost_usd: Decimal = Decimal("0"),
    latency_ms: int = 0,
) -> AgentStep:
    """Persist one agent step to the database."""
    step = AgentStep(
        conversation_id=conversation_id,
        step_index=step_index,
        step_type=step_type,
        input=input_data,
        output=output_data,
        model=model,
        prompt_template_id=prompt_template_id,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
    )
    session.add(step)
    session.flush()
    return step


def _finalize_conversation(
    session: Session,
    conversation: Conversation,
    state: AgentState,
    loop_start: float,
) -> None:
    """Update conversation totals and commit."""
    conversation.total_tokens_in = state.total_tokens_in
    conversation.total_tokens_out = state.total_tokens_out
    conversation.total_cost_usd = state.total_cost_usd
    conversation.latency_ms = int((time.perf_counter() - loop_start) * 1000)
    session.commit()
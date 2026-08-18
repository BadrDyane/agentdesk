"""
Agent loop orchestrator.
Hand-rolled ReAct loop: classify → plan → act → observe → draft → validate → score → route.
Every step persisted to Postgres. Cost tracked from call #1.
"""
import logging
import time
import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.agent.classifier import classify_ticket
from app.agent.drafter import draft_response
from app.agent.planner import plan_next_action
from app.agent.router import route_decision
from app.agent.scorer import compute_confidence
from app.agent.state import AgentState, ToolCallRecord
from app.agent.validator import validate_draft
from app.streaming.bus import event_bus
from app.config import settings
from app.db.models import (
    AgentStep,
    AgentStepType,
    Conversation,
    ConversationStatus,
    Escalation,
    EscalationStatus,
    FinalDecision,
    PolicyViolation,
    PolicyViolationSeverity,
    Ticket,
    TicketStatus,
    ToolCall,
)
from app.tools.registry import execute_tool

logger = logging.getLogger(__name__)


async def run_agent_loop(
    session: Session,
    ticket: Ticket,
    model: str | None = None,
    conversation: Conversation | None = None,
) -> Conversation:
    """Run the full agent loop for a ticket."""
    loop_start = time.perf_counter()
    selected_model = model or settings.model_primary

    state = AgentState(
        conversation_id=conversation.id if conversation is not None else uuid.uuid4(),
        ticket_id=ticket.id,
        subject=ticket.subject,
        body=ticket.body,
        customer_email=ticket.customer_email,
        model_primary=selected_model,
        max_steps=settings.max_agent_steps,
        max_cost_usd=Decimal(str(settings.max_conversation_cost_usd)),
    )

    if conversation is None:
        conversation = Conversation(
            id=state.conversation_id,
            ticket_id=ticket.id,
            status=ConversationStatus.running,
            model_primary=state.model_primary,
        )
        session.add(conversation)
    else:
        if conversation.ticket_id != ticket.id:
            raise ValueError("Replay conversation does not belong to the ticket")
        if conversation.status != ConversationStatus.running:
            raise ValueError("Replay conversation is not running")
        conversation.model_primary = state.model_primary
    session.flush()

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

    await _publish_event(conversation.id, "conversation_started", {
        "ticket_id": str(ticket.id),
        "subject": ticket.subject,
        "customer_email": ticket.customer_email,
    })

    try:
        # --- CLASSIFY ---
        classification = await classify_ticket(
            session=session,
            subject=state.subject,
            body=state.body,
            customer_email=state.customer_email,
            model=state.model_primary,
        )

        state.category = classification.category
        state.urgency = classification.urgency
        state.sentiment = classification.sentiment
        state.classification_reasoning = classification.reasoning
        state.classifier_certainty = 0.85  # Placeholder — GPT-4o-mini doesn't expose logprobs in json mode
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

        await _publish_event(conversation.id, "step_completed", {
            "step_index": 0,
            "step_type": "classify",
            "category": classification.category,
            "urgency": classification.urgency,
            "sentiment": classification.sentiment,
        })

        # --- PLAN / ACT / OBSERVE LOOP ---
        while not state.is_max_steps_reached and not state.is_budget_exceeded:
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
                model=state.model_primary,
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
                    "planning_error": planner_action.planning_error,
                },
                model=planner_action.model,
                tokens_in=planner_action.tokens_in,
                tokens_out=planner_action.tokens_out,
                cost_usd=planner_action.cost_usd,
                latency_ms=planner_action.latency_ms,
            )
            state.step_index += 1

            await _publish_event(conversation.id, "step_completed", {
                "step_index": state.step_index - 1,
                "step_type": "plan",
                "action_type": planner_action.action_type,
                "tool_name": planner_action.tool_name,
                "reasoning": planner_action.reasoning,
            })

            if planner_action.action_type == "respond":
                break

            if planner_action.action_type == "uncertain":
                state.planning_errors.append(
                    planner_action.planning_error or "Planner decision was uncertain."
                )
                break

            if planner_action.action_type == "tool":
                tool_result = await execute_tool(
                    planner_action.tool_name,
                    planner_action.tool_args or {},
                )
                state.add_cost(0, 0, tool_result.cost_usd)

                tc_record = ToolCallRecord(
                    tool_name=tool_result.tool_name,
                    args=tool_result.args,
                    result=tool_result.result,
                    error=tool_result.error,
                    latency_ms=tool_result.latency_ms,
                    cost_usd=tool_result.cost_usd,
                )
                state.tool_calls.append(tc_record)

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
                    cost_usd=tool_result.cost_usd,
                    latency_ms=tool_result.latency_ms,
                )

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
                _update_state_from_tool(state, tool_result.tool_name, tool_result.result)
                state.step_index += 1

                await _publish_event(conversation.id, "step_completed", {
                    "step_index": state.step_index - 1,
                    "step_type": "tool_call",
                    "tool_name": tool_result.tool_name,
                    "has_error": tool_result.error is not None,
                })

        # --- Check budget/steps termination ---
        if state.is_budget_exceeded:
            return _terminate(
                session, conversation, ticket, state, loop_start,
                "cost_budget_exceeded", str(state.total_cost_usd),
            )

        if state.is_max_steps_reached:
            return _terminate(
                session, conversation, ticket, state, loop_start,
                "max_steps_reached", str(state.step_index),
            )

        # --- DRAFT ---
        draft = await draft_response(
            subject=state.subject,
            body=state.body,
            customer_email=state.customer_email,
            category=state.category,
            urgency=state.urgency,
            sentiment=state.sentiment,
            context_summary=state.get_context_summary(),
            model=state.model_primary,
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

        await _publish_event(conversation.id, "step_completed", {
            "step_index": state.step_index - 1,
            "step_type": "draft",
            "response_len": len(draft.response_text),
        })

        # --- VALIDATE ---
        policy_result, policy_id = await validate_draft(
            session=session,
            draft_text=state.draft_response,
            ticket_context={
                "category": state.category,
                "urgency": state.urgency,
                "sentiment": state.sentiment,
                "customer_email": state.customer_email,
            },
            model=state.model_primary,
        )

        validation_pass_rate = 1.0
        policy_passed: bool | None = True

        if policy_result is not None:
            policy_passed = policy_result.passed
            validation_pass_rate = policy_result.pass_rate
            state.add_cost(
                policy_result.tokens_in,
                policy_result.tokens_out,
                policy_result.cost_usd,
            )

            # Persist violations
            for v in policy_result.violations:
                pv = PolicyViolation(
                    conversation_id=conversation.id,
                    policy_id=uuid.UUID(policy_id),
                    rule_name=v.rule_name,
                    severity=PolicyViolationSeverity(v.severity),
                    details=v.details,
                )
                session.add(pv)

            _persist_step(
                session, conversation.id, state.step_index,
                AgentStepType.validate,
                input_data={"draft_len": len(state.draft_response)},
                output_data={
                    "passed": policy_passed,
                    "n_violations": len(policy_result.violations),
                    "violations": [
                        {"rule": v.rule_name, "severity": v.severity, "details": v.details}
                        for v in policy_result.violations
                    ],
                    "evaluation_errors": policy_result.evaluation_errors,
                    "pass_rate": validation_pass_rate,
                },
                tokens_in=policy_result.tokens_in,
                tokens_out=policy_result.tokens_out,
                cost_usd=policy_result.cost_usd,
                latency_ms=policy_result.latency_ms,
            )
            state.step_index += 1
        else:
            # No active policy — skip validation step, full pass
            _persist_step(
                session, conversation.id, state.step_index,
                AgentStepType.validate,
                input_data={},
                output_data={"passed": True, "reason": "no_active_policy"},
            )
            state.step_index += 1

        # --- SCORE ---
        retrieval_scores = [h.get("similarity", 0) for h in state.kb_context]

        confidence = compute_confidence(
            classifier_certainty=state.classifier_certainty,
            retrieval_scores=retrieval_scores,
            validation_pass_rate=validation_pass_rate,
            category=state.category,
        )

        _persist_step(
            session, conversation.id, state.step_index,
            AgentStepType.score,
            input_data={
                "classifier_certainty": state.classifier_certainty,
                "retrieval_scores": retrieval_scores,
                "validation_pass_rate": validation_pass_rate,
                "category": state.category,
            },
            output_data={
                "classifier": confidence.classifier,
                "retrieval": confidence.retrieval,
                "validation": confidence.validation,
                "category_multiplier": confidence.category_multiplier,
                "raw_score": confidence.raw_score,
                "final_score": confidence.final_score,
            },
        )
        state.step_index += 1

        # Store confidence breakdown on conversation
        conversation.confidence = Decimal(str(confidence.final_score))
        conversation.confidence_classifier = Decimal(str(confidence.classifier))
        conversation.confidence_retrieval = Decimal(str(confidence.retrieval))
        conversation.confidence_validation = Decimal(str(confidence.validation))
        conversation.confidence_category_multiplier = Decimal(str(confidence.category_multiplier))

        # --- ROUTE ---
        tool_failures = [
            {"tool_name": call.tool_name, "error": call.error}
            for call in state.failed_tool_calls
        ]
        routing = route_decision(
            confidence=confidence.final_score,
            customer_profile=state.customer_profile,
            policy_passed=policy_passed,
            category=state.category,
            urgency=state.urgency,
            sentiment=state.sentiment,
            planning_errors=state.planning_errors,
            tool_failures=[failure["tool_name"] for failure in tool_failures],
        )

        _persist_step(
            session, conversation.id, state.step_index,
            AgentStepType.route,
            input_data={
                "confidence": confidence.final_score,
                "threshold": routing.threshold,
                "policy_passed": policy_passed,
                "planning_errors": state.planning_errors,
                "tool_failures": tool_failures,
            },
            output_data={
                "action": routing.action,
                "reason": routing.reason,
                "forced": routing.forced,
            },
        )
        state.step_index += 1

        await _publish_event(conversation.id, "step_completed", {
            "step_index": state.step_index - 1,
            "step_type": "route",
            "action": routing.action,
            "confidence": confidence.final_score,
        })

        # --- FINALIZE ---
        if routing.action == "autonomous_send":
            conversation.final_decision = FinalDecision.autonomous_send
            ticket.status = TicketStatus.resolved_auto
        else:
            conversation.final_decision = FinalDecision.escalated
            ticket.status = TicketStatus.escalated

            # Create escalation record
            escalation = Escalation(
                conversation_id=conversation.id,
                status=EscalationStatus.open,
                draft_response=state.draft_response or "",
                reasoning_summary=routing.reason,
            )
            session.add(escalation)

        conversation.status = ConversationStatus.completed
        _finalize_conversation(session, conversation, state, loop_start)

        logger.info(
            "Agent loop completed",
            extra={
                "conversation_id": str(conversation.id),
                "decision": routing.action,
                "confidence": confidence.final_score,
                "steps": state.step_index,
                "total_cost": str(state.total_cost_usd),
            },
        )
        
        await _publish_event(conversation.id, "conversation_completed", {
            "decision": routing.action,
            "confidence": confidence.final_score,
            "total_cost": str(state.total_cost_usd),
            "steps": state.step_index,
        })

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


def _terminate(
    session: Session,
    conversation: Conversation,
    ticket: Ticket,
    state: AgentState,
    loop_start: float,
    reason: str,
    detail: str,
) -> Conversation:
    """Handle forced termination (budget/steps exceeded)."""
    _persist_step(
        session, conversation.id, state.step_index,
        AgentStepType.terminate,
        input_data={},
        output_data={"reason": reason, "detail": detail},
    )
    conversation.status = ConversationStatus.completed
    conversation.final_decision = FinalDecision.escalated
    ticket.status = TicketStatus.escalated

    escalation = Escalation(
        conversation_id=conversation.id,
        status=EscalationStatus.open,
        draft_response=state.draft_response or "(no draft — terminated early)",
        reasoning_summary=f"Agent loop terminated: {reason} ({detail})",
    )
    session.add(escalation)

    _finalize_conversation(session, conversation, state, loop_start)
    return conversation


def _update_state_from_tool(state: AgentState, tool_name: str, result: dict) -> None:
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

async def _publish_event(conversation_id: uuid.UUID, event_type: str, data: dict) -> None:
    """Publish an event to both the conversation channel and the dashboard."""
    event = {"type": event_type, "conversation_id": str(conversation_id), **data}
    await event_bus.publish(f"conversation:{conversation_id}", event)
    await event_bus.publish("dashboard", event)

def _finalize_conversation(
    session: Session,
    conversation: Conversation,
    state: AgentState,
    loop_start: float,
) -> None:
    conversation.total_tokens_in = state.total_tokens_in
    conversation.total_tokens_out = state.total_tokens_out
    conversation.total_cost_usd = state.total_cost_usd
    conversation.latency_ms = int((time.perf_counter() - loop_start) * 1000)
    session.commit()

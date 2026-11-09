# =====================================================================
# FILE: app/services/reporting.py
# =====================================================================
"""Plain-text renderings of plans and execution results."""

from typing import List

from app.models.execution import ExecutionStatus, ProvisioningExecutionResult
from app.models.plan import ProvisioningPlan


def format_plan(plan: ProvisioningPlan) -> str:
    request = plan.request
    lines: List[str] = [
        "MiSOC Provisioning Plan",
        "=======================",
        "",
        f"User:        {request.full_name}",
        f"Username:    {request.username}",
        f"Email:       {request.email}",
        f"Manager:     {request.manager_name}",
        f"Lifecycle:   {plan.lifecycle.value if plan.lifecycle else request.request_type}",
    ]
    if request.requested_tools:
        lines.append(f"Requested:   {', '.join(request.requested_tools)}")
    lines.extend([
        f"Matrix:      {plan.matrix_source}",
        "",
        "CRQ",
        "---",
        f"Description:        {plan.change_description} "
        f"({len(plan.change_description)}/100)",
        f"Change Manager:     {plan.change_manager}",
        f"Change Coordinator: {plan.change_coordinator}",
        f"Support Group:      {plan.change_support_group}",
        "",
        f"Tasks: {plan.task_count} "
        f"(queue {plan.queue_assignee_count}, "
        f"person {plan.named_assignee_count})",
        "",
    ])

    for task in plan.tasks:
        definition = task.definition
        lines.append(
            f"{task.sequence:03d} | {definition.display_name} "
            f"[{definition.resource_key}]"
        )
        lines.append(f"      {task.task_name}")
        lines.append(f"      {task.assignment_label}")
        if task.assignment is not None:
            lines.append(f"      {task.assignment.describe()}")
        if definition.tool_owner:
            lines.append(f"      Owner (info): {definition.tool_owner}")
        lines.append(f"      Source: {definition.source_location}")
        for issue in task.issues:
            lines.append(f"      ! {issue}")
        lines.append("")

    if plan.warnings:
        lines.append("Warnings:")
        lines.extend(f"  - {w}" for w in plan.warnings)
        lines.append("")

    lines.append("Validation:")
    lines.append("  PASS" if plan.is_valid else "  FAIL")
    if plan.errors:
        lines.append("")
        lines.append("Errors:")
        lines.extend(f"  - {e}" for e in plan.errors)

    return "\n".join(lines)


def format_execution(result: ProvisioningExecutionResult) -> str:
    headline = {
        ExecutionStatus.IN_PROGRESS: "Provisioning did not finish",
        ExecutionStatus.SUCCEEDED: "Provisioning successful",
        ExecutionStatus.PARTIAL: "Provisioning PARTIALLY completed",
        ExecutionStatus.CRQ_FAILED: "Provisioning FAILED",
    }[result.status]

    lines = [
        headline,
        "",
        f"Execution: {result.execution_id} (backend: {result.backend})",
        f"User:      {result.user_full_name}",
        f"CRQ:       {result.crq_number or '-'}",
        f"Tasks Created: {len(result.succeeded)} / {len(result.tasks)}",
    ]
    if result.crq_error:
        lines.extend(["", f"CRQ error: {result.crq_error}"])
    if result.execution_error:
        lines.extend(["", f"Error: {result.execution_error}"])

    lines.append("")
    for task in result.tasks:
        marker = {
            "succeeded": "OK  ",
            "failed": "FAIL",
            "not_attempted": "--  ",
        }[task.status.value]
        lines.append(
            f"{marker} {task.sequence:03d} {task.task_id or '':<16} "
            f"{task.resource_key}: {task.task_name}"
        )
        if task.error:
            lines.append(f"          {task.error}")

    if result.failed or result.not_attempted:
        lines.extend([
            "",
            "Do NOT re-run this request. Created records are listed "
            "above; remaining tasks must be completed deliberately.",
            "",
            "Tasks to complete by hand (check the CRQ in Helix first; a "
            "task marked FAIL may already exist):",
        ])
        for task in result.failed + result.not_attempted:
            lines.extend([
                "",
                f"  {task.sequence:03d} {task.task_name}",
                f"      Routed to: {task.assignment or 'unresolved'}",
            ])
            if task.notes:
                lines.append("      Notes:")
                lines.extend(f"        {line}" for line in task.notes.splitlines())
    return "\n".join(lines)

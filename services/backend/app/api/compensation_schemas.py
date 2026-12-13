"""P8-COMP-0.1: additive, explicit development-only Recovery branches."""
from typing import Annotated, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, StrictBool, StrictInt
from app.api.schemas import Strict
from app.api.no_delivery_schemas import P8NDObservation, P8NDInspectionTask
from app.api.recovery_schemas import (ClosureTask, ReconciliationTask, ActionTask,
    AuthorizationIntentTask, InspectionTask, RecoveryTask)

Positive = Annotated[StrictInt, Field(ge=1)]


class Versions(Strict):
    protocol_version: Literal['P8-COMP-0.1']
    expected_version: Positive
    swap_version: Positive
    refund_version: Positive


class Begin(Versions):
    action: Literal['BEGIN_OLD_POSSESSION','BEGIN_OLD_RETURN']


class Authorize(Versions):
    action: Literal['AUTHORIZE_OLD_RETURN']
    operation_id: UUID
    context_hash: str


class Human(Strict):
    protocol_version: Literal['P8-COMP-0.1']
    operation_id: UUID
    context_hash: str
    receipt_id: UUID
    receipt_hash: str
    confirm: StrictBool


class Technician(Human):
    expected_version: Positive
    action: Literal['ATTEST_OLD_POSSESSION']


class Finalize(Versions):
    operation_id: UUID
    context_hash: str
    action: Literal['FINALIZE_COMPENSATION']
    resolution_note: str = Field(min_length=1)


class OldPossession(Strict):
    serial: str
    customer_id: UUID
    swap_id: UUID
    never_accepted: StrictBool


class Observation(Strict):
    protocol_version: Literal['P8-COMP-0.1']
    operation_id: UUID
    context_hash: str
    event_id: UUID
    device_id: UUID
    boot_id: UUID
    seq: Positive
    observed_at: AwareDatetime
    old_possession: OldPossession
    no_delivery: P8NDObservation
    terminal_sealed: StrictBool
    effect_count_delta: Annotated[StrictInt, Field(ge=0,le=1)]
    authorization_id: UUID | None = None
    return_slot_empty: StrictBool


class TerminalAck(Strict):
    protocol_version: Literal['P8-COMP-0.1']
    action: Literal['TERMINAL_ACK']
    operation_id: UUID
    context_hash: str
    finalization_hash: str
    event_id: UUID
    device_id: UUID
    boot_id: UUID
    seq: Positive
    observed_at: AwareDatetime


class Task(Strict):
    protocol_version: Literal['P8-COMP-0.1']
    task_kind: Literal['COMPENSATION_INSPECT','COMPENSATION_COMMITTED','COMPENSATION_RETURN']
    context: dict
    finalization_hash: str | None = None
    effect_allowed: StrictBool
    authorization_id: UUID | None = None
    valid_until: AwareDatetime | None = None
    terminal: dict | None = None


class CompatibleTasks(Strict):
    items: list[Task | ClosureTask | ReconciliationTask | ActionTask | AuthorizationIntentTask
                | InspectionTask | RecoveryTask | P8NDInspectionTask]

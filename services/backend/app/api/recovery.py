"""P8-REC-0.1 evidence endpoints; source authentication remains distinct."""
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from app.api.recovery_schemas import (CustomerConfirmation, LegacyEvidence, StructuredEvidence,
    LegacySettlement, StructuredSettlement, DeviceObservation, RecoveryTasks,
    RecoveryConfirmationReceipt, RecoveryObservationReceipt, PreActionInspection, AuthorizationAcknowledgment, PostActionReceipt)
from app.api.no_delivery_schemas import (P8NDBeginRequest, P8NDTechnicianAttestation,
    P8NDDecideRequest, P8NDCustomerConfirmation, P8NDObservation, P8NDCompatibleTasks)
from app.application import no_delivery
from app.application import recovery as service
from app.application.device import device_actor
from app.api.recovery_schemas import ReconciliationInspection, NoEffectClosure
from app.api import compensation_schemas as comp_dto


def build_router(session, principal, mutation):
    router = APIRouter(tags=['FR12'])

    def device(request: Request, key: str | None = Header(default=None, alias='X-Device-Key'),
               current=Depends(session, scope='function')):
        return device_actor(current, request.app.state.db, key)

    @router.get('/v1/device/recovery-tasks', operation_id='pollRecoveryTasks', response_model=comp_dto.CompatibleTasks, response_model_exclude_unset=True)
    def tasks(request: Request, actor=Depends(device, scope='function'), current=Depends(session, scope='function')):
        if getattr(request.app.state,'compensation_development',False):
            from app.application.compensation import tasks as comp_tasks
            service.assets.station_lock(current,request.app.state.db,actor['station_id'])
            result=comp_tasks(current,request.app.state.db,actor)
            if result is not None:return result
        return service.tasks(current, request.app.state.db, actor)

    @router.post('/v1/device/recovery-observations', status_code=202, operation_id='receiveRecoveryObservation', response_model=RecoveryObservationReceipt)
    def observation(body: comp_dto.Observation | comp_dto.TerminalAck | P8NDObservation | ReconciliationInspection | NoEffectClosure | PostActionReceipt | AuthorizationAcknowledgment | PreActionInspection | DeviceObservation, request: Request, actor=Depends(device, scope='function'),
                    current=Depends(session, scope='function')):
        if isinstance(body,(comp_dto.Observation,comp_dto.TerminalAck)):
            from app.application.compensation import receive
            return receive(request,current,actor,body)
        if isinstance(body, P8NDObservation):
            return no_delivery.receive(current, request.app.state.db, actor, body)
        if isinstance(body, (PreActionInspection, AuthorizationAcknowledgment, PostActionReceipt, NoEffectClosure)):
            from app.application.recovery_inspection import receive
            return receive(current, request.app.state.db, actor, body)
        return service.observe(current, request.app.state.db, actor, body)

    @router.get('/v1/swaps/{swap_id}/recovery', operation_id='getRecovery')
    def get(swap_id: UUID, request: Request, actor=Depends(principal, scope='function'),
            current=Depends(session, scope='function')):
        if getattr(request.app.state,'compensation_development',False):
            from app.application import compensation as comp
            db=request.app.state.db;swap=service.assets.get_row(current,db,'swap_transactions',swap_id)
            service.authorize(current,db,actor,swap)
            if comp.latest(current,db,swap_id):return comp.view(current,db,comp.lock(current,db,swap_id),include_limits=True)
            if swap['state']=='COMPENSATING':
                from sqlalchemy import select
                refunds=db.table('refunds'); payments=db.table('payments')
                version=current.scalar(select(refunds.c.version).join(payments,payments.c.id==refunds.c.payment_id)
                    .where(payments.c.swap_id==swap_id,refunds.c.state=='SUCCEEDED'))
                if version is not None:
                    result=service.get(current,db,actor,swap_id)
                    result['compensation_versions']=dict(expected_version=result['version'],
                        swap_version=swap['version'],refund_version=version)
                    return result
        return service.get(current, request.app.state.db, actor, swap_id)

    @router.post('/v1/swaps/{swap_id}/recovery/evidence', operation_id='recordRecoveryEvidence')
    def record(swap_id: UUID, body: comp_dto.Begin | comp_dto.Authorize | comp_dto.Technician | P8NDBeginRequest | P8NDTechnicianAttestation | P8NDDecideRequest | LegacyEvidence | StructuredEvidence, request: Request,
            key: UUID = Header(alias='Idempotency-Key'), actor=Depends(principal, scope='function'),
            current=Depends(session, scope='function')):
        db = request.app.state.db
        swap = service.assets.get_row(current, db, 'swap_transactions', swap_id)
        service.authorize(current, db, actor, swap, write=True)
        if isinstance(body,(comp_dto.Begin,comp_dto.Authorize,comp_dto.Technician)):
            from app.application.compensation import record as comp_record
            return comp_record(request,current,actor,key,swap_id,body)
        if isinstance(body, (P8NDBeginRequest, P8NDTechnicianAttestation, P8NDDecideRequest)):
            return no_delivery.record(request, current, actor, key, swap_id, body)
        return mutation(request, current, actor, key, body.model_dump(), 200,
            lambda: service.record(current, db, actor, swap_id, body,
                request.app.state.settings.recovery_operation_ttl_seconds))

    @router.post('/v1/swaps/{swap_id}/recovery/confirmations', status_code=201,
                 operation_id='confirmRecovery', response_model=RecoveryConfirmationReceipt)
    def confirm(swap_id: UUID, body: comp_dto.Human | P8NDCustomerConfirmation | CustomerConfirmation, request: Request,
            key: UUID = Header(alias='Idempotency-Key'), actor=Depends(principal, scope='function'),
            current=Depends(session, scope='function')):
        db = request.app.state.db
        swap = service.assets.get_row(current, db, 'swap_transactions', swap_id)
        if actor['user']['role'] != 'CUSTOMER' or swap['customer_id'] != actor['user']['id']:
            raise service.DomainError(403, 'FORBIDDEN')
        if isinstance(body,comp_dto.Human):
            from app.application.compensation import confirmation
            return confirmation(request,current,actor,key,swap_id,body)
        if isinstance(body, P8NDCustomerConfirmation):
            return no_delivery.confirmation(request, current, actor, key, swap_id, body)
        return mutation(request, current, actor, key, body.model_dump(), 201,
            lambda: service.confirmation(current, db, actor, swap_id, body))

    @router.post('/v1/swaps/{swap_id}/recovery/settle', operation_id='settleRecovery')
    def settle(swap_id: UUID, body: comp_dto.Finalize | LegacySettlement | StructuredSettlement, request: Request,
            key: UUID = Header(alias='Idempotency-Key'), actor=Depends(principal, scope='function'),
            current=Depends(session, scope='function')):
        db = request.app.state.db
        swap = service.assets.get_row(current, db, 'swap_transactions', swap_id)
        service.authorize(current, db, actor, swap, write=True)
        if isinstance(body,comp_dto.Finalize):
            from app.application.compensation import finalize
            return finalize(request,current,actor,key,swap_id,body)
        return mutation(request, current, actor, key, body.model_dump(), 200,
            lambda: service.settle(current, db, actor, swap_id, body))

    return router

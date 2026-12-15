const protocol_version = '0.3';
const stage = 'NO_DELIVERY_INSPECTION';
const purpose = 'VERIFY_NO_DELIVERY';
type Link = { operation_id: string; context_hash: string; expected_serial: string; expires_at: string;
  protocol_version: string; purpose: string };
type Proof = { id: string; operation_id: string; source_kind: 'SIMULATOR' | 'CUSTOMER' | 'TECHNICIAN';
  stage: string; confirmed: boolean | null; reference_receipt_id: string | null;
  payload_hash: string; observed_at: string; received_at: string };
type Context = Link & { swap_id: string; case_id: string; station_id: string; device_id: string;
  customer_id: string; created_by: string; new_battery_id: string; supply_compartment_id: string;
  return_compartment_id: string; base_swap_version: number; base_case_version: number;
  created_at: string; predecessor_id?: string };
type Certificate = { certificate_id: string; operation_id: string; receipt_id: string; receipt_hash: string;
  context_hash: string; swap_id: string; case_id: string; serial: string; valid_until: string; validated_at: string;
  technician_attestation_id: string; customer_attestation_id: string; payment_id: string };
export type Projection = Link & { stage: string; receipt_id: string | null; receipt_hash: string | null; confirmation_status: string };
export type NDView = { protocol_version?: string; swap_id?: string; id?: string; customer_id?: string;
  case_id?: string; version: number; state?: string; active_operation?: unknown;
  operation?: Context; proofs?: Proof[]; certificate?: Certificate | null; recovery_confirmation?: Projection;
  new_pin_delivered?: string; old_pin_settled?: boolean; compensation_versions?: unknown; compensation_confirmation?: unknown };
export type Choice = { label: string; endpoint: 'evidence' | 'confirmations'; body: object };
const uuid = (s: unknown) => typeof s === 'string' && /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(s);
const hash = (s: unknown) => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s);
export function isND(v: NDView) {
  return v.protocol_version === protocol_version || v.recovery_confirmation?.protocol_version === protocol_version;
}
export function facts(v: NDView, now: number) {
  const proofs = v.proofs ?? [];
  const sim = proofs.find(p => p.source_kind === 'SIMULATOR');
  const tech = proofs.find(p => p.source_kind === 'TECHNICIAN');
  const customer = proofs.find(p => p.source_kind === 'CUSTOMER');
  const deadline = Math.min(...proofs.flatMap(p => [Date.parse(p.observed_at), Date.parse(p.received_at)])) + 15000;
  const rejected = [tech, customer].some(p => p?.confirmed === false);
  const expired = Date.parse((v.operation ?? v.recovery_confirmation)?.expires_at ?? '') <= now;
  return { sim, tech, customer, deadline, rejected, expired };
}

export function choices(v: NDView, id: string, role: string, owner: string, serial: string, note: string, now = Date.now()): Choice[] {
  if (!uuid(id) || !uuid(owner) || v.compensation_versions || v.compensation_confirmation) return [];
  const op = role === 'CUSTOMER' ? v.recovery_confirmation : v.operation;
  const options: Choice[] = [];
  const evidence = (label: string, statement: object) => options.push({ label, endpoint: 'evidence',
    body: { protocol_version, expected_version: v.version, note: note.trim(), statement } });
  const techRole = role === 'TECHNICIAN' && v.swap_id === id && Number.isSafeInteger(v.version) && v.version > 0;
  if (!op) {
    if (techRole && !v.protocol_version && !v.active_operation && v.state && v.state !== 'RESOLVED')
      evidence('Bắt đầu xác minh chưa giao pin', { kind: 'BEGIN_OPERATION', purpose });
    return options;
  }
  if (op.protocol_version !== protocol_version || op.purpose !== purpose || !uuid(op.operation_id)
      || !hash(op.context_hash) || !op.expected_serial || !Number.isFinite(Date.parse(op.expires_at))) return [];
  const link = { protocol_version, stage, operation_id: op.operation_id, context_hash: op.context_hash };
  if (role === 'CUSTOMER') {
    const p = v.recovery_confirmation!;
    if (v.id !== id || v.customer_id !== owner || !['REVIEW_REQUIRED','COMPENSATING'].includes(v.state ?? '')
        || p.stage !== stage || p.confirmation_status !== 'AVAILABLE' || Date.parse(p.expires_at) <= now
        || !uuid(p.receipt_id) || !hash(p.receipt_hash)) return [];
    return [true, false].map(confirm => ({ endpoint: 'confirmations',
      label: confirm ? 'Tôi xác nhận chưa nhận pin mới' : 'Tôi từ chối xác nhận',
      body: { ...link, receipt_id: p.receipt_id, receipt_hash: p.receipt_hash, confirm } }));
  }
  const ctx = v.operation!;
  if (!techRole || v.protocol_version !== protocol_version || ctx.swap_id !== id || !uuid(v.case_id)
      || ctx.case_id !== v.case_id || !Array.isArray(v.proofs)) return [];
  const { sim, tech, customer, deadline, rejected, expired } = facts(v, now);
  if (new Set(v.proofs.map(p => p.source_kind)).size !== v.proofs.length ||
      v.proofs.some(p => !uuid(p.id) || !hash(p.payload_hash) || p.stage !== stage || p.operation_id !== op.operation_id
        || (p.source_kind === 'SIMULATOR' ? p.reference_receipt_id !== null :
          !['TECHNICIAN','CUSTOMER'].includes(p.source_kind) || !sim || p.reference_receipt_id !== sim.id))) return [];
  if (expired || rejected) {
    evidence('Tạo lượt kiểm tra kế tiếp', { kind: 'BEGIN_OPERATION', purpose, predecessor_id: op.operation_id });
    return options;
  }
  if (!sim || ctx.created_by !== owner || v.certificate || !(deadline > now)) return [];
  const ref = { ...link, receipt_id: sim.id, receipt_hash: sim.payload_hash };
  if (!tech && serial.trim() === ctx.expected_serial) {
    for (const observation of ['CONFIRM', 'REJECT'])
      evidence(observation === 'CONFIRM' ? 'Xác nhận chưa giao pin' : 'Từ chối bằng chứng',
        { ...ref, kind: 'TECHNICIAN_ATTEST', actual_serial: serial.trim(), observation });
  }
  if (tech?.confirmed === true && customer?.confirmed === true)
    evidence('Yêu cầu Backend cấp chứng nhận', { ...ref, kind: 'VERIFY_NO_DELIVERY_DECIDE' });
  return options;
}

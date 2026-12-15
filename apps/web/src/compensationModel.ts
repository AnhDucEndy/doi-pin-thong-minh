export const protocol = 'P8-COMP-0.1';
type Versions = { expected_version: number; swap_version: number; refund_version: number };
type Link = { operation_id: string; context_hash: string };
type Stage = 'POSSESSION' | 'PRE' | 'POST';
type Limits = { expires_at: string; proof_deadline: string | null; terminal_ack: boolean };
type Projection = Link & { limits?: Limits; protocol_version: string; stage: Stage; old_serial: string; closed: boolean;
  confirmed: boolean | null; receipt_id: string | null; receipt_hash: string | null };
type Proof = { id: string; source_kind: string; payload_hash: string; confirmed: boolean | null; observed_at: string };
export type View = Partial<Link> & {
  limits?: Limits;
  state: string; version: number; id?: string; customer_id?: string; swap_id?: string;
  protocol_version?: string; compensation_versions?: Versions; compensation_confirmation?: Projection;
  swap_version?: number; refund_version?: number; expires_at?: string; returning?: boolean;
  old_serial?: string; proofs?: Proof[]; new_pin_delivered?: string; old_pin_settled?: boolean;
};
const uuid = (s: unknown) => typeof s === 'string' && /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(s);
const hash = (s: unknown) => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s);
const version = (n: unknown) => typeof n === 'number' && Number.isSafeInteger(n) && n > 0;
const linked = (v: Partial<Link>) => uuid(v.operation_id) && hash(v.context_hash);
export const explanations = {
  POSSESSION: 'Pin cũ vẫn do khách hàng giữ và chưa từng được tủ tiếp nhận.',
  PRE: 'Pin cũ đang trong ngăn trả. Khách hàng đã trình pin này và chưa nhận lại.',
  POST: 'Khách hàng đã nhận lại đúng pin cũ từ ngăn trả.',
};
export function isCompensation(v: View) {
  return v.protocol_version === protocol || !!v.compensation_versions || !!v.compensation_confirmation;
}
export type Decision = { label: string; endpoint: 'evidence' | 'confirmations' | 'settle'; body: Record<string, unknown> };
export function decisions(v: View, id: string, role: string, owner: string, note = '', now = Date.now()): Decision[] {
  const actions: Decision[] = [];
  const add = (label: string, endpoint: Decision['endpoint'], body: object) =>
    actions.push({ label, endpoint, body: { protocol_version: protocol, ...body } });
  const attest = (link: Link, receipt_id: string, receipt_hash: string, tech: boolean) => {
    for (const confirm of [true, false]) {
      add(confirm ? 'Xác nhận đúng' : 'Từ chối xác nhận', tech ? 'evidence' : 'confirmations', {
        ...link, receipt_id, receipt_hash, confirm,
        ...(tech ? { action: 'ATTEST_OLD_POSSESSION', expected_version: v.version } : {}),
      });
    }
  };
  if (!uuid(id)) return [];
  if (role === 'CUSTOMER') {
    const p = v.compensation_confirmation;
    if (v.id === id && owner && v.customer_id === owner && v.state === 'COMPENSATING' &&
        p?.protocol_version === protocol && p.closed === false && p.confirmed === null &&
        p.old_serial?.trim() && Object.hasOwn(explanations, p.stage) && linked(p) && uuid(p.receipt_id) && hash(p.receipt_hash))
      attest({ operation_id: p.operation_id, context_hash: p.context_hash }, p.receipt_id!, p.receipt_hash!, false);
    return actions;
  }
  if (role !== 'TECHNICIAN' || v.swap_id !== id || !version(v.version) || v.state === 'RESOLVED' ||
      v.new_pin_delivered !== 'NO') return [];
  const versions = { expected_version: v.version, swap_version: v.compensation_versions?.swap_version ?? v.swap_version,
    refund_version: v.compensation_versions?.refund_version ?? v.refund_version };
  if (!version(versions.swap_version) || !version(versions.refund_version)) return [];
  if (v.protocol_version === '0.3' && v.compensation_versions?.expected_version === v.version) {
    add('Kiểm tra pin khách đang giữ', 'evidence', { ...versions, action: 'BEGIN_OLD_POSSESSION' });
    add('Bắt đầu quy trình trả pin cũ', 'evidence', { ...versions, action: 'BEGIN_OLD_RETURN' });
    return actions;
  }
  if (v.protocol_version !== protocol || v.compensation_versions || !linked(v) || !v.old_serial?.trim() ||
      typeof v.returning !== 'boolean' || !(Date.parse(v.expires_at ?? '') > now) || !Array.isArray(v.proofs)) return [];
  const link = { operation_id: v.operation_id!, context_hash: v.context_hash! };
  const by = new Map(v.proofs.map(p => [p.source_kind, p]));
  const allowed = ['SIMULATOR', 'TECHNICIAN', 'CUSTOMER'];
  if (v.returning) allowed.push('AUTHORIZATION','POST_SIMULATOR','POST_TECHNICIAN','POST_CUSTOMER');
  if (by.size !== v.proofs.length || new Set(v.proofs.map(p => p.id)).size !== by.size ||
      v.proofs.some(p => !allowed.includes(p.source_kind) || !uuid(p.id) || !hash(p.payload_hash) ||
        !Number.isFinite(Date.parse(p.observed_at)) || p.confirmed === false)) return [];
  const complete = (prefix: string) => by.has(prefix + 'SIMULATOR') &&
    ['TECHNICIAN','CUSTOMER'].every(k => by.get(prefix + k)?.confirmed === true);
  const post = by.has('POST_SIMULATOR');
  if ((post || by.has('POST_TECHNICIAN') || by.has('POST_CUSTOMER')) && (!post || !by.has('AUTHORIZATION'))) return [];
  if (by.has('AUTHORIZATION') && !complete('')) return [];
  const prefix = post ? 'POST_' : '';
  const receipt = by.get(prefix + 'SIMULATOR');
  if (receipt && !by.has(prefix + 'TECHNICIAN')) attest(link, receipt.id, receipt.payload_hash, true);
  if (complete('') && v.returning && !by.has('AUTHORIZATION'))
    add('Cấp phép trả đúng pin cũ', 'evidence', { ...versions, ...link, action: 'AUTHORIZE_OLD_RETURN' });
  if (complete('') && (!v.returning || complete('POST_')))
    add('Chốt bù trừ', 'settle', { ...versions, ...link, action: 'FINALIZE_COMPENSATION', resolution_note: note.trim() });
  return actions;
}

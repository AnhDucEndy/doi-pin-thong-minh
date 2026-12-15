import test from 'node:test';
import assert from 'node:assert/strict';
import { choices } from '../src/noDeliveryModel.ts';
const id = crypto.randomUUID(), owner = crypto.randomUUID(), case_id = crypto.randomUUID();
const now = Date.now(), at = new Date(now).toISOString();
const op = { operation_id: crypto.randomUUID(), purpose:'VERIFY_NO_DELIVERY', protocol_version:'0.3',
  swap_id:id, case_id, created_by:owner, context_hash:'a'.repeat(64), expected_serial:'S01-B002',
  expires_at:new Date(now+120000).toISOString() };
const sim={source_kind:'SIMULATOR', stage:'NO_DELIVERY_INSPECTION', operation_id:op.operation_id, id:crypto.randomUUID(),
  payload_hash:'b'.repeat(64), reference_receipt_id:null, received_at:at, observed_at:at, confirmed:null};
const tech={...sim,source_kind:'TECHNICIAN',confirmed:true,reference_receipt_id:sim.id,id:crypto.randomUUID()};
const user={...tech,source_kind:'CUSTOMER',id:crypto.randomUUID()};
const view={case_id,swap_id:id,version:6,operation:op,protocol_version:'0.3',proofs:[sim,tech,user]};
const get=(override={},when=now)=>choices({...view,...override},id,'TECHNICIAN',owner,'S01-B002','note',when);
test('decision binds exact case version and receipt, never supplies NO',()=>{
  assert.deepEqual(get()[0].body,{protocol_version:'0.3',expected_version:6,note:'note',statement:{
    protocol_version:'0.3',kind:'VERIFY_NO_DELIVERY_DECIDE',stage:sim.stage,operation_id:op.operation_id,
    context_hash:op.context_hash,receipt_id:sim.id,receipt_hash:sim.payload_hash}});
  assert.equal(get({certificate:{}}).length,0);
});
test('attestation requires creator, observed serial and current simulator',()=>{
  const initial={...view,proofs:[sim]};
  assert.deepEqual(get(initial).map(x=>x.body.statement.observation),['CONFIRM','REJECT']);
  for(const [role,who,serial] of [['ADMIN',owner,op.expected_serial],['TECHNICIAN',id,op.expected_serial],['TECHNICIAN',owner,'other']])
    assert.deepEqual(choices(initial,id,role,who,serial,'n',now),[]);
  for(const proofs of [[],[sim,sim],[sim,tech,{...user,reference_receipt_id:id}],[{...sim,operation_id:id}]])
    assert.deepEqual(get({proofs}),[]);
});
test('proof expiry does not allow renewal before operation expiry',()=>{
  assert.deepEqual(get({},now+15000),[]);
  assert.equal(get({},now+120000)[0].body.statement.predecessor_id,op.operation_id);
  assert.equal(get({proofs:[sim,{...tech,confirmed:false}]})[0].body.statement.kind,'BEGIN_OPERATION');
});
test('owner explicit true/false only, no financial or case fields',()=>{
  const p={...op,stage:sim.stage,receipt_id:sim.id,receipt_hash:sim.payload_hash,confirmation_status:'AVAILABLE'};
  const options=(status,who=owner)=>choices({id,customer_id:owner,state:'REVIEW_REQUIRED',recovery_confirmation:{...p,confirmation_status:status}},id,'CUSTOMER',who,'','',now);
  assert.deepEqual(options('AVAILABLE').map(o=>o.body.confirm),[true,false]);
  assert(!('expected_version' in options('AVAILABLE')[0].body));
  assert.deepEqual(options('AVAILABLE',id),[]);
  for (const s of ['UNAVAILABLE','EXPIRED','CONFIRMED','REJECTED','REVOKED','CONSUMED'])assert.deepEqual(options(s),[]);
});

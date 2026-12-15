import { test, expect, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import * as tech from '../e2e-technician/fixtures';
import * as admin from '../e2e-admin/fixtures';
import * as buyer from '../e2e-customer/fixtures';

const protocol_version = 'P8-COMP-0.1';
const operation_id = randomUUID(), context_hash = 'a'.repeat(64);
const link = {operation_id,context_hash};
const proof = (source_kind:string,confirmed:boolean|null=null) => ({
  source_kind, confirmed, id:randomUUID(), payload_hash:source_kind.startsWith('POST_')?'c'.repeat(64):'b'.repeat(64),
  observed_at:new Date().toISOString(),
});
const panel = (p:Page) => p.getByRole('region',{name:'Bù trừ pin cũ'});
const button = (p:Page,name:string) => panel(p).getByRole('button',{name,exact:true});
async function recovery(page:Page, returning:boolean, readOnly=false) {
  const ui=readOnly?admin:tech;
  const base=await ui.fixture(page);
  const id=admin.swapid;
  const versions={expected_version:4,swap_version:5,refund_version:3};
  const start={protocol_version:'0.3',case_id:randomUUID(),swap_id:id,version:4,new_pin_delivered:'NO',old_pin_settled:false,compensation_versions:versions};
  const m={view:start as any, posts:[] as any[], lose:false, status:200};
  function begin(){
    m.view={...start,protocol_version,...link,compensation_versions:undefined,version:5,state:'EVIDENCE_RECORDED',
      swap_version:5,refund_version:3,old_serial:'OLD-012',returning,expires_at:new Date(Date.now()+120000).toISOString(),proofs:[]};
  }
  function append(...entries:any[]){m.view.proofs.push(...entries);m.view.version+=entries.length;}
  if(readOnly)begin();
  await page.route('**/v1/swaps/'+id+'/recovery**',async route=>{
    const req=route.request();
    if(req.method()==='GET')return route.fulfill({json:m.view});
    const body=req.postDataJSON();
    m.posts.push({path:new URL(req.url()).pathname,key:req.headers()['idempotency-key'],body});
    if(m.lose)return route.abort();
    if(m.status!==200)return route.fulfill({status:m.status,json:{code:({401:'SESSION_REVOKED',403:'FORBIDDEN',409:'VERSION_CONFLICT',422:'EVENT_STALE'} as Record<number,string>)[m.status]}});
    if(body.action.startsWith('BEGIN_'))begin();
    else if(body.action==='ATTEST_OLD_POSSESSION')append(proof(m.view.proofs.some((p:any)=>p.source_kind==='POST_SIMULATOR')?'POST_TECHNICIAN':'TECHNICIAN',body.confirm));
    else if(body.action==='AUTHORIZE_OLD_RETURN')append(proof('AUTHORIZATION'));
    else if(body.action==='FINALIZE_COMPENSATION')Object.assign(m.view,{state:'RESOLVED',old_pin_settled:true,version:m.view.version+1,swap_version:6});
    return route.fulfill({json:m.view});
  });
  await ui.login(page);await ui.nav(page,'Recovery');
  await page.getByLabel('ID phiên',{exact:true}).fill(id);
  await page.getByRole('button',{name:'Tra cứu trạng thái Backend'}).click();
  await expect(panel(page)).toBeVisible();
  return {m,append,base,versions};
}
for(const returning of [false,true])test('Technician '+(returning?'PRE to POST':'POSSESSION')+' exact bindings',async({page},info)=>{
  if(returning)await page.setViewportSize({width:375,height:812});
  const {m,append,versions,base}=await recovery(page,returning);
  await button(page,returning?'Bắt đầu quy trình trả pin cũ':'Kiểm tra pin khách đang giữ').click();
  await expect(panel(page)).toContainText('OLD-012');
  expect(m.posts[0].body).toEqual({protocol_version,...versions,action:returning?'BEGIN_OLD_RETURN':'BEGIN_OLD_POSSESSION'});
  for(const post of returning?[false,true]:[false]){
    const prefix=post?'POST_':'';
    const receipt=proof(prefix+'SIMULATOR');
    append(receipt);
    const expected_version=m.view.version;
    await expect(button(page,'Xác nhận đúng')).toBeEnabled();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();
    if(post)await tech.capture(page,info,'post-mobile');
    await button(page,'Xác nhận đúng').click();
    await expect(button(page,'Xác nhận đúng')).toHaveCount(0);
    expect(m.posts.at(-1).body).toEqual({protocol_version,expected_version,...link,action:'ATTEST_OLD_POSSESSION',
      receipt_id:receipt.id,receipt_hash:receipt.payload_hash,confirm:true});
    append(proof(prefix+'CUSTOMER',true));
    if(returning&&!post){
      await button(page,'Cấp phép trả đúng pin cũ').click();
      await expect(panel(page)).toContainText('Chờ biên nhận trả pin');
      expect(m.posts.at(-1).body).toEqual({protocol_version,...link,...versions,action:'AUTHORIZE_OLD_RETURN',expected_version:8});
      await expect(button(page,'Chốt bù trừ')).toHaveCount(0);
    }
  }
  await panel(page).getByLabel('Ghi chú chốt bù trừ').fill(' Đã kiểm tra ');
  const version=m.view.version;
  await button(page,'Chốt bù trừ').click();await expect(panel(page)).toContainText('RESOLVED');
  expect(m.posts.at(-1).body).toEqual({protocol_version,...versions,...link,action:'FINALIZE_COMPENSATION',expected_version:version,resolution_note:'Đã kiểm tra'});
  expect(m.posts.at(-1).path).toMatch(/[/]settle$/);
  expect(new Set(m.posts.map(p=>p.key)).size).toBe(m.posts.length);
  expect(base.posts).toHaveLength(0);
});
test('Admin reads compensation without physical authority',async({page})=>{
  const {m}=await recovery(page,true,true);
  await expect(panel(page)).toContainText('OLD-012');
  await expect(panel(page).getByRole('button')).toHaveCount(1);
  expect(m.posts).toHaveLength(0);
});
test('Lost response only permits exact explicit replay',async({page})=>{
  const {m}=await recovery(page,false);m.lose=true;
  await button(page,'Kiểm tra pin khách đang giữ').click();
  await expect(button(page,'Gửi lại đúng yêu cầu trước')).toBeEnabled();
  expect(m.posts).toHaveLength(1);m.lose=false;
  await button(page,'Gửi lại đúng yêu cầu trước').click();
  await expect(panel(page)).toContainText('OLD-012');expect(m.posts[1]).toEqual(m.posts[0]);
});
for(const status of [401,403,409,422])test('Compensation refusal '+status,async({page})=>{
  const {m}=await recovery(page,false);m.status=status;
  await button(page,'Kiểm tra pin khách đang giữ').click();
  if(status===401)await expect(page.getByLabel('Tên tài khoản')).toBeVisible();
  else await expect(panel(page).getByRole('alert')).toBeVisible();
  expect(m.posts).toHaveLength(1);
});
for(const stage of ['POSSESSION','PRE','POST'])test('Customer decision '+stage,async({page})=>{
  const model=await buyer.fixture(page);
  const p={protocol_version,...link,old_serial:'OLD-123',stage,confirmed:null as boolean|null,closed:false,
    receipt_id:randomUUID(),receipt_hash:'e'.repeat(64)};
  model.current={...buyer.swap('COMPENSATING'),...{compensation_confirmation:p}};
  const posts:any[]=[];
  await page.route('**/v1/swaps/*/recovery/confirmations',async route=>{
    const body=route.request().postDataJSON();posts.push(body);p.confirmed=body.confirm;
    await route.fulfill({status:201,json:{id:randomUUID(),operation_id,accepted:true,confirmed:body.confirm}});
  });
  await buyer.login(page);await buyer.sessions(page);
  await expect(panel(page)).toContainText(stage);expect(posts).toHaveLength(0);
  await expect(button(page,'Chốt bù trừ')).toHaveCount(0);
  const confirm=stage!=='PRE';
  await button(page,confirm?'Xác nhận đúng':'Từ chối xác nhận').click();
  await expect(panel(page)).toContainText(confirm?'Bạn đã xác nhận đúng':'Bạn đã từ chối');
  expect(posts).toEqual([{protocol_version,...link,receipt_id:p.receipt_id,receipt_hash:p.receipt_hash,confirm}]);
  await expect(button(page,'Xác nhận đúng')).toHaveCount(0);
});
test('Customer stale receipt never silently replaced',async({page})=>{
  const model=await buyer.fixture(page);
  const p={protocol_version,...link,old_serial:'OLD-123',stage:'PRE',confirmed:null,closed:false,receipt_id:randomUUID(),receipt_hash:'e'.repeat(64)};
  model.current={...buyer.swap('COMPENSATING'),...{compensation_confirmation:p}};
  await buyer.login(page);await buyer.sessions(page);
  await expect(button(page,'Xác nhận đúng')).toBeEnabled();
  p.receipt_id=randomUUID();p.stage='POST';
  await button(page,'Xác nhận đúng').click();
  await expect(panel(page)).toContainText('Bằng chứng hoặc phiên bản đã đổi');
  expect(model.posts.filter(p=>p.path.endsWith('/confirmations'))).toHaveLength(0);
});

test('Closed compensation does not imply successful delivery or active controls', async({page})=>{
  const model=await buyer.fixture(page);
  model.history=[{...buyer.swap('CLOSED_COMPENSATED'),closed_at:new Date().toISOString(),
    ...{compensation_confirmation:{protocol_version,...link,old_serial:'OLD-123',stage:'POST',
      confirmed:true,closed:true,receipt_id:randomUUID(),receipt_hash:'c'.repeat(64)}}}];
  await buyer.login(page);await buyer.sessions(page);
  await page.getByRole('button',{name:'Lịch sử đổi pin',exact:true}).click();
  await page.getByRole('button',{name:/Xem chi tiết →/}).first().click();
  await expect(panel(page)).toContainText('Không giao pin mới');
  await expect(panel(page)).toContainText('khóa trạm cần được kiểm tra riêng');
  await expect(button(page,'Xác nhận đúng')).toHaveCount(0);
  await expect(page.getByText('Đổi pin mô phỏng đã hoàn tất',{exact:false})).toHaveCount(0);
});
test('Settlement and terminal ACK are independent read states', async({page})=>{
  const {m}=await recovery(page,true,true);
  m.view.state='RESOLVED';
  m.view.limits={expires_at:m.view.expires_at,proof_deadline:null,terminal_ack:false};
  await expect(panel(page)).toContainText('Chờ Terminal ACK');
  m.view.limits.terminal_ack=true;
  await expect(panel(page)).toContainText('Đã nhận Terminal ACK');
  await expect(panel(page)).not.toContainText('Trạm vẫn bị khóa');
  expect(m.posts).toHaveLength(0);
});

test('A fresh POST does not reset the original PRE deadline', async({page})=>{
  const {m,append}=await recovery(page,true);
  await button(page,'Bắt đầu quy trình trả pin cũ').click();
  await expect(panel(page)).toContainText('OLD-012');
  append(proof('SIMULATOR'),proof('TECHNICIAN',true),proof('CUSTOMER',true),
    proof('AUTHORIZATION'),proof('POST_SIMULATOR'));
  m.view.limits={expires_at:m.view.expires_at,proof_deadline:new Date(Date.now()-1000).toISOString(),terminal_ack:false};
  await expect(panel(page)).toContainText('Bằng chứng còn tối đa 0 giây');
  await expect(button(page,'Xác nhận đúng')).toBeDisabled();
  expect(m.posts).toHaveLength(1);
});

test('Expired operation hides decisions but retains proof and expiry',async({page})=>{
  const {m,append}=await recovery(page,false);
  await button(page,'Kiểm tra pin khách đang giữ').click();
  await expect(panel(page)).toContainText('OLD-012');
  m.view.expires_at=new Date(Date.now()-1000).toISOString();append(proof('SIMULATOR'));
  await expect(panel(page)).toContainText('Đã đến hạn');
  await expect(button(page,'Xác nhận đúng')).toHaveCount(0);
  expect(m.posts).toHaveLength(1);
});

test('Customer cannot decide for a different owner',async({page})=>{
  const model=await buyer.fixture(page);
  model.current={...buyer.swap('COMPENSATING'),customer_id:'different-user',...{compensation_confirmation:{
    protocol_version,...link,old_serial:'SENSITIVE-OLD',stage:'POSSESSION',confirmed:null,closed:false,
    receipt_id:randomUUID(),receipt_hash:'e'.repeat(64)}}};
  await buyer.login(page);await buyer.sessions(page);
  await expect(page.getByRole('region',{name:'Chi tiết phiên đổi pin'})).toContainText(buyer.swapId);
  await expect(panel(page)).toHaveCount(0);
  await expect(page.getByText('SENSITIVE-OLD')).toHaveCount(0);
});
test('Technician must review a changed version before submitting again',async({page})=>{
  const {m}=await recovery(page,false);
  const start=button(page,'Kiểm tra pin khách đang giữ');
  await start.focus();await expect(start).toBeFocused();
  m.view.version++;m.view.compensation_versions.expected_version++;
  await page.keyboard.press('Enter');
  await expect(panel(page)).toContainText('Bằng chứng hoặc phiên bản đã đổi');
  expect(m.posts).toHaveLength(0);
});

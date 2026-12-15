import {test,expect,type Page} from '@playwright/test';
import {randomUUID} from 'node:crypto';
import * as tech from '../e2e-technician/fixtures';
import * as buyer from '../e2e-customer/fixtures';

const owner=randomUUID(), id=buyer.swapId, case_id=randomUUID();
const link={protocol_version:'0.3',operation_id:randomUUID(),context_hash:'a'.repeat(64),purpose:'VERIFY_NO_DELIVERY',expected_serial:'S01-B002'};
const receipt={id:randomUUID(),stage:'NO_DELIVERY_INSPECTION',operation_id:link.operation_id,source_kind:'SIMULATOR',
  reference_receipt_id:null,payload_hash:'b'.repeat(64),confirmed:null};
const panel=(page:Page)=>page.getByRole('region',{name:'Xác minh chưa giao pin'});
async function loginId(page:Page,role:string) {
  await page.route('**/v1/auth/login',route=>route.fulfill({json:{access_token:'fixture',user:{id:owner,role,state:'ACTIVE',username:'demo'}}}));
}
for(const mode of ['stale','conflict','denied','lost']) test('0.3 Technician '+mode,async({page})=>{
  await tech.fixture(page);await loginId(page,'TECHNICIAN');
  const time=new Date(Date.now()-(mode==='stale'?16000:0)).toISOString();
  const view={protocol_version:'0.3',swap_id:id,case_id,version:3,operation:{...link,case_id,swap_id:id,created_by:owner,
    expires_at:new Date(Date.now()+120000).toISOString()},proofs:[{...receipt,observed_at:time,received_at:time}],certificate:null};
  const posts:any[]=[];
  await page.route('**/v1/swaps/'+id+'/recovery**',route=>{
    const req=route.request();
    if(req.method()==='GET')return route.fulfill({json:view});
    posts.push([req.headers()['idempotency-key'],req.postDataJSON()]);
    if(mode==='lost')return route.abort();
    const denied=mode==='denied';
    return route.fulfill({status:denied?403:409,json:{code:denied?'FORBIDDEN':'VERSION_CONFLICT'}});
  });
  await tech.login(page);await tech.nav(page,'Recovery');
  await page.getByLabel('ID phiên',{exact:true}).fill(id);
  await page.getByText('Tra cứu trạng thái Backend').click();
  await panel(page).getByLabel('Ghi chú xác minh').fill('Kiểm tra');
  await panel(page).getByLabel('Serial pin cấp đã kiểm tra').fill('S01-B002');
  if(mode==='stale'){
    await expect(panel(page)).toContainText('Bằng chứng đã cũ');
    await expect(panel(page).getByRole('button')).toHaveCount(0);
    expect(posts).toHaveLength(0);return;
  }
  await panel(page).getByText('Từ chối bằng chứng').click();
  if(mode==='lost'){
    const replay=panel(page).getByText(/Đối chiếu yêu cầu/);
    await expect(replay).toBeVisible();expect(posts).toHaveLength(1);
    await replay.click();await expect.poll(()=>posts.length).toBe(2);expect(posts[0]).toEqual(posts[1]);
  } else {
    await expect(panel(page)).toContainText(mode==='denied'?'FORBIDDEN':'VERSION_CONFLICT');
    expect(posts).toHaveLength(1);
  }
  expect(posts[0][1].statement.observation).toBe('REJECT');
});
for(const own of [true,false]) test('0.3 Customer owner '+own,async({page})=>{
  const m=await buyer.fixture(page);await loginId(page,'CUSTOMER');
  const projection={...link,receipt_id:receipt.id,receipt_hash:receipt.payload_hash,stage:receipt.stage,
    expires_at:new Date(Date.now()+120000).toISOString(),confirmation_status:'AVAILABLE'};
  m.current=Object.assign(buyer.swap('REVIEW_REQUIRED'),{customer_id:own?owner:randomUUID(),recovery_confirmation:projection});
  const posts:any[]=[];
  await page.route('**/recovery/confirmations',route=>{
    posts.push(route.request().postDataJSON());projection.confirmation_status='REJECTED';
    return route.fulfill({status:201,json:{accepted:true,confirmed:false,operation_id:link.operation_id,id:randomUUID()}});
  });
  await buyer.login(page);await buyer.sessions(page);
  await expect(page.getByText('Chi tiết phiên',{exact:true})).toBeVisible();
  if(!own){await expect(panel(page)).toHaveCount(0);return;}
  await expect(panel(page)).toBeVisible();expect(posts).toHaveLength(0);
  await panel(page).getByText('Tôi từ chối xác nhận').click();
  await expect(panel(page)).toContainText('Đã từ chối');
  expect(posts).toHaveLength(1);expect(posts[0].confirm).toBe(false);
  expect(posts[0]).not.toHaveProperty('expected_version');
});

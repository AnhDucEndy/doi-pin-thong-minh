import { useCallback, useState } from 'react';
import type { Api } from './api';
import type { ReadState, Slot, Station } from './adminModel';
import type { ScopedStation } from './technicianModel';
import { uuidPattern } from './technicianModel';
import { allPages, operationalNames } from './adminModel';
import { stationLabels } from './customerModel';
import { Feedback, useResource } from './CustomerUI';
import { ActionFeedback, AdminHeading as Heading, useAdminAction as useAction } from './AdminUI';

export function TechnicianStations({ api, scope }: { api: Api; scope: ReadState<ScopedStation[]> }) {
  const [selected, setSelected] = useState('');
  return <section className="admin-space"><Heading eyebrow="PHẠM VI KỸ THUẬT" title="Trạm và ngăn được phép truy cập" description="Danh sách chỉ gồm trạm được Backend cho phép đọc detail tại lần kiểm tra quyền. Không suy phân công từ heartbeat hoặc thiết bị." refresh={scope.refresh}/>
    <Feedback loading={scope.loading} error={scope.error} retry={scope.refresh} empty={!scope.data?.length && 'Chưa có trạm được Backend cho phép truy cập.'}/>
    {!scope.error && <><div className="station-grid">{scope.data?.map(station => <article className="card" key={station.station_id}><span className="badge">{stationLabels[station.operational_state] ?? station.operational_state}</span><h3>{station.name}</h3><p>{station.address}</p><p>{station.available_count} pin khả dụng theo projection</p><button onClick={() => setSelected(station.station_id)}>Kiểm tra trạm {station.name}</button></article>)}</div>
    {selected && scope.data?.some(station => station.station_id === selected) && <StationDetail key={selected} api={api} id={selected} onChanged={scope.refresh}/>}</>}
  </section>;
}
function StationDetail({ api, id, onChanged }: { api: Api; id: string; onChanged: () => void }) {
  const load = useCallback(async () => ({ station: await api<Station>('/v1/stations/' + id), slots: await allPages<Slot>(api, `/v1/stations/${id}/compartments`) }), [api, id]);
  const detail = useResource('tech-station:' + id, load, 3000); const action = useAction(api);
  return <section className="card" aria-label="Chi tiết trạm kỹ thuật"><Heading eyebrow="KIỂM TRA TẠI TRẠM" title={detail.data?.station.name ?? 'Chi tiết trạm'} refresh={detail.refresh}/><Feedback loading={detail.loading} error={detail.error} retry={detail.refresh}/><ActionFeedback api={api} action={action}/>
    {detail.data && <><p>Phục vụ: {operationalNames[detail.data.station.state]} · phiên bản {detail.data.station.version}</p><p className="message">Cửa, cảm biến pin và trạng thái phục vụ độc lập. Restore phải có SNAPSHOT mới, hợp lệ và qua kiểm tra của hệ thống; không có nút mở cửa.</p>
      <Feedback empty={!detail.data.slots.length && 'Trạm chưa có ngăn trong phạm vi truy cập.'}/><div className="compartment-grid">{detail.data.slots.map(slot => <SlotForm key={slot.id + ':' + slot.version} slot={slot} api={api} disabled={detail.loading || !!detail.error} onChanged={() => { detail.refresh(); onChanged(); }}/>)}</div></>}
  </section>;
}
function SlotForm({ api, slot, disabled, onChanged }: { api: Api; slot: Slot; disabled: boolean; onChanged: () => void }) {
  const action = useAction(api); const [kind, setKind] = useState(slot.service_state === 'ACTIVE' ? 'SET_MAINTENANCE' : 'RESTORE');
  return <article className="slot-card"><span className="eyebrow">NGĂN {slot.slot_no}</span><h3>{operationalNames[slot.service_state]}</h3><p>Cửa: {operationalNames[slot.door_state]} · Pin quan sát: {slot.observed_present == null ? 'Chưa rõ' : slot.observed_present ? slot.observed_serial ?? 'Có pin, chưa rõ serial' : 'Trống'}</p><p className="hint">Phiên bản {slot.version}</p><ActionFeedback api={api} action={action}/>
    {slot.service_state !== 'RETIRED' && <form onSubmit={event => { event.preventDefault(); const form = new FormData(event.currentTarget); if (!confirm(`Xác nhận ${kind === 'RESTORE' ? 'gửi bằng chứng khôi phục' : 'bảo trì'} ngăn ${slot.slot_no}? Hệ thống kiểm tra quyền, holds và evidence.`)) return; void action.run('slot:' + slot.id, `/v1/compartments/${slot.id}/actions`, 'POST', { expected_version: slot.version, action: kind, reason: form.get('reason'), ...(kind === 'RESTORE' ? { evidence_event_id: form.get('evidence') } : {}) }).then(result => { if (result) onChanged(); }); }}>
      <label>Thao tác ngăn {slot.slot_no}<select value={kind} onChange={event => setKind(event.target.value)}>{['ACTIVE', 'BLOCKED'].includes(slot.service_state) && <option value="SET_MAINTENANCE">Đưa vào bảo trì</option>}{['BLOCKED', 'MAINTENANCE'].includes(slot.service_state) && <option value="RESTORE">Khôi phục có bằng chứng</option>}</select></label><label>Lý do ngăn {slot.slot_no}<input name="reason" required/></label>{kind === 'RESTORE' && <label>ID SNAPSHOT ngăn {slot.slot_no}<input name="evidence" required pattern={uuidPattern} placeholder="UUID sự kiện SNAPSHOT"/></label>}
      <button disabled={disabled || action.busy || action.blocked('slot:' + slot.id)}>{kind === 'RESTORE' ? 'Gửi bằng chứng khôi phục ngăn ' : 'Bảo trì ngăn '}{slot.slot_no}</button>
    </form>}
  </article>;
}

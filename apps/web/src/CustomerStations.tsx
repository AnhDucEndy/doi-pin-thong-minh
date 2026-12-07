import { useCallback, useState } from 'react';
import type { Api, Page } from './api';
import { Feedback, useResource } from './CustomerUI';
import { dateTime, stationLabels } from './customerModel';
import type { StationAvailability, Swap } from './customerModel';

export function CustomerStations({ api, onStart }: { api: Api; onStart?: (station?: string) => void }) {
  const [selected, setSelected] = useState('');
  const load = useCallback(async () => {
    let cursor: string | null = null; const stations: StationAvailability[] = [];
    do {
      const page: Page<StationAvailability> = await api('/v1/stations?limit=100' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''));
      stations.push(...page.items); cursor = page.next_cursor;
    } while (cursor);
    return stations;
  }, [api]);
  const stations = useResource('stations', load, 15_000);
  const loadActive = useCallback(() => api<Page<Swap>>('/v1/swaps?active=true&limit=1'), [api]);
  const active = useResource('landing-active', loadActive, 3000);
  const detail = stations.data?.find(station => station.station_id === selected);
  return <section className="customer-space" aria-label="Không gian khách hàng">
    <div className="customer-hero"><div><span className="eyebrow">SẴN SÀNG CHO HÀNH TRÌNH MỚI</span><h2>Đổi pin tại trạm.<br/>Theo dõi từng bước.</h2><p>Tìm trạm, xác thực tại tủ và chấp thuận phí trước khi trả pin. Mọi kết quả đều được hệ thống xác minh.</p></div><div className="journey-note"><span>01 · Xác thực</span><span>02 · Chấp thuận phí</span><span>03 · Trả & nhận pin</span></div></div>
    <div className="customer-summary card"><div><span className="eyebrow">PHIÊN CỦA BẠN</span><h3>{active.data?.items.length ? 'Bạn có phiên đang xử lý' : 'Bắt đầu từ một trạm'}</h3><p>{active.data?.items.length ? 'Tiếp tục theo dõi phiên hiện tại, tránh tạo thêm yêu cầu.' : 'Xem phiên đang hoạt động hoặc tra cứu các lần đổi trước.'}</p><Feedback loading={active.loading} error={active.error} retry={active.refresh}/></div><button onClick={() => onStart?.()}>Phiên đang hoạt động & lịch sử →</button></div>
    <div className="section-heading"><div><span className="eyebrow">MẠNG LƯỚI</span><h2>Chọn trạm đổi pin</h2></div><button onClick={stations.refresh} disabled={stations.loading}>Làm mới trạm</button></div>
    <p className="hint">Số pin khả dụng và trạng thái kết nối do Backend cung cấp tại thời điểm cập nhật; chưa phải cam kết giữ pin.</p>
    <Feedback loading={stations.loading} error={stations.error} retry={stations.refresh} empty={!stations.data?.length && 'Chưa có trạm trong mạng lưới.'}/>
    <div className="station-grid">{stations.data?.map(station => <article className="card customer-station" key={station.station_id}>
      <div className="section-heading"><span className="eyebrow">TRẠM ĐỔI PIN</span><span className={'badge ' + (station.operational_state === 'ONLINE' ? '' : 'muted')}>{stationLabels[station.operational_state] ?? station.operational_state}</span></div>
      <h3>{station.name}</h3><p>{station.address}</p><div className="availability"><strong>{station.available_count}</strong><span>pin khả dụng<br/><small>Theo dữ liệu hệ thống</small></span></div>
      {station.available_count === 0 && <p>Hiện chưa có pin đủ điều kiện cấp.</p>}
      <button onClick={() => setSelected(station.station_id)} aria-expanded={selected === station.station_id}>Xem chi tiết trạm {station.name}</button>
    </article>)}</div>
    {detail && <section className="card station-detail" aria-label="Chi tiết trạm"><span className="eyebrow">THÔNG TIN TRẠM</span><h3>{detail.name}</h3><p>{detail.address}</p><p>{stationLabels[detail.operational_state] ?? detail.operational_state} · {detail.available_count} pin khả dụng</p><p className="hint">Cập nhật: {dateTime(detail.as_of)}</p><p>Đến đúng trạm và dùng QR một lần hoặc RFID đã được cấp để xác thực. Hệ thống kiểm tra lại điều kiện khi giữ pin.</p><button className="primary" disabled={!!stations.error || stations.loading} onClick={() => onStart?.(detail.station_id)}>Đổi pin tại trạm này →</button><button onClick={() => setSelected('')}>Đóng chi tiết</button></section>}
  </section>;
}

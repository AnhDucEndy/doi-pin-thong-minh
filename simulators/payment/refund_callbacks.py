"""Opt-in B3 delivery of B2's existing durable events. No CLI/startup hook."""
from contextlib import closing
import json
import time

import httpx

from app.api.payments import secret
from app.domain.refund_protocol import checked, private_url


def deliver(ledger, url, *, client=None):
    private_url(url, callback=True)
    owned = client is None
    client = client or httpx.Client(timeout=5, trust_env=False, follow_redirects=False)
    delivered = 0
    try:
        with closing(ledger.connect()) as c:
            rows = c.execute('''SELECT e.* FROM refund_callback_events e
                WHERE NOT EXISTS(SELECT 1 FROM callback_deliveries d WHERE d.event_id=e.provider_event_id)
                ORDER BY e.created_at,e.provider_event_id''').fetchall()
        for row in rows:
            payload = json.loads(row['payload'])
            checked('RefundCallback' if 'protocol_version' in payload else 'LegacyRefundCallback', payload)
            try:
                response = client.post(url, headers={'X-Payment-Key': secret('PAYMENT_CALLBACK_KEY')}, json=payload)
                response.raise_for_status()
                if response.status_code != 202 or response.json().get('accepted') is not True:
                    continue
            except (httpx.HTTPError, ValueError):
                continue
            with closing(ledger.connect()) as c:
                c.execute('INSERT OR IGNORE INTO callback_deliveries VALUES (?,?)',
                          (row['provider_event_id'], time.time()))
            delivered += 1
    finally:
        if owned:
            client.close()
    return delivered

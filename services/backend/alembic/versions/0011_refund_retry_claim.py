"""B3 guarded retry claim. Not applied to retained schemas by development."""
from alembic import op

revision = '0011_refund_retry_claim'
down_revision = '0010_no_delivery_eligibility'
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE OR REPLACE FUNCTION guard_refund_identity() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE charge payments%ROWTYPE;
    BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Refund history is retained'; END IF;
      IF TG_OP='UPDATE' THEN
        IF ROW(NEW.id,NEW.payment_id,NEW.requested_by,NEW.provider_key,NEW.amount_minor,NEW.reason,NEW.created_at)
          IS DISTINCT FROM ROW(OLD.id,OLD.payment_id,OLD.requested_by,OLD.provider_key,OLD.amount_minor,OLD.reason,OLD.created_at)
          OR (OLD.provider_reference IS NOT NULL AND NEW.provider_reference IS DISTINCT FROM OLD.provider_reference)
          OR (OLD.state='SUCCEEDED' AND NEW.state<>'SUCCEEDED')
        THEN RAISE EXCEPTION 'Immutable refund identity or terminal result'; END IF;
        IF NEW.version<>OLD.version+1 THEN RAISE EXCEPTION 'Refund version must advance once'; END IF;
        IF NEW.state<>OLD.state AND NOT (
          (OLD.state='REQUESTED' AND NEW.state IN ('PENDING','UNKNOWN')) OR
          (OLD.state='PENDING' AND NEW.state IN ('UNKNOWN','FAILED','SUCCEEDED')) OR
          (OLD.state='UNKNOWN' AND NEW.state IN ('FAILED','SUCCEEDED')) OR
          (OLD.state='FAILED' AND NEW.state='PENDING' AND EXISTS(
            SELECT 1 FROM refund_attempts a
            JOIN refund_retry_permissions p ON p.id=a.permit_id
            JOIN refund_permit_redemptions r ON r.permit_id=p.id AND r.attempt_id=a.id
            WHERE a.refund_id=OLD.id AND a.generation>0 AND p.refund_id=OLD.id
              AND p.attempt_id=a.id AND p.generation=a.generation
              AND a.generation=(SELECT max(x.generation) FROM refund_attempts x WHERE x.refund_id=OLD.id)
              AND r.redeemed_at>=p.issued_at AND r.redeemed_at<p.expires_at
              AND r.redeemed_at>=OLD.verified_at
              AND p.expires_at=p.issued_at+interval '15 seconds'
              AND p.payload->>'provider_key'=OLD.provider_key::text
              AND p.payload->>'refund_id'=OLD.id::text
              AND p.payload->>'payment_id'=OLD.payment_id::text
              AND p.payload->>'amount_minor'=OLD.amount_minor::text
              AND p.payload->'no_effect_receipt'->>'attempt_durably_denied'='true'
              AND p.payload->'no_effect_receipt'->>'journal_state'='NEVER_PREPARED'
              AND p.payload->'no_effect_receipt'->>'cumulative_effect_count'='0')) )
        THEN RAISE EXCEPTION 'Refund transition requires verified provider retry authority'; END IF;
      ELSE
        SELECT * INTO STRICT charge FROM payments WHERE id=NEW.payment_id;
        IF charge.state<>'SUCCEEDED' OR charge.verified_at IS NULL OR charge.provider_reference IS NULL
          OR charge.currency<>'VND' OR NEW.amount_minor<>charge.amount_minor
        THEN RAISE EXCEPTION 'Refund must bind the full verified charge'; END IF;
      END IF;
      RETURN NEW;
    END $$''')


def downgrade():
    raise RuntimeError('Refund authority and financial history must be retained.')

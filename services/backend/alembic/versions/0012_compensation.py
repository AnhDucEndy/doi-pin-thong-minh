"""8C append-only proof and terminal-handshake records; no historical backfill."""
from alembic import op

revision = '0012_compensation'
down_revision = '0011_refund_retry_claim'
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE TABLE compensation_operations (
      id uuid PRIMARY KEY, swap_id uuid NOT NULL REFERENCES swap_transactions(id),
      case_id uuid NOT NULL REFERENCES recovery_cases(id),
      refund_id uuid NOT NULL REFERENCES refunds(id),
      fence_operation_id uuid NOT NULL REFERENCES recovery_operations(id),
      created_by uuid NOT NULL REFERENCES users(id), auth_session_id uuid NOT NULL REFERENCES auth_sessions(id),
      context jsonb NOT NULL, context_hash text NOT NULL,
      created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
      CHECK(expires_at>created_at), UNIQUE(swap_id))''')
    op.execute('''CREATE TABLE compensation_proofs (
      id uuid PRIMARY KEY, operation_id uuid NOT NULL REFERENCES compensation_operations(id),
      source_kind text NOT NULL CHECK(source_kind IN ('SIMULATOR','TECHNICIAN','CUSTOMER','TERMINAL_ACK',
          'AUTHORIZATION','POST_SIMULATOR','POST_TECHNICIAN','POST_CUSTOMER')),
      event_id uuid NOT NULL UNIQUE, actor_user_id uuid REFERENCES users(id),
      device_id uuid REFERENCES devices(id), observed_at timestamptz NOT NULL,
      received_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL, payload_hash text NOT NULL,
      UNIQUE(operation_id,source_kind),
      CHECK((source_kind IN ('TECHNICIAN','CUSTOMER','AUTHORIZATION','POST_TECHNICIAN','POST_CUSTOMER')
             AND actor_user_id IS NOT NULL AND device_id IS NULL)
        OR (source_kind IN ('SIMULATOR','TERMINAL_ACK','POST_SIMULATOR') AND device_id IS NOT NULL AND actor_user_id IS NULL)))''')
    op.execute('''CREATE TABLE compensation_finalizations (
      operation_id uuid PRIMARY KEY REFERENCES compensation_operations(id),
      swap_id uuid NOT NULL UNIQUE REFERENCES swap_transactions(id),
      case_version integer NOT NULL CHECK(case_version>0), swap_version integer NOT NULL CHECK(swap_version>0),
      payload jsonb NOT NULL, payload_hash text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())''')
    for table in ('compensation_operations','compensation_proofs','compensation_finalizations'):
        op.execute(f'''CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table}
          FOR EACH ROW EXECUTE FUNCTION reject_audit_change()''')


def downgrade():
    raise RuntimeError('Destructive compensation downgrade is disabled')

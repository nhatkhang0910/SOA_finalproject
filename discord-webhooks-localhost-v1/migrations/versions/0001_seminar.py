"""Initial seminar workflows, durable delivery state and sample event."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE customer_order (
        customer_name VARCHAR NOT NULL,
        product_name VARCHAR NOT NULL,
        quantity INTEGER NOT NULL,
        unit_price INTEGER NOT NULL,
        total INTEGER NOT NULL,
        currency VARCHAR NOT NULL,
        id UUID NOT NULL,
        status VARCHAR NOT NULL,
        version INTEGER NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
        discord_message_id VARCHAR,
        lease_event_id UUID,
        uncertain_post BOOLEAN NOT NULL,
        lease_token UUID,
        lease_until TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        CHECK (status IN ('pending','confirmed','cancelled')),
        CHECK (quantity BETWEEN 1 AND 10 AND unit_price > 0 AND total = quantity * unit_price)
        )
    """)
    op.execute("""
        CREATE TABLE leave_request (
        employee_id VARCHAR NOT NULL,
        employee_name VARCHAR NOT NULL,
        reason VARCHAR NOT NULL,
        from_date DATE NOT NULL,
        to_date DATE NOT NULL,
        reviewed_by VARCHAR,
        rejection_reason VARCHAR,
        id UUID NOT NULL,
        status VARCHAR NOT NULL,
        version INTEGER NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
        discord_message_id VARCHAR,
        lease_event_id UUID,
        uncertain_post BOOLEAN NOT NULL,
        lease_token UUID,
        lease_until TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        CHECK (status IN ('pending','approved','rejected')),
        CHECK (to_date >= from_date)
        )
    """)
    op.execute('CREATE INDEX ix_leave_request_employee_id ON leave_request (employee_id)')
    op.execute("""
        CREATE TABLE seminar_event (
        id UUID NOT NULL,
        name VARCHAR NOT NULL,
        capacity INTEGER NOT NULL,
        starts_at TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        CHECK (capacity > 0)
        )
    """)
    op.execute("""
        CREATE TABLE event_registration (
        event_id UUID NOT NULL,
        event_name VARCHAR NOT NULL,
        attendee_code VARCHAR NOT NULL,
        attendee_name VARCHAR NOT NULL,
        id UUID NOT NULL,
        status VARCHAR NOT NULL,
        version INTEGER NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE NOT NULL,
        updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
        discord_message_id VARCHAR,
        lease_event_id UUID,
        uncertain_post BOOLEAN NOT NULL,
        lease_token UUID,
        lease_until TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        CHECK (status IN ('registered','cancelled')),
        FOREIGN KEY(event_id) REFERENCES seminar_event (id)
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_active_attendee ON event_registration (event_id, attendee_code) WHERE status = 'registered'")
    op.execute("""
        CREATE TABLE notification_event (
        id UUID NOT NULL,
        type VARCHAR NOT NULL,
        source VARCHAR NOT NULL,
        title VARCHAR NOT NULL,
        description VARCHAR NOT NULL,
        payload JSONB NOT NULL,
        occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
        actor VARCHAR,
        leave_request_id UUID,
        registration_id UUID,
        order_id UUID,
        business_version INTEGER,
        status VARCHAR NOT NULL,
        discord_message_id VARCHAR,
        attempt_count INTEGER NOT NULL,
        last_attempt_at TIMESTAMP WITH TIME ZONE,
        last_error_code VARCHAR,
        retry_after_at TIMESTAMP WITH TIME ZONE,
        external_id VARCHAR,
        scope VARCHAR NOT NULL,
        idempotency_key UUID NOT NULL,
        payload_hash VARCHAR NOT NULL,
        retry_keys JSONB NOT NULL,
        lease_token UUID,
        lease_until TIMESTAMP WITH TIME ZONE,
        PRIMARY KEY (id),
        CONSTRAINT uq_notification_idempotency UNIQUE (scope, idempotency_key),
        CHECK (num_nonnulls(leave_request_id, registration_id, order_id) <= 1),
        CHECK (status IN ('PENDING','SENDING','SENT','FAILED','UNKNOWN','SUPERSEDED')),
        FOREIGN KEY(leave_request_id) REFERENCES leave_request (id),
        FOREIGN KEY(registration_id) REFERENCES event_registration (id),
        FOREIGN KEY(order_id) REFERENCES customer_order (id)
        )
    """)
    op.execute('CREATE INDEX ix_notification_event_leave_request_id ON notification_event (leave_request_id)')
    op.execute('CREATE INDEX ix_notification_event_occurred_at ON notification_event (occurred_at)')
    op.execute('CREATE INDEX ix_notification_event_order_id ON notification_event (order_id)')
    op.execute('CREATE INDEX ix_notification_event_registration_id ON notification_event (registration_id)')
    op.execute("""
        INSERT INTO seminar_event (id, name, capacity)
        VALUES ('11111111-1111-4111-8111-111111111111', 'Workshop SOA (dữ liệu mẫu)', 5)
    """)


def downgrade():
    op.drop_table("notification_event")
    op.drop_table("event_registration")
    op.drop_table("seminar_event")
    op.drop_table("leave_request")
    op.drop_table("customer_order")

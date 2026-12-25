-- Synthetic ERP for the commit-contract experiment. Money is in integer minor units.

CREATE TABLE suppliers (
    id            text    PRIMARY KEY,
    status        text    NOT NULL CHECK (status IN ('active', 'on_hold')),
    contact_email text    NOT NULL,
    version       integer NOT NULL DEFAULT 1
);

CREATE TABLE prices (
    supplier_id      text    PRIMARY KEY REFERENCES suppliers,
    unit_price_minor bigint  NOT NULL CHECK (unit_price_minor > 0),
    version          integer NOT NULL DEFAULT 1
);

CREATE TABLE policies (
    id              text    PRIMARY KEY,
    max_total_minor bigint  NOT NULL CHECK (max_total_minor >= 0),
    version         integer NOT NULL DEFAULT 1
);

CREATE TABLE orders (
    id          text   PRIMARY KEY,
    supplier_id text   NOT NULL REFERENCES suppliers,
    policy_id   text   NOT NULL REFERENCES policies,
    quantity    bigint NOT NULL CHECK (quantity >= 0)
);

-- A human approved exactly this change, against the facts in force at the time.
CREATE TABLE approvals (
    operation_id     text    PRIMARY KEY,
    order_id         text    NOT NULL REFERENCES orders,
    quantity_before  bigint  NOT NULL,
    quantity_delta   bigint  NOT NULL CHECK (quantity_delta > 0),
    unit_price_minor bigint  NOT NULL,
    revoked          boolean NOT NULL DEFAULT false,
    version          integer NOT NULL DEFAULT 1
);

-- One row per idempotency key. 'closed' is a refusal that can never be overtaken.
CREATE TABLE requests (
    key          text PRIMARY KEY,
    operation_id text NOT NULL REFERENCES approvals,
    state        text NOT NULL CHECK (state IN ('applied', 'closed'))
);
CREATE INDEX requests_operation ON requests (operation_id);

CREATE TABLE amendments (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operation_id text   NOT NULL REFERENCES approvals,
    key          text   NOT NULL,
    -- Set by the test harness for scoring. The service never reads it.
    delivery     text   NOT NULL CHECK (delivery IN ('original', 'recovery'))
);
CREATE INDEX amendments_operation ON amendments (operation_id);

-- Written only by whoever changes a fact, in the same transaction. The audit orders
-- these rows against amendments by commit timestamp, so scoring adds no locks or
-- statements to the write path that is being measured.
CREATE TABLE validity_events (
    id           bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operation_id text    NOT NULL REFERENCES approvals,
    valid        boolean NOT NULL
);
CREATE INDEX validity_events_operation ON validity_events (operation_id);

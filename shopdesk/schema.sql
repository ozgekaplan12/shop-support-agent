-- Everything the agent knows and does lives here, so each answer can be traced back.
CREATE TABLE IF NOT EXISTS customers (
  id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name  text NOT NULL,
  email text NOT NULL UNIQUE CHECK (email = lower(email))
);
CREATE TABLE IF NOT EXISTS products (
  sku        text PRIMARY KEY,
  name       text NOT NULL,
  final_sale boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS orders (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  number       text NOT NULL UNIQUE,
  customer_id  bigint NOT NULL REFERENCES customers(id),
  status       text NOT NULL CHECK (status IN ('processing', 'shipped', 'delivered', 'cancelled')),
  placed_on    date NOT NULL,
  carrier      text,
  tracking     text,
  expected_on  date,
  delivered_on date,
  CHECK (status <> 'delivered' OR delivered_on IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS order_items (
  order_id   bigint NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  sku        text NOT NULL REFERENCES products(sku),
  quantity   int NOT NULL CHECK (quantity > 0),
  unit_price numeric(10,2) NOT NULL CHECK (unit_price >= 0),
  PRIMARY KEY (order_id, sku)
);

-- A chat. customer_id is set by the verification step only, never by the model.
CREATE TABLE IF NOT EXISTS sessions (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id   bigint REFERENCES customers(id),
  failed_checks int NOT NULL DEFAULT 0,
  state         text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'handed_off', 'closed')),
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS messages (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  role       text NOT NULL CHECK (role IN ('customer', 'agent', 'staff')),
  body       text NOT NULL,
  sources    text[] NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_session ON messages (session_id, id);

-- Every step the agent took, also the refused ones.
CREATE TABLE IF NOT EXISTS steps (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  kind       text NOT NULL CHECK (kind IN ('tool', 'reply_rejected', 'model_error')),
  name       text NOT NULL,
  args       jsonb NOT NULL DEFAULT '{}',
  result     jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS steps_session ON steps (session_id, id);

CREATE TABLE IF NOT EXISTS returns (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id   bigint NOT NULL REFERENCES orders(id),
  sku        text NOT NULL,
  quantity   int NOT NULL CHECK (quantity > 0),
  reason     text NOT NULL,
  amount     numeric(10,2) NOT NULL CHECK (amount >= 0),
  status     text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
  session_id uuid REFERENCES sessions(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  decided_at timestamptz,
  decided_by text,
  FOREIGN KEY (order_id, sku) REFERENCES order_items (order_id, sku)
);
-- The same item cannot be returned twice, whatever the application does.
CREATE UNIQUE INDEX IF NOT EXISTS returns_one_live ON returns (order_id, sku) WHERE status <> 'rejected';

CREATE TABLE IF NOT EXISTS handoffs (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id uuid NOT NULL UNIQUE REFERENCES sessions(id) ON DELETE CASCADE,
  reason     text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  closed_at  timestamptz
);

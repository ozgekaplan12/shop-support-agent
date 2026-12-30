-- A fictional shop. Dates are relative to today, so the demo never gets old.
TRUNCATE customers, products, orders, order_items, sessions, messages, steps, returns, handoffs RESTART IDENTITY CASCADE;
INSERT INTO customers (name, email) VALUES
  ('Mira Sample', 'mira@example.com'), ('Jonas Placeholder', 'jonas@example.com'), ('Ada Mockup', 'ada@example.com');
INSERT INTO products (sku, name, final_sale) VALUES
  ('LAMP-01', 'Reading lamp', false), ('RUG-02', 'Wool rug', false), ('MUG-03', 'Stoneware mug', false),
  ('THROW-04', 'Clearance throw blanket', true), ('CHAIR-05', 'Oak side chair', false);
INSERT INTO orders (number, customer_id, status, placed_on, carrier, tracking, expected_on, delivered_on) VALUES
  ('LL-1001', 1, 'delivered',  current_date - 14, 'Fictional Post', 'FP100001', current_date - 9,  current_date - 10),
  ('LL-1002', 1, 'shipped',    current_date - 3,  'Fictional Post', 'FP100002', current_date + 2,  NULL),
  ('LL-1003', 1, 'delivered',  current_date - 80, 'Fictional Post', 'FP100003', current_date - 74, current_date - 75),
  ('LL-2001', 2, 'delivered',  current_date - 12, 'Fictional Post', 'FP200001', current_date - 7,  current_date - 8),
  ('LL-2002', 2, 'processing', current_date - 1,  NULL, NULL, current_date + 5, NULL),
  ('LL-3001', 3, 'delivered',  current_date - 9,  'Fictional Post', 'FP300001', current_date - 5,  current_date - 6),
  ('LL-3002', 3, 'cancelled',  current_date - 20, NULL, NULL, NULL, NULL);
INSERT INTO order_items (order_id, sku, quantity, unit_price)
SELECT o.id, v.sku, v.q, v.p FROM (VALUES
  ('LL-1001', 'LAMP-01', 1, 49.00), ('LL-1001', 'MUG-03', 4, 12.50), ('LL-1001', 'THROW-04', 1, 19.00),
  ('LL-1002', 'RUG-02', 1, 180.00), ('LL-1003', 'CHAIR-05', 2, 95.00),
  ('LL-2001', 'CHAIR-05', 1, 95.00), ('LL-2002', 'LAMP-01', 2, 49.00),
  ('LL-3001', 'MUG-03', 2, 12.50), ('LL-3002', 'RUG-02', 1, 180.00)
) AS v(number, sku, q, p) JOIN orders o ON o.number = v.number;

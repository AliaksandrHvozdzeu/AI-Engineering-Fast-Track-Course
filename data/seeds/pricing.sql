CREATE TABLE IF NOT EXISTS pricing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    location_id TEXT NOT NULL,
    resource_name TEXT NOT NULL,
    price_amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD'
);

INSERT INTO pricing (
    location_id,
    resource_name,
    price_amount,
    currency
) VALUES
    ('downtown', 'window-table-1', 45.00, 'USD'),
    ('downtown', 'private-room-a', 160.00, 'USD'),
    ('riverside', 'garden-table-3', 35.00, 'USD');

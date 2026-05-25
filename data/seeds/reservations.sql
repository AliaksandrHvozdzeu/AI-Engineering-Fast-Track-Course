CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_code TEXT NOT NULL UNIQUE,
    customer_name TEXT NOT NULL,
    location_id TEXT NOT NULL,
    resource_name TEXT NOT NULL,
    reservation_date TEXT NOT NULL,
    reservation_time TEXT NOT NULL,
    party_size INTEGER NOT NULL,
    status TEXT NOT NULL
);

INSERT INTO reservations (
    reservation_code,
    customer_name,
    location_id,
    resource_name,
    reservation_date,
    reservation_time,
    party_size,
    status
) VALUES
    ('RSV-1001', 'Alex Johnson', 'downtown', 'window-table-1', '2026-05-30', '19:00', 4, 'confirmed'),
    ('RSV-1002', 'Mina Lee', 'riverside', 'garden-table-3', '2026-05-30', '18:30', 2, 'cancelled');

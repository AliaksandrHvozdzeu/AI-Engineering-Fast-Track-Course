CREATE TABLE IF NOT EXISTS availability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    location_id TEXT NOT NULL,
    resource_name TEXT NOT NULL,
    reservation_date TEXT NOT NULL,
    reservation_time TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    is_available INTEGER NOT NULL DEFAULT 1
);

INSERT INTO availability (
    location_id,
    resource_name,
    reservation_date,
    reservation_time,
    capacity,
    is_available
) VALUES
    ('downtown', 'window-table-1', '2026-05-30', '19:00', 4, 1),
    ('downtown', 'private-room-a', '2026-05-30', '20:00', 8, 1),
    ('riverside', 'garden-table-3', '2026-05-30', '18:30', 2, 0);

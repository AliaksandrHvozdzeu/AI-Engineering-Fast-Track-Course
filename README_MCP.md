# MCP Reservation Writer Server

This document describes the lightweight MCP server that appends confirmed
reservations to `reservations.txt`.

## Purpose

The main reservation agent can use this MCP server after a booking has been
approved. The exposed `write_reservation` tool accepts a confirmed reservation,
formats it as a single pipe-separated line, and appends it to the local file:

```text
Name | Car Number | Reservation Period | Approval Time
```

The server is designed for local use and runs over the official Python `mcp`
SDK using the `stdio` transport.

## Project Files

```text
mcp_server/
├── server.py
├── schemas.py
├── validation.py
└── reservation_writer.py
```

Runtime output is stored in:

```text
data/mcp/reservations.txt
```

## How To Run

Install dependencies:

```bash
pip install -r requirements.txt
```

Start the MCP server:

```bash
python -m mcp_server.server
```

The server uses `stdio`, which is the standard transport used by local MCP-aware
AI clients and agent runtimes.

## Exposed Tool

### `write_reservation`

Inputs:

- `name`
- `car_number`
- `reservation_period`
- `approval_time`

Example logical payload:

```json
{
  "name": "Ivan Petrov",
  "car_number": "AB1234CD",
  "reservation_period": "2026-06-01 10:00 - 2026-06-01 12:00",
  "approval_time": "2026-06-01T09:30:00"
}
```

Formatted append result:

```text
Ivan Petrov | AB1234CD | 2026-06-01 10:00 - 2026-06-01 12:00 | 2026-06-01T09:30:00
```

## Validation And Reliability

- `car_number` is validated against a conservative plate-like regex.
- `approval_time` must be a valid ISO-8601 datetime string.
- `reservation_period` must be a single-line range string containing ` - ` or ` to `.
- Pipe characters and multiline values are rejected to protect the append-only file format.
- File writes are protected with `portalocker`, which provides safe cross-process file locking.

## How An AI Client Connects

An AI client that supports MCP can register this server as a local stdio server.
The exact client configuration depends on the MCP host, but the process command
is simply:

```text
python -m mcp_server.server
```

Once connected, the client can call:

```text
write_reservation(name, car_number, reservation_period, approval_time)
```

## Integration With The Existing Reservation Agent

The intended flow is:

1. The reservation workflow reaches an approved booking state.
2. The agent gathers the final confirmed values.
3. The agent calls the MCP tool `write_reservation`.
4. The server appends the confirmed reservation to `data/mcp/reservations.txt`.

Recommended mapping from the current project:

- `name` <- confirmed customer name
- `car_number` <- vehicle identifier collected by the booking flow
- `reservation_period` <- approved time range string
- `approval_time` <- admin approval timestamp

## Testing

Run the targeted MCP tests:

```bash
pytest tests/test_mcp_server.py tests/test_reservation_writer.py
```

Run the full project suite:

```bash
pytest
```

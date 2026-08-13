import sqlite3

from telemetry_gateway.database import TelemetryStore
from telemetry_gateway.migrations import migration_001
from telemetry_gateway.models import BootRegistrationInput, TelemetryInput


def telemetry(**overrides) -> TelemetryInput:
    values = {
        "deviceId": "device-01",
        "bootId": "boot-a",
        "sequence": 1,
        "deviceTime": "2026-08-12T09:00:00+00:00",
        "metric": "temperature",
        "value": 21.4,
    }
    values.update(overrides)
    return TelemetryInput.model_validate(values)


def test_registers_a_boot_idempotently() -> None:
    store = TelemetryStore(":memory:")
    try:
        event = BootRegistrationInput(deviceId="device-01", bootId="boot-a")

        first = store.register_boot(event)
        second = store.register_boot(event)

        assert first.to_api() == {
            "deviceId": "device-01",
            "bootId": "boot-a",
            "generation": 1,
            "created": True,
        }
        assert second.to_api() == {
            "deviceId": "device-01",
            "bootId": "boot-a",
            "generation": 1,
            "created": False,
        }
    finally:
        store.close()


def test_stores_a_basic_event_and_calculates_current_state() -> None:
    store = TelemetryStore(":memory:")
    try:
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-a"))

        result = store.ingest(telemetry(), "2026-08-12T09:00:01+00:00")

        assert result.duplicate is False
        assert result.current_changed is True
        assert store.list_current_states()[0].to_api() == {
            "deviceId": "device-01",
            "bootId": "boot-a",
            "generation": 1,
            "sequence": 1,
            "deviceTime": "2026-08-12T09:00:00+00:00",
            "receivedAt": "2026-08-12T09:00:01+00:00",
            "metric": "temperature",
            "value": 21.4,
        }
        assert len(store.list_events(10)) == 1
    finally:
        store.close()


def test_repeated_event_from_same_boot_is_a_duplicate() -> None:
    store = TelemetryStore(":memory:")
    try:
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-a"))
        store.ingest(telemetry(), "2026-08-12T09:00:01+00:00")

        duplicate = store.ingest(telemetry(), "2026-08-12T09:00:02+00:00")

        assert duplicate.to_api() == {
            "accepted": True,
            "duplicate": True,
            "currentChanged": False,
        }
        assert len(store.list_events(10)) == 1
    finally:
        store.close()


def test_boot_generation_follows_registration_order_not_boot_id_text() -> None:
    store = TelemetryStore(":memory:")
    try:
        first = store.register_boot(
            BootRegistrationInput(deviceId="device-01", bootId="boot-z")
        )
        second = store.register_boot(
            BootRegistrationInput(deviceId="device-01", bootId="boot-a")
        )
        repeated = store.register_boot(
            BootRegistrationInput(deviceId="device-01", bootId="boot-z")
        )

        assert first.generation == 1
        assert second.generation == 2
        assert repeated.generation == 1
        assert repeated.created is False
    finally:
        store.close()


def test_same_sequence_from_a_new_boot_is_a_distinct_event() -> None:
    store = TelemetryStore(":memory:")
    try:
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-a"))
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-b"))

        first = store.ingest(telemetry(), "2026-08-12T09:00:01+00:00")
        restarted = store.ingest(
            telemetry(bootId="boot-b", value=22.5),
            "2026-08-12T09:00:02+00:00",
        )

        assert first.duplicate is False
        assert restarted.duplicate is False
        assert restarted.current_changed is True
        assert restarted.state is not None
        assert restarted.state.generation == 2
        assert len(store.list_events(10)) == 2
    finally:
        store.close()


def test_current_state_uses_generation_and_sequence_not_device_time() -> None:
    store = TelemetryStore(":memory:")
    try:
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-a"))

        future_clock = store.ingest(
            telemetry(deviceTime="2099-01-01T00:00:00+00:00", value=20.0),
            "2026-08-12T09:00:01+00:00",
        )
        later_sequence = store.ingest(
            telemetry(
                sequence=3,
                deviceTime="2000-01-01T00:00:00+00:00",
                value=21.0,
            ),
            "2026-08-12T09:00:02+00:00",
        )
        delayed_sequence = store.ingest(
            telemetry(
                sequence=2,
                deviceTime="2100-01-01T00:00:00+00:00",
                value=99.0,
            ),
            "2026-08-12T09:00:03+00:00",
        )

        assert future_clock.current_changed is True
        assert later_sequence.current_changed is True
        assert delayed_sequence.duplicate is False
        assert delayed_sequence.current_changed is False
        current = store.list_current_states()[0]
        assert current.sequence == 3
        assert current.value == 21.0
        assert len(store.list_events(10)) == 3
    finally:
        store.close()


def test_event_from_an_older_boot_cannot_replace_newer_boot_state() -> None:
    store = TelemetryStore(":memory:")
    try:
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-a"))
        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-b"))

        store.ingest(
            telemetry(bootId="boot-b", value=22.0),
            "2026-08-12T09:00:01+00:00",
        )
        older_boot = store.ingest(
            telemetry(
                bootId="boot-a",
                sequence=50,
                deviceTime="2100-01-01T00:00:00+00:00",
                value=99.0,
            ),
            "2026-08-12T09:00:02+00:00",
        )

        assert older_boot.duplicate is False
        assert older_boot.current_changed is False
        assert older_boot.state is None
        current = store.list_current_states()[0]
        assert current.boot_id == "boot-b"
        assert current.generation == 2
        assert current.value == 22.0
        assert len(store.list_events(10)) == 2
    finally:
        store.close()


def test_migration_preserves_events_and_repairs_event_identity(tmp_path) -> None:
    database_path = tmp_path / "version-one.db"
    connection = sqlite3.connect(database_path, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        connection.execute("BEGIN IMMEDIATE")
        migration_001(connection)
        connection.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (1, datetime('now'))"
        )
        connection.execute(
            """
            INSERT INTO device_boots
                (device_id, boot_id, generation, registered_at)
            VALUES ('device-01', 'boot-a', 1, datetime('now'))
            """
        )
        connection.execute(
            """
            INSERT INTO telemetry_events
                (device_id, boot_id, generation, sequence, device_time,
                 received_at, metric, value)
            VALUES ('device-01', 'boot-a', 1, 1, ?, ?, 'temperature', 99.0)
            """,
            ("2099-01-01T00:00:00+00:00", "2026-08-12T09:00:01+00:00"),
        )
        connection.execute(
            """
            INSERT INTO telemetry_events
                (device_id, boot_id, generation, sequence, device_time,
                 received_at, metric, value)
            VALUES ('device-01', 'boot-a', 1, 2, ?, ?, 'temperature', 21.4)
            """,
            ("2000-01-01T00:00:00+00:00", "2026-08-12T09:00:02+00:00"),
        )
        connection.execute(
            """
            INSERT INTO current_state
                (device_id, metric, boot_id, generation, sequence,
                 device_time, received_at, value)
            VALUES ('device-01', 'temperature', 'boot-a', 1, 1, ?, ?, 99.0)
            """,
            ("2099-01-01T00:00:00+00:00", "2026-08-12T09:00:01+00:00"),
        )
        connection.commit()
    finally:
        connection.close()

    store = TelemetryStore(str(database_path))
    try:
        migrated_state = store.list_current_states()[0]
        assert migrated_state.sequence == 2
        assert migrated_state.value == 21.4

        store.register_boot(BootRegistrationInput(deviceId="device-01", bootId="boot-b"))
        result = store.ingest(
            telemetry(bootId="boot-b"),
            "2026-08-12T09:00:02+00:00",
        )

        assert result.duplicate is False
        assert len(store.list_events(10)) == 3
    finally:
        store.close()

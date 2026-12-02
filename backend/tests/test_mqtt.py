"""MQTT payload normalization tests (no broker required)."""

from __future__ import annotations

from backend.app.services.mqtt_listener import _normalize_payload, _sensor_code_from_topic


def test_sensor_code_extracted_from_topic():
    assert _sensor_code_from_topic("aquawatch/sensors/FI-B-102/readings") == "FI-B-102"
    assert _sensor_code_from_topic("unexpected/topic") is None


def test_payload_aliases_and_topic_sensor_code():
    normalized = _normalize_payload(
        {
            "flow_in": 180,
            "flow_out": 120,
            "pressure": 1.2,
            "volume_in": 10800,
            "volume_out": 7200,
            "level": 55,
        },
        "aquawatch/sensors/FI-B-102/readings",
    )
    assert normalized["sensor_code"] == "FI-B-102"
    assert normalized["source"] == "live"
    assert normalized["flow_in_lpm"] == 180
    assert normalized["flow_out_lpm"] == 120
    assert normalized["pressure_bar"] == 1.2
    assert normalized["volume_in_liters"] == 10800
    assert normalized["volume_out_liters"] == 7200
    assert normalized["tank_level_pct"] == 55

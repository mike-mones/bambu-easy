"""Read-only status poll for Bambu Lab printers over the local MQTT broker.

The printer pushes a status report about once a second to ``device/<serial>/report``
once a client connects with user ``bblp`` and the LAN access code. We subscribe,
wait for the first full report, and disconnect. This module never publishes.
"""
from __future__ import annotations

import json
import ssl
import time
from dataclasses import dataclass, field
from typing import Any

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover - paho is a declared dependency
    mqtt = None  # type: ignore[assignment]

# The first three characters of a Bambu serial number identify the model.
# Only single-toolhead printers are listed because those are the supported ones.
SERIAL_PREFIX_MODEL = {
    "22E": "Bambu Lab P2S",
    "01P": "Bambu Lab P1S",
    "01S": "Bambu Lab P1P",
    "00M": "Bambu Lab X1 Carbon",
    "00W": "Bambu Lab X1",
    "03W": "Bambu Lab X1E",
    "039": "Bambu Lab A1",
    "030": "Bambu Lab A1 mini",
}
# Dual-nozzle serial prefixes, recognised so we can explain why they are unsupported.
DUAL_NOZZLE_PREFIXES = {"094": "Bambu Lab H2D"}


class PrinterError(Exception):
    """The printer could not be queried. ``kind`` is auth, network, timeout or missing-dependency."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass
class Spool:
    slot: str            # "A1".."A4" for AMS unit 0, "B1".. for unit 1 and so on
    material: str        # tray_type, e.g. "PLA"
    name: str            # tray_sub_brands, e.g. "PLA Matte"
    filament_id: str     # tray_info_idx, e.g. "GFA01". Matches Bambu's filament preset ids.
    color: str | None    # "#RRGGBB"
    remain: int          # percent, -1 when unknown

    @property
    def loaded(self) -> bool:
        return bool(self.material)


@dataclass
class PrinterStatus:
    nozzle: str | None
    nozzle_type: str | None
    spools: list[Spool] = field(default_factory=list)


def model_from_serial(serial: str) -> str | None:
    return SERIAL_PREFIX_MODEL.get((serial or "").strip().upper()[:3])


def dual_nozzle_model_from_serial(serial: str) -> str | None:
    return DUAL_NOZZLE_PREFIXES.get((serial or "").strip().upper()[:3])


def _hex_color(raw: str) -> str | None:
    value = (raw or "").strip().lstrip("#").upper()
    if len(value) >= 6 and all(c in "0123456789ABCDEF" for c in value[:6]):
        return f"#{value[:6]}"
    return None


def parse_spools(ams_data: dict) -> list[Spool]:
    spools: list[Spool] = []
    for unit in ams_data.get("ams", []) or []:
        try:
            unit_index = int(unit.get("id", 0))
        except (TypeError, ValueError):
            unit_index = 0
        letter = chr(ord("A") + unit_index) if 0 <= unit_index < 26 else "?"
        for tray in unit.get("tray", []) or []:
            try:
                number = int(tray.get("id", 0)) + 1
            except (TypeError, ValueError):
                number = 0
            try:
                remain = int(tray.get("remain", -1))
            except (TypeError, ValueError):
                remain = -1
            spools.append(Spool(
                slot=f"{letter}{number}",
                material=tray.get("tray_type", "") or "",
                name=tray.get("tray_sub_brands", "") or "",
                filament_id=tray.get("tray_info_idx", "") or "",
                color=_hex_color(tray.get("tray_color", "")),
                remain=remain,
            ))
    return spools


def parse_report(payload: dict) -> PrinterStatus:
    report = payload.get("print", {}) or {}
    nozzle = report.get("nozzle_diameter")
    return PrinterStatus(
        nozzle=str(nozzle) if nozzle not in (None, "") else None,
        nozzle_type=report.get("nozzle_type") or None,
        spools=parse_spools(report.get("ams", {}) or {}),
    )


def query_printer(ip: str, access_code: str, timeout: float = 8.0) -> PrinterStatus:
    """Return the printer's status or raise PrinterError with the real reason."""
    if mqtt is None:
        raise PrinterError("missing-dependency", "paho-mqtt is not installed. Run: pip install paho-mqtt")

    state: dict[str, Any] = {"payload": None, "failure": None}

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if getattr(reason_code, "is_failure", reason_code != 0):
            state["failure"] = str(reason_code)
            client.disconnect()
        else:
            client.subscribe("device/+/report")

    def on_message(client, userdata, msg):
        try:
            payload = json.loads(msg.payload)
        except ValueError:
            return
        report = payload.get("print", {}) or {}
        if "ams" in report or "nozzle_diameter" in report:
            state["payload"] = payload
            client.disconnect()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set("bblp", access_code)
    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(ip, 8883, 30)
    except OSError as exc:
        raise PrinterError("network", f"could not reach {ip}:8883 ({exc})") from exc

    client.loop_start()
    try:
        deadline = time.time() + timeout
        while state["payload"] is None and state["failure"] is None and time.time() < deadline:
            time.sleep(0.1)
    finally:
        client.loop_stop()
        try:
            client.disconnect()
        except Exception:
            pass

    if state["failure"]:
        if "authorized" in state["failure"].lower() or "bad user" in state["failure"].lower():
            raise PrinterError("auth", "the printer rejected the access code. "
                                       "Re-check it on the printer (Settings, LAN Only). It changes when reset.")
        raise PrinterError("network", f"the printer refused the connection ({state['failure']})")
    if state["payload"] is None:
        raise PrinterError("timeout", f"{ip} accepted the connection but sent no status within {timeout:.0f}s")
    return parse_report(state["payload"])

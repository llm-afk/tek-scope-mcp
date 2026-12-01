"""Serial-bus / protocol layer.

The instrument performs the actual decoding; the SDK configures the bus,
trigger and search trees and (where the firmware allows it) exports the
results.  Every protocol supported by the 4 Series B is listed in
:data:`PROTOCOLS` together with the option that unlocks it and the SCPI
sub-tree used for its settings.

The API is intentionally generic: a protocol has dozens (sometimes
hundreds) of settings, so :class:`Bus` maps *any* sub-tree path to the
correct command for decode, trigger and search::

    bus = scope.bus(1, "I2C")
    bus.decode("ADDRess:VALue", "0x50")     # BUS:B1:I2C:ADDRess:VALue 0x50
    bus.trigger("CONDition", "STARt")       # TRIGger:A:BUS:B1:I2C:CONDition STARt
    bus.search("ADDRess:VALue", "0x50")     # SEARCH:SEARCH1:TRIGger:A:BUS:B1:I2C:ADDRess:VALue 0x50

This keeps 100 % command coverage without hand-writing ~2000 wrappers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class Protocol:
    name: str
    scpi: str
    option: Optional[str]
    note: str = ""


#: Protocols supported by the 4 Series B MSO (MSO44B / MSO46B).
PROTOCOLS: dict[str, Protocol] = {
    "I2C": Protocol("I2C", "I2C", "4-SREMBD"),
    "SPI": Protocol("SPI", "SPI", "4-SREMBD"),
    "ESPI": Protocol("eSPI", "ESPI", "4-SRESPI", "decode/search only"),
    "I3C": Protocol("I3C", "I3C", "4-SRI3C"),
    "UART": Protocol("UART (RS-232/422/485)", "RS232C", "4-SRCOMP"),
    "SPMI": Protocol("SPMI", "SPMI", "4-SRPM"),
    "SMBUS": Protocol("SMBus", "SMBUS", "4-SRSMBUS", "decode/search only"),
    "CAN": Protocol("CAN", "CAN", "4-SRAUTO"),
    "CANFD": Protocol("CAN FD", "CAN", "4-SRAUTO", "CAN:FD:* sub-tree"),
    "LIN": Protocol("LIN", "LIN", "4-SRAUTO"),
    "FLEXRAY": Protocol("FlexRay", "FLEXray", "4-SRAUTO"),
    "SENT": Protocol("SENT", "SENT", "4-SRAUTOSEN"),
    "PSI5": Protocol("PSI5", "PSIFIVe", "4-SRPSI5", "decode/search only"),
    "CXPI": Protocol("CXPI", "CXPI", "4-SRCXPI", "decode/search only"),
    "USB": Protocol("USB 2.0 LS/FS/HS", "USB", "4-SRUSB2"),
    "EUSB": Protocol("eUSB2", "EUSB", "4-SREUSB2", "decode/search only"),
    "ETHERNET": Protocol("Ethernet 10/100", "ETHERnet", "4-SRENET"),
    "ETHERCAT": Protocol("EtherCAT", "ETHERCAT", "4-SRETHERCAT", "decode/search only"),
    "AUDIO": Protocol("Audio (I2S/LJ/RJ/TDM)", "AUDio", "4-SRAUDIO"),
    "MIL1553": Protocol("MIL-STD-1553", "MIL1553B", "4-SRAERO"),
    "ARINC429": Protocol("ARINC 429", "ARINC429A", "4-SRAERO"),
    "SPACEWIRE": Protocol("SpaceWire", "SPACEWIRe", "4-SRSPACEWIRE", "decode/search only"),
    "NRZ": Protocol("NRZ", "NRZ", "4-SRNRZ", "decode/search only"),
    "MANCHESTER": Protocol("Manchester", "MANChester", "4-SRMANCH", "decode/search only"),
    "SVID": Protocol("SVID", "SVID", "4-SRSVID"),
    "SDLC": Protocol("SDLC", "SDLC", "4-SRSDLC", "decode/search only"),
    "ONEWIRE": Protocol("1-Wire", "ONEWIRe", "4-SRONEWIRE", "decode/search only"),
    "MDIO": Protocol("MDIO", "MDIO", "4-SRMDIO", "decode/search only"),
    "NFC": Protocol("NFC", "NFC", "4-RFNFC", "decode/search only"),
    "PARALLEL": Protocol("Parallel bus (1-48 bit)", "PARallel", None, "standard"),
}

_ALIASES = {
    "RS232": "UART",
    "RS-232": "UART",
    "CAN-FD": "CANFD",
    "FLEX": "FLEXRAY",
    "1553": "MIL1553",
    "ARINC": "ARINC429",
    "1WIRE": "ONEWIRE",
    "1-WIRE": "ONEWIRE",
}


def lookup(name: str) -> Protocol:
    key = name.strip().upper().replace(" ", "")
    key = _ALIASES.get(key, key)
    if key not in PROTOCOLS:
        raise KeyError(
            f"unknown protocol {name!r}; known: {', '.join(sorted(PROTOCOLS))}"
        )
    return PROTOCOLS[key]


def available(options: Iterable[str]) -> list[Protocol]:
    """Protocols unlocked by an instrument's ``*OPT?`` list."""
    opts = {o.strip().upper() for o in options}
    return [p for p in PROTOCOLS.values() if p.option is None or p.option.upper() in opts]


class Bus:
    """A bus object (``B1``, ``B2`` ...) bound to one protocol."""

    def __init__(self, scope, index: int, protocol: str) -> None:
        self.scope = scope
        self.index = index
        self.protocol = lookup(protocol)
        self.scope.session.write(f"BUS:B{index}:TYPe {self.protocol.scpi}")

    # -- command builders -------------------------------------------------
    def decode_cmd(self, suffix: str = "", value: object | None = None) -> str:
        path = f"BUS:B{self.index}:{self.protocol.scpi}"
        if suffix:
            path += f":{suffix}"
        return path if value is None else f"{path} {value}"

    def trigger_cmd(self, suffix: str = "", value: object | None = None) -> str:
        path = f"TRIGger:A:BUS:B{self.index}:{self.protocol.scpi}"
        if suffix:
            path += f":{suffix}"
        return path if value is None else f"{path} {value}"

    def search_cmd(self, suffix: str = "", value: object | None = None, search: int = 1) -> str:
        path = f"SEARCH:SEARCH{search}:TRIGger:A:BUS:B{self.index}:{self.protocol.scpi}"
        if suffix:
            path += f":{suffix}"
        return path if value is None else f"{path} {value}"

    # -- public API --------------------------------------------------------
    def decode(self, suffix: str = "", value: object | None = None) -> Optional[str]:
        """Write a decode setting, or query it when *value* is ``None``."""
        cmd = self.decode_cmd(suffix, value)
        if value is None and suffix:
            return self.scope.session.query(cmd + "?")
        self.scope.session.write(cmd)
        return None

    def trigger(self, suffix: str = "", value: object | None = None) -> Optional[str]:
        cmd = self.trigger_cmd(suffix, value)
        if value is None and suffix:
            return self.scope.session.query(cmd + "?")
        self.scope.session.write(cmd)
        return None

    def search(self, suffix: str = "", value: object | None = None, search: int = 1) -> Optional[str]:
        cmd = self.search_cmd(suffix, value, search)
        if value is None and suffix:
            return self.scope.session.query(cmd + "?")
        self.scope.session.write(cmd)
        return None

    def __repr__(self) -> str:
        return f"<Bus B{self.index} {self.protocol.name}>"

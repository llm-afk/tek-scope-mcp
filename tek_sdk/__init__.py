"""Python SDK for Tektronix 4/5/6 Series MSO oscilloscopes (LAN control).

Quick start::

    from tek_sdk import Scope, discover

    print(discover.scan())
    with Scope.open("192.168.1.50") as scope:
        print(scope.idn)
        print(scope.waveform("CH1").y[:10])

The core is dependency-free (standard library only) for socket transport;
``numpy`` is used for waveform arrays and ``pyvisa`` is optional.
"""

from .buses import PROTOCOLS, Bus, Protocol, available, lookup
from .session import Identity, ScpiError, ScpiSession
from .scope import Acquire, Channel, Horizontal, Measure, Scope, Trigger
from .transport import (
    BaseTransport,
    SocketTransport,
    TransportError,
    VisaTransport,
    open_transport,
)
from .waveform import Waveform

__version__ = "0.1.0"

__all__ = [
    "Acquire",
    "BaseTransport",
    "Bus",
    "Channel",
    "Horizontal",
    "Identity",
    "Measure",
    "PROTOCOLS",
    "Protocol",
    "Scope",
    "ScpiError",
    "ScpiSession",
    "SocketTransport",
    "TransportError",
    "Trigger",
    "VisaTransport",
    "Waveform",
    "available",
    "lookup",
    "open_transport",
]

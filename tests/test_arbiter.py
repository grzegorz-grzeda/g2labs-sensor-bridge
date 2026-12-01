from sensor_bridge.aggregator.arbiter import Arbiter

T, H = 300, 6


def arb(alpha=1.0):  # alpha=1: EMA == last sample, easy to reason about
    return Arbiter(takeover_after=T, rssi_hysteresis=H, smoothing=alpha)


def test_first_scanner_becomes_receiver_and_keeps_it_on_comparable_signal():
    a = arb()
    assert a.observe("d", "rpi", -70, 0) == "rpi"
    assert a.observe("d", "pc", -66, 1) == "rpi"      # better, but within hysteresis
    assert a.observe("d", "pc", -80, 2) == "rpi"


def test_takeover_on_clearly_better_signal():
    a = arb()
    a.observe("d", "rpi", -72, 0)
    assert a.observe("d", "pc", -66, 1) == "pc"
    assert a.observe("d", "rpi", -70, 2) == "pc"      # old receiver now within hysteresis


def test_takeover_when_receiver_silent():
    a = arb()
    a.observe("d", "rpi", -60, 0)
    assert a.observe("d", "pc", -90, T - 1) == "rpi"
    assert a.observe("d", "pc", -90, T) == "pc"


def test_smoothing_ignores_a_single_spike():
    a = arb(alpha=0.3)
    for t in range(5):
        a.observe("d", "rpi", -70, t)
        a.observe("d", "pc", -75, t)
    assert a.observe("d", "pc", -55, 6) == "rpi"      # one spike: EMA -75 -> -69
    assert round(a.rssi("d", "pc")) == -69
    for t in range(7, 12):
        last = a.observe("d", "pc", -55, t)
    assert last == "pc"                               # sustained: takes over


def test_missing_rssi_only_silence_takeover():
    a = arb()
    a.observe("d", "rpi", None, 0)
    assert a.observe("d", "pc", -40, 1) == "rpi"
    assert a.rssi("d", "rpi") is None
    assert a.observe("d", "pc", None, T) == "pc"


def test_devices_independent():
    a = arb()
    a.observe("d1", "rpi", -70, 0)
    assert a.observe("d2", "pc", -90, 0) == "pc"

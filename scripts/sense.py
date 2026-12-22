"""Nominal symmetric current-sense range, with a user-supplied voltage window."""
import argparse
import json
import math


def estimate(*, peak=None, sine_rms=None, milliohm, gain, ref, low, high):
    if (peak is None) == (sine_rms is None):
        raise ValueError("specify either peak or sine_rms")
    current = peak if peak is not None else sine_rms
    if not all(map(math.isfinite, (current, milliohm, gain, ref, low, high))):
        raise ValueError("inputs must be finite")
    if current < 0 or min(milliohm, gain) <= 0 or low >= high:
        raise ValueError("invalid current, resistance, gain or voltage window")
    amplitude = current if peak is not None else current * math.sqrt(2)
    slope = milliohm / 1000 * gain
    vmin, vmax = ref - amplitude * slope, ref + amplitude * slope
    margin = min(vmin - low, high - vmax)
    if slope == 0 or not all(map(math.isfinite, (amplitude, slope, vmin, vmax, margin))):
        raise ValueError("calculation outside numeric range")
    return dict(peak_a=amplitude, volts_per_amp=slope, min_v=vmin, max_v=vmax,
                margin_v=margin, within_window=margin >= 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--peak", type=float)
    group.add_argument("--sine-rms", type=float)
    for name in ("milliohm", "gain", "ref", "low", "high"):
        parser.add_argument("--" + name, type=float, required=True)
    try:
        print(json.dumps(estimate(**vars(parser.parse_args())), allow_nan=False))
    except ValueError as error:
        parser.error(str(error))

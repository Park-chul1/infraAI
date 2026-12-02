"""Synthetic reference implementation; not an nPASS DB writer. Python >=3.10."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import combinations
import math


def number(value, name="value") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{name}: finite number required")
    out = float(value)
    if not math.isfinite(out) or abs(out) > 1e9:
        raise ValueError(f"{name}: nonfinite or unsupported magnitude")
    return out


def raw_number(text: str) -> float:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("raw distance must be nonblank text")
    try:
        return number(Decimal(text.strip()), "raw distance")
    except InvalidOperation as exc:
        raise ValueError("raw distance is not a decimal number") from exc


def nonnegative(value, name):
    value = number(value, name)
    if value < 0:
        raise ValueError(f"{name} must be nonnegative")
    return value


@dataclass(frozen=True)
class Transform:
    transform_id: str
    run_id: str
    frame_id: str  # frozen A/B endpoints + length revision
    origin: str  # A, B, interior, unknown
    travel_sign: int  # +1 toward B, -1 toward A; never inferred from distance sign
    counter_sign: int = 1  # +1 increasing / -1 decreasing counter in this leg
    raw_zero: str = "0"
    unit: str = "m"
    scale: float = 1.0
    length_m: float | None = None
    length_status: str = "unknown"  # verified/provisional/conflict/unknown
    origin_offset_m: float = 0.0  # offset from A/B, or absolute x for interior
    anchor_verified: bool = False
    calibration_verified: bool = False
    length_error_m: float = 0.0
    origin_error_m: float = 0.0
    raw_error: float = 0.0  # in raw unit; bound, NOT Gaussian sigma
    scale_error: float = 0.0  # absolute scale-factor bound
    max_progress_m: float | None = None  # independently measured leg extent

    def __post_init__(self):
        if not all(isinstance(x, str) and x.strip() for x in
                   (self.transform_id, self.run_id, self.frame_id)):
            raise ValueError("transform/run/frame IDs are required")
        if self.origin not in ("A", "B", "interior", "unknown"):
            raise ValueError("unknown origin kind")
        if type(self.travel_sign) is not int or self.travel_sign not in (-1, 1):
            raise ValueError("travel_sign must be +1/-1")
        if type(self.counter_sign) is not int or self.counter_sign not in (-1, 1):
            raise ValueError("counter_sign must be +1/-1")
        if self.unit not in ("m", "cm", "mm"):
            raise ValueError("unit requires an explicit supported mapping")
        if self.length_status not in ("verified", "provisional", "conflict", "unknown"):
            raise ValueError("invalid length status")
        if self.length_status != "unknown" and self.length_m is None:
            raise ValueError("length status requires a length value")
        if self.length_m is not None and number(self.length_m) <= 0:
            raise ValueError("length must be positive")
        if number(self.scale) <= 0:
            raise ValueError("scale must be positive")
        raw_number(self.raw_zero)
        number(self.origin_offset_m)
        for key in ("length_error_m", "origin_error_m", "raw_error", "scale_error"):
            nonnegative(getattr(self, key), key)
        if self.max_progress_m is not None:
            nonnegative(self.max_progress_m, "max_progress_m")


@dataclass(frozen=True)
class Position:
    raw_text: str
    transform_id: str
    frame_id: str
    x_m: float | None
    error_bound_m: float | None
    progress_m: float | None
    status: str
    flags: tuple[str, ...]

    def __post_init__(self):
        if self.status not in ('valid', 'review', 'blocked'):
            raise ValueError('invalid position status')
        if self.x_m is not None:
            number(self.x_m, 'position')
        if self.error_bound_m is not None:
            nonnegative(self.error_bound_m, 'position error bound')
        if self.status == 'valid' and (self.x_m is None or self.error_bound_m is None or self.flags):
            raise ValueError('valid position requires coordinates, error bound and no flags')


def normalize(raw_text: str, t: Transform) -> Position:
    raw = raw_number(raw_text)
    factor = {"m": 1.0, "cm": 0.01, "mm": 0.001}[t.unit]
    delta = t.counter_sign * (raw - raw_number(t.raw_zero)) * factor
    progress = t.scale * delta
    if delta < -1e-9:
        return Position(raw_text, t.transform_id, t.frame_id, None, None, progress,
                        "blocked", ("counter_reset_or_wrong_sign",))
    if t.origin == "unknown" or (t.origin == "B" and t.length_m is None):
        return Position(raw_text, t.transform_id, t.frame_id, None, None, progress,
                        "blocked", ("missing_origin_or_length",))
    anchor = (t.length_m if t.origin == "B" else 0.0) + t.origin_offset_m
    x = anchor + t.travel_sign * progress
    # Conservative additive bound including the product term; shared systematic
    # length/origin errors must not shrink by averaging multiple observations.
    dr = t.raw_error * factor
    error = t.origin_error_m + t.scale * dr + abs(delta) * t.scale_error + dr * t.scale_error
    if t.origin == "B":
        error += t.length_error_m
    flags = []
    if not t.anchor_verified:
        flags.append("anchor_unverified")
    if not t.calibration_verified:
        flags.append("calibration_unverified")
    if t.length_status != "verified":
        flags.append("length_" + t.length_status)
    if t.max_progress_m is not None and progress > t.max_progress_m + 1e-9:
        flags.append("past_recorded_extent")
    # Never silently clamp to an endpoint, even when within an error bound.
    if x < -1e-9 or (t.length_m is not None and x > t.length_m + 1e-9):
        flags.append("out_of_bounds")
    return Position(raw_text, t.transform_id, t.frame_id, x, error, progress,
                    "review" if flags else "valid", tuple(flags))


def endpoint_scale(*, length_m, raw_start, raw_end, unit="m", counter_sign=1,
                   completed=False, endpoints_verified=False, approved=False,
                   max_relative_correction=0.03):
    """Explicit, reviewed two-endpoint calibration. Never fit an incomplete run."""
    if not (completed and endpoints_verified and approved):
        raise ValueError("completed run, verified endpoints and explicit approval required")
    if unit not in ("m", "cm", "mm") or type(counter_sign) is not int or counter_sign not in (-1, 1):
        raise ValueError("unsupported unit/sign")
    length = number(length_m)
    limit = nonnegative(max_relative_correction, "correction limit")
    measured = counter_sign * (raw_number(raw_end) - raw_number(raw_start)) * {"m": 1, "cm": .01, "mm": .001}[unit]
    if length <= 0 or measured <= 0:
        raise ValueError("positive independent length and measured span required")
    scale = length / measured
    if abs(scale - 1) > limit:
        raise ValueError("large correction: resolve length/odometer conflict")
    return scale


@dataclass(frozen=True)
class Span:
    run_id: str
    pipe_id: str
    inspection_id: str
    frame_id: str
    lo: float
    hi: float
    lo_error: float = 0.0
    hi_error: float = 0.0
    readable: bool = True


def union(intervals):
    merged = []
    for lo, hi in sorted(intervals):
        if hi <= lo:
            continue
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return merged


def complement(length, intervals):
    result, pos = [], 0.0
    for lo, hi in intervals:
        if lo > pos:
            result.append([pos, lo])
        pos = max(pos, hi)
    if pos < length:
        result.append([pos, length])
    return result


def coverage(length_m, spans, *, pipe_id, inspection_id, frame_id, unresolved_runs=()):
    """Use explicit continuous monotonic leg intervals, NOT total odometer travel.

    Split spans at unreadable boundaries and counter resets before calling.
    An unresolved run leaves global completeness unknown, unless known readable
    spans already prove full coverage. Numerical intervals are nominal estimates.
    """
    length = number(length_m)
    if length <= 0:
        raise ValueError("positive length required")
    filmed, readable, guaranteed, unique_by_run = [], [], [], {}
    for s in spans:
        if (s.pipe_id, s.inspection_id, s.frame_id) != (pipe_id, inspection_id, frame_id):
            raise ValueError("mixed pipe, inspection or coordinate revision")
        lo, hi = number(s.lo), number(s.hi)
        if not 0 <= lo <= hi <= length:
            raise ValueError("invalid span: resolve bounds without clamping")
        nonnegative(s.lo_error, "lo_error")
        nonnegative(s.hi_error, "hi_error")
        filmed.append((lo, hi))
        unique_by_run.setdefault(s.run_id, []).append((lo, hi))
        if s.readable:
            readable.append((lo, hi))
            guaranteed.append((lo + s.lo_error, hi - s.hi_error))
    filmed, readable, guaranteed = union(filmed), union(readable), union(guaranteed)
    size = lambda xs: sum(b-a for a, b in xs)
    proven_complete = not complement(length, guaranteed)
    return {
        "nominal_filmed_intervals": filmed, "nominal_readable_intervals": readable,
        "nominal_unfilmed_intervals": complement(length, filmed),
        "guaranteed_readable_intervals": guaranteed,
        "nominal_filmed_m": size(filmed), "nominal_readable_m": size(readable),
        "nominal_unfilmed_m": length-size(filmed),
        "nominal_overlap_m": sum(size(union(v)) for v in unique_by_run.values())-size(filmed),
        "filmed_nominal_complete": not complement(length, filmed),
        "readable_complete": True if proven_complete else (None if unresolved_runs else False),
        "unresolved_runs": list(unresolved_runs),
        "filmed_and_readable_are_lower_bounds": bool(unresolved_runs),
        "unfilmed_is_upper_bound": bool(unresolved_runs),
    }


@dataclass(frozen=True)
class Observation:
    observation_id: str
    pipe_id: str
    inspection_id: str
    run_id: str
    position: Position
    code: str
    code_version: str = "synthetic-v1"
    kind: str = "defect"  # defect / state / context
    canonical_clock: int | None = None  # only after view/roll convention verified
    joint_id: str | None = None  # independently reviewed landmark
    shape: str = "point"  # interval defects require an interval-specific review

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in
                   (self.observation_id, self.pipe_id, self.inspection_id, self.run_id, self.code, self.code_version)):
            raise ValueError("observation scope and code required")
        if self.canonical_clock is not None and (type(self.canonical_clock) is not int or not 1 <= self.canonical_clock <= 12):
            raise ValueError("canonical clock must be 1..12")
        if self.kind not in ("defect", "state", "context") or self.shape not in ("point", "interval"):
            raise ValueError("invalid observation kind/shape")


@dataclass(frozen=True)
class Pair:
    left: str
    right: str
    outcome: str  # distinct / review / strong_candidate; never auto-merged
    reason: str
    separation_m: float | None = None


def compare(a: Observation, b: Observation, tolerance_m=0.30, max_error_m=0.50) -> Pair:
    tolerance_m = nonnegative(tolerance_m, "tolerance")
    max_error_m = nonnegative(max_error_m, "maximum error")
    ids = sorted((a.observation_id, b.observation_id))
    result = lambda outcome, reason, d=None: Pair(*ids, outcome, reason, d)
    if a.observation_id == b.observation_id:
        raise ValueError("cannot compare a record with itself")
    if (a.pipe_id, a.inspection_id) != (b.pipe_id, b.inspection_id):
        return result("distinct", "different_scope")
    if a.kind != "defect" or b.kind != "defect":
        return result("distinct", "state_or_context_is_not_defect")
    if a.position.frame_id != b.position.frame_id:
        return result("review", "coordinate_revision_mismatch")
    if a.code_version != b.code_version:
        return result("review", "code_mapping_required")
    if a.code != b.code:
        return result("distinct", "different_defect_codes")
    if a.shape != "point" or b.shape != "point":
        return result("review", "interval_defect_requires_extent_review")
    if a.position.status != "valid" or b.position.status != "valid":
        return result("review", "distance_unverified")
    if a.run_id == b.run_id:
        return result("review", "same_run_temporal_tracking_required")
    if any(p.x_m is None or p.error_bound_m is None for p in (a.position, b.position)):
        return result("review", "position_missing")
    d = abs(a.position.x_m - b.position.x_m)
    errors = a.position.error_bound_m + b.position.error_bound_m
    if max(a.position.error_bound_m, b.position.error_bound_m) > max_error_m:
        return result("review", "uncertainty_too_large", d)
    if d > tolerance_m + errors:
        return result("distinct", "position_separated", d)
    if a.canonical_clock is not None and b.canonical_clock is not None:
        diff = abs(a.canonical_clock-b.canonical_clock)
        if min(diff, 12-diff) > 1:
            return result("distinct", "circumference_separated", d)
    if a.joint_id and b.joint_id and a.joint_id != b.joint_id:
        return result("distinct", "different_verified_landmarks", d)
    if (a.joint_id and a.joint_id == b.joint_id and
            a.canonical_clock is not None and b.canonical_clock is not None):
        return result("strong_candidate", "position_code_clock_and_landmark", d)
    return result("review", "position_match_needs_visual_evidence", d)


def merge_approved(observations, approved_pairs, *, reviewer, reason,
                   tolerance_m=0.30, max_error_m=0.50):
    """Non-destructive clustering with explicit human decisions.

    A cluster must have an approved edge for EVERY pair. Connected-components
    transitivity alone is unsafe for nearby repeated defects. Each run contributes
    at most one observation; same-run tracking is a separate workflow.
    """
    if not isinstance(reviewer, str) or not reviewer.strip() or not isinstance(reason, str) or not reason.strip():
        raise ValueError("reviewer and decision reason required")
    rows = {o.observation_id: o for o in observations}
    if len(rows) != len(observations):
        raise ValueError("duplicate observation ID")
    edges, graph = set(), {key: set() for key in rows}
    for left, right in approved_pairs:
        if left not in rows or right not in rows or left == right:
            raise ValueError("invalid approved edge")
        a, b = rows[left], rows[right]
        pair = compare(a, b, tolerance_m, max_error_m)
        if pair.outcome == "distinct" or pair.reason not in (
                "position_code_clock_and_landmark", "position_match_needs_visual_evidence"):
            raise ValueError(f"resolve before merge: {pair.reason}")
        edge = tuple(sorted((left, right)))
        edges.add(edge)
        graph[left].add(right)
        graph[right].add(left)
    visited, clusters = set(), []
    for key in sorted(rows):
        if key in visited:
            continue
        stack, members = [key], set()
        while stack:
            node = stack.pop()
            if node not in members:
                members.add(node)
                stack.extend(graph[node] - members)
        visited |= members
        ordered = sorted(members)
        if any(tuple(pair) not in edges for pair in combinations(ordered, 2)):
            raise ValueError("non-clique merge: every member pair needs approval")
        if len({rows[k].run_id for k in members}) != len(members):
            raise ValueError("same-run observations require separate tracking")
        # Choose a real reviewed observation; do not invent an averaged location.
        representative = min(ordered, key=lambda k: (
            rows[k].position.error_bound_m if rows[k].position.error_bound_m is not None else math.inf, k))
        clusters.append({"members": ordered, "representative": representative,
                         "reviewer": reviewer, "reason": reason})
    return clusters


def validate_media_locator(*, time_ms, duration_ms, pts=None, time_base_num=None,
                           time_base_den=None, pts_origin=0):
    """PTS is relative to the source file time base; no frame/fps inference for VFR."""
    if type(time_ms) is not int or type(duration_ms) is not int or not 0 <= time_ms < duration_ms:
        raise ValueError("media time must be inside the source file")
    if pts is None:
        if time_base_num is not None or time_base_den is not None:
            raise ValueError("partial PTS locator")
        return
    if (type(pts) is not int or type(pts_origin) is not int or
            type(time_base_num) is not int or type(time_base_den) is not int or
            time_base_num <= 0 or time_base_den <= 0):
        raise ValueError("invalid rational PTS timebase")
    exact_ms = (pts-pts_origin) * time_base_num * 1000 / time_base_den
    if abs(exact_ms-time_ms) > 1:
        raise ValueError("PTS and timestamp disagree")

"""Hypothesis properties for aggregation conservation and zone geometry.

Complements test_aggregation_properties.py: these focus on count conservation
across arbitrary zone sets, geometric containment, and the rule that an
unavailable count is never a number, for every quality state.
"""
from __future__ import annotations

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crowdsight.service.domain.aggregation import (
    ZoneAvailability,
    aggregate_frame,
)
from crowdsight.service.domain.models import (
    CrowdFrameObservationV1,
    DetectionV1,
    QualityState,
)
from crowdsight.service.domain.zones import (
    Point2D,
    ZoneDefinition,
    ZonePolygon,
    ZoneSet,
)

SHA = "a" * 64
IMAGE_W = 1000
IMAGE_H = 1000

# Anchors are normalized bottom-centre points in [0,1].
anchor = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

detection_strategy = st.builds(
    DetectionV1,
    x=anchor,
    y=anchor,
    confidence=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    track_id=st.none(),
    bbox_xyxy=st.none(),
)


def _grid_zone_set(columns: int) -> ZoneSet:
    """Build `columns` disjoint vertical stripes spanning the whole image.

    Disjoint and exhaustive, so every detection falls in exactly one zone.
    """
    width = IMAGE_W / columns
    zones = []
    for i in range(columns):
        x0 = i * width
        x1 = (i + 1) * width
        zones.append(
            ZoneDefinition(
                zone_id=f"zone-{i}",
                name=f"Zone {i}",
                polygon=ZonePolygon(
                    vertices=(
                        Point2D(x=x0, y=0),
                        Point2D(x=x1, y=0),
                        Point2D(x=x1, y=IMAGE_H),
                        Point2D(x=x0, y=IMAGE_H),
                    )
                ),
            )
        )
    return ZoneSet(
        zone_set_id="zs-grid",
        version=1,
        name="Grid",
        image_width=IMAGE_W,
        image_height=IMAGE_H,
        zones=tuple(zones),
    )


def _observation(
    *,
    quality: QualityState,
    detections: tuple[DetectionV1, ...],
    fully_observed: tuple[str, ...],
) -> CrowdFrameObservationV1:
    return CrowdFrameObservationV1(
        source_id="src",
        session_id="sess",
        model_profile_id="crowd_best_local_v2",
        model_profile_sha256=SHA,
        checkpoint_sha256=SHA,
        tracker_config_sha256=None,
        frame_index=0,
        media_time_s=0.0,
        image_width=IMAGE_W,
        image_height=IMAGE_H,
        observation_valid=quality in (QualityState.VALID, QualityState.PARTIAL),
        registration_valid=False,
        fully_observed_zones=fully_observed,
        confidence_semantics="RAW_MODEL_SCORE",
        quality=quality,
        detections=detections,
    )


# --- Unavailable is never a number ------------------------------------------


@given(
    columns=st.integers(min_value=1, max_value=5),
    quality=st.sampled_from([QualityState.UNKNOWN, QualityState.STALE]),
)
@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
def test_unknown_and_stale_never_produce_a_count(
    columns: int, quality: QualityState
) -> None:
    """Core safety property: no UNKNOWN/STALE zone ever carries a number.

    Note: the v1 model refuses to construct an UNKNOWN/STALE observation that
    carries detections at all (see
    test_unknown_quality_cannot_carry_detections), so the only reachable shape
    is the empty one tested here.
    """
    zone_set = _grid_zone_set(columns)
    observation = _observation(
        quality=quality, detections=(), fully_observed=()
    )

    result = aggregate_frame(observation, zone_set)

    assert result.quality == quality
    assert len(result.zones) == columns, "every configured zone must be reported"
    for zone in result.zones:
        assert zone.visible_count is None
        assert zone.availability != ZoneAvailability.COUNTED
        assert zone.density_people_per_m2 is None


@given(
    detections=st.lists(detection_strategy, min_size=1, max_size=10),
    quality=st.sampled_from([QualityState.UNKNOWN, QualityState.STALE]),
)
@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow])
def test_unknown_quality_cannot_carry_detections(
    detections: list[DetectionV1], quality: QualityState
) -> None:
    """The contract is enforced at construction, not merely at aggregation.

    An UNKNOWN/STALE frame carrying detections is rejected outright, so a
    failed observation cannot be smuggled through as evidence.
    """
    import pytest

    with pytest.raises(ValueError, match="must have empty detections"):
        _observation(
            quality=quality, detections=tuple(detections), fully_observed=()
        )


# --- Conservation ------------------------------------------------------------


@given(
    detections=st.lists(detection_strategy, min_size=0, max_size=25),
    columns=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
def test_valid_frame_never_drops_a_detection(
    detections: list[DetectionV1], columns: int
) -> None:
    """Across exhaustive zones, no detection is silently dropped.

    The sum is `>=` rather than `==` because `contains_point` is
    boundary-inclusive: an anchor lying exactly on an edge shared by two
    adjacent zones is counted in both. See
    test_shared_boundary_anchor_is_double_counted and docs/ai/FINDINGS.md.
    """
    zone_set = _grid_zone_set(columns)
    zone_ids = tuple(z.zone_id for z in zone_set.zones)
    observation = _observation(
        quality=QualityState.VALID,
        detections=tuple(detections),
        fully_observed=zone_ids,
    )

    result = aggregate_frame(observation, zone_set)
    total = sum(z.visible_count or 0 for z in result.zones)

    assert total >= len(detections), (
        f"{len(detections)} detections aggregated to only {total}: a detection was dropped"
    )


def test_shared_boundary_anchor_is_double_counted() -> None:
    """Policy: an anchor on a shared edge is counted in both zones.

    `ZoneDefinition.contains_point` accepts `poly.contains(pt) or
    poly.touches(pt)`, so adjacent zones that share an edge both claim an
    anchor lying exactly on it.

    Decided (F-12): this is the same rule the validator already documents
    for overlapping zones - a person in both zones counts in both - and the
    count is per zone, never a site total, so no zone is over-reported. The
    validator now warns about shared edges too. Changing to a tie-break rule
    would make a person's zone depend on vertex order or float rounding.
    See docs/DESIGN_DECISIONS.md #4.
    """
    zone_set = _grid_zone_set(2)  # stripes meet exactly at x = 500
    on_the_edge = DetectionV1(x=0.5, y=0.5, confidence=0.9, track_id=None, bbox_xyxy=None)

    result = aggregate_frame(
        _observation(
            quality=QualityState.VALID,
            detections=(on_the_edge,),
            fully_observed=("zone-0", "zone-1"),
        ),
        zone_set,
    )

    counts = {z.zone_id: z.visible_count for z in result.zones}
    assert counts == {"zone-0": 1, "zone-1": 1}
    assert sum(counts.values()) == 2, "one person currently counts twice"


@given(
    detections=st.lists(detection_strategy, max_size=20),
    columns=st.integers(min_value=2, max_value=5),
)
@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
def test_partial_reports_exactly_the_observed_zones(
    detections: list[DetectionV1], columns: int
) -> None:
    """PARTIAL counts exactly the fully observed zones; the rest stay null.

    The count total is not asserted as `<= len(detections)` because a
    boundary anchor can be claimed by two zones (see
    test_shared_boundary_anchor_is_double_counted).
    """
    zone_set = _grid_zone_set(columns)
    observed = tuple(z.zone_id for z in zone_set.zones[: columns - 1])
    observation = _observation(
        quality=QualityState.PARTIAL,
        detections=tuple(detections),
        fully_observed=observed,
    )

    result = aggregate_frame(observation, zone_set)
    counted = [z for z in result.zones if z.availability == ZoneAvailability.COUNTED]
    unavailable = [
        z for z in result.zones if z.availability != ZoneAvailability.COUNTED
    ]

    assert {z.zone_id for z in counted} == set(observed)
    for zone in counted:
        assert zone.visible_count is not None
        assert zone.visible_count >= 0
    for zone in unavailable:
        assert zone.visible_count is None, "an unobserved zone must not carry a count"


@given(
    detections=st.lists(detection_strategy, max_size=20),
    columns=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
def test_counts_are_never_negative(
    detections: list[DetectionV1], columns: int
) -> None:
    """A count is a cardinality: never negative, for any quality state."""
    zone_set = _grid_zone_set(columns)
    zone_ids = tuple(z.zone_id for z in zone_set.zones)

    for quality in QualityState:
        # UNKNOWN/STALE cannot carry detections at all, so they are exercised
        # with an empty frame.
        if quality in (QualityState.UNKNOWN, QualityState.STALE):
            frame_detections: tuple[DetectionV1, ...] = ()
            fully_observed: tuple[str, ...] = ()
        else:
            frame_detections = tuple(detections)
            fully_observed = (
                zone_ids if quality == QualityState.VALID else zone_ids[:1]
            )
        result = aggregate_frame(
            _observation(
                quality=quality,
                detections=frame_detections,
                fully_observed=fully_observed,
            ),
            zone_set,
        )
        for zone in result.zones:
            if zone.visible_count is not None:
                assert zone.visible_count >= 0


# --- Reporting completeness and determinism ----------------------------------


@given(columns=st.integers(min_value=1, max_value=6))
@settings(max_examples=25)
def test_every_configured_zone_is_reported_for_every_quality(columns: int) -> None:
    """A configured zone must never silently vanish from the result."""
    zone_set = _grid_zone_set(columns)
    expected = {z.zone_id for z in zone_set.zones}

    for quality in QualityState:
        fully_observed = (
            tuple(expected) if quality == QualityState.VALID
            else ("zone-0",) if quality == QualityState.PARTIAL
            else ()
        )
        result = aggregate_frame(
            _observation(
                quality=quality, detections=(), fully_observed=fully_observed
            ),
            zone_set,
        )
        assert {z.zone_id for z in result.zones} == expected


@given(
    detections=st.lists(detection_strategy, max_size=15),
    columns=st.integers(min_value=1, max_value=4),
)
@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow])
def test_aggregation_is_deterministic(
    detections: list[DetectionV1], columns: int
) -> None:
    """Aggregating the same observation twice must give identical results."""
    zone_set = _grid_zone_set(columns)
    zone_ids = tuple(z.zone_id for z in zone_set.zones)
    observation = _observation(
        quality=QualityState.VALID,
        detections=tuple(detections),
        fully_observed=zone_ids,
    )

    first = aggregate_frame(observation, zone_set)
    second = aggregate_frame(observation, zone_set)

    assert [(z.zone_id, z.availability, z.visible_count) for z in first.zones] == [
        (z.zone_id, z.availability, z.visible_count) for z in second.zones
    ]


@given(
    detections=st.lists(detection_strategy, max_size=15),
    columns=st.integers(min_value=1, max_value=4),
)
@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow])
def test_density_never_available_without_registration(
    detections: list[DetectionV1], columns: int
) -> None:
    """registration_valid is false, so metric density stays unavailable."""
    zone_set = _grid_zone_set(columns)
    zone_ids = tuple(z.zone_id for z in zone_set.zones)
    result = aggregate_frame(
        _observation(
            quality=QualityState.VALID,
            detections=tuple(detections),
            fully_observed=zone_ids,
        ),
        zone_set,
    )
    for zone in result.zones:
        assert zone.density_people_per_m2 is None


# --- Geometry ----------------------------------------------------------------


@given(
    x=st.floats(min_value=0.001, max_value=0.999, allow_nan=False),
    y=st.floats(min_value=0.001, max_value=0.999, allow_nan=False),
)
@settings(max_examples=50)
def test_single_detection_lands_in_exactly_one_stripe(x: float, y: float) -> None:
    """With disjoint, exhaustive stripes, a detection belongs to exactly one zone."""
    zone_set = _grid_zone_set(4)
    zone_ids = tuple(z.zone_id for z in zone_set.zones)
    detection = DetectionV1(x=x, y=y, confidence=0.5, track_id=None, bbox_xyxy=None)

    result = aggregate_frame(
        _observation(
            quality=QualityState.VALID,
            detections=(detection,),
            fully_observed=zone_ids,
        ),
        zone_set,
    )

    non_zero = [z for z in result.zones if (z.visible_count or 0) > 0]
    # Exactly one zone, except on a shared boundary where both adjacent zones
    # claim the anchor (see test_shared_boundary_anchor_is_double_counted).
    on_boundary = any(abs(x * 4 - i) < 1e-9 for i in range(1, 4))
    assert len(non_zero) == (2 if on_boundary else 1), (
        f"x={x} produced {len(non_zero)} counted zones"
    )

    if not on_boundary:
        expected_index = min(int(x * 4), 3)
        assert non_zero[0].zone_id == f"zone-{expected_index}"
        assert non_zero[0].visible_count == 1


@given(detections=st.lists(detection_strategy, min_size=1, max_size=10))
@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow])
def test_detections_outside_all_zones_are_not_counted(
    detections: list[DetectionV1],
) -> None:
    """A zone covering only part of the frame must not absorb outside anchors."""
    half_zone = ZoneDefinition(
        zone_id="left-half",
        name="Left Half",
        polygon=ZonePolygon(
            vertices=(
                Point2D(x=0, y=0),
                Point2D(x=IMAGE_W / 2, y=0),
                Point2D(x=IMAGE_W / 2, y=IMAGE_H),
                Point2D(x=0, y=IMAGE_H),
            )
        ),
    )
    zone_set = ZoneSet(
        zone_set_id="zs-half",
        version=1,
        name="Half",
        image_width=IMAGE_W,
        image_height=IMAGE_H,
        zones=(half_zone,),
    )

    result = aggregate_frame(
        _observation(
            quality=QualityState.VALID,
            detections=tuple(detections),
            fully_observed=("left-half",),
        ),
        zone_set,
    )

    expected = sum(1 for d in detections if d.x <= 0.5)
    assert result.zones[0].visible_count is not None
    assert result.zones[0].visible_count <= len(detections)
    # Anchors strictly inside the left half must all be counted.
    strictly_inside = sum(1 for d in detections if d.x < 0.5)
    assert result.zones[0].visible_count >= strictly_inside
    assert result.zones[0].visible_count <= expected

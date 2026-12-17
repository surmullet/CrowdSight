"""Tests for the media catalog router: traversal safety, range streaming, uploads.

These cover the rule that a client must never address server files by path:
media is reachable only through a server-managed asset id.
"""
from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from crowdsight.service.api.app import create_app
from crowdsight.service.api.deps import (
    get_media_registry,
    init_service_dependencies,
)
from crowdsight.service.artifacts.store import ArtifactSecurityError
from crowdsight.service.storage.media_registry import MediaRegistry
from tests.conftest import seed_users_and_authenticate
from tests.e2e.test_synthetic_video_e2e import generate_synthetic_video


@pytest.fixture
def media_context(tmp_path: Path) -> Generator[tuple[TestClient, str, Path], None, None]:
    media_dir = tmp_path / "media"
    artifacts_dir = tmp_path / "artifacts"
    media_dir.mkdir()
    artifacts_dir.mkdir()

    init_service_dependencies(
        db_url=f"sqlite:///{tmp_path / 'media_test.db'}",
        media_dir=media_dir,
        artifacts_dir=artifacts_dir,
    )
    app = create_app()
    client = seed_users_and_authenticate(TestClient(app))

    video_path = media_dir / "clip.mp4"
    generate_synthetic_video(video_path, num_frames=12, width=320, height=240)
    asset = get_media_registry().register_file(video_path, display_name="Clip")

    yield client, asset.id, media_dir


# --- Addressing: server-managed reference only -------------------------------


@pytest.mark.parametrize(
    "traversal_id",
    [
        "../../../etc/passwd",
        "..%2f..%2f..%2fetc%2fpasswd",
        "....//....//etc/passwd",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "..\\..\\..\\Windows\\win.ini",
    ],
)
def test_stream_rejects_path_like_asset_ids(
    media_context: tuple[TestClient, str, Path], traversal_id: str
) -> None:
    """A traversal string in the asset-id position must never read a file.

    Asset ids are opaque DB keys, so these resolve to "not found" (or are
    rejected by routing) - never 200 with file content.
    """
    client, _, _ = media_context
    resp = client.get(f"/api/v1/media/{traversal_id}/stream")
    assert resp.status_code in (307, 404, 422), resp.status_code
    assert b"root:" not in resp.content
    assert b"[fonts]" not in resp.content


def test_registry_resolve_safe_blocks_escape(tmp_path: Path) -> None:
    """_resolve_safe must reject a relpath escaping the media root."""
    from crowdsight.service.storage.database import DatabaseManager

    media_root = tmp_path / "media"
    media_root.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("classified", encoding="utf-8")

    registry = MediaRegistry(
        media_root, DatabaseManager(f"sqlite:///{tmp_path / 'r.db'}")
    )

    for relpath in ("../secret.txt", "..\\secret.txt", "sub/../../secret.txt"):
        with pytest.raises(ArtifactSecurityError, match="Path traversal"):
            registry._resolve_safe(relpath)

    # A legitimate relative path inside the root still resolves.
    assert registry._resolve_safe("clip.mp4") == (media_root / "clip.mp4").resolve()


def test_registry_rejects_file_outside_media_root(tmp_path: Path) -> None:
    """Registering a file from outside the managed root must be refused."""
    from crowdsight.service.storage.database import DatabaseManager

    media_root = tmp_path / "media"
    media_root.mkdir()
    outside = tmp_path / "outside.mp4"
    generate_synthetic_video(outside, num_frames=4, width=64, height=48)

    registry = MediaRegistry(
        media_root, DatabaseManager(f"sqlite:///{tmp_path / 'r2.db'}")
    )
    with pytest.raises(ArtifactSecurityError, match="must reside inside media root"):
        registry.register_file(outside)


def test_get_media_path_missing_asset_raises(tmp_path: Path) -> None:
    from crowdsight.service.storage.database import DatabaseManager

    media_root = tmp_path / "media"
    media_root.mkdir()
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'r3.db'}")
    manager.init_db()
    registry = MediaRegistry(media_root, manager)
    with pytest.raises(FileNotFoundError, match="Media asset not found"):
        registry.get_media_path("no-such-asset")


# --- Metadata ----------------------------------------------------------------


def test_list_and_get_media_asset(media_context: tuple[TestClient, str, Path]) -> None:
    client, asset_id, _ = media_context

    listing = client.get("/api/v1/media")
    assert listing.status_code == 200
    assert any(item["id"] == asset_id for item in listing.json())

    detail = client.get(f"/api/v1/media/{asset_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["display_name"] == "Clip"
    assert body["width"] == 320
    assert body["height"] == 240
    assert len(body["sha256"]) == 64, "provenance hash must be persisted"


def test_get_unknown_media_asset_returns_404(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, _, _ = media_context
    resp = client.get("/api/v1/media/unknown-asset-id")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Media asset not found"


def test_stream_missing_asset_returns_404(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, _, _ = media_context
    resp = client.get("/api/v1/media/unknown-asset-id/stream")
    assert resp.status_code == 404


# --- Range streaming ---------------------------------------------------------


def test_stream_full_content(media_context: tuple[TestClient, str, Path]) -> None:
    client, asset_id, media_dir = media_context
    expected = (media_dir / "clip.mp4").stat().st_size

    resp = client.get(f"/api/v1/media/{asset_id}/stream")
    assert resp.status_code == 200
    assert resp.headers["Accept-Ranges"] == "bytes"
    assert resp.headers["Content-Length"] == str(expected)
    assert len(resp.content) == expected


def test_stream_partial_range_returns_206(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, asset_id, media_dir = media_context
    total = (media_dir / "clip.mp4").stat().st_size

    resp = client.get(
        f"/api/v1/media/{asset_id}/stream", headers={"Range": "bytes=0-99"}
    )
    assert resp.status_code == 206
    assert resp.headers["Content-Range"] == f"bytes 0-99/{total}"
    assert resp.headers["Content-Length"] == "100"
    assert len(resp.content) == 100


def test_stream_open_ended_range(media_context: tuple[TestClient, str, Path]) -> None:
    """`bytes=N-` must serve from N to the final byte."""
    client, asset_id, media_dir = media_context
    total = (media_dir / "clip.mp4").stat().st_size

    resp = client.get(
        f"/api/v1/media/{asset_id}/stream", headers={"Range": "bytes=10-"}
    )
    assert resp.status_code == 206
    assert resp.headers["Content-Range"] == f"bytes 10-{total - 1}/{total}"
    assert len(resp.content) == total - 10


def test_stream_range_end_is_clamped(
    media_context: tuple[TestClient, str, Path],
) -> None:
    """An end beyond EOF is clamped rather than over-reading."""
    client, asset_id, media_dir = media_context
    total = (media_dir / "clip.mp4").stat().st_size

    resp = client.get(
        f"/api/v1/media/{asset_id}/stream",
        headers={"Range": f"bytes=0-{total + 10_000}"},
    )
    assert resp.status_code == 206
    assert resp.headers["Content-Range"] == f"bytes 0-{total - 1}/{total}"
    assert len(resp.content) == total


@pytest.mark.parametrize(
    "bad_range",
    ["bytes=99999999-", "bytes=500-100", "bytes=abc-def", "nonsense"],
)
def test_stream_unsatisfiable_range_returns_416(
    media_context: tuple[TestClient, str, Path], bad_range: str
) -> None:
    """Out-of-bounds, inverted, and unparseable ranges must yield 416."""
    client, asset_id, media_dir = media_context
    total = (media_dir / "clip.mp4").stat().st_size

    resp = client.get(
        f"/api/v1/media/{asset_id}/stream", headers={"Range": bad_range}
    )
    assert resp.status_code == 416
    assert resp.headers["Content-Range"] == f"bytes */{total}"


def test_stream_bare_dash_range_serves_full_content(
    media_context: tuple[TestClient, str, Path],
) -> None:
    """Documents current behaviour for the degenerate `bytes=-`.

    RFC 7233 would call this malformed, but both bounds default to the full
    extent, so it serves the whole file as 206. Benign (no over-read, no
    traversal), so this pins the behaviour rather than asserting 416.
    """
    client, asset_id, media_dir = media_context
    total = (media_dir / "clip.mp4").stat().st_size

    resp = client.get(f"/api/v1/media/{asset_id}/stream", headers={"Range": "bytes=-"})
    assert resp.status_code == 206
    assert resp.headers["Content-Range"] == f"bytes 0-{total - 1}/{total}"
    assert len(resp.content) == total


# --- Frame extraction --------------------------------------------------------


def test_get_media_frame_returns_jpeg(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, asset_id, _ = media_context
    resp = client.get(f"/api/v1/media/{asset_id}/frame", params={"frame_index": 0})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"
    assert resp.content.startswith(b"\xff\xd8"), "JPEG SOI marker expected"


def test_get_media_frame_out_of_range_returns_404(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, asset_id, _ = media_context
    resp = client.get(
        f"/api/v1/media/{asset_id}/frame", params={"frame_index": 99_999}
    )
    assert resp.status_code == 404


def test_get_media_frame_rejects_negative_index(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, asset_id, _ = media_context
    resp = client.get(f"/api/v1/media/{asset_id}/frame", params={"frame_index": -1})
    assert resp.status_code == 422


def test_get_media_frame_missing_asset_returns_404(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, _, _ = media_context
    resp = client.get("/api/v1/media/unknown-asset-id/frame")
    assert resp.status_code == 404


# --- Upload ------------------------------------------------------------------


@pytest.mark.parametrize("ext", [".exe", ".sh", ".txt", ".pt", ".zip", ""])
def test_upload_rejects_unsupported_extension(
    media_context: tuple[TestClient, str, Path], ext: str
) -> None:
    client, _, _ = media_context
    resp = client.post(
        "/api/v1/media/upload", params={"filename": f"payload{ext}"}, content=b"data"
    )
    assert resp.status_code == 400
    assert "không được hỗ trợ" in resp.json()["detail"]


def test_upload_strips_directory_components_from_filename(
    media_context: tuple[TestClient, str, Path],
) -> None:
    """A traversal filename must not write outside the media root.

    The upload is expected to fail at the OpenCV probe (the body is not a real
    video); the security property under test is that nothing is written to the
    traversal target.
    """
    client, _, media_dir = media_context
    escape_target = media_dir.parent / "escaped.mp4"

    resp = client.post(
        "/api/v1/media/upload",
        params={"filename": "../../escaped.mp4"},
        content=b"not a real video",
    )

    assert resp.status_code == 400, "an unreadable video must be rejected"
    assert not escape_target.exists(), "upload escaped the media root"
    # The sanitised name is used, and the unreadable file is cleaned up.
    assert not (media_dir / "escaped.mp4").exists(), "temp file must be removed on failure"


def test_upload_cleans_up_unreadable_video(
    media_context: tuple[TestClient, str, Path],
) -> None:
    client, _, media_dir = media_context
    resp = client.post(
        "/api/v1/media/upload",
        params={"filename": "broken.mp4"},
        content=b"\x00\x01\x02 not a video",
    )
    assert resp.status_code == 400
    assert not (media_dir / "broken.mp4").exists(), "failed upload must not linger"


def test_upload_registers_valid_video(
    media_context: tuple[TestClient, str, Path], tmp_path: Path
) -> None:
    client, _, media_dir = media_context
    source = tmp_path / "upload_me.mp4"
    generate_synthetic_video(source, num_frames=6, width=160, height=120)

    resp = client.post(
        "/api/v1/media/upload",
        params={"filename": "upload_me.mp4", "display_name": "Uploaded"},
        content=source.read_bytes(),
    )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["display_name"] == "Uploaded"
    assert len(body["sha256"]) == 64
    assert (media_dir / "upload_me.mp4").is_file()


# --- Upload limits and error hygiene (findings F-08, F-09) -------------------


def test_upload_rejects_body_over_size_limit(
    media_context: tuple[TestClient, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-08: an unbounded upload could fill the disk. Over the cap -> 413."""
    monkeypatch.setenv("CROWDSIGHT_MAX_UPLOAD_BYTES", "1024")
    client, _, media_dir = media_context

    resp = client.post(
        "/api/v1/media/upload", params={"filename": "huge.mp4"}, content=b"x" * 4096
    )

    assert resp.status_code == 413, resp.status_code
    assert not (media_dir / "huge.mp4").exists(), "partial upload must be removed"


def test_upload_rejects_oversized_content_length_before_reading(
    media_context: tuple[TestClient, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A declared Content-Length over the cap is refused without streaming."""
    monkeypatch.setenv("CROWDSIGHT_MAX_UPLOAD_BYTES", "1024")
    client, _, media_dir = media_context

    resp = client.post(
        "/api/v1/media/upload",
        params={"filename": "declared.mp4"},
        content=b"x" * 2048,
        headers={"Content-Length": "2048"},
    )

    assert resp.status_code == 413
    assert not (media_dir / "declared.mp4").exists()


def test_upload_error_does_not_leak_server_paths(
    media_context: tuple[TestClient, str, Path],
) -> None:
    """F-09: error details must not echo exception text with absolute paths."""
    client, _, media_dir = media_context

    resp = client.post(
        "/api/v1/media/upload",
        params={"filename": "corrupt.mp4"},
        content=b"\x00 definitely not a video",
    )

    assert resp.status_code == 400
    detail = resp.text
    assert str(media_dir) not in detail
    assert str(media_dir.resolve()) not in detail
    assert "Cannot open video file" not in detail, "raw exception text leaked"

"""Tests for the FFmpeg web-proxy generator.

No real ffmpeg process and no real video are invoked: `subprocess.run` and
`cv2.VideoCapture` are patched so these tests run identically on a machine
without ffmpeg installed.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from crowdsight.service.storage.proxy import VideoProxyGenerator


class _FakeCapture:
    """Minimal stand-in for cv2.VideoCapture."""

    def __init__(self, *, opened: bool = True, fps: float = 25.0, frames: int = 250) -> None:
        self._opened = opened
        self._fps = fps
        self._frames = frames
        self.released = False

    def isOpened(self) -> bool:  # noqa: N802 - mirrors the cv2 API
        return self._opened

    def get(self, prop: int) -> float:
        import cv2

        if prop == cv2.CAP_PROP_FPS:
            return self._fps
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return float(self._frames)
        return 0.0

    def release(self) -> None:
        self.released = True


def _completed(returncode: int = 0, stderr: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(args=["ffmpeg"], returncode=returncode, stderr=stderr)


def test_is_ffmpeg_available_reflects_which(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("crowdsight.service.storage.proxy.shutil.which", lambda _: "/usr/bin/ffmpeg")
    assert VideoProxyGenerator.is_ffmpeg_available() is True

    monkeypatch.setattr("crowdsight.service.storage.proxy.shutil.which", lambda _: None)
    assert VideoProxyGenerator.is_ffmpeg_available() is False


def test_generate_proxy_returns_none_without_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing ffmpeg must degrade gracefully, not raise."""
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: False))

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi",
        tmp_path / "proxies",
        source_fps=25.0,
        source_duration_s=10.0,
    )
    assert result is None


def test_generate_proxy_success_returns_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    captured: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        captured["cmd"] = cmd
        captured["timeout"] = kwargs.get("timeout")
        return _completed(0)

    monkeypatch.setattr("crowdsight.service.storage.proxy.subprocess.run", fake_run)
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.cv2.VideoCapture",
        lambda _: _FakeCapture(fps=25.0, frames=250),
    )

    proxy_dir = tmp_path / "proxies"
    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", proxy_dir, source_fps=25.0, source_duration_s=10.0
    )

    assert result == proxy_dir / "source_proxy.mp4"
    assert proxy_dir.is_dir(), "proxy_dir must be created"
    # H.264 + yuv420p + faststart are what make the output browser-playable.
    cmd = captured["cmd"]
    assert "libx264" in cmd
    assert "yuv420p" in cmd
    assert "+faststart" in cmd
    assert captured["timeout"] == 120, "ffmpeg must not run unbounded"


def test_generate_proxy_returns_none_on_ffmpeg_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.subprocess.run",
        lambda cmd, **kw: _completed(1, b"Invalid data found"),
    )

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=10.0
    )
    assert result is None


def test_generate_proxy_returns_none_when_output_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ffmpeg exiting 0 is not enough: the output must actually open."""
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.subprocess.run", lambda cmd, **kw: _completed(0)
    )
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.cv2.VideoCapture",
        lambda _: _FakeCapture(opened=False),
    )

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=10.0
    )
    assert result is None


def test_generate_proxy_rejects_duration_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A proxy that lost content must be rejected: replay would desynchronise.

    Frame indices and media_time_s must stay aligned with the source, so a
    truncated proxy is worse than no proxy.
    """
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.subprocess.run", lambda cmd, **kw: _completed(0)
    )
    # 25 fps * 100 frames = 4s generated, against a 60s source.
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.cv2.VideoCapture",
        lambda _: _FakeCapture(fps=25.0, frames=100),
    )

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=60.0
    )
    assert result is None


def test_generate_proxy_allows_drift_within_tolerance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tolerance is max(1.0s, 10% of source); 10.4s vs 10.0s must pass."""
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.subprocess.run", lambda cmd, **kw: _completed(0)
    )
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.cv2.VideoCapture",
        lambda _: _FakeCapture(fps=25.0, frames=260),
    )

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=10.0
    )
    assert result is not None


def test_generate_proxy_handles_zero_fps_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A zero-FPS header must not raise ZeroDivisionError."""
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.subprocess.run", lambda cmd, **kw: _completed(0)
    )
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.cv2.VideoCapture",
        lambda _: _FakeCapture(fps=0.0, frames=250),
    )

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=10.0
    )
    assert result is None


def test_generate_proxy_releases_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The capture handle must be released even on the rejection path."""
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.subprocess.run", lambda cmd, **kw: _completed(0)
    )
    capture = _FakeCapture(fps=25.0, frames=100)
    monkeypatch.setattr(
        "crowdsight.service.storage.proxy.cv2.VideoCapture", lambda _: capture
    )

    VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=60.0
    )
    assert capture.released is True


def test_generate_proxy_swallows_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hung ffmpeg must surface as None, not propagate and fail the job."""
    monkeypatch.setattr(VideoProxyGenerator, "is_ffmpeg_available", staticmethod(lambda: True))

    def raise_timeout(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=120)

    monkeypatch.setattr("crowdsight.service.storage.proxy.subprocess.run", raise_timeout)

    result = VideoProxyGenerator.generate_proxy(
        tmp_path / "source.avi", tmp_path / "proxies", source_fps=25.0, source_duration_s=10.0
    )
    assert result is None

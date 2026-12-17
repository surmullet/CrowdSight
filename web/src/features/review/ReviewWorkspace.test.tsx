import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { ReviewWorkspace, type SessionMetadata } from './ReviewWorkspace';
import { useAuthStore } from '@/shared/state/authStore';
import { usePlaybackStore } from '@/shared/state/playbackStore';
import type { ZoneReading } from '@/shared/types/domain';

const session: SessionMetadata = {
  sessionId: 'sess-001',
  sourceId: 'demo-camera-01',
  mediaName: 'plaza-clip.mp4',
  duration: 30,
  imageWidth: 1920,
  imageHeight: 1080,
  synthetic: true,
  modelProfileId: 'crowd_best_local_v2',
  modelProfileSha256: 'a'.repeat(64),
  checkpointSha256: 'b'.repeat(64),
  videoSrc: '/api/v1/media/asset-1/stream',
  heatmapUrl: null,
};

const zones = [
  {
    zone_id: 'north-gate',
    name: 'North Gate',
    color: '#38bdf8',
    vertices: [
      [0, 0],
      [960, 0],
      [960, 1080],
      [0, 1080],
    ] as [number, number][],
  },
];

type Props = React.ComponentProps<typeof ReviewWorkspace>;

function renderWorkspace(overrides: Partial<Props> = {}) {
  return render(
    <ReviewWorkspace
      session={session}
      zones={zones}
      activeObservation={null}
      activeReadings={[]}
      qualityIntervals={[]}
      zoneTrends={[]}
      {...overrides}
    />
  );
}

/** Tab labels are Vietnamese and carry a count suffix, e.g. "Ghi chú (2)". */
function openTab(label: 'Vùng quan sát' | 'Khoảnh khắc' | 'Ghi chú' | 'Nguồn gốc') {
  const tab = screen
    .getAllByRole('button')
    .find((b) => (b.textContent ?? '').startsWith(label));
  if (!tab) throw new Error(`tab not found: ${label}`);
  fireEvent.click(tab);
}

function setRole(role: 'ADMIN' | 'OPERATOR' | 'VIEWER') {
  useAuthStore.setState({
    user: {
      id: `u-${role}`,
      username: role.toLowerCase(),
      email: `${role.toLowerCase()}@crowdsight.ai`,
      role,
      fullName: role,
    },
    token: 'token',
    isAuthenticated: true,
    isLoading: false,
  });
}

beforeEach(() => {
  setRole('OPERATOR');
  usePlaybackStore.setState({ currentTime: 0 });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('ReviewWorkspace render stability', () => {
  it('settles instead of re-rendering forever when initialNotes is omitted', () => {
    // Regression test: `initialNotes = []` created a new array identity on
    // every render, and `useEffect(..., [initialNotes])` called setNotes each
    // time, so the component re-rendered in an unbounded synchronous loop.
    // A state update (clicking a tab) made it diverge and hang the test run.
    renderWorkspace();

    openTab('Nguồn gốc');

    expect(screen.getByText('crowd_best_local_v2')).toBeInTheDocument();
  });

  it('settles when initialNotes is passed as a fresh array literal', () => {
    renderWorkspace({ initialNotes: [{ id: 'n1', time: 3, text: 'Reviewed' }] });

    openTab('Ghi chú');

    expect(screen.getByText('Reviewed')).toBeInTheDocument();
  });
});

describe('ReviewWorkspace zone readings', () => {
  it('renders a genuine fully observed zero as a count', () => {
    const readings: ZoneReading[] = [
      { status: 'COUNTED', count: 0, zoneId: 'north-gate', zoneName: 'North Gate' },
    ];
    renderWorkspace({ activeReadings: readings });

    expect(screen.getByText('0')).toBeInTheDocument();
  });

  it('never renders a zero for an UNKNOWN zone', () => {
    const readings: ZoneReading[] = [
      {
        status: 'UNKNOWN',
        zoneId: 'north-gate',
        zoneName: 'North Gate',
        reasonCode: 'DECODE_FAILURE',
      },
    ];
    renderWorkspace({ activeReadings: readings });

    expect(screen.getByText('North Gate')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('never renders a zero for a STALE zone', () => {
    const readings: ZoneReading[] = [
      { status: 'STALE', zoneId: 'north-gate', zoneName: 'North Gate', staleGapSeconds: 7.5 },
    ];
    renderWorkspace({ activeReadings: readings });

    expect(screen.getByText('North Gate')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('never renders a zero for a NOT_FULLY_OBSERVED zone', () => {
    const readings: ZoneReading[] = [
      { status: 'NOT_FULLY_OBSERVED', zoneId: 'north-gate', zoneName: 'North Gate' },
    ];
    renderWorkspace({ activeReadings: readings });

    expect(screen.getByText('North Gate')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('shows a counted zone and an unavailable zone differently', () => {
    const readings: ZoneReading[] = [
      { status: 'COUNTED', count: 4, zoneId: 'north-gate', zoneName: 'North Gate' },
      { status: 'NOT_FULLY_OBSERVED', zoneId: 'south-gate', zoneName: 'South Gate' },
    ];
    renderWorkspace({ activeReadings: readings });

    expect(screen.getByText('4')).toBeInTheDocument();
    expect(screen.getByText('South Gate')).toBeInTheDocument();
  });
});

describe('ReviewWorkspace provenance', () => {
  it('shows the model profile id and both provenance hashes', () => {
    renderWorkspace();
    openTab('Nguồn gốc');

    expect(screen.getByText('crowd_best_local_v2')).toBeInTheDocument();
    expect(screen.getByText('a'.repeat(64))).toBeInTheDocument();
    expect(screen.getByText('b'.repeat(64))).toBeInTheDocument();
  });

  it('states the experimental status and that alerts are blocked', () => {
    renderWorkspace();
    openTab('Nguồn gốc');

    expect(screen.getByText(/EXPERIMENTAL_NO_APPROVAL/)).toBeInTheDocument();
  });
});

describe('ReviewWorkspace RBAC', () => {
  it('disables zone editing and reanalysis for a viewer', () => {
    setRole('VIEWER');
    const onEditZones = vi.fn();
    const onReanalyze = vi.fn();
    renderWorkspace({ onEditZones, onReanalyze });

    const editBtn = screen
      .getAllByRole('button')
      .find((b) => (b.textContent ?? '').includes('Chỉnh sửa khu vực'))!;
    const reanalyzeBtn = screen
      .getAllByRole('button')
      .find((b) => (b.textContent ?? '').includes('Phân tích lại'))!;

    expect(editBtn).toBeDisabled();
    expect(reanalyzeBtn).toBeDisabled();

    fireEvent.click(editBtn);
    fireEvent.click(reanalyzeBtn);
    expect(onEditZones).not.toHaveBeenCalled();
    expect(onReanalyze).not.toHaveBeenCalled();
  });

  it('enables zone editing for an operator', () => {
    const onEditZones = vi.fn();
    renderWorkspace({ onEditZones });

    const editBtn = screen
      .getAllByRole('button')
      .find((b) => (b.textContent ?? '').includes('Chỉnh sửa khu vực'))!;
    expect(editBtn).not.toBeDisabled();

    fireEvent.click(editBtn);
    expect(onEditZones).toHaveBeenCalledTimes(1);
  });

  it('tells a viewer they cannot create notes, and hides the input', () => {
    setRole('VIEWER');
    renderWorkspace({ onAddNote: vi.fn() });
    openTab('Ghi chú');

    expect(screen.getByText(/Chế độ Khách xem/)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Nội dung ghi chú/)).not.toBeInTheDocument();
  });

  it('hides note deletion from a viewer', () => {
    setRole('VIEWER');
    renderWorkspace({
      initialNotes: [{ id: 'n1', time: 3, text: 'Reviewed' }],
      onDeleteNote: vi.fn(),
    });
    openTab('Ghi chú');

    expect(screen.queryByTitle('Xóa ghi chú')).not.toBeInTheDocument();
  });
});

describe('ReviewWorkspace notes', () => {
  it('submits a new note at the current media time', () => {
    const onAddNote = vi.fn().mockResolvedValue(undefined);
    usePlaybackStore.setState({ currentTime: 12.5 });
    renderWorkspace({ onAddNote });
    openTab('Ghi chú');

    fireEvent.change(screen.getByPlaceholderText(/Nội dung ghi chú/), {
      target: { value: 'Operator reviewed this frame' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Lưu/ }));

    expect(onAddNote).toHaveBeenCalledWith('Operator reviewed this frame', 12.5);
  });

  it('does not allow submitting an empty note', () => {
    const onAddNote = vi.fn();
    renderWorkspace({ onAddNote });
    openTab('Ghi chú');

    expect(screen.getByRole('button', { name: /Lưu/ })).toBeDisabled();
    expect(onAddNote).not.toHaveBeenCalled();
  });

  it('renders existing notes and offers deletion to an operator', () => {
    renderWorkspace({
      initialNotes: [{ id: 'n1', time: 3, text: 'Crowd forming near the gate' }],
      onDeleteNote: vi.fn(),
    });
    openTab('Ghi chú');

    expect(screen.getByText('Crowd forming near the gate')).toBeInTheDocument();
    expect(screen.getByTitle('Xóa ghi chú')).toBeInTheDocument();
  });
});

describe('ReviewWorkspace exports', () => {
  it('wires the CSV and JSONL export callbacks', () => {
    const onExportCsv = vi.fn();
    const onExportJsonl = vi.fn();
    renderWorkspace({ onExportCsv, onExportJsonl });

    fireEvent.click(
      screen.getAllByRole('button').find((b) => /csv/i.test(b.textContent ?? ''))!
    );
    expect(onExportCsv).toHaveBeenCalled();

    fireEvent.click(
      screen.getAllByRole('button').find((b) => /jsonl/i.test(b.textContent ?? ''))!
    );
    expect(onExportJsonl).toHaveBeenCalled();
  });
});

describe('ReviewWorkspace experimental status and wording', () => {
  it('labels a synthetic session as simulated data', () => {
    renderWorkspace();
    expect(screen.getByText(/Dữ liệu Mô phỏng/)).toBeInTheDocument();
  });

  it('does not present the heat map as geographic', () => {
    const { container } = renderWorkspace({
      session: { ...session, heatmapUrl: '/api/v1/artifacts/heat-1' },
    });

    expect(container.textContent ?? '').not.toMatch(
      /geographic|địa lý|GPS|latitude|longitude/i
    );
  });

  it('never presents a people-per-square-metre density figure', () => {
    const readings: ZoneReading[] = [
      { status: 'COUNTED', count: 3, zoneId: 'north-gate', zoneName: 'North Gate' },
    ];
    const { container } = renderWorkspace({ activeReadings: readings });

    expect(container.textContent ?? '').not.toMatch(
      /\d+(\.\d+)?\s*(người\/m2|people\/m2|\/m²)/i
    );
  });

  it('renders without an observation rather than fabricating data', () => {
    renderWorkspace({ activeObservation: null, activeReadings: [] });
    expect(screen.getByText(/plaza-clip\.mp4/)).toBeInTheDocument();
  });
});

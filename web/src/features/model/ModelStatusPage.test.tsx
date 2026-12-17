import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ModelStatusPage } from './ModelStatusPage';

describe('ModelStatusPage', () => {
  it('renders model profile id and hashes', () => {
    render(
      <ModelStatusPage
        modelProfileId="crowd_best_local_v2"
        modelProfileSha256={'1'.repeat(64)}
        checkpointSha256={'2'.repeat(64)}
        applicabilityStatus="EXPERIMENTAL_NO_APPROVAL"
        operationalAlertsAllowed={false}
      />
    );

    expect(screen.getByText('crowd_best_local_v2')).toBeInTheDocument();
    expect(screen.getByText('1'.repeat(64))).toBeInTheDocument();
    expect(screen.getByText('2'.repeat(64))).toBeInTheDocument();
  });

  it('renders locked operational alerts banner with no enable button', () => {
    render(
      <ModelStatusPage
        modelProfileId="crowd_best_local_v2"
        modelProfileSha256={'1'.repeat(64)}
        checkpointSha256={'2'.repeat(64)}
        applicabilityStatus="EXPERIMENTAL_NO_APPROVAL"
        operationalAlertsAllowed={false}
      />
    );

    expect(screen.getByText(/Cảnh báo vận hành: ĐANG TẮT HOÀN TOÀN/i)).toBeInTheDocument();
    expect(screen.getByText('KHÓA (FAIL-CLOSED)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Bật cảnh báo/i })).not.toBeInTheDocument();
  });
});

describe('ModelStatusPage provenance honesty', () => {
  const base = {
    modelProfileId: 'crowd_best_local_v2',
    modelProfileSha256: 'p'.repeat(64),
    checkpointSha256: 'c'.repeat(64),
    applicabilityStatus: 'EXPERIMENTAL_NO_APPROVAL',
    operationalAlertsAllowed: false,
  };

  it('shows the server-reported raw score threshold, not a hardcoded one', () => {
    render(<ModelStatusPage {...base} rawConfidenceThreshold={0.18} />);
    expect(screen.getByText(/0\.18/)).toBeInTheDocument();
    expect(screen.queryByText(/0\.25/)).not.toBeInTheDocument();
  });

  it('marks the threshold unavailable before the server answers', () => {
    render(<ModelStatusPage {...base} rawConfidenceThreshold={null} />);
    expect(screen.queryByText(/0\.25/)).not.toBeInTheDocument();
  });

  it('renders a missing hash as unavailable, never a fabricated value', () => {
    render(<ModelStatusPage {...base} modelProfileSha256="" rawConfidenceThreshold={0.18} />);
    // SHA-256 of the empty string was previously used as a default.
    expect(
      screen.queryByText('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')
    ).not.toBeInTheDocument();
  });

  it('does not claim GPU acceleration it has not detected', () => {
    const { container } = render(<ModelStatusPage {...base} rawConfidenceThreshold={0.18} />);
    expect(container.textContent ?? '').not.toMatch(/CUDA ACTIVE|RTX 4050|Tensor Cores/i);
  });
});

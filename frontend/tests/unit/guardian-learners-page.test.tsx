// Unit test: issue #108 -- GuardianLearnersPage's mount fetch had no
// `.catch`, so a failed `GET /api/learners/mine` (e.g. an expired
// session) silently rendered "No learners yet" instead of surfacing
// the real problem.

import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import GuardianLearnersPage from "@/app/(auth)/guardian/learners/page";
import * as api from "@/services/api";
import { ApiError } from "@/services/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/services/api")>("@/services/api");
  return {
    ...actual,
    listMyLearners: vi.fn(),
    createLearner: vi.fn(),
  };
});

beforeEach(() => {
  vi.mocked(api.listMyLearners).mockReset();
  vi.mocked(api.createLearner).mockReset();
});

describe("GuardianLearnersPage", () => {
  it("shows the empty state once the fetch resolves with no learners", async () => {
    vi.mocked(api.listMyLearners).mockResolvedValue({ learners: [] });
    render(<GuardianLearnersPage />);

    expect(await screen.findByText(/no learners yet/i)).toBeInTheDocument();
  });

  it("issue #108: surfaces a 401 from the mount fetch instead of silently showing the empty state", async () => {
    vi.mocked(api.listMyLearners).mockRejectedValue(
      new ApiError(401, "/api/learners/mine failed (401): unauthorized"),
    );
    render(<GuardianLearnersPage />);

    expect(await screen.findByText(/please sign in as a guardian first/i)).toBeInTheDocument();
    expect(screen.queryByText(/no learners yet/i)).not.toBeInTheDocument();
  });

  it("doesn't flash the empty state while the fetch is still pending", async () => {
    let resolveLearners: (value: Awaited<ReturnType<typeof api.listMyLearners>>) => void;
    vi.mocked(api.listMyLearners).mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveLearners = resolve;
        }),
    );
    render(<GuardianLearnersPage />);

    expect(await screen.findByText(/loading your learners/i)).toBeInTheDocument();
    expect(screen.queryByText(/no learners yet/i)).not.toBeInTheDocument();

    resolveLearners!({ learners: [] });
    await waitFor(() => expect(screen.getByText(/no learners yet/i)).toBeInTheDocument());
  });
});

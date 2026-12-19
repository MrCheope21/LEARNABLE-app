import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, beforeAll, vi } from "vitest";
import { loadAllCatalogs } from "../i18n";

// Pages are fetched when first opened: on a busy machine that can take more than the default second.
configure({ asyncUtilTimeout: 10_000 });

beforeAll(() => loadAllCatalogs());

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

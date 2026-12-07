import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { App } from "../App";
import { ErrorBoundary } from "./ErrorBoundary";
import { Loading } from "./Loading";
import { Logo } from "./Logo";
import { NotFound } from "./NotFound";
import { ToastProvider, useToast } from "./Toasts";
import "../i18n";

afterEach(cleanup);

function Boom(): never {
  throw new Error("boom");
}

describe("shell (RB-10)", () => {
  it("renders the logo with the light variant by default", () => {
    render(<Logo />);
    expect(screen.getByAltText("Petrichor").getAttribute("src")).toContain("clair");
  });

  it("renders the loading state with a status role", () => {
    render(<Loading />);
    expect(screen.getByRole("status").textContent).toBe("Loading…");
  });

  it("renders the 404 page with a main landmark", () => {
    render(<NotFound />);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeTruthy();
    expect(document.getElementById("main")).toBeTruthy();
  });

  it("error boundary catches and retries", () => {
    const consoleError = console.error;
    console.error = () => undefined;
    try {
      render(
        <ErrorBoundary>
          <Boom />
        </ErrorBoundary>,
      );
      expect(screen.getByRole("alert").textContent).toContain("Something went wrong");
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    } finally {
      console.error = consoleError;
    }
  });

  it("toasts are pushed and dismissed", () => {
    function Pusher() {
      const toast = useToast();
      return (
        <button type="button" onClick={() => { toast("saved"); }}>
          push
        </button>
      );
    }
    render(
      <ToastProvider>
        <Pusher />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "push" }));
    expect(screen.getByText("saved")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));
    expect(screen.queryByText("saved")).toBeNull();
  });

  it("App shows the 404 on an unknown route", () => {
    window.history.replaceState(null, "", "/ui/no-such-page");
    render(<App />);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeTruthy();
    window.history.replaceState(null, "", "/ui/");
  });
});

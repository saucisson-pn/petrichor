import { useTranslation } from "react-i18next";

import { ErrorBoundary } from "./components/ErrorBoundary";
import { Loading } from "./components/Loading";
import { Logo } from "./components/Logo";
import { NotFound } from "./components/NotFound";
import { ToastProvider } from "./components/Toasts";

// RB-10: the shell - logo, skip link, error boundary, toasts; 404 fallback.
export function App() {
  const { t, ready } = useTranslation();
  const knownRoutes = new Set(["/", "/ui/", "/ui"]);
  const path = globalThis.location.pathname;
  return (
    <ErrorBoundary>
      <ToastProvider>
        <a href="#main" className="sr-only focus:not-sr-only">
          {t("shell.skip")}
        </a>
        <header className="p-4">
          <Logo />
          <h1 className="text-2xl font-bold">{t("app.title")}</h1>
        </header>
        {!ready ? (
          <Loading />
        ) : knownRoutes.has(path) ? (
          <main id="main" className="p-4">
            <p>{t("app.title")}</p>
          </main>
        ) : (
          <NotFound />
        )}
      </ToastProvider>
    </ErrorBoundary>
  );
}

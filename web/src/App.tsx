import { useTranslation } from "./i18n";

/** Root component: the shell the workshop zones mount into (M7). */
export function App() {
  const { t } = useTranslation();
  return (
    <main className="min-h-screen bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <h1 className="p-4 text-2xl font-semibold">{t("app.title")}</h1>
    </main>
  );
}

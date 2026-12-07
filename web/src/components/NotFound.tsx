import { useTranslation } from "react-i18next";

// RB-10: the 404 page.
export function NotFound() {
  const { t } = useTranslation();
  return (
    <main id="main">
      <h1>{t("notfound.title")}</h1>
      <p>{t("notfound.body")}</p>
    </main>
  );
}

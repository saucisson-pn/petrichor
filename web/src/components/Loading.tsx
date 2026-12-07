import { useTranslation } from "react-i18next";

// RB-10: the shared loading state.
export function Loading() {
  const { t } = useTranslation();
  return (
    <div role="status" aria-busy="true">
      {t("shell.loading")}
    </div>
  );
}

import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

interface Toast {
  id: number;
  message: string;
}

const ToastContext = createContext<(message: string) => void>(() => undefined);

export function useToast(): (message: string) => void {
  return useContext(ToastContext);
}

let nextToastId = 0;

// RB-10: the toast host, aria-live so screen readers announce notifications.
export function ToastProvider(props: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const { t } = useTranslation();
  const push = useCallback((message: string) => {
    nextToastId += 1;
    const id = nextToastId;
    setToasts((current) => [...current, { id, message }]);
  }, []);
  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {props.children}
      <div aria-live="polite" aria-atomic="false">
        {toasts.map((toast) => (
          <div key={toast.id} role="status">
            <span>{toast.message}</span>
            <button type="button" aria-label={t("shell.toast.dismiss")} onClick={() => {
              dismiss(toast.id);
            }}>
              ×
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

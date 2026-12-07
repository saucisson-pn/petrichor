import { Component, type ErrorInfo, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

interface Props {
  children: ReactNode;
  fallback?: (error: Error, retry: () => void) => ReactNode;
}

interface State {
  error: Error | null;
}

// RB-10: the shell's error boundary.
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("error boundary caught", error, info.componentStack);
  }

  retry = (): void => {
    this.setState({ error: null });
  };

  render(): ReactNode {
    if (this.state.error && this.props.fallback) {
      return this.props.fallback(this.state.error, this.retry);
    }
    if (this.state.error) {
      return <DefaultFallback error={this.state.error} retry={this.retry} />;
    }
    return this.props.children;
  }
}

function DefaultFallback(props: { error: Error; retry: () => void }) {
  const { t } = useTranslation();
  return (
    <div role="alert">
      <h1>{t("shell.error.title")}</h1>
      <p>{props.error.message}</p>
      <button type="button" onClick={props.retry}>
        {t("shell.error.retry")}
      </button>
    </div>
  );
}

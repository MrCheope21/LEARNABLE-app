import { Component, type ReactNode } from "react";
import { useI18n } from "../i18n";
import { reloadHere } from "./entry";

/** A page that can't be shown (its code didn't arrive, or it failed) leaves the rest of the app in
 * place and offers to try again. Going to another page (`resetKey`) clears it. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override componentDidUpdate(previous: { resetKey?: string }) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }

  override render() {
    return this.state.failed ? <PageFailed /> : this.props.children;
  }
}

function PageFailed() {
  const { t } = useI18n();
  return (
    <div className="state error-state" role="alert">
      <p>{t(navigator.onLine ? "error.generic" : "error.transport")}</p>
      <button type="button" onClick={reloadHere}>
        {t("common.tryAgain")}
      </button>
    </div>
  );
}

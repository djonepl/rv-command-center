import { Component, type ReactNode } from "react";

interface Props { children: ReactNode; /** A new value, such as another address, tries again. */ resetKey?: string; /** Shown instead of the message. */ fallback?: ReactNode }

/** A mistake in one page stays in that page. Without this, React empties the whole screen. */
export class ErrorBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidUpdate(before: Props) {
    if (this.state.failed && before.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }
  render() {
    if (!this.state.failed) return this.props.children;
    if (this.props.fallback !== undefined) return this.props.fallback;
    return (
      <div className="tile" role="alert">
        <h3>THIS PAGE COULD NOT BE SHOWN</h3>
        <p>Something went wrong here. The other pages still work.</p>
        <button type="button" onClick={() => window.location.reload()}>Reload</button>
      </div>
    );
  }
}

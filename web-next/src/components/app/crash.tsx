import { TriangleAlert } from "lucide-react";
import { Component, type ReactNode } from "react";
import { EmptyState } from "@/components/app/page";
import { Button } from "@/components/ui/button";

/** Catches a screen that breaks, so the rest of the app stays usable. Give it a key per screen and it clears on leaving. */
export class Crash extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  render() {
    if (!this.state.broken) return this.props.children;
    return (
      <div role="alert" className="mx-auto w-full max-w-3xl px-4 py-10 sm:px-8">
        <EmptyState icon={TriangleAlert} title="This screen stopped working" action={<Button onClick={() => location.reload()}>Reload</Button>}>
          Your tasks keep running and nothing is lost. Reload to pick up where you were.
        </EmptyState>
      </div>
    );
  }
}

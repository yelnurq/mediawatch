import { SearchX } from "lucide-react";

export function EmptyState({
  title = "No results",
  description = "Nothing matched the current filters.",
  icon: Icon = SearchX,
}: {
  title?: string;
  description?: string;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 px-6 py-16 text-center">
      <div className="mb-3 grid h-12 w-12 place-items-center rounded-full border border-border bg-surface">
        <Icon className="h-5 w-5 text-muted" />
      </div>
      <p className="text-sm font-medium text-slate-200">{title}</p>
      <p className="mt-1 max-w-sm text-xs text-muted">{description}</p>
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-danger/30 bg-danger/5 px-6 py-12 text-center">
      <p className="text-sm font-medium text-danger">Failed to load data</p>
      <p className="mt-1 max-w-md text-xs text-muted">{message}</p>
    </div>
  );
}

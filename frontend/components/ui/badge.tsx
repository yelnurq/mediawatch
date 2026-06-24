import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium tracking-wide",
  {
    variants: {
      variant: {
        default: "border-border bg-surface text-slate-300",
        critical: "border-danger/40 bg-danger/10 text-danger",
        high: "border-warning/40 bg-warning/10 text-warning",
        medium: "border-accent/40 bg-accent/10 text-accent",
        low: "border-success/40 bg-success/10 text-success",
        outline: "border-border bg-transparent text-slate-400",
      },
    },
    defaultVariants: { variant: "default" },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export function SeverityBadge({ severity }: { severity: string }) {
  const variant = (["critical", "high", "medium", "low"].includes(severity)
    ? severity
    : "default") as "critical" | "high" | "medium" | "low" | "default";
  return (
    <Badge variant={variant} className="uppercase">
      {severity}
    </Badge>
  );
}

import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50 disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        default:
          "bg-accent text-slate-950 hover:bg-accent-glow shadow-[0_4px_20px_-6px_rgba(56,189,248,0.6)]",
        secondary: "border border-border bg-surface text-slate-200 hover:bg-border/60",
        ghost: "text-slate-300 hover:bg-surface hover:text-slate-100",
        danger: "bg-danger/90 text-white hover:bg-danger",
        outline: "border border-border bg-transparent text-slate-300 hover:bg-surface",
      },
      size: {
        default: "h-9 px-4",
        sm: "h-8 px-3 text-xs",
        lg: "h-11 px-6",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export function Button({ className, variant, size, ...props }: ButtonProps) {
  return <button className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}

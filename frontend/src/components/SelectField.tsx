import { Children, isValidElement, type ReactNode } from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./ui/select";

// Base UI reserves null/empty for no selection. This private UI sentinel maps
// the existing empty semantic (unassigned, unmatched, all) without changing APIs.
const EMPTY = "__care_imaging_empty_selection__";
interface Choice {
  value?: string;
  disabled?: boolean;
  children?: ReactNode;
}
interface SelectFieldProps {
  value: string;
  onValueChange: (value: string) => void;
  children: ReactNode;
  className?: string;
  disabled?: boolean;
  required?: boolean;
  id?: string;
  "aria-label"?: string;
  "data-testid"?: string;
}
export function SelectField({
  value,
  onValueChange,
  children,
  className,
  disabled,
  required,
  ...trigger
}: SelectFieldProps) {
  const choices = Children.toArray(children).filter(isValidElement<Choice>);
  return (
    <Select
      value={value || EMPTY}
      onValueChange={(next) => onValueChange(next === EMPTY ? "" : next)}
      disabled={disabled}
      required={required}
    >
      <SelectTrigger className={className} {...trigger}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {choices.map((choice, index) => {
          const selectedValue =
            choice.props.value ?? String(choice.props.children ?? "");
          return (
            <SelectItem
              key={choice.key ?? index}
              value={selectedValue || EMPTY}
              disabled={choice.props.disabled}
            >
              {choice.props.children}
            </SelectItem>
          );
        })}
      </SelectContent>
    </Select>
  );
}

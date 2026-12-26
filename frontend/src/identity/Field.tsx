// SPDX-License-Identifier: AGPL-3.0-only
// One labelled input with optional help and field errors. Help and errors are linked with
// aria-describedby (not part of the label), and aria-invalid marks a refused value.
import { useId, type InputHTMLAttributes } from "react";

import { FieldError } from "./FieldError";

type Props = InputHTMLAttributes<HTMLInputElement> & { label: string; help?: string; errors?: string[] };

export function Field({ label, help, errors = [], ...input }: Props) {
  const id = useId();
  const helpId = help ? `${id}-help` : undefined;
  const errorId = errors.length > 0 ? `${id}-error` : undefined;
  const described = [helpId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} aria-invalid={errors.length > 0 || undefined} aria-describedby={described} {...input} />
      {help && (
        <span id={helpId} className="muted">
          {help}
        </span>
      )}
      {errorId && <FieldError id={errorId} codes={errors} />}
    </div>
  );
}

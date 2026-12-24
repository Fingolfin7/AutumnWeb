import type { CSSProperties, ReactNode } from "react";

/* The page heading, with an optional eyebrow link above the title. */
export function DeskHead({ eyebrow, title, titleClass }: { eyebrow?: ReactNode; title: ReactNode; titleClass?: string }) {
  return (
    <div className="desk-head">
      <div>
        {eyebrow ? <p className="page-eyebrow">{eyebrow}</p> : null}
        <h1 className={`page-title${titleClass ? ` ${titleClass}` : ""}`}>{title}</h1>
      </div>
    </div>
  );
}

/* Field errors, in the markup Django renders so focus_desk.css styles them. */
export function FieldErrors({ errors }: { errors?: string[] }) {
  if (!errors?.length) return null;
  return (
    <ul className="errorlist">
      {errors.map((message) => (
        <li key={message}>{message}</li>
      ))}
    </ul>
  );
}

export function FormLevelErrors({ errors }: { errors: string[] }) {
  if (!errors.length) return null;
  return (
    <ul className="errorlist nonfield" role="alert">
      {errors.map((message) => (
        <li key={message}>{message}</li>
      ))}
    </ul>
  );
}

/* A tag's colour reaches .tag-chip through the --tag custom property. */
export const tagStyle = (color: string | null | undefined) =>
  color ? ({ "--tag": color } as CSSProperties) : undefined;

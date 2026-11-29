/**
 * Inline SVG icon set. Every icon is decorative (aria-hidden); adjacent text
 * always carries the meaning, so nothing here is announced on its own.
 */

interface IconProps {
  size?: number;
}

function base(size: number) {
  return {
    width: size,
    height: size,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 2,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    'aria-hidden': true,
    focusable: false,
  };
}

export function CheckIcon({ size = 16 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

export function PartialIcon({ size = 16 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M5 12h14" />
    </svg>
  );
}

export function GapIcon({ size = 16 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M18 6 6 18M6 6l12 12" />
    </svg>
  );
}

export function AlertTriangleIcon({ size = 16 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
      <path d="M12 9v4" />
      <path d="M12 17h.01" />
    </svg>
  );
}

export function ExternalLinkIcon({ size = 13 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M15 3h6v6" />
      <path d="M10 14 21 3" />
      <path d="M21 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5" />
    </svg>
  );
}

export function CopyIcon({ size = 13 }: IconProps) {
  return (
    <svg {...base(size)}>
      <rect x="9" y="9" width="13" height="13" rx="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </svg>
  );
}

export function RefreshIcon({ size = 16 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M21 12a9 9 0 1 1-2.6-6.4" />
      <path d="M21 3v6h-6" />
    </svg>
  );
}

export function FileTextIcon({ size = 18 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6" />
      <path d="M16 13H8M16 17H8M10 9H8" />
    </svg>
  );
}

export function RepoIcon({ size = 18 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
      <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
    </svg>
  );
}

export function LedgerIcon({ size = 18 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M4 4h11a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z" />
      <path d="M8 8h5M8 12h5M8 16h3" />
    </svg>
  );
}

export function ClipboardListIcon({ size = 18 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M9 4h6v3H9z" />
      <path d="M9 5H7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" />
      <path d="M9 12h6M9 16h4" />
    </svg>
  );
}

export function SprintIcon({ size = 18 }: IconProps) {
  return (
    <svg {...base(size)}>
      <path d="M13 2 3 14h7l-1 8 11-13h-7z" />
    </svg>
  );
}

export function BrandMark({ size = 30 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <rect width="64" height="64" rx="15" fill="#147d78" />
      <circle cx="46.5" cy="15" r="5.5" fill="#ffc9ce" opacity="0.95" />
      <path
        d="M10 44c8.5-1.7 10.5-17 21-19.5S50.5 29.5 54 21.5"
        fill="none"
        stroke="#8fd3cf"
        strokeWidth="4.5"
        strokeLinecap="round"
        strokeDasharray="0.5 8"
      />
      <circle cx="46.5" cy="25.5" r="13" fill="#fff5ee" />
      <path
        d="M40.8 25.7 45.4 30.3 52.8 21.6"
        fill="none"
        stroke="#147d78"
        strokeWidth="3.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

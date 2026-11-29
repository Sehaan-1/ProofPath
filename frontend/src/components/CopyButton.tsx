import { useCallback, useEffect, useState } from 'react';
import { CheckIcon, CopyIcon } from './Icon';

interface CopyButtonProps {
  /** Text copied to the clipboard. */
  value: string;
  /** Accessible label, e.g. "Copy canonical URI". */
  label: string;
  className?: string;
}

/** Small clipboard button with an inline "Copied" confirmation. */
export function CopyButton({ value, label, className }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(timer);
  }, [copied]);

  const copy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      // Clipboard API unavailable (permissions or old engine): fall back to a
      // temporary textarea + execCommand, which still works in every engine.
      const textarea = document.createElement('textarea');
      textarea.value = value;
      textarea.setAttribute('readonly', '');
      textarea.style.position = 'absolute';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      try {
        document.execCommand('copy');
        setCopied(true);
      } finally {
        textarea.remove();
      }
    }
  }, [value]);

  return (
    <button
      type="button"
      className={`copy-button${className ? ` ${className}` : ''}`}
      aria-label={copied ? 'Copied' : label}
      title={copied ? 'Copied' : label}
      onClick={() => void copy()}
    >
      {copied ? <CheckIcon size={13} /> : <CopyIcon size={13} />}
      <span aria-hidden="true">{copied ? 'Copied' : 'Copy'}</span>
    </button>
  );
}

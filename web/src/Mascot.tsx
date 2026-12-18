interface MascotProps {
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

/**
 * Солька — маскот SaltTalk в духе пиксельной игровой мастерской.
 * Декоративный SVG: не перехватывает клики и не мешает чтению.
 */
export function Mascot({ size = 'md', className }: MascotProps) {
  const classes = ['mascot', `mascot-${size}`, className].filter(Boolean).join(' ');
  return (
    <svg
      className={classes}
      viewBox="0 0 72 80"
      role="img"
      aria-label="Солька — солонка-хакер, маскот SaltTalk"
    >
      <rect x="34" y="2" width="4" height="8" fill="#ffd43b" />
      <rect x="32" y="2" width="8" height="3" fill="#ff7a59" />
      <path
        d="M11 42 C11 13 61 13 61 42"
        fill="none"
        stroke="#8b7cf6"
        strokeWidth="4"
        strokeLinecap="round"
      />
      <rect x="21" y="8" width="30" height="11" rx="4" fill="#0f9b8e" />
      <rect x="25" y="11" width="4" height="4" fill="#fff8e7" />
      <rect x="34" y="10" width="4" height="4" fill="#fff8e7" />
      <rect x="43" y="12" width="4" height="4" fill="#fff8e7" />
      <rect
        x="15"
        y="19"
        width="42"
        height="53"
        rx="14"
        fill="#fffdf7"
        stroke="#17324d"
        strokeWidth="3"
      />
      <rect x="22" y="26" width="6" height="6" fill="#56b8e6" />
      <rect x="30" y="24" width="5" height="5" fill="#ffd43b" />
      <rect x="44" y="27" width="6" height="6" fill="#ff7a59" />
      <rect x="26" y="39" width="6" height="8" fill="#17324d" />
      <rect x="40" y="39" width="6" height="8" fill="#17324d" />
      <rect x="27" y="40" width="2" height="2" fill="#ffffff" />
      <rect x="41" y="40" width="2" height="2" fill="#ffffff" />
      <rect x="21" y="49" width="7" height="5" fill="#ffb199" />
      <rect x="44" y="49" width="7" height="5" fill="#ffb199" />
      <path
        d="M29 53 Q36 61 43 53"
        fill="none"
        stroke="#17324d"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <rect x="6" y="34" width="9" height="18" rx="4.5" fill="#8b7cf6" />
      <rect x="57" y="34" width="9" height="18" rx="4.5" fill="#8b7cf6" />
      <rect x="8" y="38" width="5" height="10" rx="2.5" fill="#32c7e6" />
      <rect x="59" y="38" width="5" height="10" rx="2.5" fill="#32c7e6" />
      <rect x="4" y="54" width="8" height="5" rx="2.5" fill="#32c7e6" />
      <rect x="60" y="54" width="8" height="5" rx="2.5" fill="#32c7e6" />
      <rect x="58" y="24" width="5" height="5" fill="#ffd43b" />
      <rect x="9" y="64" width="5" height="5" fill="#ff7a59" />
    </svg>
  );
}

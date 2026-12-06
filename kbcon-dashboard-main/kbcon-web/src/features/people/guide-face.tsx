"use client";

/**
 * An animated face that shows the person at the robot what to do: look straight, or
 * turn the head to one side. It faces the person, as the camera sees them, so asking
 * for the person's right turns the face toward the left of the screen. Flip
 * TURN_DIRECTION if that reads the wrong way round.
 */

export type GuideMode =
  | "front"
  | "right"
  | "left"
  | "done"
  | "scan"
  | "analyze"
  | "happy"
  | "unknown"
  | "idle";

export type GuideTone = "sky" | "emerald" | "amber" | "rose" | "slate";

/** Screen direction the face moves for each head turn the person is asked to make. */
const TURN_DIRECTION = { right: -1, left: 1 } as const;

const RING_COLOR: Record<GuideTone, string> = {
  sky: "#38bdf8",
  emerald: "#34d399",
  amber: "#fbbf24",
  rose: "#fb7185",
  slate: "#94a3b8",
};

const STYLES = `
.gf-head, .gf-features, .gf-nose, .gf-pupils, .gf-arrow, .gf-scan, .gf-ring, .gf-sparkle {
  transform-origin: 120px 140px;
}
.gf-eyelid { transform: scaleY(0); }
.gf-turn .gf-head { animation: gf-head 3.4s ease-in-out infinite; }
.gf-turn .gf-features { animation: gf-features 3.4s ease-in-out infinite; }
.gf-turn .gf-nose { animation: gf-nose 3.4s ease-in-out infinite; }
.gf-turn .gf-pupils { animation: gf-pupils 3.4s ease-in-out infinite; }
.gf-turn .gf-arrow { animation: gf-arrow 1.1s ease-in-out infinite; }
.gf-front .gf-head { animation: gf-nod 3.4s ease-in-out infinite; }
.gf-front .gf-eyelid { animation: gf-blink 3.4s infinite; }
.gf-scan .gf-head { animation: gf-look 7s ease-in-out infinite; }
.gf-scan .gf-features { animation: gf-look-features 7s ease-in-out infinite; }
.gf-scan .gf-nose { animation: gf-look-nose 7s ease-in-out infinite; }
.gf-scan .gf-scan-line { animation: gf-sweep 2.4s ease-in-out infinite; }
.gf-analyze .gf-ring { animation: gf-pulse 1.2s ease-in-out infinite; }
.gf-analyze .gf-pupils { animation: gf-focus 1.2s ease-in-out infinite; }
.gf-happy .gf-head, .gf-done .gf-head { animation: gf-bounce 1.6s ease-in-out infinite; }
.gf-happy .gf-sparkle, .gf-done .gf-sparkle { animation: gf-twinkle 1.6s ease-in-out infinite; }
.gf-unknown .gf-head { animation: gf-shake 2.2s ease-in-out infinite; }
.gf-idle .gf-eyelid { animation: gf-blink 4.5s infinite; }
@keyframes gf-head {
  0%, 8% { transform: translateX(0) scaleX(1); }
  38%, 70% { transform: translateX(calc(var(--s) * 10px)) scaleX(0.93); }
  100% { transform: translateX(0) scaleX(1); }
}
@keyframes gf-features {
  0%, 8% { transform: translateX(0); }
  38%, 70% { transform: translateX(calc(var(--s) * 24px)); }
  100% { transform: translateX(0); }
}
@keyframes gf-nose {
  0%, 8% { transform: translateX(0); }
  38%, 70% { transform: translateX(calc(var(--s) * 32px)); }
  100% { transform: translateX(0); }
}
@keyframes gf-pupils {
  0%, 8% { transform: translateX(0); }
  38%, 70% { transform: translateX(calc(var(--s) * 4px)); }
  100% { transform: translateX(0); }
}
@keyframes gf-arrow {
  0%, 100% { transform: translateX(0); opacity: 0.55; }
  50% { transform: translateX(calc(var(--s) * 10px)); opacity: 1; }
}
@keyframes gf-nod {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(5px); }
}
@keyframes gf-blink {
  0%, 90%, 100% { transform: scaleY(0); }
  94% { transform: scaleY(1); }
}
@keyframes gf-look {
  0%, 100% { transform: translateX(0) scaleX(1); }
  25% { transform: translateX(-9px) scaleX(0.94); }
  75% { transform: translateX(9px) scaleX(0.94); }
}
@keyframes gf-look-features {
  0%, 100% { transform: translateX(0); }
  25% { transform: translateX(-22px); }
  75% { transform: translateX(22px); }
}
@keyframes gf-look-nose {
  0%, 100% { transform: translateX(0); }
  25% { transform: translateX(-30px); }
  75% { transform: translateX(30px); }
}
@keyframes gf-sweep {
  0%, 100% { transform: translateY(-88px); opacity: 0; }
  15%, 85% { opacity: 0.9; }
  50% { transform: translateY(88px); }
}
@keyframes gf-pulse {
  0%, 100% { transform: scale(1); opacity: 0.6; }
  50% { transform: scale(1.04); opacity: 1; }
}
@keyframes gf-focus {
  0%, 100% { transform: scale(1); }
  50% { transform: scale(1.25); }
}
@keyframes gf-bounce {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-6px); }
}
@keyframes gf-twinkle {
  0%, 100% { transform: scale(0.6); opacity: 0.2; }
  50% { transform: scale(1); opacity: 1; }
}
@keyframes gf-shake {
  0%, 100% { transform: translateX(0); }
  10%, 30% { transform: translateX(-7px); }
  20%, 40% { transform: translateX(7px); }
  50% { transform: translateX(0); }
}
@media (prefers-reduced-motion: reduce) {
  .gf-head, .gf-features, .gf-nose, .gf-pupils, .gf-arrow, .gf-scan-line, .gf-ring,
  .gf-sparkle, .gf-eyelid { animation: none !important; }
}
`;

interface GuideFaceProps {
  mode: GuideMode;
  /** Colour of the ring around the face. */
  tone?: GuideTone;
  /** Label for screen readers, e.g. the instruction being shown. */
  label?: string;
  className?: string;
}

export function GuideFace({ mode, tone = "sky", label, className }: GuideFaceProps) {
  const turning = mode === "right" || mode === "left";
  const sign = turning ? TURN_DIRECTION[mode] : 1;
  const groupClass = turning
    ? "gf-turn"
    : mode === "done"
      ? "gf-done"
      : `gf-${mode}`;
  const happy = mode === "happy" || mode === "done";
  const mouth = happy
    ? "M94 168 Q120 200 146 168 Q120 180 94 168 Z"
    : mode === "unknown"
      ? "M104 178 L136 178"
      : "M100 172 Q120 186 140 172";
  const ring = RING_COLOR[tone];

  return (
    <svg
      viewBox="0 0 240 280"
      role="img"
      aria-label={label}
      className={className}
      style={{ ["--s" as string]: sign }}
    >
      <style>{STYLES}</style>
      <g className={groupClass}>
        {/* Ring around the face */}
        <g className="gf-ring">
          <ellipse
            cx="120"
            cy="132"
            rx="98"
            ry="112"
            fill="none"
            stroke={ring}
            strokeWidth="3"
            strokeDasharray={mode === "scan" || mode === "analyze" ? "10 8" : "0"}
            opacity="0.85"
          />
        </g>

        {/* Shoulders */}
        <path d="M34 280 Q34 218 120 206 Q206 218 206 280 Z" fill="#38bdf8" />
        <path d="M96 206 L120 232 L144 206 Z" fill="#e0f2fe" />

        <g className="gf-head">
          {/* Neck */}
          <rect x="102" y="176" width="36" height="40" rx="12" fill="#e8b890" />
          {/* Ears and head */}
          <circle cx="56" cy="134" r="12" fill="#f2c7a0" />
          <circle cx="184" cy="134" r="12" fill="#f2c7a0" />
          <ellipse cx="120" cy="128" rx="66" ry="78" fill="#f7d3b0" />
          {/* Hair */}
          <path
            d="M52 118 Q50 52 120 48 Q190 52 188 118 Q176 84 150 78 Q120 92 90 78 Q64 84 52 118 Z"
            fill="#334155"
          />

          <g clipPath="url(#gf-face)">
          <g className="gf-features">
            {/* Eyebrows */}
            <path d="M80 104 Q94 96 108 104" fill="none" stroke="#475569" strokeWidth="4" strokeLinecap="round" />
            <path d="M132 104 Q146 96 160 104" fill="none" stroke="#475569" strokeWidth="4" strokeLinecap="round" />
            {/* Eyes */}
            <ellipse cx="94" cy="122" rx="14" ry="11" fill="#ffffff" />
            <ellipse cx="146" cy="122" rx="14" ry="11" fill="#ffffff" />
            <g className="gf-pupils">
              <circle cx="94" cy="123" r="6" fill="#1e293b" />
              <circle cx="146" cy="123" r="6" fill="#1e293b" />
              <circle cx="96" cy="120.5" r="1.8" fill="#ffffff" />
              <circle cx="148" cy="120.5" r="1.8" fill="#ffffff" />
            </g>
            <ellipse className="gf-eyelid" cx="94" cy="122" rx="15" ry="12" fill="#f7d3b0" style={{ transformOrigin: "94px 111px" }} />
            <ellipse className="gf-eyelid" cx="146" cy="122" rx="15" ry="12" fill="#f7d3b0" style={{ transformOrigin: "146px 111px" }} />
            {/* Cheeks */}
            <circle cx="80" cy="154" r="9" fill="#f4a6a0" opacity="0.45" />
            <circle cx="160" cy="154" r="9" fill="#f4a6a0" opacity="0.45" />
            {/* Mouth */}
            <path
              d={mouth}
              fill={happy ? "#ffffff" : "none"}
              stroke="#9a3412"
              strokeWidth="4"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>
          {/* The nose moves further than the eyes, which reads as a turn of the head. */}
          <g className="gf-nose">
            <path d="M120 128 Q112 150 122 154" fill="none" stroke="#c98f66" strokeWidth="4" strokeLinecap="round" />
          </g>
          </g>
        </g>

        {/* Sweeping scan line while looking for a face */}
        {mode === "scan" ? (
          <g clipPath="url(#gf-clip)">
            <rect className="gf-scan-line" x="40" y="136" width="160" height="3" rx="2" fill="#38bdf8" opacity="0.8" />
          </g>
        ) : null}

        {/* Arrow toward the side the person is asked to turn to */}
        {turning ? (
          <g className="gf-arrow" style={{ transformOrigin: "120px 140px" }}>
            <path
              d={sign < 0 ? "M24 134 L8 134 M16 124 L6 134 L16 144" : "M216 134 L232 134 M224 124 L234 134 L224 144"}
              fill="none"
              stroke={ring}
              strokeWidth="5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>
        ) : null}

        {/* Sparkles when finished */}
        {happy ? (
          <g>
            <path className="gf-sparkle" d="M36 70 l4 10 10 4 -10 4 -4 10 -4 -10 -10 -4 10 -4 z" fill="#fbbf24" style={{ transformOrigin: "36px 84px" }} />
            <path className="gf-sparkle" d="M206 56 l3 8 8 3 -8 3 -3 8 -3 -8 -8 -3 8 -3 z" fill="#34d399" style={{ transformOrigin: "206px 67px" }} />
          </g>
        ) : null}

        <defs>
          <clipPath id="gf-face">
            <ellipse cx="120" cy="128" rx="60" ry="74" />
          </clipPath>
          <clipPath id="gf-clip">
            <ellipse cx="120" cy="132" rx="98" ry="112" />
          </clipPath>
        </defs>
      </g>
    </svg>
  );
}

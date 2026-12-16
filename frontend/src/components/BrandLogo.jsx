export function OwlSilhouetteIcon({ size = 22, className = "" }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      {/* Cute black owl silhouette with ear tufts & rounded body */}
      <path
        d="M18 11C21 14 25 16 32 16C39 16 43 14 46 11C48 16 48 21 47 25C51 30 52 38 49 45C46 51 40 55 32 55C24 55 18 51 15 45C12 38 13 30 17 25C16 21 16 16 18 11Z"
        fill="#101010"
      />
      {/* Left & right talons */}
      <path
        d="M23 54L21 58M26 54L26 58M38 54L38 58M41 54L43 58"
        stroke="#101010"
        strokeWidth="2.8"
        strokeLinecap="round"
      />
      {/* Large eyes */}
      <circle cx="24" cy="29" r="7.2" fill="#FFF7ED" />
      <circle cx="40" cy="29" r="7.2" fill="#FFF7ED" />
      {/* Pupils & catchlights */}
      <circle cx="24.8" cy="29" r="3.8" fill="#101010" />
      <circle cx="39.2" cy="29" r="3.8" fill="#101010" />
      <circle cx="26.2" cy="27.4" r="1.3" fill="#FFF7ED" />
      <circle cx="40.6" cy="27.4" r="1.3" fill="#FFF7ED" />
      {/* Small beak */}
      <path d="M29.2 34.5L32 39.2L34.8 34.5H29.2Z" fill="#FF982F" />
    </svg>
  );
}

export default function BrandLogo({
  showText = true,
  subtitle = "",
  iconSize = 22,
  textClassName = "fs-5",
  badgeClassName = "",
  className = "",
}) {
  return (
    <div className={`d-inline-flex align-items-center gap-2 ${className}`.trim()}>
      <div
        className={`brand-icon rounded-3 d-grid align-items-center justify-content-center ${badgeClassName}`.trim()}
      >
        <OwlSilhouetteIcon size={iconSize} />
      </div>
      {showText && (
        <div>
          <div className={`brand-text fw-bold lh-1 ${textClassName}`.trim()}>
            VPCM
          </div>
          {subtitle && (
            <small className="text-secondary d-block mt-1" style={{ fontSize: 11 }}>
              {subtitle}
            </small>
          )}
        </div>
      )}
    </div>
  );
}

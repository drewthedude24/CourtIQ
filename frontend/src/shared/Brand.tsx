// The pieces both the landing page and the app show: the CourtIQ mark and the photo credit.

// The CourtIQ mark: a basketball inside tracking brackets, and the dotted path the tracker
// draws behind it.
export function Mark({ className = "logo" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 46 34" aria-hidden="true">
      <path className="logo-brackets" d="M1 12 V7 H6 M24 7 H29 V12 M29 28 V33 H24 M6 33 H1 V28" />
      <circle className="logo-ball" cx="15" cy="20" r="10" />
      <path className="logo-seam" d="M5 20 H25 M15 10 V30 M8 13 Q15 20 8 27 M22 13 Q15 20 22 27" />
      <path className="logo-path" d="M33 6 Q38 2.5 44 2" />
    </svg>
  );
}

// The photo's licence (CC BY-SA 4.0) asks for the photographer's name, a link, and a note
// that the picture was changed. Both the landing page and the welcome panel show the photo.
export function Credit() {
  return (
    <footer>
      Photo of Breanna Stewart by{" "}
      <a href="https://commons.wikimedia.org/wiki/File:260927_Lynx_Liberty_JohnMc90_(55555504475).jpg">John McClellan</a>,{" "}
      <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>, cropped.
    </footer>
  );
}

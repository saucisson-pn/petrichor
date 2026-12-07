import { useEffect, useState } from "react";

// RB-10: the petrichor logo family (reused from the original repository),
// switching variant with the system color scheme.
export function Logo() {
  const [dark, setDark] = useState<boolean>(
    () => globalThis.matchMedia("(prefers-color-scheme: dark)").matches,
  );
  useEffect(() => {
    const media = globalThis.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => {
      setDark(media.matches);
    };
    media.addEventListener("change", onChange);
    return () => {
      media.removeEventListener("change", onChange);
    };
  }, []);
  const src = dark ? "/ui/logos/petrichor-logo-sombre.svg" : "/ui/logos/petrichor-logo-clair.svg";
  return <img src={src} alt="Petrichor" className="h-12 w-auto" />;
}

import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { faCog, faSignOutAlt } from "@fortawesome/free-solid-svg-icons";
import { requestJson } from "@/api/client";
import { bootstrap } from "@/bootstrap";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { SegmentedControl } from "@/components/ui";
import { csrfToken } from "@/lib/csrf";
import { hasCustomAvatar } from "@/features/profile/model";
import { AppLink, urls } from "./links";
import { clearPersistedQueries } from "./persist";
import { setTheme, useTheme, type Theme } from "./theme";

const THEMES: { value: Theme; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "light", label: "Day" },
  { value: "dark", label: "Night" },
];

export function ThemeControl() {
  return <SegmentedControl label="Theme" value={useTheme()} options={THEMES} onChange={setTheme} />;
}

/* Behind the avatar: settings, day or night, the photo's dimming, log out. */
export function AccountMenu() {
  const [open, setOpen] = useState(false);
  const { key } = useLocation();
  const boot = bootstrap();
  useEffect(() => setOpen(false), [key]);
  return (
    <>
      <button className="avatar" type="button" aria-haspopup="dialog" aria-label={`${boot.user.username}, account menu`} onClick={() => setOpen(true)}>
        {boot.user.username.slice(0, 1).toUpperCase()}
        <img src={boot.profile.avatar_url} alt="" hidden={!hasCustomAvatar(boot.profile.avatar_url)} />
      </button>
      <Sheet open={open} onClose={() => setOpen(false)} title={boot.user.username} className="sheet--menu">
        {open ? (
          <>
            <div className="menu-row">
              <span>Theme</span>
              <ThemeControl />
            </div>
            {document.body.classList.contains("bg-active") ? <DimControl /> : null}
            <AppLink className="sheet-item" href={urls.settings()}>
              <Icon icon={faCog} className="sheet-item-icon" /> Settings
            </AppLink>
            <form method="POST" action={urls.logout()} onSubmit={clearPersistedQueries}>
              <input type="hidden" name="csrfmiddlewaretoken" value={csrfToken()} />
              <button className="sheet-item" type="submit">
                <Icon icon={faSignOutAlt} className="sheet-item-icon" /> Log out
              </button>
            </form>
          </>
        ) : null}
      </Sheet>
    </>
  );
}

/* Backdrop dimming, at hand while a photo is showing. Applies instantly;
   saves debounced. */
function DimControl() {
  const [value, setValue] = useState(bootstrap().profile.background_dimming);
  const timer = useRef<number | undefined>(undefined);
  const change = (next: number) => {
    setValue(next);
    bootstrap().profile.background_dimming = next;
    document.body.style.setProperty("--background-dim-opacity", (next / 100).toFixed(2));
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      void requestJson("PATCH", "/api/v2/me/preferences/", { background_dimming: next }).catch(() => {
        /* cosmetic: a failed save just means the old level returns next visit */
      });
    }, 400);
  };
  return (
    <div className="menu-row">
      <label htmlFor="header-dimming">Backdrop dimming</label>
      <input type="range" id="header-dimming" min={0} max={85} step={5} value={value} onChange={(event) => change(Number(event.target.value))} />
    </div>
  );
}

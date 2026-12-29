import { useEffect, useState } from "react";
import { useLocation } from "react-router";
import { bootstrap } from "@/bootstrap";
import { draftKeys, drafts } from "@/lib/mediaDrafts";
import { AppLink } from "./links";

export function MediaDraftNotice() {
  const { pathname } = useLocation();
  const [keys, setKeys] = useState<string[]>([]);
  useEffect(() => {
    if (!bootstrap().media || typeof indexedDB === "undefined") return;
    let active = true;
    function refresh() {
      const prefix = bootstrap().user.id + ":";
      void draftKeys().then(all => {
        if (active) setKeys(all.filter(k => k.startsWith(prefix)));
      }).catch(() => undefined);
    }
    refresh();
    window.addEventListener("autumn-media-change", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.removeEventListener("autumn-media-change", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, []);
  if (!keys.length || /^\/(stop_timer|update_session)\//.test(pathname)) return null;
  return <section className="slab slab-pad" aria-label="Local attachment drafts">
    <strong>Attachments on this device</strong>
    <p>After the timer syncs, review and save the attachments in its session.</p>
    {keys.map(key => {
      const uuid = key.split(":")[1]!;
      return <div key={key} className="action-row">
        <AppLink className="btn btn--ghost" href={"/update_session/" + uuid + "/"}>Review draft · {uuid.slice(0, 8)}</AppLink>
        <button type="button" className="quiet-link" onClick={() => {
          if (confirm("Discard the local attachments for this session?")) void drafts(key, []);
        }}>Discard</button>
      </div>;
    })}
  </section>;
}

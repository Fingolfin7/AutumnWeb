import { useState, useSyncExternalStore } from "react";
import { faBookmark, faTimes } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { useToast } from "@/app/toasts";
import { deleteView, matchingView, saveView, savedViews, subscribeSavedViews, viewForPage, type ViewPage } from "./savedViews";

/* The saved views row: open one, save the current filters under a name, or
   remove one. Views live on this device (features/search/savedViews.ts) and
   open on any of Sessions, Charts and Insights. */
export function SavedViews({ page, current, onApply }: { page: ViewPage; current: URLSearchParams; onApply: (params: URLSearchParams) => void }) {
  const views = useSyncExternalStore(subscribeSavedViews, savedViews);
  const toast = useToast();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const active = matchingView(views, current, page);

  /* Not a <form>: the bar sits inside each page's filter form. */
  const onSave = () => {
    if (!name.trim()) return;
    const view = saveView(name, current, page);
    setNaming(false);
    setName("");
    toast.success(`Saved view ${view.name}.`);
  };

  return (
    <div className="saved-views" role="group" aria-label="Saved views">
      {views.map((view) => (
        <span key={view.id} className={`chip-btn${active?.id === view.id ? " is-active" : ""}`}>
          <button
            type="button"
            className="btn-icon"
            aria-pressed={active?.id === view.id}
            onClick={() => {
              const { params, unused } = viewForPage(view, page);
              onApply(params);
              if (unused.length) toast.info(`${view.name}: the ${unused.join(" and ")} isn't used on this page.`);
            }}
          >
            {view.name}
          </button>
          <button
            type="button"
            className="btn-icon chip-x"
            aria-label={`Delete saved view ${view.name}`}
            onClick={() => {
              if (window.confirm(`Delete the saved view ${view.name}?`)) deleteView(view.id);
            }}
          >
            <Icon icon={faTimes} />
          </button>
        </span>
      ))}
      {naming ? (
        <div className="saved-views">
          <label className="sr-only" htmlFor={`view-name-${page}`}>
            Name for this view
          </label>
          <input
            id={`view-name-${page}`}
            type="text"
            maxLength={60}
            placeholder="View name"
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setNaming(false);
              if (e.key === "Enter") {
                e.preventDefault(); // or the page's filter form submits
                onSave();
              }
            }}
          />
          <button className="btn btn--quiet" type="button" disabled={!name.trim()} onClick={onSave}>
            Save
          </button>
          <button className="btn btn--quiet" type="button" onClick={() => setNaming(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <button type="button" className="chip-btn" onClick={() => setNaming(true)}>
          <Icon icon={faBookmark} /> Save view
        </button>
      )}
    </div>
  );
}

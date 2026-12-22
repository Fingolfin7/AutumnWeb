import { Navigate, useLocation } from "react-router";
import { faBell, faImage, faChartBar, faSearch, faFileExport, faFileImport, faLayerGroup, faPlug, faTags, faUserCircle } from "@fortawesome/free-solid-svg-icons";
import { bootstrap } from "@/bootstrap";
import { csrfToken } from "@/lib/csrf";
import { clearPersistedQueries } from "@/app/persist";
import { useAccount, useProfilePreferences } from "@/features/profile/api";
import { ThemeControl } from "@/app/AccountMenu";
import { AppLink } from "@/app/links";
import { ReturnLink } from "@/app/PageHistory";
import { Icon } from "@/components/Icon";
import ProfilePage from "@/features/profile/ProfilePage";
import ContextsPage from "@/features/contexts-tags/ContextsPage";
import TagsPage from "@/features/contexts-tags/TagsPage";
import NotificationsPage from "@/features/notifications/NotificationsPage";
import { useBrowserPushState } from "@/features/notifications/BrowserPush";
import ImportPage from "@/features/import-export/ImportPage";
import ExportPage from "@/features/import-export/ExportPage";
import BackupPage from "@/features/backup/BackupPage";

const sections = [
  { id: "account", title: "Account", description: "Your details, timezone and sign-in", icon: faUserCircle },
  { id: "appearance", title: "Appearance", description: "Day or night, and the photo behind your clock", icon: faImage },
  { id: "defaults", title: "Reporting defaults", description: "Your usual ranges and chart size", icon: faChartBar },
  { id: "search", title: "Search preferences", description: "How closely related sessions should match", icon: faSearch },
  { id: "contexts", title: "Contexts", description: "Separate work, study and the rest of life", icon: faLayerGroup },
  { id: "tags", title: "Tags", description: "Connect projects with a shared theme", icon: faTags },
  { id: "notifications", title: "Reminders & notifications", description: "A nudge at the right time", icon: faBell },
  { id: "ai", title: "AI connections", description: "Model providers, related search and connected apps", icon: faPlug },
  { id: "import", title: "Import", description: "Bring your existing time into Autumn", icon: faFileImport },
  { id: "export", title: "Export", description: "Take your projects and journal with you", icon: faFileExport },
  { id: "backup", title: "Backup & restore", description: "A complete copy of your account, and putting one back", icon: faFileExport },
] as const;

/* Settings > Data: the account backup, then the CLI-compatible JSON import
   and export it sits beside. */
const DATA_SECTIONS = ["backup", "import", "export"];
const DATA_LINKS = [
  { id: "backup", title: "Backup & restore" },
  { id: "import", title: "Import" },
  { id: "export", title: "Export" },
];

const navigation = [
  { id: "account", title: "Account", icon: faUserCircle },
  { id: "appearance", title: "Appearance", icon: faImage },
  { id: "defaults", title: "Reporting", icon: faChartBar },
  { id: "notifications", title: "Reminders", icon: faBell },
  { id: "contexts", title: "Contexts", icon: faLayerGroup },
  { id: "tags", title: "Tags", icon: faTags },
  { id: "ai", title: "AI", icon: faPlug },
  { id: "backup", title: "Data", icon: faFileExport },
] as const;

export default function SettingsPage() {
  const location = useLocation();
  const prefs = useProfilePreferences();
  const account = useAccount();
  const push = useBrowserPushState();
  const connected = prefs.data ? Object.values(prefs.data.configured_api_keys).filter(Boolean).length : null;
  const stateText = (id: string) => {
    if (id === "ai" && connected !== null) return `${connected} connected`;
    if (id === "notifications" && push.data) return ({ denied: "Blocked", granted: "Allowed", default: "Not enabled", unavailable: "Unavailable", loading: "Checking" } as Record<string, string>)[push.data.state];
    if (id === "account") return account.data?.username;
    if (id === "backup") return "Backup, restore, import and export";
    if (id === "appearance" && prefs.data) return prefs.data.automatic_background ? "A new photo every day" : prefs.data.background.image_url ? "Your photo" : "No photo";
    return undefined;
  };
  const id = location.pathname.split("/")[2] || (window.matchMedia("(min-width: 1000px)").matches ? "account" : undefined);
  const section = sections.find((item) => item.id === id);
  const activeId = id === "search" ? "ai" : DATA_SECTIONS.includes(id ?? "") ? "backup" : id;
  return <div className={`settings-page${section ? " settings-page--section" : ""}`}>
    <header className="settings-heading">
      {section ? <ReturnLink className="settings-back" href="/settings/" aria-label="All settings"><span aria-hidden="true">&lsaquo;</span></ReturnLink> : null}
      <h1 className="page-title">{section?.title ?? "Settings"}</h1>
      <p>{section?.description ?? "Your account and workspace."}</p>
    </header>
    <div className="settings-layout">
      <nav className="settings-sections" aria-label="Settings sections">
        {navigation.map((item) => <AppLink key={item.id} href={`/settings/${item.id}/`} aria-current={activeId === item.id ? "page" : undefined}>
          <Icon icon={item.icon} /><span><strong>{item.title}</strong><small>{stateText(item.id) ?? sections.find(section => section.id === item.id)?.description}</small></span><span className="settings-chevron" aria-hidden="true">&rsaquo;</span>
        </AppLink>)}
      </nav>
      <div className="settings-content" key={id ?? "index"}>
        {DATA_SECTIONS.includes(id ?? "") ? <nav className="settings-data-links" aria-label="Data">{DATA_LINKS.map((link) => <AppLink key={link.id} className="text-link" aria-current={id === link.id ? "page" : undefined} href={`/settings/${link.id}/`}>{link.title}</AppLink>)}</nav> : null}
        {id === "appearance" ? <section className="slab slab-pad appearance-theme"><h2 className="disclose-title">Day or night</h2><p className="muted">Auto follows this device. Each device keeps its own choice.</p><ThemeControl /></section> : null}
        {["account", "appearance", "defaults", "search"].includes(id ?? "") ? <ProfilePage section={id as "account" | "appearance" | "defaults" | "search"} /> : id === "ai" ? <ProfilePage section="ai" /> : id === "contexts" ? <ContextsPage /> : id === "tags" ? <TagsPage /> : id === "notifications" ? <NotificationsPage /> : id === "import" ? <ImportPage /> : id === "export" ? <ExportPage /> : id === "backup" ? <BackupPage /> :<section className="settings-overview slab slab-pad"><h2>Your workspace</h2><dl><div><dt>Signed in as</dt><dd>{account.data?.username ?? bootstrap().user.username}</dd></div><div><dt>Timezone</dt><dd>{prefs.data?.timezone ?? bootstrap().profile.timezone}</dd></div><div><dt>Photo</dt><dd>{prefs.data?.automatic_background ? "A new photo every day" : prefs.data?.background.image_url ? "Yours" : "None"}</dd></div><div><dt>Reporting range</dt><dd>{prefs.data ? prefs.data.default_filter_unit.endsWith("_to_date") ? prefs.data.default_filter_unit.replaceAll("_", " ") : `${prefs.data.default_filter_value} ${prefs.data.default_filter_value === 1 ? prefs.data.default_filter_unit.slice(0, -1) : prefs.data.default_filter_unit}` : "Loading…"}</dd></div></dl><AppLink className="btn btn--secondary" href="/settings/account/">Edit account</AppLink></section>}
      </div>
    </div>
    {location.pathname === "/settings/" ? <form className="settings-logout" method="POST" action="/logout/" onSubmit={clearPersistedQueries}><input type="hidden" name="csrfmiddlewaretoken" value={csrfToken()} /><button className="btn btn--quiet" type="submit">Log out</button></form> : null}
  </div>;
}

/** Bookmarks and cached SPA links follow the same redirects as Django. */
export function LegacySettingsPage() {
  const { pathname, search, hash } = useLocation();
  const section = ({ profile: "account", contexts: "contexts", tags: "tags", notifications: "notifications", import: "import", export: "export" } as Record<string, string>)[pathname.split("/")[1] ?? ""];
  return <Navigate replace to={`/settings/${section ?? ""}/${search}${hash}`} />;
}

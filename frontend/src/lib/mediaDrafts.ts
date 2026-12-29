export type Draft = { id: string; file: Blob; caption: string; mode: "store" | "text" | "both" };

// One key per account and session. Blobs never enter the persisted query cache.
let connection: Promise<IDBDatabase> | undefined;
function database() {
  return (connection ??= new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open("autumn-media", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("drafts");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => resolve(open.result);
  }));
}

export async function draftKeys(): Promise<string[]> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const request = db.transaction("drafts").objectStore("drafts").getAllKeys();
    request.onsuccess = () => resolve(request.result.map(String));
    request.onerror = () => reject(request.error);
  });
}

export async function drafts(key: string, value?: Draft[]): Promise<Draft[]> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const tx = db.transaction("drafts", value ? "readwrite" : "readonly");
    const store = tx.objectStore("drafts");
    const request = !value ? store.get(key) : value.length ? store.put(value, key) : store.delete(key);
    tx.oncomplete = () => {
      if (value) window.dispatchEvent(new Event("autumn-media-change"));
      resolve(value ?? request.result ?? []);
    };
    tx.onabort = () => reject(tx.error);
  });
}

/* /insights/ is a new chat, /insights/<uuid>/ an existing one. */
export function chatPath(chatId?: string): string {
  return chatId ? `/insights/${chatId}/` : "/insights/";
}

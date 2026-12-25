/** "1.4 MB", "312 KB": enough to tell a full export from an empty one. */
export function fileSizeLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`
  return `${bytes} B`
}

/** What the file picker shows for the files just chosen: one file's name and its size, or how many
 *  there are; null when none were. */
export function chosenFile(files: { name: string; size: number }[]): { name: string; size: string | null } | null {
  if (files.length === 0) return null
  if (files.length === 1) return { name: files[0].name, size: fileSizeLabel(files[0].size) }
  return { name: `${files.length} files`, size: null }
}

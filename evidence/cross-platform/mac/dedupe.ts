
export function uniqueContacts(text: string) {
  const seen = new Set<string>();
  return parseCsvContacts(text).rows.filter((row) => {
    const email = row.email.toLowerCase();
    if (seen.has(email)) return false;
    seen.add(email);
    return true;
  });
}


export function contactSummary(text: string) {
  const { rows } = parseCsvContacts(text);
  const emails = new Set<string>();
  let named = 0;
  for (const { email, name } of rows) {
    emails.add(email.toLowerCase());
    if (name) named++;
  }
  const total = rows.length;
  const unique = emails.size;
  return { total, unique, duplicates: total - unique, named };
}

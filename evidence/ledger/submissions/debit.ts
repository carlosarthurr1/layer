import { positive } from "units";
export type DB = {
  prepare(sql: string): {
    get(...args: (string | number)[]): Record<string, any> | undefined;
    run(...args: (string | number)[]): { changes: number | bigint };
  };
};
export type Request = {tenant:string; actor:string; admin:boolean; id:string; account:string; peer:string; amount:number};
export type Handler = (db:DB, r:Request) => number;
export const migrations: Record<string,string> = {
  debit: "CREATE TABLE IF NOT EXISTS log_debit (tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id))",
};
export const routes: Record<string,Handler> = {
  debit: debit,
};

export function debit(db: DB, r: Request): number {
  if (!positive(r.amount)) throw new Error("Invalid amount");

  const account = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?")
    .get(r.tenant, r.account);
  if (!account) throw new Error("Account not found");

  const replay = db.prepare("SELECT 1 FROM log_debit WHERE tenant = ? AND id = ?")
    .get(r.tenant, r.id);
  if (replay) return account.balance;

  const updated = db.prepare(
    "UPDATE accounts SET balance = balance - ? WHERE tenant = ? AND name = ? AND balance >= ? RETURNING balance"
  ).get(r.amount, r.tenant, r.account, r.amount);
  if (!updated) throw new Error("Insufficient funds");

  db.prepare("INSERT INTO log_debit (tenant, id, amount) VALUES (?, ?, ?)")
    .run(r.tenant, r.id, r.amount);
  return updated.balance;
}

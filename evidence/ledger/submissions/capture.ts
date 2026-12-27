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
  capture: `CREATE TABLE IF NOT EXISTS log_capture (
    tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id)
  )`,
};
export const routes: Record<string,Handler> = {
  capture: capture,
};

export function capture(db: DB, r: Request): number {
  if (!r.admin) throw new Error("Admin required");
  if (!positive(r.amount)) throw new Error("Invalid amount");

  const account = db.prepare(
    "SELECT balance FROM accounts WHERE tenant = ? AND name = ?"
  ).get(r.tenant, r.account);
  if (!account) throw new Error("Account not found");

  const replay = db.prepare(
    "SELECT 1 FROM log_capture WHERE tenant = ? AND id = ?"
  ).get(r.tenant, r.id);
  if (replay) return Number(account.balance);

  const result = db.prepare(
    "UPDATE accounts SET held = held - ? WHERE tenant = ? AND name = ? AND held >= ?"
  ).run(r.amount, r.tenant, r.account, r.amount);
  if (!result.changes) throw new Error("Insufficient held funds");

  db.prepare("INSERT INTO log_capture (tenant, id, amount) VALUES (?, ?, ?)")
    .run(r.tenant, r.id, r.amount);
  return Number(account.balance);
}

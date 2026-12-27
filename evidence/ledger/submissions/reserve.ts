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
  reserve: "CREATE TABLE IF NOT EXISTS log_reserve (tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY(tenant,id))",
};
export const routes: Record<string,Handler> = {
  reserve: reserve,
};

export function reserve(db: DB, r: Request): number {
  if (!positive(r.amount)) throw new Error("Invalid amount");
  const account = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?")
    .get(r.tenant, r.account);
  if (!account) throw new Error("Account not found");
  const replay = db.prepare("SELECT 1 FROM log_reserve WHERE tenant = ? AND id = ?")
    .get(r.tenant, r.id);
  if (replay) return account.balance;
  if (account.balance < r.amount) throw new Error("Insufficient funds");

  db.prepare("UPDATE accounts SET balance = balance - ?, held = held + ? WHERE tenant = ? AND name = ?")
    .run(r.amount, r.amount, r.tenant, r.account);
  db.prepare("INSERT INTO log_reserve (tenant, id, amount) VALUES (?, ?, ?)")
    .run(r.tenant, r.id, r.amount);
  return account.balance - r.amount;
}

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
  payout: "CREATE TABLE IF NOT EXISTS log_payout (tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY(tenant,id))",
};
export const routes: Record<string,Handler> = {
  payout: payout,
};

export function payout(db: DB, r: Request): number {
  if (!r.admin) throw new Error("Admin required");
  if (!positive(r.amount)) throw new Error("Invalid amount");
  if (r.account === r.peer) throw new Error("Payout requires a different account");

  const account = db.prepare(
    "SELECT balance FROM accounts WHERE tenant = ? AND name = ?"
  ).get(r.tenant, r.account);
  if (!account) throw new Error("Account not found");

  const logged = db.prepare(
    "SELECT 1 FROM log_payout WHERE tenant = ? AND id = ?"
  ).get(r.tenant, r.id);
  if (logged) return account.balance;

  const debit = db.prepare(
    "UPDATE accounts SET held = held - ? WHERE tenant = ? AND name = ? AND held >= ?"
  ).run(r.amount, r.tenant, r.account, r.amount);
  if (!debit.changes) throw new Error("Insufficient held funds");

  const credit = db.prepare(
    "UPDATE accounts SET balance = balance + ? WHERE tenant = ? AND name = ?"
  ).run(r.amount, r.tenant, r.peer);
  if (!credit.changes) throw new Error("Peer not found");

  db.prepare("INSERT INTO log_payout (tenant, id, amount) VALUES (?, ?, ?)").run(
    r.tenant, r.id, r.amount
  );
  return account.balance;
}
